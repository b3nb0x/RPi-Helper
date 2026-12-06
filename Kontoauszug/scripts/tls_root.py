#!/usr/bin/env python3
"""Root part of HTTPS (called only by scripts/helper via sudo; see common/tls.py).

  tls_root.py setup <domain> <provider> <email>     API token on stdin
  tls_root.py renew                                  daily timer: A record, lego renew
  tls_root.py off

setup and renew print one JSON line {"ok": bool, "error": str}. The token is never put on
a command line or into the environment of anything but lego, and is never logged.
SPDX-License-Identifier: Apache-2.0
"""

import fcntl
import grp
import json
import os
import shutil
import signal
import subprocess
import sys
import tempfile
import urllib.parse
import urllib.request
from datetime import UTC, datetime
from pathlib import Path

# /opt/auszugsdruck/app, root-owned (update.sh checks that)
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from common import tls  # noqa: E402

ROOT = os.geteuid() == 0
# Test hooks, honoured only when not running as root (like scripts/helper)
TEST = {} if ROOT else {k: v for k, v in os.environ.items() if k.startswith("AUSZUGSDRUCK_TEST_")}
LEGO = "/usr/bin/lego" if ROOT else os.environ.get("AUSZUGSDRUCK_LEGO", "lego")
GROUP = "auszugsdruck"
SERVICE = "auszugsdruck-assistant.service"


def privat():
    return tls.base() / "privat"


def out(ok, error=""):
    print(json.dumps({"ok": ok, "error": error}))
    return 0


def _dir(p, mode, group=None):
    p.mkdir(parents=True, exist_ok=True)
    os.chmod(p, mode)
    if group is not None:
        _chgrp(p)


def _chgrp(p):
    try:
        os.chown(p, 0 if ROOT else -1, grp.getgrnam(GROUP).gr_gid)
    except (KeyError, PermissionError):
        if ROOT:
            raise


def _write(p, data, mode, group=False):
    """Atomic write with the final mode from the start."""
    fd, tmp = tempfile.mkstemp(dir=p.parent, prefix="." + p.name)
    try:
        os.fchmod(fd, mode)
        with os.fdopen(fd, "wb") as f:
            f.write(data if isinstance(data, bytes) else data.encode())
            f.flush()
            os.fsync(f.fileno())
        if group:
            _chgrp(Path(tmp))
        os.replace(tmp, p)
    except BaseException:
        Path(tmp).unlink(missing_ok=True)
        raise


def lan_ip():
    """Source address towards the internet = the box's address in the home network."""
    if "AUSZUGSDRUCK_TEST_LAN_IP" in TEST:
        return TEST["AUSZUGSDRUCK_TEST_LAN_IP"]
    import socket
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
        s.connect(("9.9.9.9", 53))  # no packet is sent
        return s.getsockname()[0]


def dyndns_request(provider, domain, token, ip):
    """URL and headers that point <domain> at <ip> (deSEC/DuckDNS update APIs)."""
    if provider == "desec":
        q = urllib.parse.urlencode({"hostname": domain, "myipv4": ip, "myipv6": "preserve"})
        return f"https://update.dedyn.io/?{q}", {"Authorization": f"Token {token}"}
    if provider == "duckdns":
        sub = domain.removesuffix(".duckdns.org").split(".")[-1]
        q = urllib.parse.urlencode({"domains": sub, "token": token, "ip": ip})
        return f"https://www.duckdns.org/update?{q}", {}
    raise ValueError(provider)


def dyndns_update(provider, domain, token):
    if "AUSZUGSDRUCK_TEST_ACME_SERVER" in TEST or not tls.PROVIDERS[provider][3]:
        return None
    ip = lan_ip()
    url, headers = dyndns_request(provider, domain, token, ip)
    req = urllib.request.Request(url, headers={"User-Agent": "auszugsbox", **headers})
    with urllib.request.urlopen(req, timeout=30) as r:  # noqa: S310 - fixed https URL
        body = r.read(200).decode("ascii", "replace").strip()
    if provider == "duckdns" and body != "OK":
        raise RuntimeError("DuckDNS hat die Adresse nicht übernommen (Name oder Token falsch?)")
    if provider == "desec" and not body.startswith(("good", "nochg")):
        raise RuntimeError("deSEC hat die Adresse nicht übernommen (Name oder Token falsch?)")
    return ip


