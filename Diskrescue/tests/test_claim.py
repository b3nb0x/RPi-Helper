# SPDX-License-Identifier: Apache-2.0
"""Audit follow-ups: the box has no password, so the first browser that acts owns it
(TOFU) - other LAN clients (curl included) cannot start, stop or format anything."""
import subprocess

import pytest
from test_app import box  # noqa: F401  (fixture)

from rescue import app as webapp
from rescue import system


@pytest.fixture(autouse=True)
def fresh_claim():
    webapp.CLAIM.clear()
    yield
    webapp.CLAIM.clear()


def other_client():
    c = webapp.app.test_client()
    c.environ_base["HTTP_ORIGIN"] = "http://localhost"
    return c


def test_second_device_cannot_act(box):  # noqa: F811
    client, calls = box
    client.post("/auswahl", data={"src": "usb-WD-0:0", "dst": "usb-SG-0:0", "retries": "1"})
    r = other_client().post("/start", data={"mode": "auto"})
    assert r.status_code == 403
    assert "anderen Gerät" in r.get_data(as_text=True)
    assert calls == []
    client.post("/start", data={"mode": "auto"})
    assert len(calls) == 1


def test_claim_lapses_when_idle_and_no_job(box, monkeypatch):  # noqa: F811
    client, calls = box
    client.post("/auswahl", data={"src": "usb-WD-0:0", "dst": "usb-SG-0:0", "retries": "1"})
    webapp.CLAIM["seen"] -= webapp.CLAIM_IDLE + 1
    other = other_client()
    other.post("/start", data={"mode": "auto"})
    assert len(calls) == 1
    assert client.post("/stop").status_code == 403   # the first one lost it


def test_claim_does_not_lapse_while_a_job_runs(box, monkeypatch):  # noqa: F811
    client, calls = box
    client.post("/stop")
    webapp.CLAIM["seen"] -= webapp.CLAIM_IDLE + 1
    monkeypatch.setattr(system, "job_active", lambda: True)
    assert other_client().post("/stop").status_code == 403


def test_page_tells_the_second_device(box):  # noqa: F811
    client, _ = box
    client.post("/stop")
    html = other_client().get("/").get_data(as_text=True)
    assert "von einem anderen Gerät bedient" in html


def test_status_and_page_stay_readable(box):  # noqa: F811
    client, _ = box
    client.post("/stop")
    assert other_client().get("/status").status_code == 200


def test_clickjacking_headers(box):  # noqa: F811
    client, _ = box
    r = client.get("/")
    assert r.headers["X-Frame-Options"] == "DENY"
    assert "frame-ancestors 'none'" in r.headers["Content-Security-Policy"]
    assert r.headers["X-Content-Type-Options"] == "nosniff"


def test_session_cookie_is_strict(box):  # noqa: F811
    client, _ = box
    r = client.post("/stop")
    cookie = r.headers.get("Set-Cookie", "")
    assert "SameSite=Strict" in cookie and "HttpOnly" in cookie


# --- system: SMART and job state ------------------------------------------------

def test_smart_is_not_polled_while_a_job_runs(monkeypatch):
    monkeypatch.setattr(system, "DEMO", "")
    monkeypatch.setattr(system, "job_active", lambda: True)
    monkeypatch.setattr(system, "helper", lambda *a, **k: pytest.fail("no smartctl during a job"))
    system._smart_cache.clear()
    s = system.smart({"id": "usb-X", "boot": False, "name": "sda"})
    assert s == system.disks.smart_summary(None)


@pytest.mark.parametrize("state,active", [("active", True), ("deactivating", True),
                                          ("activating", True), ("reloading", True),
                                          ("inactive", False), ("failed", False),
                                          ("", False)])
def test_job_active_counts_transitions(monkeypatch, state, active):
    monkeypatch.setattr(system, "DEMO", "")

    def fake(args, **kw):
        return subprocess.CompletedProcess(args, 0 if state == "active" else 3, stdout=state + "\n")

    monkeypatch.setattr(system.subprocess, "run", fake)
    assert system.job_active() is active
