"""Everything that touches the system: lsblk, by-id links, the root helper, job state.

DISKRESCUE_DEMO=<state> (idle | running | done) serves fixture data instead, for the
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
CHOICE = Path(os.environ.get("DISKRESCUE_STATE_DIR", "/var/lib/diskrescue")) / "auswahl.json"
FIXTURES = Path(__file__).resolve().parent.parent / "tests" / "fixtures"
DEMO = os.environ.get("DISKRESCUE_DEMO", "")
RUNNING = ("preparing", "imaging", "mounting", "scanning", "copying", "carving")
_smart_cache: dict[str, tuple[float, dict]] = {}


class HelperError(Exception):
    pass


def helper(*args: str, timeout: int = 120) -> str:
    if DEMO:
        return ""
    r = subprocess.run([*HELPER, *args], capture_output=True, text=True, timeout=timeout)
    if r.returncode != 0:
        msg = r.stderr.strip().removeprefix("helper: ") or "Unbekannter Fehler"
        raise HelperError(msg)
    return r.stdout


def _fixture(name: str):
    return json.loads((FIXTURES / name).read_text())


def list_disks() -> list[dict]:
    if DEMO:
        data = _fixture("lsblk.json")
        ids = {"sda": "usb-WD_Elements_2621_575834-0:0", "sdb": "usb-Seagate_Expansion_NAA5-0:0"}
        return disks.parse_lsblk(data, ids)
    out = subprocess.run(
        ["lsblk", "-J", "-b", "-o", "NAME,TYPE,SIZE,MODEL,SERIAL,TRAN,FSTYPE,LABEL,MOUNTPOINT"],
        capture_output=True, text=True, check=True, timeout=30,
    ).stdout
    links = {}
    if BYID.is_dir():
        links = {p.name: os.path.basename(os.path.realpath(p)) for p in BYID.iterdir()}
    return disks.parse_lsblk(json.loads(out), disks.pick_ids(links))


def smart(disk: dict) -> dict:
    """SMART summary, cached 10 min: a dying disk should not be polled every page view."""
    if DEMO:
        name = {"sda": "smart-warn.json", "sdb": "smart-ok.json"}.get(disk["name"])
        return disks.smart_summary(_fixture(name) if name else None)
    if not disk["id"] or disk["boot"]:
        return disks.smart_summary(None)
    hit = _smart_cache.get(disk["id"])
    if hit and time.monotonic() - hit[0] < 600:
        return hit[1]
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
    if DEMO:
        return {"src": "usb-WD_Elements_2621_575834-0:0", "dst": "usb-Seagate_Expansion_NAA5-0:0",
                "retries": "1"}
    try:
        return json.loads(CHOICE.read_text())
    except (OSError, ValueError):
        return {}


def save_choice(choice: dict) -> None:
    CHOICE.parent.mkdir(parents=True, exist_ok=True)
    tmp = CHOICE.with_suffix(".tmp")
    tmp.write_text(json.dumps(choice))
    tmp.replace(CHOICE)


def job_active() -> bool:
    if DEMO:
        return DEMO == "running"
    r = subprocess.run(["systemctl", "is-active", "--quiet", "diskrescue-job"], timeout=10)
    return r.returncode == 0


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
    mapf = Path(state.get("out", "")) / "abbild.map"
    try:
        state["progress"] = mapfile.parse(mapf.read_text())
    except OSError:
        pass
    return state
