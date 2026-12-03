from common import paths


def test_paths_use_root_prefix(root):
    assert paths.CONFIG == root / "etc/auszugsdruck/config.yaml"
    assert paths.STATE_DIR == root / "var/lib/auszugsdruck"
    assert paths.QUEUE == paths.STATE_DIR / "queue"
    assert paths.PRINTED == paths.STATE_DIR / "gedruckt"
    assert paths.STATUS_DIR == paths.STATE_DIR / "status"
    assert paths.STATE_DB == paths.STATE_DIR / "state.db"
    assert paths.SECRETS == paths.STATE_DIR / "secrets.bin"


def test_defaults_without_root(monkeypatch):
    monkeypatch.delenv("AUSZUGSDRUCK_ROOT")
    assert str(paths.CONFIG) == "/etc/auszugsdruck/config.yaml"
    assert str(paths.STATE_DIR) == "/var/lib/auszugsdruck"


def test_unknown_name():
    import pytest

    with pytest.raises(AttributeError):
        _ = paths.NOPE
