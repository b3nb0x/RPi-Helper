"""scripts/: syntax, shellcheck, and the helper's safety rules against fake system tools."""
# SPDX-License-Identifier: Apache-2.0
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
    "systemctl": '[[ $1 == is-active ]] && exit "${FAKE_ACTIVE:-1}"; true',
    "mountpoint": "exit 1",
    "df": 'echo Avail; echo "${FAKE_AVAIL:-5000000000}"',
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
    for disk in ("sda", "sdb", "mmcblk0"):
        (tmp_path / "dev" / disk).touch()
    (byid / "usb-A").symlink_to("../../sda")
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


def test_start_protects_source(box):
    run, root = box
    r, calls = run("start", "auto", "/dev/disk/by-id/usb-A", "/dev/disk/by-id/usb-B", "1")
    assert r.returncode == 0, r.stderr
    lines = calls.splitlines()
    src = f"{root}/dev/sda"
    setro = lines.index(f"blockdev --setro {src}")
    start = next(i for i, x in enumerate(lines) if x.startswith("systemd-run"))
    assert setro < start
    assert lines[start].endswith(f"/job auto /dev/disk/by-id/usb-A "
                                 f"{root}/media/diskrescue-ziel/Diskrescue/usb-A 1")
    assert not any(src in x for x in lines if x.startswith(("mount", "ntfs-3g", "wipefs")))
    assert f"blockdev --setrw {src}" not in lines
    assert "mount -t exfat -o rw,nosuid,nodev,noexec /dev/sdb1" in calls


@pytest.mark.parametrize("args, msg", [
    (("start", "auto", "/dev/disk/by-id/usb-B", "/dev/disk/by-id/usb-B2", "1"), "dieselbe"),
    (("start", "auto", "/dev/disk/by-id/mmc-SD", "/dev/disk/by-id/usb-B", "1"), "Speicherkarte"),
    (("start", "auto", "/dev/sda", "/dev/disk/by-id/usb-B", "1"), "Ungültige"),
    (("start", "auto", "/dev/disk/by-id/../../sda", "/dev/disk/by-id/usb-B", "1"), "Ungültige"),
    (("start", "rm", "/dev/disk/by-id/usb-A", "/dev/disk/by-id/usb-B", "1"), "Modus"),
    (("start", "auto", "/dev/disk/by-id/usb-A", "/dev/disk/by-id/usb-B", "9"), "Einstellung"),
    (("format", "/dev/disk/by-id/usb-B", "999"), "geändert"),
    (("format", "/dev/disk/by-id/mmc-SD", "1000"), "Speicherkarte"),
    (("frobnicate",), "usage"),
])
def test_refused(box, args, msg):
    run, _ = box
    r, calls = run(*args)
    assert r.returncode != 0 and msg in r.stderr
    assert "systemd-run" not in calls and "wipefs" not in calls and "--setrw" not in calls


def test_refused_while_job_runs(box):
    run, _ = box
    for args in (("start", "auto", "/dev/disk/by-id/usb-A", "/dev/disk/by-id/usb-B", "1"),
                 ("format", "/dev/disk/by-id/usb-B", "1000"), ("poweroff",)):
        r, calls = run(*args, FAKE_ACTIVE="0")
        assert r.returncode == 75, args
        assert "wipefs" not in calls and "systemctl poweroff" not in calls


def test_unknown_boot_disk_fails_closed(box, tmp_path):
    """Review finding: if the root device cannot be resolved, refuse instead of allowing all."""
    run, root = box
    (root / "bin" / "findmnt").write_text("#!/bin/bash\necho overlayroot\n")
    r, calls = run("start", "auto", "/dev/disk/by-id/usb-A", "/dev/disk/by-id/usb-B", "1")
    assert r.returncode == 70 and "systemd-run" not in calls and "--setrw" not in calls


def test_start_needs_free_space(box):
    run, _ = box
    r, calls = run("start", "auto", "/dev/disk/by-id/usb-A", "/dev/disk/by-id/usb-B", "1",
                   FAKE_AVAIL="10")
    assert "Zu wenig freier Platz" in r.stderr and "systemd-run" not in calls


def test_format_target(box):
    run, root = box
    r, calls = run("format", "/dev/disk/by-id/usb-B", "1000")
    assert r.returncode == 0, r.stderr
    dev = f"{root}/dev/sdb"
    assert f"wipefs -aq {dev}" in calls and f"mkfs.exfat -L DISKRESCUE {dev}1" in calls
    assert calls.rstrip().splitlines()[-1] == f"blockdev --setro {dev}1"
