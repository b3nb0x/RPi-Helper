#!/usr/bin/env python3
"""Root part of HTTPS (called only by scripts/helper via sudo; see common/tls.py).

  tls_root.py setup <domain> <provider> <email>     API token on stdin
  tls_root.py renew                                  daily timer: A record, lego renew
  tls_root.py off

setup and renew print one JSON line {"ok": bool, "error": str}. The token is never put on
a command line or into the environment of anything but lego, and is never logged.
SPDX-License-Identifier: Apache-2.0
"""

import grp
import json
import os
import shutil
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
    r = subprocess.run(args + list(command), env=env, capture_output=True, text=True,
                       timeout=600, check=False)
    if r.returncode:
        last = [ln for ln in (r.stderr or r.stdout).splitlines() if ln.strip()][-1:] or ["?"]
        raise RuntimeError("Let's Encrypt: " + last[0].replace(cfg["token"], "***")[-240:])


def _install_cert(cfg):
    """Copy lego's files to live/ if they changed. Returns True when something changed."""
    src = privat() / "lego" / "certificates"
    cert, key = (src / f"{cfg['domain']}.crt"), (src / f"{cfg['domain']}.key")  # .crt incl. chain
    if not (cert.is_file() and key.is_file()):
        raise RuntimeError("Let's Encrypt: kein Zertifikat erhalten")
    data_c, data_k = cert.read_bytes(), key.read_bytes()
    try:
        if (tls.live() / "cert.pem").read_bytes() == data_c:
            return False
    except OSError:
        pass
    _dir(tls.live(), 0o750, group=True)
    _write(tls.live() / "key.pem", data_k, 0o640, group=True)
    _write(tls.live() / "cert.pem", data_c, 0o644)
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


def _load():
    try:
        cfg = json.loads((privat() / "config.json").read_text())
    except (OSError, ValueError):
        return None
    ok = (isinstance(cfg, dict) and tls.valid_domain(cfg.get("domain"))
          and (cfg.get("provider") in tls.PROVIDERS or _test_provider(cfg.get("provider")))
          and tls.TOKEN_RE.fullmatch(cfg.get("token") or "")
          and tls.EMAIL_RE.fullmatch(cfg.get("email") or ""))
    return cfg if ok else None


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
    _dir(tls.base(), 0o711)
    _dir(privat(), 0o700)
    _write(privat() / "config.json", json.dumps(cfg), 0o600)
    try:
        dyndns_update(provider, domain, token)
        _lego(cfg, "run")
        _install_cert(cfg)
    except (OSError, RuntimeError, subprocess.SubprocessError, ValueError) as e:
        msg = str(e) if isinstance(e, RuntimeError) else f"{type(e).__name__}"
        _state(cfg, msg)
        return out(False, msg)
    _state(cfg)
    _restart_assistant()
    return out(True)


def renew():
    cfg = _load()
    if not cfg:
        return out(True)  # HTTPS not set up: nothing to do
    try:
        dyndns_update(cfg["provider"], cfg["domain"], cfg["token"])
        _lego(cfg, "renew", "--days", str(tls.RENEW_DAYS))
        changed = _install_cert(cfg)
    except (OSError, RuntimeError, subprocess.SubprocessError, ValueError) as e:
        msg = str(e) if isinstance(e, RuntimeError) else f"{type(e).__name__}"
        _state(cfg, msg)
        print(json.dumps({"ok": False, "error": msg}))
        return 1  # the timer unit shows as failed
    _state(cfg)
    if changed:
        _restart_assistant()
    return out(True)


def off():
    shutil.rmtree(tls.base(), ignore_errors=True)
    _restart_assistant()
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