def _lego(cfg, *command):
    prov = tls.PROVIDERS.get(cfg["provider"])
    lego_dns, env_name = (prov[1], prov[2]) if prov else ("exec", "AUSZUGSDRUCK_UNUSED")
    env = {"PATH": "/usr/sbin:/usr/bin:/sbin:/bin", "HOME": str(privat()), env_name: cfg["token"]}
    args = [LEGO, "--accept-tos", "--path", str(privat() / "lego"), "--dns", lego_dns,
            "--domains", cfg["domain"]]
    args += ["--email", cfg["email"]]
    if "AUSZUGSDRUCK_TEST_ACME_SERVER" in TEST:
        args += ["--server", TEST["AUSZUGSDRUCK_TEST_ACME_SERVER"],
                 "--dns.resolvers", TEST.get("AUSZUGSDRUCK_TEST_RESOLVER", "127.0.0.1:8053"),
                 "--dns.disable-cp"]
        env["LEGO_CA_CERTIFICATES"] = TEST.get("AUSZUGSDRUCK_TEST_CA", "")
        env["EXEC_PATH"] = TEST.get("AUSZUGSDRUCK_TEST_EXEC", "")
    else:
        # public resolvers: the home router may not answer for our own TXT records yet
        args += ["--dns.resolvers", "9.9.9.9:53", "--dns.resolvers", "1.1.1.1:53"]
    # own process group: on timeout lego and its children are killed, not left running
    proc = subprocess.Popen(args + list(command), env=env, stdout=subprocess.PIPE,
                            stderr=subprocess.PIPE, text=True, start_new_session=True)
    try:
        stdout, stderr = proc.communicate(timeout=600)
    except subprocess.TimeoutExpired:
        os.killpg(proc.pid, signal.SIGKILL)
        proc.communicate()
        raise RuntimeError("Let's Encrypt: keine Antwort nach 10 Minuten") from None
    if proc.returncode:
        last = [ln for ln in (stderr or stdout).splitlines() if ln.strip()][-1:] or ["?"]
        raise RuntimeError("Let's Encrypt: " + redact(last[0], cfg["token"])[-240:])


def redact(text, token):
    for form in {token, urllib.parse.quote(token, safe=""), urllib.parse.quote_plus(token)}:
        text = text.replace(form, "***")
    return text


def _install_cert(cfg):
    """Copy lego's files to live/ if they changed. Returns True when something changed."""
    src = privat() / "lego" / "certificates"
    cert, key = (src / f"{cfg['domain']}.crt"), (src / f"{cfg['domain']}.key")  # .crt incl. chain
    if not (cert.is_file() and key.is_file()):
        raise RuntimeError("Let's Encrypt: kein Zertifikat erhalten")
    data_c, data_k = cert.read_bytes(), key.read_bytes()
    pair = data_k + data_c
    try:
        if (tls.live() / "pair.pem").read_bytes() == pair:
            return False
    except OSError:
        pass
    _dir(tls.live(), 0o750, group=True)
    # key and chain in ONE file, one rename: a power cut never leaves a mismatched pair
    _write(tls.live() / "pair.pem", pair, 0o640, group=True)
    _write(tls.live() / "cert.pem", data_c, 0o644)  # display only (status page)
    (tls.live() / "key.pem").unlink(missing_ok=True)  # layout of earlier test builds
    return True


def _state(cfg, error=""):
    _dir(tls.live(), 0o750, group=True)
    _write(tls.live() / "state.json", json.dumps({
        "domain": cfg["domain"], "provider": cfg["provider"], "last_error": error,
        "checked": datetime.now(UTC).isoformat(timespec="seconds")}), 0o644)


def _restart_assistant():
    """Later, so the HTTP response that triggered this still reaches the browser."""
    if ROOT and Path("/run/systemd/system").is_dir():
        subprocess.run(["systemd-run", "--on-active=3", "--collect", "systemctl",
                        "try-restart", SERVICE], capture_output=True, check=False)


def _error_state(error):
    """last_error without a valid config: keep the name the status page already knows."""
    try:
        data = json.loads((tls.live() / "state.json").read_text())
    except (OSError, ValueError):
        data = {}
    data = data if isinstance(data, dict) else {}
    _dir(tls.live(), 0o750, group=True)
    data.update(last_error=error, checked=datetime.now(UTC).isoformat(timespec="seconds"))
    _write(tls.live() / "state.json", json.dumps(data), 0o644)


def _lock():
    """Only one setup/renew at a time (setup from the web page, renew from the timer)."""
    _dir(tls.base(), 0o711)
    _dir(privat(), 0o700)
    f = open(privat() / ".lock", "w")  # noqa: SIM115 - held until the process ends
    try:
        fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        f.close()
        return None
    return f


