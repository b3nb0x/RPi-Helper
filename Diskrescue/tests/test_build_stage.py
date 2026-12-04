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
    assert not have & {"udisks2", "lvm2", "mdadm"}  # would auto-mount/assemble disks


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
