"""scripts/: shell syntax, root helper argument checks (with stub binaries), units."""

import configparser
import importlib.util
import os
import shutil
import stat
import subprocess
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parent.parent
SCRIPTS = REPO / "scripts"
SHELL = [SCRIPTS / n for n in ("helper", "hotspot.sh", "firstboot.sh", "install.sh", "update.sh")]
PSK = "geheim-Passwort 123"

STUB = """#!/bin/bash
printf '%s\\n' "$(basename "$0") $*" >> "$STUB_LOG"
case "$(basename "$0") $*" in
  "nmcli -t -f NAME connection show --active") printf '%s\\n' "${STUB_ACTIVE:-}" ;;
  "nmcli -t -f SSID,SIGNAL,SECURITY device wifi list --rescan yes")
    printf '%s\\n' 'Haus\\:WLAN:70:WPA2' 'Haus\\:WLAN:40:WPA2' 'Auszugsbox-Setup:99:' ':20:WPA2' ;;
  "nmcli -g IP4.ADDRESS connection show haushalt"*) echo "192.168.1.5/24" ;;
  "nmcli -w 40 connection up haushalt"*) [[ -z ${STUB_FAIL_UP:-} ]] ;;
  "systemctl cat ssh.service") [[ -z ${STUB_NO_SSH:-} ]] ;;
esac
"""


def test_bash_syntax():
    for f in SHELL:
        subprocess.run(["bash", "-n", str(f)], check=True)


# also found in the venv (shellcheck-py) when pytest runs without an activated venv
SHELLCHECK = shutil.which("shellcheck") or shutil.which("shellcheck",
                                                        path=str(Path(sys.executable).parent))


@pytest.mark.skipif(not SHELLCHECK, reason="shellcheck not installed")
def test_shellcheck():
    subprocess.run([SHELLCHECK, "-x", "-s", "bash", *map(str, SHELL)], check=True,
                   cwd=SCRIPTS)


@pytest.fixture
def helper(tmp_path):
    if os.geteuid() == 0:
        pytest.skip("test hooks are disabled for root (would touch the real system)")
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    for name in ("nmcli", "systemctl", "systemd-analyze", "sudo"):
        (bin_dir / name).write_text(STUB)
        (bin_dir / name).chmod(0o755)
    log = tmp_path / "argv.log"
    log.touch()
    env = {
        "PATH": f"{bin_dir}:/usr/bin:/bin",
        "STUB_LOG": str(log),
        "AUSZUGSDRUCK_ROOT": str(tmp_path),
        "AUSZUGSDRUCK_APP": str(REPO),
        "AUSZUGSDRUCK_PYTHON": sys.executable,
    }

    def run(*args, stdin="", **extra):
        r = subprocess.run([str(SCRIPTS / "helper"), *args], input=stdin, text=True,
                           capture_output=True, env={**env, **extra})
        r.log = log.read_text()
        return r

    return run


def test_unknown_action_and_usage(helper):
    assert helper("rm-rf").returncode == 64
    assert helper().returncode == 64
    assert helper("reboot", "now").returncode == 64
    assert helper("wifi-test").returncode == 64


@pytest.mark.parametrize("ssid", ["", "-o", "x" * 33, "ä" * 17, "a\nb", "tab\there"])
def test_invalid_ssid_rejected(helper, ssid):
    r = helper("wifi-connect", ssid, stdin=PSK)
    assert r.returncode == 65 and r.log == ""


@pytest.mark.parametrize("psk", ["", "kurz", "x" * 64, "a" * 65, "bad\tpsk1"])
def test_invalid_psk_rejected(helper, psk):
    r = helper("wifi-connect", "Haus", stdin=psk)
    assert r.returncode == 65 and r.log == ""


def test_wifi_test_keeps_psk_off_argv(helper, tmp_path):
    r = helper("wifi-test", "Haus;WLAN ä", stdin=PSK + "\n")
    assert r.returncode == 0, r.stderr
    assert r.stdout.strip() == "192.168.1.5"
    assert PSK not in r.log and "geheim" not in r.log
    assert "nmcli -w 30 connection up auszugsbox-setup" in r.log.splitlines()[-1]
    assert "connection up haushalt-test" in r.log


