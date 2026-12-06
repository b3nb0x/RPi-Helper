import subprocess

import pytest

from printer import discover


@pytest.fixture
def calls(monkeypatch):
    calls = []

    def fake_run(args, **kw):
        calls.append(args)
        return subprocess.CompletedProcess(args, 0, "", "")

    monkeypatch.setattr(discover.subprocess, "run", fake_run)
    monkeypatch.setattr(discover.socket, "getaddrinfo",
                        lambda *a, **k: [(0, 0, 0, "", ("10.0.0.7", 0))])
    return calls


SAMPLE = (
    "HP LaserJet\tipp://printer.local:631/ipp/print\n"
    "Evil\t-oFoo=bar\n"
    "-rf\tipp://ok.local/x\n"
    "Shell\tipp://h/x;rm -rf\n"
    "File\tfile:///etc/passwd\n"
    "Ctl\x1b[0m\tipp://h2/x\n"
    "\n"
)


def test_parse_ippfind_filters_malicious(calls):
    got = discover.parse_ippfind(SAMPLE)
    assert got == [{"name": "HP LaserJet", "uri": "ipp://printer.local:631/ipp/print",
                    "host": "printer.local", "ip": "10.0.0.7", "source": "ipp"}]


def test_dns_failure_tolerated(monkeypatch):
    def boom(*a, **k):
        raise OSError

    monkeypatch.setattr(discover.socket, "getaddrinfo", boom)
    assert discover.parse_ippfind("P\tipp://h/x\n")[0]["ip"] is None


def test_find_printers_without_ippfind(monkeypatch):
    monkeypatch.setattr(discover.shutil, "which", lambda n: None)
    assert discover.find_printers() == [] and discover.hplip_usb() == []


def test_find_printers_timeout(monkeypatch):
    monkeypatch.setattr(discover.shutil, "which", lambda n: "/usr/bin/" + n)

    def slow(*a, **k):
        raise subprocess.TimeoutExpired("ippfind", 1)

    monkeypatch.setattr(discover.subprocess, "run", slow)
    assert discover.find_printers() == []


def test_hplip_usb(monkeypatch):
    monkeypatch.setattr(discover.shutil, "which", lambda n: "/usr/bin/" + n)
    out = "direct hp:/usb/HP_LaserJet_1018?serial=X\ndirect hp:/usb/-bad;x y\n"
    monkeypatch.setattr(discover.subprocess, "run",
                        lambda *a, **k: subprocess.CompletedProcess(a, 0, out, ""))
    assert discover.hplip_usb() == [{"name": "HP LaserJet 1018",
                                     "uri": "hp:/usb/HP_LaserJet_1018?serial=X",
                                     "host": None, "ip": None, "source": "hplip"}]


def test_setup_everywhere(calls):
    discover.setup_queue("box", "ipp://h/ipp/print", "everywhere")
    assert calls == [["lpadmin", "-p", "box", "-E", "-v", "ipp://h/ipp/print", "-m", "everywhere",
                      "-o", "printer-error-policy=retry-job"],
                     ["lpadmin", "-d", "box"]]


def test_setup_hplip(monkeypatch):
    calls = []

    def fake(args, **kw):
        calls.append(args)
        out = ("-weird\ndrv:///hpijs.drv/x.ppd A\n"
               "drv:///hpcups.drv/hp-lj.ppd HP LaserJet\n") if args[0] == "lpinfo" else ""
        return subprocess.CompletedProcess(args, 0, out, "")

    monkeypatch.setattr(discover.subprocess, "run", fake)
    discover.setup_queue("box", "hp:/usb/HP_LaserJet_1018?serial=X", "hplip")
    assert calls[0] == ["lpinfo", "--make-and-model", "HP LaserJet 1018", "-m"]
    assert calls[1] == ["lpadmin", "-p", "box", "-E", "-v", "hp:/usb/HP_LaserJet_1018?serial=X",
                        "-m", "drv:///hpcups.drv/hp-lj.ppd", "-o", "printer-error-policy=retry-job"]
    assert calls[2] == ["lpadmin", "-d", "box"]


@pytest.mark.parametrize("queue,uri,driver", [
    ("-x", "ipp://h/x", "everywhere"),
    ("", "ipp://h/x", "everywhere"),
    ("box", "-v file:///x", "everywhere"),
    ("box", "file:///etc/passwd", "everywhere"),
    ("box", "ipp://h/x y", "everywhere"),
    ("box", "ipp://h/x", "other"),
    ("box", "ipp://h/x", "hplip"),
])
def test_setup_rejects_bad_input(calls, queue, uri, driver):
    with pytest.raises((ValueError, RuntimeError)):
        discover.setup_queue(queue, uri, driver)
    assert not any(c[0] == "lpadmin" for c in calls)


def test_setup_failure_raises(monkeypatch):
    monkeypatch.setattr(discover.subprocess, "run",
                        lambda a, **k: subprocess.CompletedProcess(a, 1, "", "denied"))
    with pytest.raises(RuntimeError, match="denied"):
        discover.setup_queue("box", "ipp://h/x", "everywhere")


def test_test_page(calls):
    discover.print_test_page("box")
    assert calls == [["lp", "-d", "box"]]


def test_ipps_preferred_over_ipp(calls):
    out = ("Office\tipp://office.local:631/ipp/print\n"
           "Old\tipp://old.local:631/ipp/print\n"
           "Office\tipps://office.local:631/ipp/print\n"
           "Office\tipp://office.local:631/ipp/print\n")
    got = discover.parse_ippfind(out)
    assert [(p["name"], p["uri"]) for p in got] == [
        ("Office", "ipps://office.local:631/ipp/print"),  # mDNS name kept, order kept
        ("Old", "ipp://old.local:631/ipp/print")]  # no IPPS announced: ipp stays
    assert got[0]["host"] == "office.local" and got[0]["ip"] == "10.0.0.7"
