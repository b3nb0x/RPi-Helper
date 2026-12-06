import json
import subprocess
from types import SimpleNamespace as NS

import pytest

from common import paths
from printer import queue, run


@pytest.fixture
def env(monkeypatch):
    paths.QUEUE.mkdir(parents=True)
    st = NS(ready=True, lpr_fail_on=None, lpr_calls=[], lpstat_out="printer q is idle.")

    def fake_run(args, **kw):
        if args[0] == "lpstat":
            out = "device for q: ipp://10.0.0.5/ipp/print" if args[1] == "-v" else st.lpstat_out
            return subprocess.CompletedProcess(args, 0, out, "")
        st.lpr_calls.append(args)
        bad = st.lpr_fail_on and args[-1].endswith(st.lpr_fail_on)
        return subprocess.CompletedProcess(args, 1 if bad else 0, "", "boom" if bad else "")

    def fake_conn(addr, timeout):
        if not st.ready:
            raise OSError("down")
        st.addr = addr
        return NS(close=lambda: None)

    monkeypatch.setattr(queue.subprocess, "run", fake_run)
    monkeypatch.setattr(queue.socket, "create_connection", fake_conn)
    return st


def add(name, data=b"%PDF-1.4 x"):
    (paths.QUEUE / name).write_bytes(data)


def state():
    return json.loads((paths.STATUS_DIR / "printer.json").read_text())


def test_prints_and_archives(env):
    add("b.pdf")
    add("a.pdf")
    add("a.pdf.tmp")
    assert queue.process_queue("q") == (2, 0)
    assert [c[-1].rsplit("/", 1)[1] for c in env.lpr_calls] == ["a.pdf", "b.pdf"]
    assert env.lpr_calls[0][:7] == ["lpr", "-P", "q", "-o", "media=A4", "-o", "sides=one-sided"]
    assert env.addr == ("10.0.0.5", 631)
    month = next(paths.PRINTED.iterdir())
    assert sorted(p.name for p in month.iterdir()) == ["a.pdf", "b.pdf"]
    assert (paths.QUEUE / "a.pdf.tmp").exists()
    s = state()
    assert s["state"] == "ok" and s["detail"]["printed"] == 2


def test_unreachable_keeps_files(env):
    env.ready = False
    add("a.pdf")
    assert queue.process_queue("q") == (0, 1)
    assert env.lpr_calls == [] and (paths.QUEUE / "a.pdf").exists()
    assert state()["state"] == "no_printer"


def test_disabled_queue_keeps_files(env):
    env.lpstat_out = "printer q disabled since Thu"
    add("a.pdf")
    assert queue.process_queue("q") == (0, 1)
    assert state()["state"] == "no_printer"


def test_lpr_failure_midway(env):
    for n in ("a.pdf", "b.pdf", "c.pdf"):
        add(n)
    env.lpr_fail_on = "b.pdf"
    assert queue.process_queue("q") == (1, 2)
    assert sorted(p.name for p in paths.QUEUE.iterdir()) == ["b.pdf", "c.pdf"]
    s = state()
    assert s["state"] == "no_printer" and s["detail"] == {"error": "boom", "waiting": 2}


def test_corrupt_files_go_to_defekt(env):
    add("a.pdf", b"")
    add("b.pdf", b"<html>")
    add("c.pdf")
    assert queue.process_queue("q") == (1, 0)
    assert sorted(p.name for p in (paths.STATE_DIR / "defekt").iterdir()) == ["a.pdf", "b.pdf"]
    assert len(env.lpr_calls) == 1


def test_name_collision_in_archive(env):
    add("a.pdf")
    queue.process_queue("q")
    add("a.pdf", b"%PDF second")
    queue.process_queue("q")
    month = next(paths.PRINTED.iterdir())
    assert len(list(month.iterdir())) == 2
    assert {p.read_bytes() for p in month.iterdir()} == {b"%PDF-1.4 x", b"%PDF second"}


def test_empty_queue(env):
    assert queue.process_queue("q") == (0, 0)


def test_main_without_config():
    assert run.main() == 1
    assert not paths.STATUS_DIR.exists()


