import json

import pytest

from common import paths, status


def test_write_and_read_back():
    status.write("sync", "tan_required", None, {"days": 3})
    data = json.loads((paths.STATUS_DIR / "sync.json").read_text())
    assert data["state"] == "tan_required"
    assert data["message"] == "Neue TAN nötig – bitte Vertrauensperson fragen"
    assert data["detail"] == {"days": 3}
    assert data["updated"]


def test_custom_message_and_default_detail():
    status.write("printer", "ok", "Fertig")
    data = json.loads((paths.STATUS_DIR / "printer.json").read_text())
    assert data["message"] == "Fertig"
    assert data["detail"] == {}


def test_default_messages():
    assert status.MESSAGES == {
        "ok": "Alles gut",
        "no_wifi": "WLAN fehlt",
        "bank_unreachable": "Bank nicht erreichbar",
        "tan_required": "Neue TAN nötig – bitte Vertrauensperson fragen",
        "no_printer": "Kein Drucker gefunden",
        "setup": "Einrichtung nötig",
    }


@pytest.mark.parametrize("component,state", [("../x", "ok"), ("sync", "bogus"), ("wifi", "ok")])
def test_invalid_input_rejected(component, state):
    with pytest.raises(ValueError):
        status.write(component, state)


def test_overall_setup_without_config():
    status.write("sync", "ok")
    assert status.overall() == "setup"


def test_overall_worst_wins_and_missing_ignored():
    paths.CONFIG.parent.mkdir(parents=True)
    paths.CONFIG.write_text("version: 1\n")
    assert status.overall() == "ok"
    status.write("network", "ok")
    status.write("sync", "tan_required")
    status.write("printer", "no_printer")
    assert status.overall() == "tan_required"
    status.write("network", "no_wifi")
    assert status.overall() == "no_wifi"
    status.write("printer", "setup")
    assert status.overall() == "setup"
