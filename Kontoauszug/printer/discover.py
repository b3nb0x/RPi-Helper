"""Find printers and create the CUPS queue. `python -m printer.discover` prints JSON."""

import json
import re
import shutil
import socket
import subprocess
from urllib.parse import unquote, urlparse

TIMEOUT = 30
_URI_SCHEMES = ("ipp://", "ipps://", "http://", "https://", "hp:/")
_QUEUE = re.compile(r"^[A-Za-z0-9_][A-Za-z0-9_.-]{0,126}$")


def valid_uri(uri):
    return (isinstance(uri, str) and uri.startswith(_URI_SCHEMES) and uri.isprintable()
            and not any(c.isspace() for c in uri))


def valid_name(name):
    return isinstance(name, str) and bool(name.strip()) and name.isprintable() \
        and not name.startswith("-")


def _run(args, **kw):
    return subprocess.run(args, capture_output=True, text=True, timeout=TIMEOUT, **kw)


def _ip(host):
    try:
        return socket.getaddrinfo(host, None, type=socket.SOCK_STREAM)[0][4][0]
    except (OSError, IndexError, UnicodeError):
        return None


def find_printers():
    """Network printers announced via mDNS (ippfind, from cups-ipp-utils / cups-client)."""
    if not shutil.which("ippfind"):
        return []
    # ippfind prints nothing itself with -x; printf gives one tab-separated line per service.
    # Exit code 1 just means "nothing found".
    try:
        out = _run(["ippfind", "-T", "5", "_ipp._tcp", "_ipps._tcp", "-x", "printf",
                    r"%s\t%s\n", "{service_name}", "{service_uri}", ";"]).stdout
    except (OSError, subprocess.TimeoutExpired):
        return []
    return parse_ippfind(out)


def parse_ippfind(out):
    """One entry per printer: a printer announcing _ipp and _ipps shows up twice under
    the same service name, keep the ipps:// URI (encrypted printing)."""
    found = {}
    for line in out.splitlines():
        name, _, uri = line.partition("\t")
        if not (valid_name(name) and valid_uri(uri)):
            continue
        host = urlparse(uri).hostname
        key = (name, host)
        if key in found and not (uri.startswith("ipps://")
                                 and found[key]["uri"].startswith("ipp://")):
            continue
        found[key] = {"name": name, "uri": uri, "host": host, "ip": None, "source": "ipp"}
    for p in found.values():
        p["ip"] = p["host"] and _ip(p["host"])
    return list(found.values())


def hplip_usb():
    """USB printers HPLIP knows about; lpinfo lists them as `direct hp:/usb/MODEL?serial=..`."""
    if not shutil.which("hp-setup"):
        return []
    try:
        out = _run(["lpinfo", "-v", "--include-schemes", "hp"]).stdout
    except (OSError, subprocess.TimeoutExpired):
        return []
    found = []
    for line in out.splitlines():
        uri = line.partition(" ")[2].strip()
        if valid_uri(uri) and uri.startswith("hp:/usb/"):
            name = unquote(uri.split("/usb/", 1)[1].split("?")[0]).replace("_", " ")
            if valid_name(name):
                found.append({"name": name, "uri": uri, "host": None, "ip": None,
                              "source": "hplip"})
    return found


def _hplip_ppd(uri):
    # Why not hp-setup: its non-interactive flags differ between HPLIP versions; a plain
    # lpadmin with the PPD that CUPS itself lists for the model is stable.
    if not uri.startswith("hp:/"):
        raise RuntimeError("hplip driver needs an hp: device URI")
    model = unquote(uri.split("/", 3)[-1].split("?")[0]).replace("_", " ")
    out = _run(["lpinfo", "--make-and-model", model, "-m"]).stdout
    ppds = [line.split(" ", 1)[0] for line in out.splitlines()]
    for driver in ("hpcups", "hpijs"):
        for ppd in ppds:
            if ppd and not ppd.startswith("-") and driver in ppd.lower():
                return ppd
    raise RuntimeError(f"Kein HPLIP-Treiber für {model} gefunden")


def setup_queue(queue, uri, driver):
    if not _QUEUE.match(queue or ""):
        raise ValueError("invalid queue name")
    if not valid_uri(uri):
        raise ValueError("invalid printer URI")
    try:
        if driver == "everywhere":
            model = "everywhere"
        elif driver == "hplip":
            model = _hplip_ppd(uri)
        else:
            raise ValueError(f"unknown driver {driver!r}")
        # retry-job: a printer that was off or out of paper must not leave CUPS' default
        # stop-printer policy behind - the box would report "kein Drucker" for good.
        for args in (["lpadmin", "-p", queue, "-E", "-v", uri, "-m", model,
                      "-o", "printer-error-policy=retry-job"],
                     ["lpadmin", "-d", queue]):
            r = _run(args)
            if r.returncode:
                raise RuntimeError(f"{args[0]} failed: {r.stderr.strip()}")
    except (OSError, subprocess.TimeoutExpired) as e:
        raise RuntimeError(f"Drucker-Einrichtung fehlgeschlagen: {e}") from e


def print_test_page(queue):
    if not _QUEUE.match(queue or ""):
        raise ValueError("invalid queue name")
    text = "Testseite der Auszugsdruck-Box\n"
    try:
        r = _run(["lp", "-d", queue], input=text)
    except (OSError, subprocess.TimeoutExpired) as e:
        raise RuntimeError(f"Testseite fehlgeschlagen: {e}") from e
    if r.returncode:
        raise RuntimeError(f"Testseite fehlgeschlagen: {r.stderr.strip()}")


if __name__ == "__main__":
    print(json.dumps(find_printers() + hplip_usb(), indent=2, ensure_ascii=False))