def test_main_with_config(env):
    paths.CONFIG.parent.mkdir(parents=True)
    paths.CONFIG.write_text("version: 1\nprinter:\n  queue: q\nreset_button:\n  gpio: 17\n")
    add("a.pdf")
    assert run.main() == 0
    assert state()["state"] == "ok"


def test_lpr_failure_restores_file_and_leaves_no_druckt(env):
    add("a.pdf")
    env.lpr_fail_on = "a.pdf"
    queue.process_queue("q")
    assert (paths.QUEUE / "a.pdf").exists()
    assert not list((paths.STATE_DIR / "druckt").iterdir())
    assert "druckt" in env.lpr_calls[0][-1]


def test_crash_leftover_is_printed_again(env):
    # a duplicate is better than a lost statement (audit follow-up)
    (paths.STATE_DIR / "druckt").mkdir()
    (paths.STATE_DIR / "druckt" / "old.pdf").write_bytes(b"%PDF old")
    assert queue.process_queue("q") == (1, 0)
    assert len(env.lpr_calls) == 1
    assert next(paths.PRINTED.iterdir()).joinpath("old.pdf").exists()


def test_vanishing_file_is_skipped(env, monkeypatch):
    add("a.pdf")
    add("b.pdf")
    real = queue._is_pdf

    def gone(p):
        if p.name == "a.pdf":
            p.unlink()
        return real(p)

    monkeypatch.setattr(queue, "_is_pdf", gone)
    assert queue.process_queue("q") == (1, 0)


def test_move_error_stops_run(env, monkeypatch):
    add("a.pdf")
    real = queue.os.replace

    def replace(src, dst):
        if "druckt" in str(dst):
            raise OSError("ro")
        real(src, dst)  # status files use os.replace too

    monkeypatch.setattr(queue.os, "replace", replace)
    assert queue.process_queue("q") == (0, 1)
    assert state()["detail"] == {"error": "ro", "waiting": 1}


def test_move_never_overwrites(env):
    d = paths.PRINTED / "x"
    d.mkdir(parents=True)
    (d / "a.pdf").write_bytes(b"1")
    (d / "a~1.pdf").write_bytes(b"2")
    add("a.pdf", b"3")
    queue._move(paths.QUEUE / "a.pdf", d)
    assert (d / "a~2.pdf").read_bytes() == b"3" and (d / "a.pdf").read_bytes() == b"1"


def test_empty_queue_keeps_last_print(env):
    add("a.pdf")
    queue.process_queue("q")
    first = state()["detail"]["last_print"]
    assert queue.process_queue("q") == (0, 0)
    s = state()
    assert s["state"] == "ok" and s["detail"]["last_print"] == first


@pytest.mark.parametrize("uri,port", [("socket://10.0.0.5", 9100), ("lpd://10.0.0.5/q", 515)])
def test_raw_ports_checked(env, monkeypatch, uri, port):
    orig = queue._lpstat
    monkeypatch.setattr(queue, "_lpstat", lambda *a: (
        subprocess.CompletedProcess(a, 0, f"device for q: {uri}", "") if a[0] == "-v"
        else orig(*a)))
    assert queue.printer_ready("q") and env.addr == ("10.0.0.5", port)


def test_bad_uri_and_usb(env, monkeypatch):
    out = {"v": "device for q: ipp://h:notaport/x"}
    monkeypatch.setattr(queue, "_lpstat", lambda *a: subprocess.CompletedProcess(
        a, 0, out["v"] if a[0] == "-v" else "printer q is idle.", ""))
    assert not queue.printer_ready("q")
    out["v"] = "device for q: usb://HP/x"
    env.ready = False  # TCP must not be consulted
    assert queue.printer_ready("q")


def test_main_skips_when_locked(env):
    import fcntl

    paths.CONFIG.parent.mkdir(parents=True)
    paths.CONFIG.write_text("version: 1\nprinter:\n  queue: q\n")
    add("a.pdf")
    with open(paths.STATE_DIR / "printer.lock", "w") as f:
        fcntl.flock(f, fcntl.LOCK_EX)
        assert run.main() == 0
    assert (paths.QUEUE / "a.pdf").exists() and env.lpr_calls == []
