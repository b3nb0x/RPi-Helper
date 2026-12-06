"""scripts/: shell syntax, root helper argument checks (with stub binaries), units."""

import configparser
import importlib.util
import os
import re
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

    def run(*args, stdin="", timeout=None, **extra):
        r = subprocess.run([str(SCRIPTS / "helper"), *args], input=stdin, text=True,
                           capture_output=True, env={**env, **extra}, timeout=timeout)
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
    r = helper("wifi-test", "Haus;WLAN ä", stdin=PSK + "\n", STUB_ACTIVE="auszugsbox-setup")
    assert r.returncode == 0, r.stderr
    assert r.stdout.strip() == "192.168.1.5"
    assert PSK not in r.log and "geheim" not in r.log
    assert "connection add type wifi" in r.log  # hotspot_on ran again at the end
    assert (tmp_path / "run/auszugsdruck/hotspot-active").exists()
    assert "connection up haushalt-test" in r.log


def test_wifi_test_on_cable_box_leaves_hotspot_alone(helper):
    r = helper("wifi-test", "Haus", stdin=PSK)
    assert r.returncode == 0 and r.stdout.strip() == "192.168.1.5"
    assert "auszugsbox-setup" not in r.log and "connection up haushalt-test" in r.log
    r = helper("wifi-test", "Haus", stdin=PSK, STUB_FAIL_UP="1")
    assert r.returncode == 1 and "auszugsbox-setup" not in r.log


def test_wifi_connect_on_cable_box_keeps_cable(helper, tmp_path):
    r = helper("wifi-connect", "Haus", stdin=PSK)
    assert r.returncode == 0 and r.stdout.strip() == "192.168.1.5"
    assert "auszugsbox-setup" not in r.log and "connection down" not in r.log
    assert "autoconnect=true" in (
        tmp_path / "etc/NetworkManager/system-connections/haushalt.nmconnection").read_text()
    r = helper("wifi-connect", "Haus", stdin=PSK, STUB_FAIL_UP="1")
    assert r.returncode == 1 and "auszugsbox-setup" not in r.log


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


def test_wifi_connect_failure_restores_hotspot(helper, tmp_path):
    r = helper("wifi-connect", "Haus", stdin=PSK, STUB_FAIL_UP="1", STUB_ACTIVE="auszugsbox-setup")
    assert r.returncode == 1
    assert "connection add type wifi" in r.log  # hotspot_on ran again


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


def test_setup_mode_sets_flag_only(helper, tmp_path):
    """Admin re-setup runs in the LAN: no hotspot (that is for no config / the button)."""
    r = helper("setup-mode")
    assert r.returncode == 0, r.stderr
    flag = tmp_path / "var/lib/auszugsdruck/setup-mode"
    assert flag.read_text() == "admin\n"
    assert stat.S_IMODE(flag.stat().st_mode) == 0o644  # the assistant must read it
    assert "nmcli" not in r.log
    assert not (tmp_path / "run/auszugsdruck/hotspot-active").exists()
    assert not list((tmp_path / "var/lib").glob(".auszugsdruck-setup-mode.*"))


def test_hotspot_on_off(helper, tmp_path):
    r = helper("hotspot-on")
    assert r.returncode == 0, r.stderr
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


def test_setup_mode_does_not_write_through_symlink_to_fifo(helper, tmp_path):
    """A FIFO behind a planted symlink: noclobber would follow it and block (or, for a
    device node, write into it). The flag must replace the symlink instead."""
    state = tmp_path / "var/lib/auszugsdruck"
    state.mkdir(parents=True)
    fifo = tmp_path / "fifo"
    os.mkfifo(fifo)
    (state / "setup-mode").symlink_to(fifo)
    try:
        r = helper("setup-mode", timeout=10)
    except subprocess.TimeoutExpired:
        pytest.fail("helper blocked on the FIFO behind the symlink")
    assert r.returncode == 0, r.stderr
    assert stat.S_ISFIFO(fifo.stat().st_mode)
    assert not (state / "setup-mode").is_symlink()
    assert (state / "setup-mode").read_text() == "admin\n"


def test_no_noclobber_writes_left():
    """set -C follows symlinks: root writes into the user's state dir use mktemp + mv -T."""
    for f in ("helper", "firstboot.sh"):
        text = (SCRIPTS / f).read_text()
        assert "set -C" not in text, f
        assert 'mv -fT "$tmp" "$STATE/setup-mode"' in text, f


