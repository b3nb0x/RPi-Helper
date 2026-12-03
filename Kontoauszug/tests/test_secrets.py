import pytest

from common import paths, secrets

KEY = "ab" * 32


@pytest.fixture(autouse=True)
def not_pi5(tmp_path, monkeypatch):
    monkeypatch.setattr(secrets, "MODEL_FILE", tmp_path / "no-model")


def set_device_key(text=KEY + "\n"):
    paths.DEVICE_KEY.parent.mkdir(parents=True, exist_ok=True)
    paths.DEVICE_KEY.write_text(text)


def pi5(monkeypatch, tmp_path, model=b"Raspberry Pi 5 Model B Rev 1.0\x00"):
    f = tmp_path / "model"
    f.write_bytes(model)
    monkeypatch.setattr(secrets, "MODEL_FILE", f)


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


def test_pi5_without_device_key_refuses_even_with_key_file(monkeypatch, tmp_path):
    secrets.save({"pin": "1"})  # not a Pi 5: creates secret.key
    pi5(monkeypatch, tmp_path)
    with pytest.raises(secrets.SecretsError, match="Geräteschlüssel nicht lesbar"):
        secrets.load()
    with pytest.raises(secrets.SecretsError, match="Geräteschlüssel nicht lesbar"):
        secrets.save({"pin": "2"})


def test_pi5_with_device_key_works(monkeypatch, tmp_path):
    pi5(monkeypatch, tmp_path)
    set_device_key()
    secrets.save({"pin": "1"})
    assert secrets.load() == {"pin": "1"}
    assert not (paths.STATE_DIR / "secret.key").exists()


def test_other_boards_may_create_key_file(monkeypatch, tmp_path):
    pi5(monkeypatch, tmp_path, b"Raspberry Pi 4 Model B\x00")
    secrets.save({"pin": "1"})
    assert (paths.STATE_DIR / "secret.key").exists()