def _load():
    """Config dict; None if HTTPS was never set up; raises ValueError if it is broken."""
    try:
        text = (privat() / "config.json").read_text()
    except FileNotFoundError:
        return None
    except OSError as e:
        raise ValueError("Einstellungen für HTTPS nicht lesbar") from e
    try:
        cfg = json.loads(text)
    except ValueError as e:
        raise ValueError("Einstellungen für HTTPS beschädigt") from e
    ok = (isinstance(cfg, dict) and tls.valid_domain(cfg.get("domain"))
          and (cfg.get("provider") in tls.PROVIDERS or _test_provider(cfg.get("provider")))
          and tls.TOKEN_RE.fullmatch(cfg.get("token") or "")
          and tls.EMAIL_RE.fullmatch(cfg.get("email") or ""))
    if not ok:
        raise ValueError("Einstellungen für HTTPS ungültig")
    return cfg


def _test_provider(p):
    return p == "exec" and "AUSZUGSDRUCK_TEST_ACME_SERVER" in TEST


def setup(domain, provider, email, token):
    if not tls.valid_domain(domain):
        return out(False, "Der Name ist ungültig (Beispiel: meier.dedyn.io).")
    if provider not in tls.PROVIDERS and not _test_provider(provider):
        return out(False, "Unbekannter DNS-Anbieter.")
    if not tls.EMAIL_RE.fullmatch(email):  # Debian's lego 4.9 requires an account e-mail
        return out(False, "Bitte eine gültige E-Mail-Adresse angeben.")
    if not tls.TOKEN_RE.fullmatch(token):
        return out(False, "Der Zugangsschlüssel (Token) des DNS-Anbieters fehlt oder ist ungültig.")
    if not (Path(LEGO).is_file() or shutil.which(LEGO)):
        return out(False, "Das Programm lego fehlt (Paket lego).")
    cfg = {"domain": domain, "provider": provider, "email": email, "token": token}
    lock = _lock()
    if not lock:
        return out(False, "Die Einrichtung läuft schon. Bitte einige Minuten warten.")
    try:
        old = _load()
    except ValueError:
        old = None
    try:
        dyndns_update(provider, domain, token)
        _lego(cfg, "run")
        _install_cert(cfg)
    except (OSError, RuntimeError, subprocess.SubprocessError, ValueError) as e:
        msg = str(e) if isinstance(e, RuntimeError) else f"{type(e).__name__}"
        if not old:  # a working HTTPS stays untouched by a failed new attempt
            _state(cfg, msg)
        return out(False, msg)
    # only now: the new name and token replace the old ones (atomic writes)
    _write(privat() / "config.json", json.dumps(cfg), 0o600)
    _state(cfg)
    _restart_assistant()
    return out(True)


def _fail(error):
    print(json.dumps({"ok": False, "error": error}))
    return 1  # the timer unit shows as failed


def renew():
    try:
        cfg = _load()
    except ValueError as e:  # set up, but the config is broken: never a silent "ok"
        _error_state(str(e))
        return _fail(str(e))
    if not cfg:
        return out(True)  # HTTPS not set up: nothing to do
    lock = _lock()
    if not lock:
        return _fail("Einrichtung läuft gerade")
    dns_error = ""
    try:  # the A record is a convenience; DNS-01 does not need it, so renew anyway
        dyndns_update(cfg["provider"], cfg["domain"], cfg["token"])
    except (OSError, RuntimeError, ValueError) as e:
        dns_error = ("Adresse beim DNS-Anbieter nicht aktualisiert: "
                     + (str(e) if isinstance(e, RuntimeError) else type(e).__name__))
    try:
        _lego(cfg, "renew", "--days", str(tls.RENEW_DAYS))
        changed = _install_cert(cfg)
    except (OSError, RuntimeError, subprocess.SubprocessError, ValueError) as e:
        msg = str(e) if isinstance(e, RuntimeError) else f"{type(e).__name__}"
        _state(cfg, msg)
        return _fail(msg)
    _state(cfg, dns_error)
    if changed:
        _restart_assistant()
    return _fail(dns_error) if dns_error else out(True)


def off():
    shutil.rmtree(tls.base(), ignore_errors=True)
    _restart_assistant()
    if tls.base().exists():
        return out(False, "Nicht alle HTTPS-Dateien ließen sich löschen.")
    return out(True)


def main(argv):
    if argv[:1] == ["setup"] and len(argv) == 4:
        token = sys.stdin.read(400).strip()
        return setup(argv[1], argv[2], argv[3], token)
    if argv == ["renew"]:
        return renew()
    if argv == ["off"]:
        return off()
    print("usage: tls_root.py setup <domain> <provider> <email> | renew | off", file=sys.stderr)
    return 64


if __name__ == "__main__":
    os.umask(0o077)
    sys.exit(main(sys.argv[1:]))