def test_firstboot_flow():
    text = (SCRIPTS / "firstboot.sh").read_text()
    # button check lives in its own early unit; firstboot only reads the flag
    assert text.count("reset-button.py") == 1 and "--reset-button" in text
    assert "set_flag button" in text
    # derived key on tmpfs for the service user; the OTP itself never leaves root
    assert '"$RUN_DIR/device.key"' in text and "chgrp auszugsdruck" in text
    assert "auszugsdruck secrets v1" in text and "hmac" in text
    # connectivity fallback when NM has no check URI
    assert "ip route show default" in text and "getent hosts" in text


UNITS = {
    "auszugsdruck-sync.service": {"Service": ["ExecStart", "EnvironmentFile", "User",
                                              "SuccessExitStatus", "ProtectSystem",
                                              "ReadWritePaths"]},
    "auszugsdruck-sync.timer": {"Timer": ["OnCalendar", "Persistent"]},
    "auszugsdruck-print.path": {"Path": ["PathChanged", "Unit"]},
    "auszugsdruck-print.service": {"Service": ["ExecStart", "User"]},
    "auszugsdruck-print-retry.timer": {"Timer": ["OnUnitActiveSec", "Unit"]},
    "auszugsdruck-assistant.service": {"Service": ["ExecStart", "Environment",
                                                   "EnvironmentFile"]},
    "auszugsdruck-firstboot.service": {"Unit": ["Before"], "Service": ["ExecStart",
                                                                     "RemainAfterExit"]},
    "auszugsdruck-reset-button.service": {"Unit": ["After", "Before"], "Service": ["ExecStart"]},
    "auszugsdruck-tls.service": {"Unit": ["ConditionPathExists"],
                                 "Service": ["ExecStart", "NoNewPrivileges"]},
    "auszugsdruck-tls.timer": {"Timer": ["OnCalendar", "Persistent"]},
    "auszugsdruck-web-fallback.service": {"Service": ["ExecStart", "Type"]},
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
    if p.has_option("Service", "EnvironmentFile"):
        # root-owned; /etc/auszugsdruck is writable by the service user
        assert p.get("Service", "EnvironmentFile") == "-/etc/default/auszugsdruck"


def _unit(name):
    p = configparser.ConfigParser(strict=False, interpolation=None)
    p.optionxform = str
    p.read(SCRIPTS / "systemd" / name)
    return p


def test_unit_ordering():
    sync = _unit("auszugsdruck-sync.service")
    assert "auszugsdruck-firstboot.service" in sync.get("Unit", "After").split()
    assert "auszugsdruck-firstboot.service" in sync.get("Unit", "Wants").split()
    fb = _unit("auszugsdruck-firstboot.service")
    assert "auszugsdruck-sync.service" in fb.get("Unit", "Before").split()
    assert fb.get("Service", "RemainAfterExit") == "yes"  # Wants= must not re-run it
    rb = _unit("auszugsdruck-reset-button.service")
    assert rb.get("Unit", "After") == "local-fs.target"
    assert set(rb.get("Unit", "Before").split()) == {"NetworkManager.service",
                                                     "auszugsdruck-firstboot.service"}
    assert rb.get("Service", "ExecStart").endswith("firstboot.sh --reset-button")


INSTALL = (SCRIPTS / "install.sh").read_text()


def test_install_sh_hardening():
    assert 'usermod -aG lpadmin "$USER_NAME"' in INSTALL and "lpadmin video" not in INSTALL
    assert 'gpasswd -d "$USER_NAME" video' in INSTALL
    assert "--no-deps" in INSTALL and "--require-hashes -r" in INSTALL
    assert "requirements.lock" in INSTALL and "rm -rf /root/.cache/pip" in INSTALL
    assert "auszugsdruck-reset-button.service" in INSTALL
    assert 'Unattended-Upgrade::Automatic-Reboot "false"' in INSTALL
    assert 'APT::Periodic::Unattended-Upgrade "1"' in INSTALL
    # subdirectories of the user's state dir are created as the user, not root
    assert re.search(r"runuser -u \"\$USER_NAME\" -- install -d .*queue", INSTALL)


def test_tmpfiles_retention():
    lines = [line for line in (SCRIPTS / "tmpfiles-auszugsdruck.conf").read_text().splitlines()
             if line and not line.startswith("#")]
    assert lines == ["e /var/lib/auszugsdruck/gedruckt - - - 90d"]
    assert ('"$APP/scripts/tmpfiles-auszugsdruck.conf" /usr/lib/tmpfiles.d/auszugsdruck.conf'
            in INSTALL)


def _lock():
    """{name: (version, [hashes])} from requirements.lock."""
    text = (REPO / "requirements.lock").read_text().replace("\\\n", " ")
    out = {}
    for line in text.splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        m = re.fullmatch(r"([A-Za-z0-9_.-]+)==(\S+)((?:\s+--hash=sha256:[0-9a-f]{64})+)", line)
        assert m, line
        out[canon(m[1])] = (m[2], re.findall(r"[0-9a-f]{64}", m[3]))
    return out


def canon(name):
    return re.sub(r"[-_.]+", "-", name).lower()


# PyPI name -> Debian package (Trixie) for what the lock does not carry
DEBIAN = {"bleach": "python3-bleach", "mt-940": "python3-mt-940",
          "requests": "python3-requests", "enum-tools": "python3-enum-tools",
          "xmlschema": "python3-xmlschema", "text-unidecode": "python3-text-unidecode"}


def test_lock_covers_fints_requirements():
    from importlib.metadata import PackageNotFoundError, requires

    from packaging.requirements import Requirement

    lock = _lock()
    packages = set(re.search(r"PACKAGES=\((.*?)\)", INSTALL, re.S)[1].split())
    pin = re.search(r"fints==([0-9.]+)", (REPO / "pyproject.toml").read_text())[1]
    assert lock["fints"][0] == pin  # pyproject and lock agree
    for dist in lock:
        try:
            reqs = requires(dist) or []
        except PackageNotFoundError:
            continue  # not in this venv (lxml on some hosts): checked via fints' requirements
        for r in map(Requirement, reqs):
            if r.marker and not r.marker.evaluate({"extra": ""}):
                continue  # extras / other platforms
            name = canon(r.name)
            if name in lock:
                assert r.specifier.contains(lock[name][0]), (dist, str(r))
            else:
                assert DEBIAN.get(name) in packages, (dist, str(r))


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


def _update(*args):
    if os.geteuid() == 0:
        pytest.skip("would run the real install.sh")
    return subprocess.run([str(SCRIPTS / "update.sh"), *args], capture_output=True, text=True,
                          env={"PATH": "/usr/bin:/bin", "AUSZUGSDRUCK_TEST": "1"}, timeout=30)


def _tarball(tmp_path, symlink=False):
    import hashlib
    import tarfile

    src = tmp_path / "src"
    (src / "app").mkdir(parents=True)
    (src / "app" / "pyproject.toml").write_text("[project]\n")
    if symlink:
        (src / "app" / "evil").symlink_to("/etc/shadow")
    tar = tmp_path / "app.tar.gz"
    with tarfile.open(tar, "w:gz") as t:
        t.add(src / "app", arcname="app")
    sums = tmp_path / "app.tar.gz.sha256"
    sums.write_text(f"{hashlib.sha256(tar.read_bytes()).hexdigest()}  app.tar.gz\n")
    return tar, sums


def test_update_tarball_needs_matching_sha256(tmp_path):
    tar, sums = _tarball(tmp_path)
    r = _update(str(tar))  # no install.sh inside: getting that far means the checks passed
    assert r.returncode == 1 and "contains no app" in r.stderr, r.stderr
    sums.write_text("0" * 64 + "  app.tar.gz\n")
    r = _update(str(tar))
    assert r.returncode == 1 and "sha256 mismatch" in r.stderr
    sums.unlink()
    r = _update(str(tar))
    assert r.returncode == 1 and ".sha256 missing" in r.stderr


def test_update_tarball_rejects_symlinks(tmp_path):
    tar, _ = _tarball(tmp_path, symlink=True)
    r = _update(str(tar))
    assert r.returncode == 1 and "symlinks" in r.stderr


def test_update_dir_must_be_root_owned(tmp_path):
    (tmp_path / "scripts").mkdir()
    r = _update(str(tmp_path))  # owned by the test user
    assert r.returncode == 1 and "root-owned" in r.stderr


def test_update_reloads_nftables():
    text = (SCRIPTS / "update.sh").read_text()
    assert "systemctl reload nftables || nft -f /etc/nftables.conf" in text


def test_firstboot_otp_rule_matches_secrets_py():
    import re

    from common import secrets

    m = re.search(r'grep -qaE "([^"]+)" /proc/device-tree/compatible',
                  (SCRIPTS / "firstboot.sh").read_text())
    assert m
    assert all(re.search(m.group(1).encode(), chip) for chip in secrets.OTP_CHIPS)
    assert not re.search(m.group(1).encode(), b"brcm,bcm2837")


def _rollback(tmp_path, alt_mit_nginx, nginx_startet=True):
    """update.sh --rollback mit erfundenem App-Ordner und einem systemctl, das protokolliert."""
    app = tmp_path / "app"
    for d, nginx in ((app, True), (tmp_path / "app.old", alt_mit_nginx)):
        (d / "scripts").mkdir(parents=True)
        if nginx:
            (d / "scripts/nginx").mkdir()
            (d / "scripts/nginx/ohne-nginx.conf").write_text("[Service]\n")
    bin_ = tmp_path / "bin"
    bin_.mkdir()
    rc = 0 if nginx_startet else 1
    (bin_ / "systemctl").write_text(
        f'#!/bin/sh\necho "$*" >> {tmp_path}/systemctl.log\n'
        f'case "$*" in "restart nginx.service"|"-q is-active nginx.service") exit {rc};; esac\n'
        'exit 0\n')
    (bin_ / "systemctl").chmod(0o755)
    # mv --exchange (coreutils >= 9.5, Debian 13) auch auf älteren Testrechnern
    (bin_ / "mv").write_text('#!/bin/sh\nif [ "$1 $2" = "-T --exchange" ]; then\n'
                             '/bin/mv "$3" "$3.x" && /bin/mv "$4" "$3" && '
                             '/bin/mv "$3.x" "$4"; exit\n'
                             'fi\nexec /bin/mv "$@"\n')
    (bin_ / "mv").chmod(0o755)
    dropin = tmp_path / "dropin/ohne-nginx.conf"
    r = subprocess.run([str(SCRIPTS / "update.sh"), "--rollback"], capture_output=True, text=True,
                       env={"PATH": f"{bin_}:/usr/bin:/bin", "AUSZUGSDRUCK_TEST": "1",
                            "AUSZUGSDRUCK_TEST_APP": str(app),
                            "AUSZUGSDRUCK_TEST_DROPIN": str(dropin)})
    log = (tmp_path / "systemctl.log").read_text() if (tmp_path / "systemctl.log").exists() else ""
    return r, log, dropin


def test_rollback_ueber_die_nginx_umstellung_wird_abgelehnt(tmp_path):
    r, log, _ = _rollback(tmp_path, alt_mit_nginx=False)
    assert r.returncode == 1 and "not possible" in r.stderr and log == ""
    assert (tmp_path / "app/scripts/nginx").is_dir()  # nichts getauscht


def test_update_startet_nginx_wirklich_neu(tmp_path):
    r, log, dropin = _rollback(tmp_path, alt_mit_nginx=True)
    assert r.returncode == 0, r.stderr
    zeilen = log.splitlines()
    assert "restart nginx.service" in zeilen  # nicht nur try-restart
    assert (zeilen.index("try-restart auszugsdruck-assistant.service")
            < zeilen.index("restart nginx.service"))
    assert not dropin.exists()


def test_startet_nginx_nicht_uebernimmt_der_assistent_port_80(tmp_path):
    r, log, dropin = _rollback(tmp_path, alt_mit_nginx=True, nginx_startet=False)
    assert r.returncode == 0 and "serves port 80" in r.stderr
    assert dropin.exists()
    assert "disable --now nginx.service" in log.splitlines()  # nicht wieder beim Booten
    assert log.splitlines()[-1] == "restart auszugsdruck-assistant.service"


def test_nginx_scheitert_beim_booten_fallback_uebernimmt():
    dropin = (SCRIPTS / "nginx/nginx-service.conf").read_text()
    assert "OnFailure=auszugsdruck-web-fallback.service" in dropin
    ohne = (SCRIPTS / "nginx/ohne-nginx.conf").read_text()
    assert "Conflicts=nginx.service" in ohne and "AUSZUGSDRUCK_PORT=80" in ohne
    helper = (SCRIPTS / "helper").read_text()
    teil = helper[helper.index("web-fallback)"):helper.index("tls-renew | tls-off")]
    assert '-z ${SUDO_USER:-}' in teil and "systemctl disable nginx.service" in teil
    assert "restart auszugsdruck-assistant.service" in teil
