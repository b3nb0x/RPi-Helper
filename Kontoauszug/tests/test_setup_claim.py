"""Audit follow-ups: the open setup window (first install, GPIO reset) belongs to the
first browser that uses it; other devices on the LAN cannot take the box over."""
import os
import time

from test_assistant import HOTSPOT, client, env, hotspot, set_flag, write_config  # noqa: F401  (pytest fixtures)

from assistant import app as appmod
from common import paths


def claim_file():
    return paths.STATE_DIR / "setup-claim"


def age_claim(seconds):
    t = time.time() - seconds
    os.utime(claim_file(), (t, t))


def test_first_install_second_browser_is_locked_out():
    a, b = client(), client()
    assert "/schritt/" in a.get("/").headers["Location"]
    r = b.get("/", follow_redirects=True)
    assert "anderen Browser" in r.get_data(as_text=True)
    assert "/schritt/" in a.get("/").headers["Location"]   # the first one keeps going


def test_claim_expires_when_the_first_browser_is_idle():
    a, b = client(), client()
    a.get("/")
    age_claim(appmod.CLAIM_IDLE + 60)
    assert "/schritt/" in b.get("/").headers["Location"]


def test_active_claimant_refreshes_the_claim():
    a = client()
    a.get("/")
    age_claim(appmod.CLAIM_IDLE - 60)
    a.get("/")
    assert time.time() - claim_file().stat().st_mtime < 5


def test_new_reset_button_press_starts_a_new_window():
    write_config()
    set_flag("button", age=3600)
    a, b = client(), client()
    a.get("/")
    assert b.get("/").headers["Location"].endswith("/admin")   # configured box: admin login
    set_flag("button")                       # pressed again: newer than the claim
    assert "/schritt/" in b.get("/").headers["Location"]


def test_hotspot_phase_is_not_claimed(hotspot):  # noqa: F811
    a = client()
    a.get("/")                               # LAN browser claims the window
    h = client("http://10.42.0.1", **HOTSPOT)
    assert h.get("/").headers["Location"].endswith("/schritt/wlan")


def test_finish_releases_the_claim(monkeypatch):
    a = client()
    a.get("/")
    assert claim_file().exists()
    monkeypatch.setattr(appmod.system, "run", lambda *a, **k: "")
    with a.application.test_request_context():
        assert appmod.finish(skip_sync=True) == 0
    assert not claim_file().exists()
