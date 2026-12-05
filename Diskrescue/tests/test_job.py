"""scripts/job against fake system tools: the RAID and repair paths never write a source."""
# SPDX-License-Identifier: Apache-2.0
import json
import os
import re
import subprocess
from pathlib import Path

import pytest

APP = Path(__file__).resolve().parent.parent
JOB = APP / "scripts" / "job"

# Box with RAID images: every image loop has one partition loopNp1.
# FAKE_FS: what blkid says about image partitions; md devices always hold ext4.
FAKES = {
    "ddrescue": r"""
img=${@: -2:1}; map=${@: -1}; touch "$img"
case " $FAKE_BAD " in *" ${img%/abbild.img} "*|*" $(basename "$(dirname "$img")") "*)
  printf '0x0 +\n0x0 0x800 +\n0x800 0x800 -\n' >"$map" ;;
*) printf '0x0 +\n0x0 0x1000 +\n' >"$map" ;; esac""",
    "losetup": r"""
case "$*" in
  -nO*) ;;
  *--show*) n=$(cat "$LOOPN" 2>/dev/null || echo 0)
    echo $((n + 1)) >"$LOOPN"; echo "/dev/loop$n" ;;
esac""",
    "lsblk": r'[[ $1 == -lnpo ]] && { echo "${@: -1} loop"; echo "${@: -1}p1 part"; }; true',
    "blkid": r"""
dev=${@: -1}
case "$*" in
  *UUID*) echo aaaa-bbbb ;;
  *) case $dev in
       /dev/md/*) echo ext4 ;;
       /dev/loop*p1) echo "${FAKE_FS:-linux_raid_member}" ;;
     esac ;;
esac""",
    "mdadm": r"""
case "$*" in
  --examine*) printf 'MD_LEVEL=raid5\nMD_DEVICES=3\nMD_NAME=DiskStation:2\n'
    [[ $* != *--export* && " ${FAKE_REC:-} " == *" ${@: -1} "* ]] &&
      echo "Recovery Offset : 8 sectors"
    printf 'MD_DEV_UUID=%s\n' "${@: -1}" ;;
esac""",
    "ntfs-3g": r'[[ $* == *"/dev/mapper/"* ]]',  # only the repaired overlay mounts
    "mount": r'[[ $* != *ntfs3* ]]',
    "rsync": r'mkdir -p "${@: -1}"; touch "${@: -1}/brief.txt"',
    "mountpoint": "exit 1",
    "systemctl": "true",
}
for name in ("blockdev", "udevadm", "dmsetup", "umount", "ntfsfix", "dd", "vgs",
             "photorec", "tsk_recover"):
    FAKES.setdefault(name, "true")


@pytest.fixture
def job(tmp_path):
    bin_dir, log = tmp_path / "bin", tmp_path / "calls.log"
    bin_dir.mkdir()
    for name, body in FAKES.items():
        f = bin_dir / name
        f.write_text(f'#!/bin/bash\necho "{name} $*" >>"{log}"\n{body}\n')
        f.chmod(0o755)
    base = tmp_path / "ziel" / "Diskrescue"

    def run(*args, **env):
        r = subprocess.run(
            [str(JOB), args[0], str(base), *args[1:]], capture_output=True, text=True,
            env={"PATH": f"{bin_dir}:{os.environ['PATH']}", "DISKRESCUE_ROOT": str(tmp_path),
                 "DISKRESCUE_APP": str(APP), "LOOPN": str(tmp_path / "loopn"), **env})
        state = json.loads((tmp_path / "run/diskrescue/state.json").read_text())
        return r, state, log.read_text().splitlines(), base

    return run


def source_safe(calls):
    """Only blockdev --setro and ddrescue may name a source disk."""
    for c in calls:
        if "/dev/disk/by-id" in c or "/dev/sd" in c:
            assert c.startswith(("blockdev --setro", "ddrescue")), c


