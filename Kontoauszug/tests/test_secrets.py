import pytest

from common import paths, secrets

KEY = "ab" * 32


@pytest.fixture(autouse=True)
def no_otp_board(tmp_path, monkeypatch):
    monkeypatch.setattr(secrets, "COMPATIBLE_FILE", tmp_path / "no-compatible")


def set_device_key(text=KEY + "\n"):
    paths.DEVICE_KEY.parent.mkdir(parents=True, exist_ok=True)
    paths.DEVICE_KEY.write_text(text)


def board(monkeypatch, tmp_path, compatible):
    f = tmp_path / "compatible"
    f.write_bytes(compatible)
    monkeypatch.setattr(secrets, "COMPATIBLE_FILE", f)


PI5 = b"raspberrypi,5-model-b\x00brcm,bcm2712\x00"
PI4 = b"raspberrypi,4-model-b\x00brcm,bcm2711\x00"
PI3 = b"raspberrypi,3-model-b-plus\x00brcm,bcm2837\x00"


def test_roundtrip_with_device_key():
    set_device_key()
    data = {"user_id": "u", "pin": "1234", "fints_state": "x"}
    assert not secrets.exists()
    secrets.save(data)
    assert secrets.exists()
    assert secrets.load() == data
    assert not secrets.using_fallback_key()
    assert not (paths.STATE_DIR / "secret.key").exists()


def test_file_format_mode_and_no_plaintext():
    set_device_key()
    secrets.save({"pin": "1234"})
    raw = paths.SECRETS.read_bytes()
    assert raw[0] == 1 and len(raw) > 13 + 16
    assert b"1234" not in raw
    assert paths.SECRETS.stat().st_mode & 0o777 == 0o600


def test_nonce_random_per_write():
    set_device_key()
    secrets.save({"a": 1})
    first = paths.SECRETS.read_bytes()
    secrets.save({"a": 1})
    assert paths.SECRETS.read_bytes()[1:13] != first[1:13]


def test_fallback_key_file():
    assert secrets.using_fallback_key()
    secrets.save({"pin": "1"})
    key_file = paths.STATE_DIR / "secret.key"
    assert key_file.stat().st_mode & 0o777 == 0o600
    key = key_file.read_bytes()
    assert len(key) == 32
    assert secrets.load() == {"pin": "1"}
    assert key_file.read_bytes() == key


@pytest.mark.parametrize("text", ["not hex", "00" * 32, "ab" * 16, ""])
def test_invalid_device_key_is_fallback(text):
    set_device_key(text)
    assert secrets.using_fallback_key()


def test_wrong_key_or_tampering_fails():
    set_device_key()
    secrets.save({"pin": "1"})
    set_device_key("cd" * 32)
    with pytest.raises(secrets.SecretsError):
        secrets.load()
    set_device_key()
    raw = bytearray(paths.SECRETS.read_bytes())
    raw[-1] ^= 1
    paths.SECRETS.write_bytes(bytes(raw))
    with pytest.raises(secrets.SecretsError):
        secrets.load()


def test_unknown_version_rejected():
    set_device_key()
    secrets.save({"pin": "1"})
    paths.SECRETS.write_bytes(b"\x02" + paths.SECRETS.read_bytes()[1:])
    with pytest.raises(ValueError):
        secrets.load()


def test_concurrent_key_creation_keeps_first_key():
    secrets.save({"pin": "1"})
    key_file = paths.STATE_DIR / "secret.key"
    first = key_file.read_bytes()
    secrets._create_key_file(key_file)  # second process racing: must not overwrite
    assert key_file.read_bytes() == first
    assert secrets.load() == {"pin": "1"}


@pytest.mark.parametrize("compatible", [PI5, PI4])
def test_otp_board_without_device_key_refuses_even_with_key_file(monkeypatch, tmp_path, compatible):
    secrets.save({"pin": "1"})  # no OTP board yet: creates secret.key
    board(monkeypatch, tmp_path, compatible)
    with pytest.raises(secrets.SecretsError, match="Geräteschlüssel nicht lesbar"):
        secrets.load()
    with pytest.raises(secrets.SecretsError, match="Geräteschlüssel nicht lesbar"):
        secrets.save({"pin": "2"})


@pytest.mark.parametrize("compatible", [PI5, PI4])
def test_otp_board_with_device_key_works(monkeypatch, tmp_path, compatible):
    board(monkeypatch, tmp_path, compatible)
    set_device_key()
    secrets.save({"pin": "1"})
    assert secrets.load() == {"pin": "1"}
    assert not (paths.STATE_DIR / "secret.key").exists()


def test_board_without_otp_may_create_key_file(monkeypatch, tmp_path):
    board(monkeypatch, tmp_path, PI3)
    assert not secrets.has_otp_key_store()
    secrets.save({"pin": "1"})
    assert (paths.STATE_DIR / "secret.key").exists()


def test_tpm_cred_makes_hardware_key_expected():
    assert not secrets.hardware_key_expected()
    secrets.save({"pin": "1"})  # fallback key file on a board without hardware key
    paths.TPM_CRED.parent.mkdir(parents=True)
    paths.TPM_CRED.write_bytes(b"sealed")
    assert secrets.hardware_key_expected() and not secrets.has_otp_key_store()
    with pytest.raises(secrets.SecretsError, match="Geräteschlüssel nicht lesbar"):
        secrets.load()
    with pytest.raises(secrets.SecretsError, match="Geräteschlüssel nicht lesbar"):
        secrets.save({"pin": "2"})


def test_tpm_cred_with_device_key_works():
    paths.TPM_CRED.parent.mkdir(parents=True)
    paths.TPM_CRED.write_bytes(b"sealed")
    set_device_key()
    secrets.save({"pin": "1"})
    assert secrets.load() == {"pin": "1"}
    assert not (paths.STATE_DIR / "secret.key").exists()


def test_hidden_tpm_cred_fails_closed(monkeypatch):
    """Service user cannot stat inside a root-only key dir: treat as sealed key, no fallback."""
    from pathlib import Path

    class Hidden(type(Path())):
        def stat(self, *a, **k):
            raise PermissionError

    hidden = Hidden("/nonexistent/device.cred")
    monkeypatch.setattr(secrets.paths, "TPM_CRED", hidden, raising=False)
    monkeypatch.setattr(secrets, "has_otp_key_store", lambda: False)
    assert secrets.hardware_key_expected()
