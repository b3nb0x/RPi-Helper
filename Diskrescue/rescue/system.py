"""Everything that touches the system: lsblk, by-id links, the root helper, job state.

DISKRESCUE_DEMO=<state> (idle | running | done | raid) serves fixture data instead, for the
screenshots in the Readme and for local development. Never set on the box.
"""
# SPDX-License-Identifier: Apache-2.0
import json
import os
import subprocess
import time
from pathlib import Path

from . import disks, mapfile

HELPER = ["sudo", "-n", "/usr/local/lib/diskrescue/helper"]
BYID = Path("/dev/disk/by-id")
STATE = Path("/run/diskrescue/state.json")
SOURCES = Path("/var/lib/diskrescue-root/sources")  # written by the helper only
CHOICE = Path(os.environ.get("DISKRESCUE_STATE_DIR", "/var/lib/diskrescue")) / "auswahl.json"
FIXTURES = Path(__file__).resolve().parent.parent / "tests" / "fixtures"
DEMO = os.environ.get("DISKRESCUE_DEMO", "")
RUNNING = ("preparing", "imaging", "mounting", "scanning", "assembling", "repairing",
           "copying", "carving", "undeleting")
DEMO_IDS = {"sda": "usb-WD_Elements_2621_575834-0:0", "sdb": "usb-Seagate_Expansion_NAA5-0:0",
            **{f"sd{c}": f"ata-WDC_WD40EFRX-68N32N0_WD-WCC7K{i}" for i, c in enumerate("cde", 1)}}
_smart_cache: dict[str, tuple[float, dict]] = {}


class HelperError(Exception):
    pass


def former_sources() -> frozenset[str]:
    """by-id names of every disk ever chosen as defective (the helper never targets them)."""
    try:
        return frozenset(SOURCES.read_text().split())
    except OSError:
        return frozenset()


def helper(*args: str, timeout: int = 120) -> str:
    if DEMO:
        return ""
    r = subprocess.run([*HELPER, *args], capture_output=True, text=True, timeout=timeout)
    if r.returncode != 0:
        # last line: the helper's own message; shell warnings may come before it (VM test)
        lines = r.stderr.strip().splitlines()
        msg = lines[-1].removeprefix("helper: ") if lines else "Unbekannter Fehler"
        raise HelperError(msg)
    return r.stdout


def _fixture(name: str):
    return json.loads((FIXTURES / name).read_text())


def list_disks() -> list[dict]:
    if DEMO:
        data = _fixture("lsblk-raid.json" if DEMO == "raid" else "lsblk.json")
        return disks.parse_lsblk(data, DEMO_IDS)
    out = subprocess.run(
        ["lsblk", "-J", "-b", "-o",
         "NAME,TYPE,SIZE,MODEL,SERIAL,TRAN,FSTYPE,LABEL,UUID,MOUNTPOINT"],
        capture_output=True, text=True, check=True, timeout=30,
    ).stdout
    links = {}
    if BYID.is_dir():
        links = {p.name: os.path.basename(os.path.realpath(p)) for p in BYID.iterdir()}
    return disks.parse_lsblk(json.loads(out), disks.pick_ids(links))


def smart(disk: dict) -> dict:
    """SMART summary, cached 10 min: a dying disk should not be polled every page view."""
    if DEMO:
        name = {"sda": "smart-warn.json", "sdd": "smart-warn.json"}.get(disk["name"],
                                                                         "smart-ok.json")
        return disks.smart_summary(_fixture(name) if name else None)
    if not disk["id"] or disk["boot"]:
        return disks.smart_summary(None)
    hit = _smart_cache.get(disk["id"])
    if hit and time.monotonic() - hit[0] < 600:
        return hit[1]
    if job_active():
        # never poke a dying disk with smartctl (up to 60 s) while ddrescue reads it
        return hit[1] if hit else disks.smart_summary(None)
    try:
        data = json.loads(helper("smart", f"/dev/disk/by-id/{disk['id']}", timeout=60))
    except (HelperError, ValueError, subprocess.TimeoutExpired):
        data = None
    summary = disks.smart_summary(data)
    _smart_cache[disk["id"]] = (time.monotonic(), summary)
    return summary


def power_warning() -> str:
    if DEMO:
        return ""
    try:
        r = subprocess.run(["vcgencmd", "get_throttled"], capture_output=True, text=True,
                           timeout=5)
    except (OSError, subprocess.TimeoutExpired):
        return ""
    return disks.throttled_warning(r.stdout)


def load_choice() -> dict:
    """{"src": [by-id names], "dst": by-id name, "retries": "0"|"1"|"3"}."""
    if DEMO == "raid":
        return {"src": [DEMO_IDS["sdc"], DEMO_IDS["sdd"]], "dst": DEMO_IDS["sdb"],
                "retries": "1"}
    if DEMO:
        return {"src": [DEMO_IDS["sda"]], "dst": DEMO_IDS["sdb"], "retries": "1"}
    try:
        choice = json.loads(CHOICE.read_text())
    except (OSError, ValueError):
        return {}
    if isinstance(choice.get("src"), str):  # saved by v0.1: one source disk
        choice["src"] = [choice["src"]]
    return choice


def save_choice(choice: dict) -> None:
    CHOICE.parent.mkdir(parents=True, exist_ok=True)
    tmp = CHOICE.with_suffix(".tmp")
    tmp.write_text(json.dumps(choice))
    tmp.replace(CHOICE)


def job_active() -> bool:
    """Anything but inactive/failed counts: while the job is "deactivating" (cleanup, unmount)
    eject, power-off and a new start must still be refused."""
    if DEMO:
        return DEMO == "running"
    r = subprocess.run(["systemctl", "is-active", "diskrescue-job"], capture_output=True,
                       text=True, timeout=10)
    return r.stdout.strip() not in ("inactive", "failed", "")


def job_state() -> dict:
    """state.json written by scripts/job, plus mapfile progress and "unterbrochen"."""
    if DEMO in ("running", "done"):
        state = _fixture(f"state-{DEMO}.json")
        progress = mapfile.parse((FIXTURES / "abbild.map").read_text())
        if DEMO == "done":
            progress.update(rescued=progress["size"] - progress["bad"], todo=0, percent=99.9)
        state["progress"] = progress
        return state
    try:
        state = json.loads(STATE.read_text())
    except (OSError, ValueError):
        return {"phase": "idle"}
    if state.get("phase") in RUNNING and not job_active():
        state["phase"] = "interrupted"
    # the disk being copied right now; after the copy: the (first) result folder
    mapf = Path(state.get("map") or Path(state.get("out", "")) / "abbild.map")
    try:
        state["progress"] = mapfile.parse(mapf.read_text())
    except OSError:
        pass
    return state
