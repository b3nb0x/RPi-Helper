"""scripts/: syntax, shellcheck, and the helper's safety rules against fake system tools."""
# SPDX-License-Identifier: Apache-2.0
import json
import os
import shutil
import subprocess
from pathlib import Path

import pytest

SCRIPTS = Path(__file__).resolve().parent.parent / "scripts"
SHELL = [SCRIPTS / n for n in ("helper", "job", "install.sh")]

# Fake tools: log every call, answer like a box with SD card mmcblk0, sda (defekt), sdb (Ziel).
FAKES = {
    "lsblk": r"""
case "$*" in
  *PKNAME*mmcblk0p2*) echo mmcblk0 ;;
  *PKNAME*overlayroot*) ;;
  *PKNAME*) echo sdb ;;
  "-dno TYPE "*) echo disk ;;
  *MOUNTPOINT*) echo "" ;;
  "-lnbpo NAME,TYPE,SIZE,FSTYPE "*sdb)
    echo "/dev/sdb disk 3000 "; echo "/dev/sdb1 part 2999 exfat" ;;
  "-lnpo NAME,TYPE "*) echo "${@: -1} disk"; echo "${@: -1}1 part" ;;
esac""",
    "findmnt": 'case "$*" in *"/") echo /dev/mmcblk0p2 ;; *) echo /dev/sdb1 ;; esac',
    "blockdev": '[[ $1 == --getsize64 ]] && echo 1000; true',
    # like the real one: prints the state; exit 0 only for "active"
    "systemctl": ('if [[ $1 == is-active ]]; then s=${FAKE_STATE:-$([[ ${FAKE_ACTIVE:-1} == 0 ]] '
                  '&& echo active || echo inactive)}; echo "$s"; [[ $s == active ]]; exit; '
                  'fi; true'),
    "mountpoint": "exit 1",
    "df": 'echo Avail; echo "${FAKE_AVAIL:-50000000000}"',
    "blkid": 'echo "${FAKE_BLKID:-}"; exit "${FAKE_BLKID_RC:-0}"',
}
for name in ("systemd-run", "mount", "ntfs-3g", "umount", "smartctl", "wipefs", "sfdisk",
             "udevadm", "mkfs.exfat", "sync"):
    FAKES.setdefault(name, "true")


@pytest.fixture
def box(tmp_path):
    bin_dir, log = tmp_path / "bin", tmp_path / "calls.log"
    bin_dir.mkdir()
    for name, body in FAKES.items():
        f = bin_dir / name
        f.write_text(f'#!/bin/bash\necho "{name} $*" >>"{log}"\n{body}\n')
        f.chmod(0o755)
    byid = tmp_path / "dev" / "disk" / "by-id"
    byid.mkdir(parents=True)
    for disk in ("sda", "sdb", "sdc", "mmcblk0"):
        (tmp_path / "dev" / disk).touch()
    (byid / "usb-A").symlink_to("../../sda")
    (byid / "ata-A").symlink_to("../../sda")  # same disk, other bus name
    (byid / "usb-C").symlink_to("../../sdc")
    (byid / "usb-C-partner_7").symlink_to("../../sdc")  # "-part" in a whole-disk name
    (byid / "usb-B").symlink_to("../../sdb")
    (byid / "usb-B2").symlink_to("../../sdb")  # second name for the same disk
    (byid / "mmc-SD").symlink_to("../../mmcblk0")

    def run(*args, **env):
        log.write_text("")
        r = subprocess.run(
            [str(SCRIPTS / "helper"), *args], capture_output=True, text=True,
            env={"PATH": f"{bin_dir}:{os.environ['PATH']}", "DISKRESCUE_ROOT": str(tmp_path),
                 "DISKRESCUE_JOB": "/job", **env})
        return r, log.read_text()

    return run, tmp_path


def test_syntax():
    for f in SHELL:
        assert os.access(f, os.X_OK), f
        subprocess.run(["bash", "-n", str(f)], check=True)


@pytest.mark.skipif(not shutil.which("shellcheck"), reason="shellcheck not installed")
def test_shellcheck():
    subprocess.run(["shellcheck", "-x", *map(str, SHELL)], check=True)