def test_wifi_test_never_touches_home_profile(helper, tmp_path):
    nm = tmp_path / "etc/NetworkManager/system-connections"
    nm.mkdir(parents=True)
    (nm / "haushalt.nmconnection").write_text("working profile")
    helper("wifi-test", "Anderes", stdin=PSK)
    helper("wifi-test", "Anderes", stdin=PSK, STUB_FAIL_UP="1")
    assert (nm / "haushalt.nmconnection").read_text() == "working profile"
    assert not (nm / "haushalt-test.nmconnection").exists()


def test_keyfile_format(helper, tmp_path):
    assert helper("wifi-connect", "Haus;WLAN ä", stdin=PSK + "\n").returncode == 0
    keyfile = tmp_path / "etc/NetworkManager/system-connections/haushalt.nmconnection"
    assert stat.S_IMODE(keyfile.stat().st_mode) == 0o600
    text = keyfile.read_text()
    assert f"psk={PSK}\n" in text and "autoconnect=true" in text
    ssid = bytes(int(b) for b in text.split("ssid=")[1].split("\n")[0].strip(";").split(";"))
    assert ssid.decode() == "Haus;WLAN ä"


def test_wifi_connect_hex_psk_and_escaping(helper, tmp_path):
    assert helper("wifi-connect", "Haus", stdin="a" * 64).returncode == 0
    assert helper("wifi-connect", "Haus", stdin=" back\\slash ").returncode == 0
    text = (tmp_path / "etc/NetworkManager/system-connections/haushalt.nmconnection").read_text()
    assert "psk=\\sback\\\\slash\\s\n" in text and "autoconnect=true" in text


def test_wifi_connect_failure_restores_hotspot(helper):
    r = helper("wifi-connect", "Haus", stdin=PSK, STUB_FAIL_UP="1")
    assert r.returncode == 1
    assert r.log.splitlines()[-1] == "nmcli -w 30 connection up auszugsbox-setup"


def test_wifi_scan_parses_and_caches(helper, tmp_path):
    import json

    r = helper("wifi-scan")
    assert json.loads(r.stdout) == [{"ssid": "Haus:WLAN", "signal": 70, "security": "WPA2"}]
    cache = tmp_path / "run/auszugsdruck/wifi-scan.json"  # root-owned dir, not the state dir
    assert not (tmp_path / "var/lib/auszugsdruck/wifi-scan.json").exists()
    assert json.loads(cache.read_text())[0]["ssid"] == "Haus:WLAN"
    cache.write_text('[{"ssid": "cached"}]')
    before = r.log
    r = helper("wifi-scan", STUB_ACTIVE="auszugsbox-setup")
    assert json.loads(r.stdout) == [{"ssid": "cached"}]
    assert "rescan" not in r.log[len(before):]


def test_apply(helper, tmp_path):
    cfg = tmp_path / "etc/auszugsdruck/config.yaml"
    cfg.parent.mkdir(parents=True)
    cfg.write_text('version: 1\nsync: {schedule: "Mon *-*-* 07:00:00"}\n'
                   "admin: {ssh_enabled: true}\n")
    flag = tmp_path / "var/lib/auszugsdruck/setup-mode"
    flag.parent.mkdir(parents=True)
    flag.touch()
    r = helper("apply")
    assert r.returncode == 0, r.stderr
    dropin = tmp_path / "etc/systemd/system/auszugsdruck-sync.timer.d/schedule.conf"
    assert dropin.read_text() == "[Timer]\nOnCalendar=\nOnCalendar=Mon *-*-* 07:00:00\n"
    assert "systemctl enable --now ssh.service" in r.log
    assert "auszugsdruck-print.path" in r.log and not flag.exists()


