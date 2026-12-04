"""firstboot.sh on non-Pi hosts: TPM-sealed device key, no hotspot without Wi-Fi."""

import hashlib
import hmac
import subprocess
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parent.parent / "scripts" / "firstboot.sh"
HEX = "ab" * 32
EXPECTED = hmac.new(bytes.fromhex(HEX), b"auszugsdruck secrets v1", hashlib.sha256).hexdigest()


def fake(bin_dir, name, body):
    f = bin_dir / name
    f.write_text("#!/bin/bash\n" + body)
    f.chmod(0o755)


@pytest.fixture
def box(tmp_path):
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    log = tmp_path / "calls.log"
    fake(bin_dir, "chgrp", "exit 0")  # group auszugsdruck does not exist here
    fake(bin_dir, "nmcli", 'echo "$*" >>"$LOG"; echo ethernet')
    # encrypt: stdin → file as is, plus a marker; decrypt: file → stdout, fails if TPM_BROKEN
    fake(bin_dir, "systemd-creds", """echo "$*" >>"$LOG"
case $1 in
has-tpm2) exit 0 ;;
encrypt) cat >"${@: -1}" ;;
decrypt) [[ -z ${TPM_BROKEN:-} ]] || exit 1; cat "${@: -2:1}" ;;
esac""")
    (tmp_path / "run").mkdir()  # as tmpfiles would
    (tmp_path / "var/lib/auszugsdruck").mkdir(parents=True)
    env = {"PATH": f"{bin_dir}:/usr/bin:/bin", "AUSZUGSDRUCK_ROOT": str(tmp_path), "LOG": str(log)}

    def run(*args, **extra):
        return subprocess.run(["bash", str(SCRIPT), *args], env={**env, **extra},
                              capture_output=True, text=True, timeout=30)

    run.root, run.bin, run.log = tmp_path, bin_dir, log
    run.key = tmp_path / "run/auszugsdruck/device.key"
    run.cred = tmp_path / "var/lib/auszugsdruck-key/device.cred"
    return run


def calls(box):
    return box.log.read_text() if box.log.exists() else ""


def test_tpm_cred_created_once_then_decrypted_every_boot(box):
    r = box()
    assert r.returncode == 0, r.stderr
    assert "encrypt --with-key=tpm2 --tpm2-pcrs=7 --name=auszugsdruck-device-key" in calls(box)
    assert box.cred.parent.stat().st_mode & 0o777 == 0o711
    assert box.cred.stat().st_mode & 0o777 == 0o600
    first = box.cred.read_text()
    key = box.key.read_text().strip()
    assert len(first) == 64 and len(key) == 64
    box.key.unlink()
    box.log.unlink()
    assert box().returncode == 0
    assert "encrypt" not in calls(box) and "decrypt" in calls(box)
    assert box.cred.read_text() == first
    assert box.key.read_text().strip() == key
    assert box.key.stat().st_mode & 0o777 == 0o640


def test_key_derivation_matches_otp_path(box):
    box.cred.parent.mkdir(parents=True)
    box.cred.write_text(HEX)
    assert box().returncode == 0
    assert box.key.read_text().strip() == EXPECTED


def test_decrypt_failure_keeps_cred_and_writes_no_key(box):
    box.cred.parent.mkdir(parents=True)
    box.cred.write_text(HEX)
    r = box(TPM_BROKEN="1")
    assert r.returncode == 0
    assert "cannot be decrypted" in r.stderr
    assert not box.key.exists()
    assert box.cred.read_text() == HEX
    assert "encrypt" not in calls(box).replace("decrypt", "")


def test_no_tpm_no_cred_means_no_key(box):
    fake(box.bin, "systemd-creds", "exit 1")
    box()
    assert not box.key.exists() and not box.cred.exists()


def test_existing_secrets_are_not_locked_out(box):
    (box.root / "var/lib/auszugsdruck/secrets.bin").write_bytes(b"x")
    box()
    assert not box.cred.exists() and not box.key.exists()


def test_no_wifi_device_never_starts_hotspot(box):
    r = box()
    assert r.returncode == 0
    assert "no hotspot" in r.stdout and ".local" in r.stdout
    assert "connectivity" not in calls(box)  # did not even wait for the network


def test_reset_button_exits_quietly_without_device_tree(box):
    if Path("/proc/device-tree").exists():
        pytest.skip("device tree present")
    r = box("--reset-button")
    assert r.returncode == 0 and r.stdout == "" and r.stderr == ""
    assert not (box.root / "var/lib/auszugsdruck/setup-mode").exists()
