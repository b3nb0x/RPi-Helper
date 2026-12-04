"""install.sh on plain Debian 13 (amd64/arm64) besides the Raspberry Pi image."""
import configparser
import os
import re
import subprocess
from pathlib import Path

import pytest
import yaml

REPO = Path(__file__).resolve().parent.parent
INSTALL_SH = REPO / "scripts" / "install.sh"
INSTALL = INSTALL_SH.read_text()
WORKFLOWS = REPO.parent / ".github" / "workflows"


def test_lock_has_lxml_wheels_for_both_arches():
    text = (REPO / "requirements.lock").read_text()
    lxml = text.split("lxml==", 1)[1]
    assert len(re.findall(r"--hash=sha256:[0-9a-f]{64}", lxml)) == 4  # 2 aarch64 + 2 x86_64
    assert "x86_64" in text and "aarch64" in text
    assert not (REPO / "requirements-pi.lock").exists()


def test_unknown_option_rejected():
    r = subprocess.run(["bash", str(INSTALL_SH), "--bogus"], capture_output=True, text=True)
    assert r.returncode == 2 and "unknown option --bogus" in r.stderr


@pytest.mark.skipif(os.geteuid() == 0, reason="would run the real install.sh")
def test_options_parsed_before_root_check():
    r = subprocess.run(["bash", str(INSTALL_SH), "--force", "--hostname", str(REPO)],
                       capture_output=True, text=True)
    assert r.returncode == 1 and "run as root" in r.stderr


def test_foreign_nftables_guard_runs_before_any_change():
    guard = INSTALL.index('if [[ $FORCE != 1 && -e $NFT && ! -d $APP ]]')
    assert guard < INSTALL.index("apt-get update") < INSTALL.index("useradd")
    # Debian's untouched default is recognised by its conffile checksum
    assert "dpkg-query -W -f='${Conffiles}' nftables" in INSTALL
    assert "--force" in INSTALL[guard:INSTALL.index("apt-get update")]


def test_hostname_only_on_pi_or_asked():
    assert 'if [[ $SET_HOSTNAME == 1 ]] || is_pi; then\n\techo auszugsbox >/etc/hostname' in INSTALL
    assert INSTALL.count("echo auszugsbox >/etc/hostname") == 1
    assert 'grep -q "Raspberry Pi" /proc/device-tree/model' in INSTALL


def test_network_manager_only_takes_wifi_when_new():
    assert "unmanaged-devices=except:type:wifi" in INSTALL
    assert INSTALL.index("unmanaged-devices") < INSTALL.index("apt-get update")


def test_tpm_libs_optional():
    libs = re.search(r"TPM_LIBS=\((.*?)\)", INSTALL, re.S)[1].split()
    assert "libtss2-esys-3.0.2-0t64" in libs and "libtss2-rc0t64" in libs
    packages = re.search(r"\nPACKAGES=\((.*?)\)", INSTALL, re.S)[1].split()
    assert not set(libs) & set(packages)  # not required: installed only if apt knows them
    assert 'apt-cache show "$p"' in INSTALL


def test_app_swap_exchanges_directories():
    # without -T, mv --exchange with a directory target moves into it and fails
    assert 'mv -T --exchange "$APP.new" "$APP"' in INSTALL
    assert 'mv -T --exchange "$APP.old" "$APP"' in (REPO / "scripts" / "update.sh").read_text()


def test_reset_button_skipped_without_device_tree():
    p = configparser.ConfigParser(strict=False, interpolation=None)
    p.optionxform = str
    p.read(REPO / "scripts" / "systemd" / "auszugsdruck-reset-button.service")
    assert p.get("Unit", "ConditionPathExists") == "/proc/device-tree/model"


def test_ci_smoke_tests_install_on_debian():
    ci = yaml.safe_load((WORKFLOWS / "kontoauszug-ci.yml").read_text())
    assert ci["permissions"] == {"contents": "read"}
    job = ci["jobs"]["install-debian"]
    assert job["container"] == "debian:trixie"
    assert set(job["strategy"]["matrix"]["runner"]) == {"ubuntu-latest", "ubuntu-24.04-arm"}
    runs = " ".join(s.get("run", "") for s in job["steps"])
    assert "scripts/install.sh" in runs and "import fints, sync.run, assistant.app" in runs


@pytest.mark.parametrize("name", ["kontoauszug-ci.yml", "kontoauszug-release.yml"])
def test_actions_pinned_by_sha(name):
    for ref in re.findall(r"uses:\s*(\S+)", (WORKFLOWS / name).read_text()):
        assert re.fullmatch(r"[\w.-]+/[\w./-]+@[0-9a-f]{40}", ref), ref


def test_release_ships_lock_and_mentions_debian():
    text = (WORKFLOWS / "kontoauszug-release.yml").read_text()
    assert "pyproject.toml requirements.lock" in text  # install.sh needs it in the image
    assert "docs/installation-debian.md" in text