def test_raid5_assembled_from_overlays(job):
    r, state, calls, base = job("auto", "1", "usb-A", "usb-B", "usb-C")
    assert r.returncode == 0, r.stderr
    assert state["phase"] == "done" and state["files"] == 1
    source_safe(calls)
    assert all(c.startswith("losetup -r") for c in calls
               if c.startswith("losetup") and "abbild.img" in c)
    assemble = [c for c in calls if c.startswith("mdadm --assemble")]
    assert len(assemble) == 1
    assert re.fullmatch(r"mdadm --assemble --readonly --run /dev/md/diskrescue-(\d+)-1"
                        r"( /dev/mapper/diskrescue-\1-ovl-\d){3}", assemble[0]), assemble
    # every overlay sits on an image partition, never on a disk
    tables = [c for c in calls if c.startswith("dmsetup create")]
    assert len(tables) == 3 and all(" snapshot /dev/loop" in c for c in tables)
    assert (base / "Verbund-DiskStation-2" / "Dateien" / "Teil-1" / "brief.txt").exists()
    md = assemble[0].split()[4]
    assert f"mdadm --stop {md}" in calls  # cleaned up
    assert not (base / ".arbeit").exists()


def test_raid5_member_with_holes_left_out(job):
    r, state, calls, _ = job("auto", "0", "usb-A", "usb-B", "usb-C", FAKE_BAD="usb-B")
    assert r.returncode == 0, r.stderr
    assemble = next(c for c in calls if c.startswith("mdadm --assemble"))
    assert len(re.findall(r"/dev/mapper/diskrescue-\d+-ovl-", assemble)) == 2
    assert "fehlt eine Platte" in state["message"]
    assert not any(c.startswith("ddrescue -d -r") for c in calls)  # retries 0


def test_raid_too_few_members_waits_for_the_rest(job):
    r, state, calls, _ = job("auto", "1", "usb-A")
    assert r.returncode == 0, r.stderr
    assert state["phase"] == "incomplete" and "1 von 3" in state["message"]
    assert not any(c.startswith(("mdadm --assemble", "photorec")) for c in calls)


def test_ntfs_repaired_on_overlay_only(job):
    r, state, calls, base = job("auto", "1", "usb-A", FAKE_FS="ntfs")
    assert r.returncode == 0, r.stderr
    assert state["phase"] == "done" and state["files"] == 1
    source_safe(calls)
    fix = [c for c in calls if c.startswith(("ntfsfix", "dd "))]
    assert fix and all(re.search(r"/dev/mapper/diskrescue-\d+-ovl-", c) for c in fix)
    # the repair overlay is gone right after its volume, its COW space freed
    drop = calls.index(next(c for c in calls if c.startswith("dmsetup remove")))
    assert drop < calls.index(next(c for c in calls if c.startswith("losetup -d")))
    assert (base / "usb-A" / "Dateien-repariert" / "Partition-1" / "brief.txt").exists()


def test_carve_uses_photorec_default_file_types(job):
    """VM test: "everything" made photorec report 13050 dovecot files from zero blocks."""
    job("auto", "1", "usb-A", FAKE_FS="ext4")  # an image to carve from
    r, state, calls, _ = job("carve", "1", "usb-A", FAKE_FS="ext4")
    assert r.returncode == 0, r.stderr
    rec = [c for c in calls if c.startswith("photorec")]
    assert rec and not any("everything" in c for c in rec)


def test_raid_member_still_rebuilding_is_left_out(job):
    """VM test: the NAS died while rebuilding onto one disk."""
    r, state, calls, _ = job("auto", "1", "usb-A", "usb-B", "usb-C", FAKE_REC="/dev/loop2p1")
    assert r.returncode == 0, r.stderr
    assemble = next(c for c in calls if c.startswith("mdadm --assemble"))
    assert len(re.findall(r"/dev/mapper/diskrescue-\d+-ovl-", assemble)) == 2
    tables = [c for c in calls if c.startswith("dmsetup create")]
    assert not any(" snapshot /dev/loop2p1 " in c for c in tables)


def test_raid_too_few_with_one_rebuilding_says_why(job):
    r, state, _, _ = job("auto", "1", "usb-A", "usb-C", FAKE_REC="/dev/loop1p1")
    assert r.returncode == 0, r.stderr
    assert state["phase"] == "incomplete"
    assert "neu aufgebaut" in state["message"] and "anschließen" not in state["message"]


def test_carve_again_replaces_the_old_finds(job):
    _, _, _, base = job("auto", "1", "usb-A", FAKE_FS="ext4")
    old = base / "usb-A" / "Gefunden" / "datei.1"
    old.mkdir(parents=True)
    (old / "f0001.jpg").write_text("x")
    r, state, _, _ = job("carve", "1", "usb-A", FAKE_FS="ext4")
    assert r.returncode == 0, r.stderr
    assert not old.exists() and state["files"] == 0