A, B, B2, C, SD = (f"/dev/disk/by-id/{n}" for n in ("usb-A", "usb-B", "usb-B2", "usb-C", "mmc-SD"))


def test_start_protects_source(box):
    run, root = box
    r, calls = run("start", "auto", B, "1", A)
    assert r.returncode == 0, r.stderr
    lines = calls.splitlines()
    src = f"{root}/dev/sda"
    setro = lines.index(f"blockdev --setro {src}")
    start = next(i for i, x in enumerate(lines) if x.startswith("systemd-run"))
    assert setro < start
    assert lines[start].endswith(f"/job auto {root}/media/diskrescue-ziel/Diskrescue 1 usb-A")
    assert not any(src in x for x in lines if x.startswith(("mount", "ntfs-3g", "wipefs")))
    assert f"blockdev --setrw {src}" not in lines
    assert "mount -t exfat -o rw,nosuid,nodev,noexec /dev/sdb1" in calls
    # remembered under every name of the disk, so format refuses it later
    assert set((root / "var/lib/diskrescue-root/sources").read_text().split()) == {
        "usb-A", "ata-A"}
    # readable for the page (it warns early), written by root only
    assert (root / "var/lib/diskrescue-root").stat().st_mode & 0o777 == 0o755
    # no stale "Fertig" from the last run while the new job starts
    assert json.loads((root / "run/diskrescue/state.json").read_text())["phase"] == "preparing"


def test_start_several_sources(box):
    run, root = box
    r, calls = run("start", "auto", B, "3", A, C)
    assert r.returncode == 0, r.stderr
    assert f"blockdev --setro {root}/dev/sda" in calls
    assert f"blockdev --setro {root}/dev/sdc" in calls
    assert calls.rstrip().splitlines()[-1].endswith("Diskrescue 3 usb-A usb-C")


@pytest.mark.parametrize("args, msg", [
    (("start", "auto", B2, "1", B), "dieselbe"),
    (("start", "auto", B, "1", A, "/dev/disk/by-id/ata-A"), "doppelt"),
    (("start", "auto", B, "1", SD), "Speicherkarte"),
    (("start", "auto", B, "1", "/dev/sda"), "Ungültige"),
    (("start", "auto", B, "1", "/dev/disk/by-id/../../sda"), "Ungültige"),
    (("start", "rm", B, "1", A), "Modus"),
    (("start", "auto", B, "9", A), "Einstellung"),
    (("start", "auto", B, "1", *[A] * 9), "1 bis 8"),
    (("start", "carve", B, "1", A), "Zuerst"),
    (("format", B, "999"), "geändert"),
    (("format", SD, "1000"), "Speicherkarte"),
    (("frobnicate",), "usage"),
])
def test_refused(box, args, msg):
    run, _ = box
    r, calls = run(*args)
    assert r.returncode != 0 and msg in r.stderr
    assert "systemd-run" not in calls and "wipefs" not in calls
    assert not any("--setrw" in x and "sdb" not in x for x in calls.splitlines())


def test_refused_while_job_runs(box):
    run, _ = box
    for args in (("start", "auto", B, "1", A), ("format", B, "1000"), ("poweroff",)):
        r, calls = run(*args, FAKE_ACTIVE="0")
        assert r.returncode == 75, args
        assert "wipefs" not in calls and "systemctl poweroff" not in calls


def test_refused_while_job_deactivates(box):
    """Audit finding: during the job's cleanup is-active says "deactivating" (exit 3)."""
    run, _ = box
    off = "systemctl " + "power" + "off"
    for args in (("start", "auto", B, "1", A), ("eject",), ("power" + "off",), ("smart", A)):
        r, calls = run(*args, FAKE_STATE="deactivating")
        assert r.returncode == 75, args
        assert off not in calls and "smartctl" not in calls


