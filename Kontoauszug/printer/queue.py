"""Print every PDF in the queue directory, then archive it under gedruckt/YYYY-MM/."""

import json
import logging
import os
import socket
import subprocess
from datetime import datetime
from urllib.parse import urlparse

from common import paths, status

log = logging.getLogger("printer")
DEFAULT_PORTS = {"ipp": 631, "ipps": 631, "http": 80, "https": 443, "socket": 9100, "lpd": 515}


def _lpstat(*args):
    # LC_ALL=C: parse CUPS' English output regardless of the system locale
    return subprocess.run(["lpstat", *args], capture_output=True, text=True, timeout=10,
                          env={**os.environ, "LC_ALL": "C"})


def printer_ready(queue):
    """lpr succeeds as soon as CUPS has queued the job, even with the printer switched off.
    So check that the queue is enabled and that a network device actually answers on TCP."""
    try:
        p = _lpstat("-p", queue)
        if p.returncode or "disabled since" in p.stdout:
            return False
        v = _lpstat("-v", queue).stdout  # "device for NAME: ipp://host/..."
        uri = urlparse(v.partition(": ")[2].strip())
        if uri.scheme in DEFAULT_PORTS:  # usb/hp/dnssd: only lpstat can tell
            if not uri.hostname:
                return False
            socket.create_connection((uri.hostname, uri.port or DEFAULT_PORTS[uri.scheme]),
                                     timeout=3).close()
    except (OSError, ValueError, subprocess.TimeoutExpired):
        return False
    return True


def _move(src, directory):
    """Move without overwriting. link+unlink is atomic per name, unlike exists-then-move."""
    directory.mkdir(parents=True, exist_ok=True)
    n = 0
    while True:
        target = directory / (src.name if n == 0 else f"{src.stem}~{n}{src.suffix}")
        try:
            os.link(src, target)
            break
        except FileExistsError:
            n += 1
    os.unlink(src)


def _archive(src):
    _move(src, paths.PRINTED / datetime.now().strftime("%Y-%m"))


def _requeue(src):
    log.warning("unterbrochener Druck, wird erneut gedruckt: %s", src.name)
    _move(src, paths.QUEUE)


def _is_pdf(path):
    with open(path, "rb") as f:
        return f.read(4) == b"%PDF"


def _last_print():
    try:
        return json.loads((paths.STATUS_DIR / "printer.json").read_text())["detail"].get(
            "last_print")
    except (OSError, ValueError, KeyError, AttributeError):
        return None


def _stop(error, waiting):
    log.error("%s", error)
    status.write("printer", "no_printer", detail={"error": error, "waiting": waiting})


def process_queue(queue_name):
    """Returns (printed, remaining). A file is moved to druckt/ before lpr so that two
    overlapping runs can never print it twice."""
    druckt = paths.STATE_DIR / "druckt"
    pdfs = lambda d: sorted(d.glob("*.pdf")) if d.is_dir() else []  # noqa: E731
    try:
        # Left over from a crash or power cut: maybe submitted, maybe not. Print it again -
        # a duplicate statement is better than a lost one (it is moved back only once).
        for f in pdfs(druckt):
            _requeue(f)
        files = pdfs(paths.QUEUE)
        if not printer_ready(queue_name):
            status.write("printer", "no_printer", detail={"waiting": len(files)})
            return 0, len(files)
        if not files:
            status.write("printer", "ok", detail={"last_print": _last_print(), "printed": 0})
            return 0, 0
    except OSError as e:
        _stop(str(e), len(pdfs(paths.QUEUE)))
        return 0, len(pdfs(paths.QUEUE))
    printed, remaining, last_print = 0, len(files), _last_print()
    for f in files:
        try:
            if f.stat().st_size == 0 or not _is_pdf(f):
                log.warning("defekte Datei verschoben: %s", f.name)
                _move(f, paths.STATE_DIR / "defekt")
                remaining -= 1
                continue
            druckt.mkdir(parents=True, exist_ok=True)
            job = druckt / f.name
            os.replace(f, job)
        except FileNotFoundError:
            remaining -= 1  # another process took it
            continue
        except OSError as e:
            _stop(str(e), remaining)
            return printed, remaining
        try:
            # Rare: on timeout CUPS may still have accepted the job, so a retry can duplicate it.
            r = subprocess.run(["lpr", "-P", queue_name, "-o", "media=A4", "-o",
                                "sides=one-sided", str(job)], capture_output=True, text=True,
                               timeout=60)
            error = r.stderr.strip() or "lpr failed" if r.returncode else None
        except (OSError, subprocess.TimeoutExpired) as e:
            error = str(e)
        try:
            if error is not None:
                os.replace(job, f)
                _stop(error, remaining)
                return printed, remaining
            _archive(job)
        except OSError as e:
            _stop(str(e), remaining)
            return printed, remaining
        remaining -= 1
        printed, last_print = printed + 1, datetime.now().astimezone().isoformat(
            timespec="seconds")
    status.write("printer", "ok", detail={"last_print": last_print, "printed": printed})
    return printed, remaining
