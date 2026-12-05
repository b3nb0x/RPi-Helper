"""build/: pi-gen stage layout, config and release workflow stay in sync."""
# SPDX-License-Identifier: Apache-2.0
import os
import re
import shlex
import subprocess
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parent.parent
BUILD = REPO / "build"
SUB = BUILD / "stage-diskrescue" / "00-diskrescue"
WORKFLOWS = REPO.parent / ".github" / "workflows"


def config():
    out = {}
    for line in (BUILD / "config").read_text().splitlines():
        m = re.match(r"([A-Z_]+)=(.*)", line)
        if m:
            out[m[1]] = shlex.split(m[2])[0] if m[2] and not m[2].startswith("${") else m[2]
    return out


def test_stage_files():
    assert (BUILD / "stage-diskrescue" / "EXPORT_IMAGE").is_file()
    for f in (BUILD / "stage-diskrescue" / "prerun.sh", SUB / "01-run.sh"):
        assert os.access(f, os.X_OK), f
        subprocess.run(["bash", "-n", str(f)], check=True)


def test_packages_cover_install_sh():
    m = re.search(r"PACKAGES=\((.*?)\)", (REPO / "scripts" / "install.sh").read_text(), re.S)
    have = set((SUB / "00-packages-nr").read_text().split())
    assert set(m[1].split()) <= have
    assert not have & {"udisks2", "dmraid"}  # would auto-mount / auto-assemble disks
    assert {"mdadm", "lvm2", "sleuthkit", "libfsapfs-utils"} <= have


SCRIPTS = REPO / "scripts"


def test_raid_tools_tamed_before_install():
    """mdadm/lvm2 must find their off switches in place before they are ever installed."""
    text = (SCRIPTS / "install.sh").read_text()
    assert text.index("\nno_auto_assembly\n") < text.index("apt-get install")
    assert text.index("update-initramfs") > text.index("no_auto_assembly")
    assert "/etc/initramfs-tools/hooks/zz-diskrescue" in text  # VM test: initramfs assembled md
    off = re.search(r"UDEV_OFF=\((.*?)\)", text, re.S)[1].split()
    assert {"64-md-raid-assembly.rules", "69-lvm.rules"} <= set(off)
    units = re.search(r"UNITS_OFF=\((.*?)\)", text, re.S)[1].split()
    assert {"mdadm-last-resort@.timer", "mdmonitor.service", "lvm2-monitor.service"} <= set(units)
    conf = (SCRIPTS / "mdadm.conf").read_text()
    assert "AUTO -all" in conf and "DEVICE /dev/null" in conf
    assert "START_DAEMON=false" in (SCRIPTS / "mdadm-default").read_text()


def test_udev_rule_makes_every_new_disk_read_only():
    """First layer of source protection: no other test reads this file."""
    rule = [x for x in (SCRIPTS / "60-diskrescue-ro.rules").read_text().splitlines()
            if x.strip() and not x.startswith("#")]
    assert len(rule) == 1
    keys = dict(re.findall(r'(\w+)[=+]=?"([^"]*)"', rule[0]))
    assert keys["ACTION"] == "add" and keys["SUBSYSTEM"] == "block"
    assert set(keys["KERNEL"].split("|")) == {"sd*", "nvme*"}  # never mmcblk*: the box's SD card
    assert keys["RUN"] == "/usr/sbin/blockdev --setro /dev/%k"


def test_initramfs_hook_strips_raid_and_lvm(tmp_path):
    """VM test: the initramfs assembled a NAS member set at boot."""
    hook = SCRIPTS / "initramfs-hook"
    assert os.access(hook, os.X_OK)
    gone = [f"{lib}/udev/rules.d/{r}" for lib in ("usr/lib", "lib")
            for r in ("64-md-raid-assembly.rules", "69-lvm.rules")]
    gone += [f"scripts/{s}/{t}" for s in ("local-block", "local-top") for t in ("mdadm", "lvm2")]
    gone += ["usr/sbin/mdadm", "sbin/mdadm"]
    for f in [*gone, "usr/sbin/blockdev"]:
        (tmp_path / f).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / f).touch()
    env = {**os.environ, "DESTDIR": str(tmp_path)}
    out = subprocess.run([str(hook), "prereqs"], env=env, capture_output=True, text=True,
                         check=True)
    assert out.stdout.split() == ["mdadm", "lvm2"]  # runs after the hooks that add the files
    subprocess.run([str(hook)], env=env, check=True)
    assert not any((tmp_path / f).exists() for f in gone)
    assert (tmp_path / "usr/sbin/blockdev").exists()  # removes only its own list


def test_lvm_never_sees_a_real_disk():
    conf = (SCRIPTS / "lvmlocal.conf").read_text()
    assert re.search(r"event_activation\s*=\s*0", conf)
    assert re.search(r"metadata_read_only\s*=\s*1", conf)
    assert re.search(r"auto_activation_volume_list\s*=\s*\[\]", conf)
    rules = re.findall(r'"([ar])\|(.*?)\|"', re.search(r"global_filter\s*=\s*\[(.*?)\]", conf)[1])

    def accepted(dev):  # LVM: first matching pattern wins
        return next((kind == "a" for kind, rx in rules if re.search(rx, dev)), True)

    for dev in ("/dev/sda", "/dev/sdb5", "/dev/nvme0n1p1", "/dev/mmcblk0p2", "/dev/loop3",
                "/dev/mapper/vg1-volume_1", "/dev/dm-0"):
        assert not accepted(dev), dev
    for dev in ("/dev/md127", "/dev/md/diskrescue-1", "/dev/mapper/diskrescue-ovl-2"):
        assert accepted(dev), dev


def test_workflow_matches_config():
    yaml = pytest.importorskip("yaml")
    wf = yaml.safe_load((WORKFLOWS / "diskrescue-release.yml").read_text())
    assert wf[True]["push"]["tags"] == ["diskrescue-v*"]
    step = next(s for s in wf["jobs"]["image"]["steps"]
                if s.get("uses", "").startswith("usimd/pi-gen-action@"))
    w, c = step["with"], config()
    assert w["stage-list"].split()[-1] == "./Diskrescue/build/stage-diskrescue"
    pairs = {"image-name": "IMG_NAME", "release": "RELEASE", "hostname": "TARGET_HOSTNAME",
             "locale": "LOCALE_DEFAULT", "timezone": "TIMEZONE_DEFAULT",
             "keyboard-keymap": "KEYBOARD_KEYMAP", "enable-ssh": "ENABLE_SSH",
             "username": "FIRST_USER_NAME", "enable-cloud-init": "ENABLE_CLOUD_INIT"}
    for k, ck in pairs.items():
        assert str(w[k]) == c[ck], k


def test_workflows_pin_actions():
    for name in ("diskrescue-ci.yml", "diskrescue-release.yml"):
        for ref, comment in re.findall(r"uses:\s*(\S+)(.*)", (WORKFLOWS / name).read_text()):
            assert re.fullmatch(r"[\w.-]+/[\w.-]+@[0-9a-f]{40}", ref), (name, ref)
            assert re.match(r"\s*# v\d", comment), (name, ref)
