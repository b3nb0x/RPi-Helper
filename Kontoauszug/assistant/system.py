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
    """Returns stdout. The WLAN password goes via stdin only, never on the command line."""
    args = HELPER + [action] + ([arg] if arg is not None else [])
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
