"""Calls into the root helper (sudoers allows only this one script)."""

import json
import logging
import subprocess
import threading

HELPER = ["sudo", "-n", "/usr/local/lib/auszugsdruck/helper"]
log = logging.getLogger("assistant")
_lock = threading.Lock()  # one helper call at a time (they all touch NetworkManager)


class HelperError(Exception):
    pass


def run(action, arg=None, psk=None, timeout=120):
    """Returns stdout. Secrets (WLAN password, DNS token) go via stdin only, never on the
    command line. arg: one argument or a list of them."""
    extra = list(arg) if isinstance(arg, (list, tuple)) else ([arg] if arg is not None else [])
    args = HELPER + [action] + extra
    try:
        with _lock:
            r = subprocess.run(args, input=psk if psk is not None else "", capture_output=True,
                               text=True, timeout=timeout)
    except (OSError, subprocess.TimeoutExpired) as e:
        log.error("helper %s: %s", action, type(e).__name__)
        raise HelperError(action) from None
    if r.returncode:
        log.error("helper %s failed with exit %s", action, r.returncode)
        raise HelperError(action)
    return r.stdout


def tls_setup(domain, provider, email, token):
    """Let's Encrypt via DNS (minutes). Returns (ok, error text for the page)."""
    try:
        out = run("tls-setup", [domain, provider, email], psk=token, timeout=660)
        r = json.loads(out.strip().splitlines()[-1])
    except (HelperError, ValueError, IndexError):
        return False, "Das hat nicht geklappt. Bitte versuchen Sie es später noch einmal."
    return bool(r.get("ok")), str(r.get("error") or "")[:300]


def wifi_scan():
    try:
        nets = json.loads(run("wifi-scan", timeout=60))
    except ValueError:
        raise HelperError("wifi-scan") from None
    best = {}
    for n in nets if isinstance(nets, list) else []:
        ssid = n.get("ssid") if isinstance(n, dict) else None
        if isinstance(ssid, str) and ssid.strip():
            sig = n.get("signal") if isinstance(n.get("signal"), int) else 0
            if sig >= best.get(ssid, {}).get("signal", -1):
                best[ssid] = {"ssid": ssid, "signal": sig, "security": n.get("security") or ""}
    return sorted(best.values(), key=lambda n: -n["signal"])
