"""Audit follow-ups: silent 'all good' states and fragile files."""
import json
import os
from datetime import datetime, timedelta

import pytest
from test_assistant import write_config

from assistant import app as appmod
from common import paths, status
from printer import discover, queue
from sync import lock, run

# --- a busy bank dialog is not a successful sync -------------------------------

def test_busy_sync_returns_its_own_code():
    import logging
    before = list(logging.getLogger().handlers)
    try:
        with lock.locked(0):
            assert run.main() == run.BUSY != 0
    finally:
        logging.getLogger().handlers[:] = before   # run.main() installs a root handler


def test_setup_waits_for_a_running_sync(monkeypatch):
    seen = {}
    monkeypatch.setattr(run, "main", lambda wait=0: seen.setdefault("wait", wait) and 0)
    appmod.run_sync()
    assert seen["wait"] >= 60


def test_finish_does_not_leave_setup_mode_when_busy(monkeypatch):
    monkeypatch.setattr(appmod, "run_sync", lambda: run.BUSY)
    monkeypatch.setattr(appmod.system, "run", lambda *a, **k: pytest.fail("apply must not run"))
    paths.STATE_DIR.mkdir(parents=True, exist_ok=True)
    appmod.flag_path().write_text("wizard")
    assert appmod.finish(skip_sync=False) == run.BUSY
    assert appmod.flag_path().exists()


def test_sync_unit_treats_busy_as_success():
    text = open(os.path.join(os.path.dirname(__file__), "..", "scripts", "systemd",
                             "auszugsdruck-sync.service")).read()
    assert "SuccessExitStatus=2 3" in text
    assert "TimeoutStartSec=" in text


def test_print_unit_has_a_timeout():
    text = open(os.path.join(os.path.dirname(__file__), "..", "scripts", "systemd",
                             "auszugsdruck-print.service")).read()
    assert "TimeoutStartSec=" in text


# --- flask.key survives a power cut ---------------------------------------------

def test_empty_flask_key_is_regenerated():
    key = paths.STATE_DIR / "flask.key"
    key.parent.mkdir(parents=True, exist_ok=True)
    key.write_bytes(b"")
    k = appmod.secret_key()
    assert len(k) == 32 and key.read_bytes() == k
    assert key.stat().st_mode & 0o777 == 0o600


def test_valid_flask_key_is_kept():
    key = paths.STATE_DIR / "flask.key"
    key.parent.mkdir(parents=True, exist_ok=True)
    key.write_bytes(b"k" * 32)
    assert appmod.secret_key() == b"k" * 32


# --- a crash during printing loses no statement --------------------------------

def test_leftover_in_druckt_goes_back_to_the_queue(monkeypatch):
    druckt = paths.STATE_DIR / "druckt"
    druckt.mkdir(parents=True)
    (druckt / "a.pdf").write_bytes(b"%PDF-1.4 x")
    monkeypatch.setattr(queue, "printer_ready", lambda q: False)
    queue.process_queue("auszugsbox")
    assert (paths.QUEUE / "a.pdf").exists()
    assert not (druckt / "a.pdf").exists()


def test_leftover_does_not_overwrite_a_queued_file(monkeypatch):
    druckt = paths.STATE_DIR / "druckt"
    druckt.mkdir(parents=True)
    paths.QUEUE.mkdir(parents=True, exist_ok=True)
    (druckt / "a.pdf").write_bytes(b"%PDF-old")
    (paths.QUEUE / "a.pdf").write_bytes(b"%PDF-new")
    monkeypatch.setattr(queue, "printer_ready", lambda q: False)
    queue.process_queue("auszugsbox")
    assert (paths.QUEUE / "a.pdf").read_bytes() == b"%PDF-new"
    assert sorted(p.read_bytes() for p in paths.QUEUE.glob("*.pdf")) == [b"%PDF-new", b"%PDF-old"]


# --- a CUPS queue stopped once does not stay stopped ----------------------------

def test_queue_setup_sets_retry_policy(monkeypatch):
    calls = []

    class R:
        returncode, stderr, stdout = 0, "", ""

    monkeypatch.setattr(discover, "_run", lambda args, **k: calls.append(args) or R())
    discover.setup_queue("auszugsbox", "ipp://drucker.local/ipp/print", "everywhere")
    flat = [" ".join(c) for c in calls]
    assert any("printer-error-policy=retry-job" in c for c in flat), flat


# --- an old 'ok' is not 'all good' ----------------------------------------------

def _sync_status(age_hours):
    write_config()
    paths.STATUS_DIR.mkdir(parents=True, exist_ok=True)
    when = (datetime.now().astimezone() - timedelta(hours=age_hours)).isoformat(timespec="seconds")
    for c in ("network", "printer"):
        (paths.STATUS_DIR / f"{c}.json").write_text(json.dumps({"state": "ok", "updated": when}))
    (paths.STATUS_DIR / "sync.json").write_text(json.dumps({"state": "ok", "updated": when}))


def test_fresh_ok_is_ok():
    _sync_status(20)
    assert status.overall() == "ok"


def test_weekend_gap_is_still_ok():
    _sync_status(75)          # Fri 07:05 -> Mon 07:05 plus a bit
    assert status.overall() == "ok"


def test_stale_sync_is_not_ok():
    _sync_status(5 * 24)
    assert status.overall() == "bank_unreachable"
