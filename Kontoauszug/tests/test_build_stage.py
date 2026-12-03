"""build/: pi-gen stage layout, config, release workflow, and 01-run.sh with a stub chroot."""

import os
import re
import shlex
import shutil
import subprocess
from pathlib import Path

import pytest
import yaml

REPO = Path(__file__).resolve().parent.parent
BUILD = REPO / "build"
STAGE = BUILD / "stage-auszugsdruck"
SUB = STAGE / "00-auszugsdruck"
SHELL = [STAGE / "prerun.sh", SUB / "01-run.sh"]
WORKFLOW = REPO.parent / ".github" / "workflows" / "kontoauszug-release.yml"


def config():
    out = {}
    for line in (BUILD / "config").read_text().splitlines():
        m = re.match(r"([A-Z_]+)=(.*)", line)
        if m:
            out[m[1]] = shlex.split(m[2])[0] if m[2] and not m[2].startswith("${") else m[2]
    return out


def test_stage_files():
    assert (STAGE / "EXPORT_IMAGE").is_file()
    for f in SHELL:
        assert os.access(f, os.X_OK), f
        subprocess.run(["bash", "-n", str(f)], check=True)
    subprocess.run(["bash", "-n", str(BUILD / "config")], check=True)
    assert os.access(BUILD / "fetch-blz.py", os.X_OK)


@pytest.mark.skipif(not shutil.which("shellcheck"), reason="shellcheck not installed")
def test_shellcheck():
    subprocess.run(["shellcheck", "-x", "-s", "bash", *map(str, SHELL)], check=True)


def test_packages_cover_install_sh():
    """Image packages must include everything install.sh would apt-get."""
    m = re.search(r"PACKAGES=\((.*?)\)", (REPO / "scripts" / "install.sh").read_text(), re.S)
    wanted = set(m[1].split())
    have = set((SUB / "00-packages-nr").read_text().split())
    assert wanted <= have, wanted - have


def test_config_values():
    c = config()
    assert c["STAGE_LIST"] == "stage0 stage1 stage2 stage-auszugsdruck"
    assert {k: c[k] for k in ("IMG_NAME", "RELEASE", "TARGET_HOSTNAME", "LOCALE_DEFAULT",
                              "KEYBOARD_KEYMAP", "TIMEZONE_DEFAULT", "WPA_COUNTRY",
                              "ENABLE_SSH", "FIRST_USER_NAME",
                              "DISABLE_FIRST_BOOT_USER_RENAME")} == {
        "IMG_NAME": "auszugsdruck-box", "RELEASE": "trixie", "TARGET_HOSTNAME": "auszugsbox",
        "LOCALE_DEFAULT": "de_DE.UTF-8", "KEYBOARD_KEYMAP": "de",
        "TIMEZONE_DEFAULT": "Europe/Berlin", "WPA_COUNTRY": "DE", "ENABLE_SSH": "0",
        "FIRST_USER_NAME": "auszugsbox", "DISABLE_FIRST_BOOT_USER_RENAME": "1"}
    assert "openssl rand" in c["FIRST_USER_PASS"]


def test_workflow_triggers_and_matches_config():
    wf = yaml.safe_load(WORKFLOW.read_text())
    on = wf[True]  # YAML 1.1 reads the key "on" as boolean True
    assert on["push"]["tags"] == ["kontoauszug-v*"]
    assert "workflow_dispatch" in on
    job = wf["jobs"]["image"]
    assert job["needs"] == "test" and job["permissions"]["contents"] == "write"
    step = next(s for s in job["steps"] if s.get("uses", "").startswith("usimd/pi-gen-action@"))
    w, c = step["with"], config()
    assert w["stage-list"].split()[-1].endswith("Kontoauszug/build/stage-auszugsdruck")
    assert w["stage-list"].split()[:3] == c["STAGE_LIST"].split()[:3]
    pairs = {"image-name": "IMG_NAME", "release": "RELEASE", "hostname": "TARGET_HOSTNAME",
             "locale": "LOCALE_DEFAULT", "timezone": "TIMEZONE_DEFAULT",
             "keyboard-keymap": "KEYBOARD_KEYMAP", "wpa-country": "WPA_COUNTRY",
             "enable-ssh": "ENABLE_SSH", "username": "FIRST_USER_NAME",
             "disable-first-boot-user-rename": "DISABLE_FIRST_BOOT_USER_RENAME",
             "enable-cloud-init": "ENABLE_CLOUD_INIT"}
    for k, ck in pairs.items():
        assert str(w[k]) == c[ck], k
    assert w["compression"] == "xz"
    assert "secrets." not in str(w)  # password is generated, not a stored secret


def run_stage(tmp_path, product_id=None):
    """01-run.sh with on_chroot stubbed to log its script instead of chrooting."""
    sub = tmp_path / "sub"
    shutil.copytree(SUB, sub, ignore=shutil.ignore_patterns("files"))
    app = sub / "files" / "app"
    (app / "scripts").mkdir(parents=True)
    (app / "scripts" / "install.sh").touch()
    (app / "assistant" / "data").mkdir(parents=True)
    (app / "assistant" / "data" / "blz.csv").write_text("blz;name;bic;fints_url\n")
    if product_id is not None:
        (sub / "files" / "product-id").write_text(product_id)
    rootfs = tmp_path / "rootfs"
    (rootfs / "tmp").mkdir(parents=True)
    (rootfs / "etc" / "auszugsdruck").mkdir(parents=True)
    log = tmp_path / "chroot.log"
    wrapper = f'on_chroot() {{ cat >>"{log}"; }}; export -f on_chroot; exec ./01-run.sh'
    env = {"PATH": os.environ["PATH"], "ROOTFS_DIR": str(rootfs), "FIRST_USER_NAME": "auszugsbox"}
    r = subprocess.run(["bash", "-c", wrapper], cwd=sub, env=env, capture_output=True, text=True)
    return r, rootfs, log


def test_run_sh_installs_app_and_locks_user(tmp_path):
    r, rootfs, log = run_stage(tmp_path)
    assert r.returncode == 0, r.stderr
    script = log.read_text()
    assert "AUSZUGSDRUCK_NO_APT=1 bash /tmp/auszugsdruck-src/scripts/install.sh" in script
    assert 'passwd -l "auszugsbox"' in script
    assert (rootfs / "tmp" / "auszugsdruck-src" / "assistant" / "data" / "blz.csv").exists()
    assert not (rootfs / "etc" / "auszugsdruck" / "product.env").exists()


def test_run_sh_writes_product_env(tmp_path):
    r, rootfs, log = run_stage(tmp_path, "9FA6681DEC0CF3046BFC2F8A6\n")
    assert r.returncode == 0, r.stderr
    env = rootfs / "etc" / "auszugsdruck" / "product.env"
    assert env.read_text() == "AUSZUGSDRUCK_PRODUCT_ID=9FA6681DEC0CF3046BFC2F8A6\n"
    assert env.stat().st_mode & 0o077 == 0  # chown/chmod 0640 happen in the chroot
    assert "chmod 0640 /etc/auszugsdruck/product.env" in log.read_text()
    assert "9FA6681DEC0CF3046BFC2F8A6" not in r.stdout + r.stderr


def test_run_sh_rejects_bad_product_id_without_echoing_it(tmp_path):
    r, rootfs, _ = run_stage(tmp_path, "abc\nEVIL=1")
    assert r.returncode != 0
    assert "EVIL" not in r.stdout + r.stderr
    assert not (rootfs / "etc" / "auszugsdruck" / "product.env").exists()
