import subprocess
from unittest.mock import patch

import pytest

from common import paths, secrets

OTP = "ab" * 32


def otp_ok(*a, **k):
    return subprocess.CompletedProcess(a, 0, stdout=OTP + "\n")


def otp_missing(*a, **k):
    raise FileNotFoundError("rpi-otp-private-key")


def test_roundtrip_with_otp_key():
    data = {"user_id": "u", "pin": "1234", "fints_state": "x"}
    with patch("subprocess.run", otp_ok):
        assert not secrets.exists()
        secrets.save(data)
        assert secrets.exists()
        assert secrets.load() == data
        assert not secrets.using_fallback_key()
    assert not (paths.STATE_DIR / "secret.key").exists()


def test_file_format_mode_and_no_plaintext():
    with patch("subprocess.run", otp_ok):
        secrets.save({"pin": "1234"})
    raw = paths.SECRETS.read_bytes()
    assert raw[0] == 1 and len(raw) > 13 + 16
    assert b"1234" not in raw
    assert paths.SECRETS.stat().st_mode & 0o777 == 0o600


def test_nonce_random_per_write():
    with patch("subprocess.run", otp_ok):
        secrets.save({"a": 1})
        first = paths.SECRETS.read_bytes()
        secrets.save({"a": 1})
    assert paths.SECRETS.read_bytes()[1:13] != first[1:13]


def test_fallback_key_file():
    with patch("subprocess.run", otp_missing):
        assert secrets.using_fallback_key()
        secrets.save({"pin": "1"})
        key_file = paths.STATE_DIR / "secret.key"
        assert key_file.stat().st_mode & 0o777 == 0o600
        key = key_file.read_bytes()
        assert len(key) == 32
        assert secrets.load() == {"pin": "1"}
        assert key_file.read_bytes() == key


def test_fallback_on_command_failure_or_garbage():
    def fail(*a, **k):
        raise subprocess.CalledProcessError(1, "x")

    def garbage(*a, **k):
        return subprocess.CompletedProcess(a, 0, stdout="not hex\n")

    for fn in (fail, garbage):
        with patch("subprocess.run", fn):
            assert secrets.using_fallback_key()


def test_wrong_key_or_tampering_fails():
    with patch("subprocess.run", otp_ok):
        secrets.save({"pin": "1"})
    with patch("subprocess.run", otp_missing), pytest.raises(secrets.SecretsError):
        secrets.load()
    raw = bytearray(paths.SECRETS.read_bytes())
    raw[-1] ^= 1
    paths.SECRETS.write_bytes(bytes(raw))
    with patch("subprocess.run", otp_ok), pytest.raises(secrets.SecretsError):
        secrets.load()


def test_unknown_version_rejected():
    with patch("subprocess.run", otp_ok):
        secrets.save({"pin": "1"})
        paths.SECRETS.write_bytes(b"\x02" + paths.SECRETS.read_bytes()[1:])
        with pytest.raises(ValueError):
            secrets.load()


def test_concurrent_key_creation_keeps_first_key():
    with patch("subprocess.run", otp_missing):
        secrets.save({"pin": "1"})
        key_file = paths.STATE_DIR / "secret.key"
        first = key_file.read_bytes()
        secrets._create_key_file(key_file)  # second process racing: must not overwrite
        assert key_file.read_bytes() == first
        assert secrets.load() == {"pin": "1"}


def test_damaged_key_file_fails_loudly():
    with patch("subprocess.run", otp_missing):
        secrets.save({"pin": "1"})
        (paths.STATE_DIR / "secret.key").write_bytes(b"short")
        with pytest.raises(secrets.SecretsError):
            secrets.load()


def test_all_zero_otp_is_no_key():
    zero = lambda *a, **k: subprocess.CompletedProcess(a, 0, stdout="00" * 32, stderr="")  # noqa: E731
    with patch("subprocess.run", zero):
        assert secrets.using_fallback_key()
