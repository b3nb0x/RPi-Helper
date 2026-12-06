# SPDX-License-Identifier: Apache-2.0
import pytest

from rescue import system


@pytest.fixture(autouse=True)
def isolated(tmp_path, monkeypatch):
    """No test may touch the real box: choice file in tmp, no demo, no sudo."""
    monkeypatch.setattr(system, "CHOICE", tmp_path / "auswahl.json")
    monkeypatch.setattr(system, "STATE", tmp_path / "state.json")
    monkeypatch.setattr(system, "DEMO", "")
    monkeypatch.setattr(system, "HELPER", ["false"])
    from rescue import app as webapp
    webapp.CLAIM.clear()  # every test starts as the first browser on a fresh box
    yield tmp_path
    webapp.CLAIM.clear()