def test_apply_without_ssh_service(helper, tmp_path):
    cfg = tmp_path / "etc/auszugsdruck/config.yaml"
    cfg.parent.mkdir(parents=True)
    cfg.write_text("version: 1\n")
    r = helper("apply", STUB_NO_SSH="1")
    assert r.returncode == 0, r.stderr
    assert "ssh.service" not in r.log.replace("systemctl cat ssh.service", "")


def test_apply_rejects_invalid_config(helper, tmp_path):
    cfg = tmp_path / "etc/auszugsdruck/config.yaml"
    cfg.parent.mkdir(parents=True)
    cfg.write_text('version: 1\nsync: {schedule: "x\\nExecStart=/bin/sh"}\n')
    r = helper("apply")
    assert r.returncode != 0 and "systemctl" not in r.log
    assert "Traceback" not in r.stderr and "ExecStart" not in r.stderr


def test_setup_mode(helper, tmp_path):
    r = helper("setup-mode")
    assert r.returncode == 0
    assert (tmp_path / "var/lib/auszugsdruck/setup-mode").read_text() == "admin\n"
    assert "nmcli connection add type wifi" in r.log
    marker = tmp_path / "run/auszugsdruck/hotspot-active"
    assert stat.S_IMODE(marker.stat().st_mode) == 0o644
    assert stat.S_IMODE(marker.parent.stat().st_mode) == 0o755
    assert helper("hotspot-off").returncode == 0 and not marker.exists()


def test_setup_mode_does_not_follow_symlink(helper, tmp_path):
    state = tmp_path / "var/lib/auszugsdruck"
    state.mkdir(parents=True)
    victim = tmp_path / "victim"
    victim.write_text("keep")
    (state / "setup-mode").symlink_to(victim)
    assert helper("setup-mode").returncode == 0
    assert victim.read_text() == "keep"
    assert not (state / "setup-mode").is_symlink()
    assert (state / "setup-mode").read_text() == "admin\n"


UNITS = {
    "auszugsdruck-sync.service": {"Service": ["ExecStart", "EnvironmentFile", "User",
                                              "SuccessExitStatus", "ProtectSystem",
                                              "ReadWritePaths"]},
    "auszugsdruck-sync.timer": {"Timer": ["OnCalendar", "Persistent"]},
    "auszugsdruck-print.path": {"Path": ["PathChanged", "Unit"]},
    "auszugsdruck-print.service": {"Service": ["ExecStart", "User"]},
    "auszugsdruck-print-retry.timer": {"Timer": ["OnUnitActiveSec", "Unit"]},
    "auszugsdruck-assistant.service": {"Service": ["ExecStart", "AmbientCapabilities",
                                                   "EnvironmentFile"]},
    "auszugsdruck-firstboot.service": {"Unit": ["Before"], "Service": ["ExecStart"]},
}


@pytest.mark.parametrize("name", UNITS)
def test_units_parse(name):
    p = configparser.ConfigParser(strict=False, interpolation=None)
    p.optionxform = str
    p.read(SCRIPTS / "systemd" / name)
    for section, keys in UNITS[name].items():
        for k in keys:
            assert p.get(section, k), (name, section, k)
    if p.has_option("Service", "User"):
        assert p.get("Service", "User") == "auszugsdruck"


def test_units_cover_systemd_dir():
    assert {p.name for p in (SCRIPTS / "systemd").iterdir()} == set(UNITS)


def _reset_button():
    spec = importlib.util.spec_from_file_location("reset_button", SCRIPTS / "reset-button.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_reset_button_without_gpiod(monkeypatch):
    monkeypatch.setitem(sys.modules, "gpiod", None)  # import gpiod → ImportError
    assert _reset_button().main() == 1


def test_reset_button_hold_logic():
    mod = _reset_button()
    t = [0.0]

    def clock():
        return t[0]

    def sleep(s):
        t[0] += s

    assert mod.wait_held(lambda: True, clock=clock, sleep=sleep)
    t[0] = 0.0
    assert not mod.wait_held(lambda: False, clock=clock, sleep=sleep)
    t[0] = 0.0  # pressed only after 6 s: 4 s left in the window is too short
    assert not mod.wait_held(lambda: t[0] >= 6, clock=clock, sleep=sleep)