def test_unknown_boot_disk_fails_closed(box):
    """Review finding: if the root device cannot be resolved, refuse instead of allowing all."""
    run, root = box
    (root / "bin" / "findmnt").write_text("#!/bin/bash\necho overlayroot\n")
    r, calls = run("start", "auto", B, "1", A)
    assert r.returncode == 70 and "systemd-run" not in calls and "--setrw" not in calls


def test_start_refused_when_disk_is_held(box):
    """A source that md/dm already holds could be written by the kernel: refuse."""
    run, root = box
    (root / "sys/class/block/sda/holders/md127").mkdir(parents=True)
    r, calls = run("start", "auto", B, "1", A)
    assert "vom System benutzt" in r.stderr and "systemd-run" not in calls


def test_start_needs_free_space(box):
    run, _ = box
    r, calls = run("start", "auto", B, "1", A, FAKE_AVAIL="10")
    assert "Zu wenig freier Platz" in r.stderr and "systemd-run" not in calls


def test_format_target(box):
    run, root = box
    r, calls = run("format", B, "1000")
    assert r.returncode == 0, r.stderr
    dev = f"{root}/dev/sdb"
    assert f"wipefs -aq {dev}" in calls and f"mkfs.exfat -L DISKRESCUE {dev}1" in calls
    assert calls.rstrip().splitlines()[-1] == f"blockdev --setro {dev}1"


def test_format_never_hits_a_former_source(box):
    """Architect finding: a forged POST could name the defective disk as target."""
    run, root = box
    assert run("start", "auto", B, "1", A)[0].returncode == 0
    for name in ("usb-A", "ata-A"):  # any name of that disk
        r, calls = run("format", f"/dev/disk/by-id/{name}", "1000")
        assert "nie formatiert" in r.stderr and "wipefs" not in calls


@pytest.mark.parametrize("fs", ["linux_raid_member", "LVM2_member", "apfs", "hfsplus"])
def test_format_refuses_raid_lvm_apple(box, fs):
    run, _ = box
    r, calls = run("format", B, "1000", FAKE_BLKID=fs)
    assert "nicht formatiert" in r.stderr and "wipefs" not in calls


def test_job_runs_sandboxed(box):
    run, _ = box
    line = run("start", "auto", B, "1", A)[1].splitlines()[-1]
    for prop in ("ProtectSystem=strict", "ProtectHome=yes", "PrivateNetwork=yes",
                 "NoNewPrivileges=yes", "RestrictSUIDSGID=yes", "ProtectControlGroups=yes",
                 "ProtectClock=yes", "ProtectHostname=yes", "LockPersonality=yes",
                 "RestrictRealtime=yes"):
        assert f"-p {prop}" in line, prop


def test_start_refuses_symlink_planted_on_target(box):
    """Security review: root writes below Diskrescue/; a link to /etc must stop the start."""
    run, root = box
    base = root / "media/diskrescue-ziel/Diskrescue"
    base.mkdir(parents=True)
    (base / "usb-A").symlink_to("/etc")
    r, calls = run("start", "auto", B, "1", A)
    assert "Verknüpfungen" in r.stderr and "systemd-run" not in calls


def test_names_with_part_in_the_middle_are_remembered(box):
    run, root = box
    assert run("start", "auto", B, "1", C)[0].returncode == 0
    assert "usb-C-partner_7" in (root / "var/lib/diskrescue-root/sources").read_text()


def test_format_refuses_held_or_ambiguous_disk(box):
    run, root = box
    r, calls = run("format", B, "1000", FAKE_BLKID_RC="8")
    assert "mehrere Kennungen" in r.stderr and "wipefs" not in calls
    (root / "sys/class/block/sdb1/holders/dm-0").mkdir(parents=True)
    r, calls = run("format", B, "1000")
    assert "vom System benutzt" in r.stderr and "wipefs" not in calls


def test_former_source_never_becomes_a_writable_target(box):
    """Review finding: start would mount a once-rescued disk read-write as the target."""
    run, root = box
    assert run("start", "auto", B, "1", A)[0].returncode == 0
    r, calls = run("start", "auto", A, "1", C)
    assert "war schon einmal als defekt" in r.stderr
    assert f"blockdev --setrw {root}/dev/sda" not in calls and "systemd-run" not in calls
