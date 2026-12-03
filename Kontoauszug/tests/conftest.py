import pytest


@pytest.fixture(autouse=True)
def root(tmp_path, monkeypatch):
    monkeypatch.setenv("AUSZUGSDRUCK_ROOT", str(tmp_path))
    return tmp_path
