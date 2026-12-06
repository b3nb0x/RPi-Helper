#!/usr/bin/env python3
"""Root part of HTTPS (called only by scripts/helper via sudo; see common/tls.py).

  tls_root.py setup <domain> <provider> <email>     API token on stdin
  tls_root.py renew                                  daily timer: A record, lego renew
  tls_root.py off
  tls_root.py nginx-check                            before nginx starts (unit drop-in)

TLS is terminated by nginx. Port 80 always works; the 443 server block
(/etc/nginx/auszugsdruck/https.conf) exists only while a valid certificate is installed and
`nginx -t` accepts it. Otherwise it is removed and the reason is written to live/down.

setup and renew print one JSON line {"ok": bool, "error": str}. The token is never put on
a command line or into the environment of anything but lego, and is never logged.
SPDX-License-Identifier: Apache-2.0
"""

import fcntl
import grp
import json
import os
import shlex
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
PROXY_SNIPPET = "/etc/nginx/snippets/auszugsdruck-proxy.conf"
NGINX_HTTPS = """# Written by scripts/tls_root.py (HTTPS for the Auszugsbox). Do not edit.
server {{
    listen {port} ssl;
    listen [::]:{port} ssl;
    http2 on;
    server_name _;
    ssl_certificate {pair};
    ssl_certificate_key {pair};
    ssl_protocols TLSv1.2 TLSv1.3;
    ssl_prefer_server_ciphers off;
    ssl_session_tickets off;
    include {proxy};
}}
"""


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
    _write(tls.live() / "pair.pem", pair, 0o600)  # only nginx (root) reads the key
    _write(tls.live() / "cert.pem", data_c, 0o644)  # display only (status page)
    (tls.live() / "key.pem").unlink(missing_ok=True)  # layout of earlier test builds
    return True


def _state(cfg, error="", eingerichtet=True):
    """eingerichtet: HTTPS lief schon einmal (False nur nach einer gescheiterten ersten
    Einrichtung: dann keine rote Ampel, nur der Fehler)."""
    _dir(tls.live(), 0o750, group=True)
    _write(tls.live() / "state.json", json.dumps({
        "domain": cfg["domain"], "provider": cfg["provider"], "last_error": error,
        "eingerichtet": eingerichtet,
        "checked": datetime.now(UTC).isoformat(timespec="seconds")}), 0o644)


def nginx_conf():
    return Path(os.environ.get("AUSZUGSDRUCK_ROOT", "") + "/etc/nginx/auszugsdruck/https.conf")


def _nginx_cmd():
    """nginx command line; None if nginx is missing (or, in tests, not wanted)."""
    if ROOT:
        return ["/usr/sbin/nginx"] if Path("/usr/sbin/nginx").is_file() else None
    c = TEST.get("AUSZUGSDRUCK_TEST_NGINX_CMD")
    return shlex.split(c) if c else None


def _down(reason):
    if not tls.live().is_dir():
        return
    if reason:
        _write(tls.live() / "down", reason[:200] + "\n", 0o644)
    else:
        (tls.live() / "down").unlink(missing_ok=True)


def nginx_apply(reload="auto"):
    """443 only with a valid certificate that nginx accepts; never a config that would stop
    nginx (and with it port 80). reload: True, False or "auto" (when the 443 block changed).
    Returns the reason HTTPS is down, "" if it is up, None without nginx (tests w/o hook)."""
    cmd = _nginx_cmd()
    if cmd is None:
        return None
    conf, st, reason = nginx_conf(), tls.status(), ""
    vorher = conf.read_bytes() if conf.is_file() else None
    if st["active"]:
        _dir(conf.parent, 0o755)
        port = TEST.get("AUSZUGSDRUCK_TEST_TLS_PORT", "443")
        _write(conf, NGINX_HTTPS.format(port=port, pair=tls.live() / "pair.pem",
                                        proxy=TEST.get("AUSZUGSDRUCK_TEST_PROXY", PROXY_SNIPPET)),
               0o644)
        r = subprocess.run(cmd + ["-t", "-q"], capture_output=True, text=True, check=False)
        if r.returncode:
            conf.unlink(missing_ok=True)
            zeilen = [ln for ln in (r.stderr or r.stdout).splitlines() if ln.strip()] or ["?"]
            grund = next((ln for ln in zeilen if "[emerg]" in ln), zeilen[-1])  # not "test failed"
            reason = "nginx lehnt das Zertifikat ab: " + grund[-160:]
    else:
        conf.unlink(missing_ok=True)
        if st["domain"]:
            reason = "Zertifikat ungültig oder abgelaufen"
    nachher = conf.read_bytes() if conf.is_file() else None
    if (reload is True or (reload == "auto" and vorher != nachher)) and not _nginx_reload(cmd):
        reason = reason or "nginx ließ sich nicht neu laden"
    _down(reason)
    return reason


def _nginx_reload(cmd):
    """True if nginx took the new configuration."""
    if ROOT:
        if not Path("/run/systemd/system").is_dir():
            return True  # image build (chroot): nginx starts with it at boot
        r = subprocess.run(["systemctl", "reload-or-restart", "nginx.service"],
                           capture_output=True, check=False)
    else:
        r = subprocess.run(cmd + ["-s", "reload"], capture_output=True, check=False)
    return r.returncode == 0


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
    if ROOT and _nginx_cmd() is None:
        return out(False, "Das Programm nginx fehlt (Paket nginx).")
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
            _state(cfg, msg, eingerichtet=False)
        return out(False, msg)
    # only now: the new name and token replace the old ones (atomic writes)
    _write(privat() / "config.json", json.dumps(cfg), 0o600)
    _state(cfg)
    if down := nginx_apply(reload=True):
        return out(False, f"Zertifikat erhalten, aber HTTPS startet nicht: {down}")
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
        _install_cert(cfg)
    except (OSError, RuntimeError, subprocess.SubprocessError, ValueError) as e:
        msg = str(e) if isinstance(e, RuntimeError) else f"{type(e).__name__}"
        _state(cfg, msg)
        nginx_apply()  # an expired certificate must leave nginx even when renewing fails
        return _fail(msg)
    _state(cfg, dns_error)
    # every day, not only on a new certificate: an expired one must leave nginx too
    down = nginx_apply(reload=True)  # daily: also repairs an earlier failed reload
    if down:
        return _fail(down)
    return _fail(dns_error) if dns_error else out(True)


def off():
    shutil.rmtree(tls.base(), ignore_errors=True)
    nginx_conf().unlink(missing_ok=True)
    if (cmd := _nginx_cmd()) and not _nginx_reload(cmd):
        out(False, "nginx ließ sich nicht neu laden.")
        return 1
    if tls.base().exists() or nginx_conf().exists():
        out(False, "Nicht alle HTTPS-Dateien ließen sich löschen.")
        return 1
    return out(True)


def main(argv):
    if argv[:1] == ["setup"] and len(argv) == 4:
        token = sys.stdin.read(400).strip()
        return setup(argv[1], argv[2], argv[3], token)
    if argv == ["renew"]:
        return renew()
    if argv == ["off"]:
        return off()
    if argv == ["nginx-check"]:
        try:  # never fails: nginx must start, with or without 443
            nginx_apply(reload=False)
        except Exception as e:  # noqa: BLE001 - when in doubt, no 443 instead of no nginx
            nginx_conf().unlink(missing_ok=True)
            print(f"nginx-check: {type(e).__name__}, 443 removed", file=sys.stderr)
        return 0
    print("usage: tls_root.py setup <domain> <provider> <email> | renew | off | nginx-check",
          file=sys.stderr)
    return 64


if __name__ == "__main__":
    os.umask(0o077)
    sys.exit(main(sys.argv[1:]))
