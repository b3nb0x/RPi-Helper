"""HTTPS with a Let's Encrypt certificate (common/tls.py, scripts/tls_root.py, assistant)."""
import datetime
import json
import subprocess
import sys
from pathlib import Path

import pytest
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.x509.oid import NameOID
from test_assistant import client, csrf, env, helper, hotspot, login, set_flag, write_config  # noqa: F401

from assistant import app as appmod
from assistant import security, system
from common import tls

REPO = Path(__file__).resolve().parent.parent
ECHT_LISTENING = tls.https_listening  # vor dem Fixture-Ersatz
DOMAIN = "meier.dedyn.io"
TOKEN = "tok-ABCdef123456"


def make_cert(names=(DOMAIN,), days=60):
    key = ec.generate_private_key(ec.SECP256R1())
    now = datetime.datetime.now(datetime.UTC)
    cert = (x509.CertificateBuilder()
            .subject_name(x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, names[0])]))
            .issuer_name(x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "Test CA")]))
            .public_key(key.public_key()).serial_number(x509.random_serial_number())
            .not_valid_before(now - datetime.timedelta(days=max(1, 1 - days)))
            .not_valid_after(now + datetime.timedelta(days=days))
            .add_extension(x509.SubjectAlternativeName([x509.DNSName(n) for n in names]), False)
            .sign(key, hashes.SHA256()))
    return (cert.public_bytes(serialization.Encoding.PEM),
            key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                              serialization.NoEncryption()))


def install(domain=DOMAIN, days=60, names=None, error="", checked=None):
    checked = checked or datetime.datetime.now(datetime.UTC).isoformat(timespec="seconds")
    live = tls.live()
    live.mkdir(parents=True, exist_ok=True)
    c, k = make_cert(names or (domain,), days)
    (live / "cert.pem").write_bytes(c)
    (live / "pair.pem").write_bytes(k + c)
    (live / "state.json").write_text(json.dumps({"domain": domain, "provider": "desec",
                                                 "last_error": error, "checked": checked}))
    appmod._tls_cache["v"] = None


@pytest.fixture(autouse=True)
def frisch(monkeypatch):
    appmod._tls_cache["v"] = None
    monkeypatch.setattr(appmod, "https_up", lambda: True)  # Normalfall: nginx lauscht auf 443
    monkeypatch.setattr(tls, "https_listening", lambda: True)
    yield
    appmod._tls_cache["v"] = None


# ---------- status ----------

def test_ohne_zertifikat_inaktiv():
    assert tls.status() == {"domain": "", "provider": "", "active": False, "verified": False,
                            "not_after": None, "days_left": None, "last_error": "", "checked": None,
                            "eingerichtet": False}


def test_gueltiges_zertifikat_aktiv_aber_noch_nicht_bestaetigt():
    install()
    st = tls.status()
    assert st["active"] and not st["verified"] and st["days_left"] in (59, 60)


def test_zertifikat_fuer_anderen_namen_oder_abgelaufen_gilt_nicht():
    install(names=("andere.dedyn.io",))
    assert not tls.status()["active"]
    install(days=-1)
    assert not tls.status()["active"]


def test_kaputte_state_datei():
    install()
    (tls.live() / "state.json").write_text('{"domain": "../../etc"}')
    assert not tls.status()["active"]


# ---------- assistant ----------

def https_client(**env_):
    return client(base=f"https://{DOMAIN}", **env_)


def test_ohne_https_bleibt_alles_wie_bisher():
    write_config()
    r = client().get("/")
    assert r.status_code == 200 and "Strict-Transport-Security" not in r.headers


def test_erst_die_anmeldung_ueber_https_bestaetigt_dann_nur_noch_https():
    write_config()
    install()
    assert client().get("/").status_code == 200        # noch nicht bestätigt: HTTP geht
    c = https_client()
    r = c.get("/")
    assert r.status_code == 200
    assert r.headers["Strict-Transport-Security"] == "max-age=31536000"
    assert not tls.status()["verified"]                 # Aufruf ohne Anmeldung zählt nicht
    login(c)
    c.get("/admin")
    assert tls.status()["verified"]
    # http://<name>: direkt umleiten
    r = client(base=f"http://{DOMAIN}").get("/admin?x=1")
    assert r.status_code == 302 and r.headers["Location"] == f"https://{DOMAIN}/admin?x=1"
    # auszugsbox.local oder IP: Hinweisseite statt blinder Umleitung (Name löst evtl. nicht auf)
    for base in ("http://auszugsbox.local", "http://192.168.178.30"):
        r = client(base=base).get("/admin")
        html = r.get_data(as_text=True)
        assert r.status_code == 200 and f"https://{DOMAIN}/admin" in html and "Reset-Taste" in html
        assert 'name="pw"' not in html
    # Formulare (Passwort, PIN) nie mehr über HTTP
    r = client().post("/admin", data={"pw": "geheim-123"})
    assert r.status_code == 403 and f"https://{DOMAIN}" in r.get_data(as_text=True)


def test_fremder_https_aufruf_ohne_anmeldung_sperrt_niemanden_aus():
    write_config()
    install()
    for base in (f"https://{DOMAIN}", "https://192.168.178.30"):
        client(base=base).get("/")
        client(base=base).get("/admin")
    assert not tls.status()["verified"]
    assert client().get("/admin").status_code == 200


def test_ohne_laufenden_https_server_keine_umleitung():
    write_config()
    install()
    tls.mark_verified(DOMAIN)
    appmod.https_up = lambda: False  # nginx lauscht nicht auf 443 (frisch() setzt zurück)
    r = client(base=f"http://{DOMAIN}").get("/admin")
    assert r.status_code == 200 and 'name="pw"' in r.get_data(as_text=True)
    assert login(client()).status_code in (200, 302)


def test_session_cookie_ueber_https_mit_secure():
    write_config()
    install()
    c = https_client()
    r = login(c)
    cookie = [h for h in r.headers.getlist("Set-Cookie") if h.startswith("session=")][0]
    assert "Secure" in cookie and "HttpOnly" in cookie and "SameSite=Strict" in cookie


def test_fremder_host_auch_mit_https_abgelehnt():
    write_config()
    install()
    assert client(base="https://boese.example").get("/").status_code == 403


def test_name_eines_gerade_installierten_zertifikats_sofort_erlaubt():
    write_config()
    alt = tls.status()  # ohne Zertifikat
    install()
    import time
    appmod._tls_cache.update(v=alt, at=time.monotonic() - 2)  # älter als 1 s, jünger als 10 s
    assert https_client().get("/").status_code == 200
    appmod._tls_cache.update(v=alt, at=time.monotonic())  # ganz frisch: kein Neulesen
    assert https_client().get("/").status_code == 403


def test_hotspot_und_reset_taste_bleiben_per_http_erreichbar(hotspot):  # noqa: F811
    write_config()
    install()
    tls.mark_verified(DOMAIN)
    r = client(base="http://10.42.0.1", REMOTE_ADDR="10.42.0.23").get("/")
    assert r.status_code != 302
    hotspot.unlink()
    set_flag("button")
    r = client().get("/")
    assert not (r.status_code == 302 and r.headers["Location"].startswith("https://"))
    set_flag("admin")  # vom Admin gestartet: weiter nur HTTPS
    r = client(base=f"http://{DOMAIN}").get("/")
    assert r.status_code == 302 and r.headers["Location"].startswith(f"https://{DOMAIN}")


def test_admin_holt_zertifikat_token_nur_per_stdin(monkeypatch):
    write_config()
    calls = []

    def run(action, arg=None, psk=None, timeout=120, lock=None):
        calls.append((action, arg, psk, timeout))
        return '{"ok": true, "error": ""}\n'

    monkeypatch.setattr(system, "run", run)
    c = client()
    login(c)
    r = c.post("/admin/https", data={"domain": "Meier.dedyn.io.", "provider": "desec",
                                     "token": TOKEN, "email": "it@example.org",
                                     "csrf": csrf(c, "/admin")})
    assert r.status_code == 200 and "Zertifikat erhalten" in r.get_data(as_text=True)
    action, arg, psk, timeout = calls[-1]
    assert action == "tls-setup" and arg == ["meier.dedyn.io", "desec", "it@example.org"]
    assert psk == TOKEN
    assert TOKEN not in " ".join(arg) and timeout >= 600


def test_admin_formular_prueft_eingaben(monkeypatch):
    write_config()
    monkeypatch.setattr(system, "run", lambda *a, **k: pytest.fail("Helper darf nicht laufen"))
    c = client()
    login(c)
    r = c.post("/admin/https", data={"domain": "x", "provider": "boese", "token": "kurz",
                                     "email": "kein-mail", "csrf": csrf(c, "/admin")})
    html = r.get_data(as_text=True)
    assert r.status_code == 400
    for text in ("meier.dedyn.io", "Anbieter auswählen", "Token", "gültige E-Mail-Adresse"):
        assert text in html


def test_fehler_von_lets_encrypt_wird_angezeigt(monkeypatch):
    write_config()
    fehler = "deSEC hat die Adresse nicht übernommen"
    monkeypatch.setattr(system, "run", lambda *a, **k: json.dumps({"ok": False, "error": fehler}))
    c = client()
    login(c)
    r = c.post("/admin/https", data={"domain": DOMAIN, "provider": "desec", "token": TOKEN,
                                     "email": "it@example.org", "csrf": csrf(c, "/admin")})
    assert r.status_code == 400 and fehler in r.get_data(as_text=True)


def test_sicherheitsampel():
    item = lambda: [i for i in security.collect({}, False, full=False) if i["key"] == "web"][0]  # noqa: E731
    assert item()["level"] == "note"
    install()
    assert item()["level"] == "warn" and "noch nicht benutzt" in item()["text"]
    tls.mark_verified(DOMAIN)
    assert item()["level"] == "ok" and "HTTPS" in item()["text"]
    install(days=10, error="Let's Encrypt: rate limited")
    tls.mark_verified(DOMAIN)
    i = item()
    assert i["level"] == "warn" and "rate limited" in i["todo"]
    # eingerichtet, aber abgelaufen: rot, nicht still zurück auf "unverschlüsselt"
    install(days=-2, error="Let's Encrypt: timeout")
    i = item()
    assert i["level"] == "bad" and "timeout" in i["todo"]
    # Erneuerung läuft seit Tagen nicht (Timer steht)
    alt = (datetime.datetime.now(datetime.UTC) - datetime.timedelta(days=5)).isoformat()
    install(checked=alt)
    tls.mark_verified(DOMAIN)
    i = item()
    assert i["level"] == "warn" and "geprüft" in i["text"]


def test_assistent_lauscht_nur_lokal_und_vertraut_nur_nginx():
    from assistant.__main__ import serve_options
    o = serve_options()
    assert (o["host"], o["port"]) == ("127.0.0.1", 8080)
    assert o["trusted_proxy"] == "127.0.0.1" and o["trusted_proxy_count"] == 1
    assert o["trusted_proxy_headers"] == {"x-forwarded-for", "x-forwarded-proto"}
    assert o["clear_untrusted_proxy_headers"]


def test_waitress_nimmt_weiterleitungs_header_nur_von_nginx():
    """Echter waitress-Server mit den Optionen des Assistenten: Vom Proxy (127.0.0.1) gelten
    Client-Adresse und https, von einer anderen Adresse (hier 127.0.0.2) nicht."""
    import socket
    import threading

    from waitress.server import create_server

    from assistant.__main__ import serve_options

    def app(environ, start_response):
        start_response("200 OK", [("Content-Type", "text/plain")])
        return [f"{environ['REMOTE_ADDR']} {environ['wsgi.url_scheme']}".encode()]

    srv = create_server(app, **{**serve_options(), "port": 0})
    threading.Thread(target=srv.run, daemon=True).start()
    port = srv.effective_port

    def frage(quelle):
        with socket.create_connection(("127.0.0.1", port), timeout=5,
                                      source_address=(quelle, 0)) as c:
            c.sendall(b"GET / HTTP/1.0\r\nHost: meier.dedyn.io\r\n"
                      b"X-Forwarded-For: 192.168.178.40\r\nX-Forwarded-Proto: https\r\n\r\n")
            return b"".join(iter(lambda: c.recv(4096), b"")).split(b"\r\n\r\n", 1)[1].decode()
    try:
        assert frage("127.0.0.1") == "192.168.178.40 https"
        assert frage("127.0.0.2") == "127.0.0.2 http"
    finally:
        srv.close()


def test_https_laeuft_heisst_es_lauscht_jemand_auf_443(monkeypatch):
    import socket
    monkeypatch.setattr(tls, "https_listening", ECHT_LISTENING)
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    s.listen(1)
    monkeypatch.setenv("AUSZUGSDRUCK_TLS_PORT", str(s.getsockname()[1]))
    try:
        assert appmod._https_probe()
    finally:
        s.close()
    assert not appmod._https_probe()


def test_timeout_auf_443_hebt_die_sperre_nicht_auf(monkeypatch):
    import socket
    monkeypatch.setattr(tls, "https_listening", ECHT_LISTENING)

    def haengt(*a, **k):
        raise TimeoutError
    monkeypatch.setattr(socket, "create_connection", haengt)
    assert tls.https_listening()


def test_gescheiterte_erste_einrichtung_ist_nicht_rot(tmp_path):
    lego, _, _ = fake_lego(tmp_path, fail=True)
    r = tls_root("setup", DOMAIN, "cloudflare", "a@b.de", stdin=TOKEN, AUSZUGSDRUCK_LEGO=lego)
    assert not json.loads(r.stdout)["ok"]
    st = tls.status()
    assert st["domain"] == DOMAIN and not st["eingerichtet"]
    item = [i for i in security.collect({}, False, full=False) if i["key"] == "web"][0]
    assert item["level"] == "note" and "rateLimited" in item["todo"]
    write_config()
    c = client()
    login(c)
    assert "HTTPS ausschalten" in c.get("/admin").get_data(as_text=True)


def test_ausschalten_meldet_gescheitertes_neuladen(tmp_path):
    lego, _, _ = fake_lego(tmp_path)
    tls_root("setup", DOMAIN, "cloudflare", "a@b.de", stdin=TOKEN, AUSZUGSDRUCK_LEGO=lego,
             AUSZUGSDRUCK_TEST_NGINX_CMD=fake_nginx(tmp_path))
    r = tls_root("off", AUSZUGSDRUCK_TEST_NGINX_CMD=fake_nginx(tmp_path, reload_rc=1))
    assert r.returncode == 1 and not json.loads(r.stdout)["ok"]


def test_nginx_vorlagen():
    proxy = (REPO / "scripts/nginx/proxy.conf").read_text()
    for zeile in ("proxy_pass http://127.0.0.1:8080;",
                  "proxy_set_header X-Forwarded-For $remote_addr;",
                  "proxy_set_header X-Forwarded-Proto $scheme;", "proxy_set_header Host $host;",
                  "proxy_read_timeout 700s;"):
        assert zeile in proxy
    assert "$proxy_add_x_forwarded_for" not in proxy  # überschreiben, nie ergänzen
    site = (REPO / "scripts/nginx/auszugsdruck.conf").read_text()
    assert "listen 80 default_server;" in site and "include /etc/nginx/auszugsdruck/*.conf;" in site
    assert "443" not in site.split("#")[0]
    dropin = (REPO / "scripts/nginx/nginx-service.conf").read_text().splitlines()
    pre = [z for z in dropin if z.startswith("ExecStartPre=")]
    assert pre[0] == "ExecStartPre=" and pre[1].startswith("ExecStartPre=-/usr/local/lib/")
    assert "helper tls-nginx-check" in pre[1] and "nginx -t" in pre[2]
    unit = (REPO / "scripts/systemd/auszugsdruck-assistant.service").read_text()
    assert "AUSZUGSDRUCK_BIND=127.0.0.1" in unit and "AmbientCapabilities" not in unit
    inst = (REPO / "scripts/install.sh").read_text()
    assert "rm -f /etc/nginx/sites-enabled/default" in inst and "ohne-nginx.conf" in inst
    assert " nginx)" in inst and "cheroot" not in inst


# ---------- root part ----------

def tls_root(*args, stdin="", **env_):
    import os
    e = {k: v for k, v in os.environ.items() if not k.startswith("AUSZUGSDRUCK_TEST_")}
    e.update(env_)
    return subprocess.run([sys.executable, str(REPO / "scripts/tls_root.py"), *args], input=stdin,
                          capture_output=True, text=True, env=e, timeout=60)


@pytest.mark.parametrize("domain,provider,email,token,fehler", [
    ("meier", "desec", "a@b.de", TOKEN, "Name ist ungültig"),
    ("../etc/x.de", "desec", "a@b.de", TOKEN, "Name ist ungültig"),
    (DOMAIN, "exec", "a@b.de", TOKEN, "Unbekannter DNS-Anbieter"),   # nur im Test mit ACME
    (DOMAIN, "desec", "a b@c", TOKEN, "E-Mail"),
    (DOMAIN, "desec", "-", TOKEN, "E-Mail"),
    (DOMAIN, "desec", "a@b.de", "kurz", "Token"),
    (DOMAIN, "desec", "a@b.de", "tok\nLD_PRELOAD=/x", "Token"),
])
def test_root_teil_prueft_alles_selbst(domain, provider, email, token, fehler):
    r = tls_root("setup", domain, provider, email, stdin=token)
    assert r.returncode == 0 and fehler in json.loads(r.stdout)["error"]
    assert not (tls.base() / "privat").exists()


def test_root_teil_mit_falschem_lego(tmp_path):
    lego = tmp_path / "lego"
    lego.write_text("#!/bin/sh\necho \"$@\" > \"$HOME/args\"; env > \"$HOME/env\"\n"
                    "echo 'acme: error: 403 :: urn:ietf:params:acme:error:unauthorized' >&2\n"
                    "exit 1\n")
    lego.chmod(0o755)
    r = tls_root("setup", DOMAIN, "cloudflare", "a@b.de", stdin=TOKEN,
                 AUSZUGSDRUCK_LEGO=str(lego))
    res = json.loads(r.stdout)
    assert not res["ok"] and "unauthorized" in res["error"]
    privat = tls.base() / "privat"
    assert not (privat / "config.json").exists()  # erst nach Erfolg übernommen
    assert oct(privat.stat().st_mode & 0o777) == "0o700"
    args = (privat / "args").read_text()
    assert TOKEN not in args and "--dns cloudflare" in args and f"--domains {DOMAIN}" in args
    zeilen = (privat / "env").read_text().splitlines()
    env_ = dict(line.split("=", 1) for line in zeilen if "=" in line)
    assert env_["CLOUDFLARE_DNS_API_TOKEN"] == TOKEN and "LD_PRELOAD" not in env_
    state = json.loads((tls.live() / "state.json").read_text())
    assert "unauthorized" in state["last_error"] and TOKEN not in json.dumps(state)


def fake_lego(tmp_path, domain=DOMAIN, fail=False):
    c, k = make_cert((domain,))
    (tmp_path / "c.crt").write_bytes(c)
    (tmp_path / "k.key").write_bytes(k)
    lego = tmp_path / "lego"
    body = ("echo 'acme: error: 429 rateLimited' >&2; exit 1" if fail else
            f'd="$HOME/lego/certificates"; mkdir -p "$d"; cp {tmp_path}/c.crt "$d/{domain}.crt";'
            f' cp {tmp_path}/k.key "$d/{domain}.key"')
    lego.write_text("#!/bin/sh\n" + body + "\n")
    lego.chmod(0o755)
    return str(lego), c, k


def test_einrichtung_erfolgreich_paar_atomar_und_rechte(tmp_path):
    lego, c, k = fake_lego(tmp_path)
    r = tls_root("setup", DOMAIN, "cloudflare", "a@b.de", stdin=TOKEN, AUSZUGSDRUCK_LEGO=lego)
    assert json.loads(r.stdout)["ok"], r.stdout + r.stderr
    live, privat = tls.live(), tls.base() / "privat"
    assert (live / "pair.pem").read_bytes() == k + c
    assert oct((live / "pair.pem").stat().st_mode & 0o777) == "0o600"  # nur nginx (root)
    assert oct(live.stat().st_mode & 0o777) == "0o750"
    assert oct((privat / "config.json").stat().st_mode & 0o777) == "0o600"
    assert tls.status()["active"]


def test_gescheiterte_zweite_einrichtung_laesst_https_stehen(tmp_path):
    lego, _, _ = fake_lego(tmp_path)
    tls_root("setup", DOMAIN, "cloudflare", "a@b.de", stdin=TOKEN, AUSZUGSDRUCK_LEGO=lego)
    privat = tls.base() / "privat"
    vorher = ((privat / "config.json").read_text(), (tls.live() / "state.json").read_text())
    bad = tmp_path / "neu"
    bad.mkdir()
    lego2, _, _ = fake_lego(bad, "neu.dedyn.io", fail=True)
    r = tls_root("setup", "neu.dedyn.io", "cloudflare", "a@b.de", stdin=TOKEN + "x",
                 AUSZUGSDRUCK_LEGO=lego2)
    assert "rateLimited" in json.loads(r.stdout)["error"]
    assert ((privat / "config.json").read_text(), (tls.live() / "state.json").read_text()) == vorher
    st = tls.status()
    assert st["active"] and st["domain"] == DOMAIN


def test_einrichtung_laeuft_nur_einmal_gleichzeitig(tmp_path):
    import fcntl
    privat = tls.base() / "privat"
    privat.mkdir(parents=True)
    with open(privat / ".lock", "w") as f:
        fcntl.flock(f, fcntl.LOCK_EX)
        lego, _, _ = fake_lego(tmp_path)
        r = tls_root("setup", DOMAIN, "cloudflare", "a@b.de", stdin=TOKEN, AUSZUGSDRUCK_LEGO=lego)
    assert "läuft schon" in json.loads(r.stdout)["error"]


def test_renew_mit_kaputter_konfiguration_meldet_fehler():
    privat = tls.base() / "privat"
    privat.mkdir(parents=True)
    (privat / "config.json").write_text("{kaputt")
    r = tls_root("renew")
    assert r.returncode == 1 and not json.loads(r.stdout)["ok"]
    assert json.loads((tls.live() / "state.json").read_text())["last_error"]


def test_renew_erneuert_auch_wenn_dyndns_scheitert(monkeypatch):
    sys.path.insert(0, str(REPO / "scripts"))
    import tls_root as tr
    cfg = {"domain": DOMAIN, "provider": "desec", "email": "a@b.de", "token": TOKEN}
    monkeypatch.setattr(tr, "_load", lambda: cfg)
    monkeypatch.setattr(tr, "dyndns_update", lambda *a: (_ for _ in ()).throw(OSError("weg")))
    gerufen = []
    monkeypatch.setattr(tr, "_lego", lambda c, *cmd: gerufen.append(cmd))
    monkeypatch.setattr(tr, "_install_cert", lambda c: False)
    assert tr.renew() == 1
    assert gerufen and gerufen[0][0] == "renew"
    assert "DNS" in json.loads((tls.live() / "state.json").read_text())["last_error"]


def test_token_auch_url_kodiert_geschwaerzt(tmp_path):
    tok = "tok+ABC/def=123456"
    lego = tmp_path / "lego"
    lego.write_text("#!/bin/sh\n"
                    "echo 'error https://x/?token=tok%2BABC%2Fdef%3D123456' >&2\nexit 1\n")
    lego.chmod(0o755)
    r = tls_root("setup", DOMAIN, "cloudflare", "a@b.de", stdin=tok, AUSZUGSDRUCK_LEGO=str(lego))
    assert "tok%2B" not in r.stdout and tok not in r.stdout


def test_ausschalten_meldet_reste(monkeypatch, capsys):
    sys.path.insert(0, str(REPO / "scripts"))
    import tls_root as tr
    (tls.base() / "privat").mkdir(parents=True)
    monkeypatch.setattr(tr.shutil, "rmtree", lambda *a, **k: None)
    tr.off()
    assert not json.loads(capsys.readouterr().out)["ok"]


def fake_nginx(tmp_path, t_rc=0, reload_rc=0):
    n = tmp_path / "nginx"
    n.write_text(f'#!/bin/sh\necho "$*" >> {tmp_path}/nginx.log\n'
                 f'[ "$1" = "-s" ] && exit {reload_rc}\n'
                 f'[ "$1" = "-t" ] && {{ [ {t_rc} = 0 ] || '
                 f'{{ echo "nginx: [emerg] cannot load certificate"; echo "test failed"; }} >&2; '
                 f'exit {t_rc}; }}\n'
                 'exit 0\n')
    n.chmod(0o755)
    return str(n)


def test_einrichtung_schaltet_443_in_nginx_frei(tmp_path):
    lego, c, k = fake_lego(tmp_path)
    r = tls_root("setup", DOMAIN, "cloudflare", "a@b.de", stdin=TOKEN, AUSZUGSDRUCK_LEGO=lego,
                 AUSZUGSDRUCK_TEST_NGINX_CMD=fake_nginx(tmp_path))
    assert json.loads(r.stdout)["ok"], r.stdout + r.stderr
    import tls_root as tr  # noqa: F401 - Pfad wie im Root-Teil
    conf = Path(str(tls.base().parent.parent) + "/etc/nginx/auszugsdruck/https.conf")
    text = conf.read_text()
    assert "listen 443 ssl;" in text and str(tls.live() / "pair.pem") in text
    assert "ssl_protocols TLSv1.2 TLSv1.3;" in text and "auszugsdruck-proxy.conf" in text
    assert (tmp_path / "nginx.log").read_text().splitlines() == ["-t -q", "-s reload"]
    assert not (tls.live() / "down").exists()


def test_lehnt_nginx_das_zertifikat_ab_bleibt_port_80(tmp_path):
    lego, _, _ = fake_lego(tmp_path)
    r = tls_root("setup", DOMAIN, "cloudflare", "a@b.de", stdin=TOKEN, AUSZUGSDRUCK_LEGO=lego,
                 AUSZUGSDRUCK_TEST_NGINX_CMD=fake_nginx(tmp_path, t_rc=1))
    res = json.loads(r.stdout)
    assert not res["ok"] and "cannot load certificate" in res["error"]
    conf = Path(str(tls.base().parent.parent) + "/etc/nginx/auszugsdruck/https.conf")
    assert not conf.exists()  # nginx startet weiter, nur ohne 443
    assert "nginx lehnt" in (tls.live() / "down").read_text()
    item = [i for i in security.collect({}, False, full=False) if i["key"] == "web"][0]
    assert item["level"] == "bad" and "startet nicht" in item["text"]


def test_nginx_check_nimmt_abgelaufenes_zertifikat_heraus(tmp_path):
    install(days=-1)
    conf = Path(str(tls.base().parent.parent) + "/etc/nginx/auszugsdruck/https.conf")
    conf.parent.mkdir(parents=True)
    conf.write_text("alt")
    r = tls_root("nginx-check", AUSZUGSDRUCK_TEST_NGINX_CMD=fake_nginx(tmp_path))
    assert r.returncode == 0 and not conf.exists()
    assert "abgelaufen" in (tls.live() / "down").read_text()
    assert not (tmp_path / "nginx.log").exists()  # beim Start kein reload, kein -t ohne 443


def test_nginx_check_im_zweifel_ohne_443(tmp_path):
    install()
    (tls.live() / "pair.pem").unlink()
    (tls.live() / "pair.pem").mkdir()  # unlesbar: _write des 443-Blocks klappt, -t nicht
    conf = Path(str(tls.base().parent.parent) + "/etc/nginx/auszugsdruck/https.conf")
    conf.parent.mkdir(parents=True)
    conf.write_text("alt")
    kaputt = tmp_path / "nginx"
    kaputt.write_text("#!/bin/sh\nexit 99\n")  # auch ein unerwarteter Fehler
    kaputt.chmod(0o755)
    r = tls_root("nginx-check", AUSZUGSDRUCK_TEST_NGINX_CMD=str(kaputt))
    assert r.returncode == 0 and not conf.exists()


def test_gescheitertes_neuladen_wird_gemeldet(tmp_path):
    lego, _, _ = fake_lego(tmp_path)
    r = tls_root("setup", DOMAIN, "cloudflare", "a@b.de", stdin=TOKEN, AUSZUGSDRUCK_LEGO=lego,
                 AUSZUGSDRUCK_TEST_NGINX_CMD=fake_nginx(tmp_path, reload_rc=1))
    res = json.loads(r.stdout)
    assert not res["ok"] and "neu laden" in res["error"]
    assert "neu laden" in (tls.live() / "down").read_text()


def test_renew_scheitert_abgelaufenes_zertifikat_verlaesst_nginx(tmp_path, monkeypatch, capsys):
    sys.path.insert(0, str(REPO / "scripts"))
    import tls_root as tr
    install(days=-1)
    conf = tr.nginx_conf()
    conf.parent.mkdir(parents=True)
    conf.write_text("alt")
    cfg = {"domain": DOMAIN, "provider": "cloudflare", "email": "a@b.de", "token": TOKEN}
    monkeypatch.setattr(tr, "_load", lambda: cfg)
    monkeypatch.setattr(tr, "_lego", lambda *a: (_ for _ in ()).throw(RuntimeError("LE weg")))
    monkeypatch.setattr(tr, "_nginx_cmd", lambda: [fake_nginx(tmp_path)])
    assert tr.renew() == 1
    assert not conf.exists()
    assert (tmp_path / "nginx.log").read_text().splitlines() == ["-s reload"]


def test_ampel_rot_wenn_nichts_auf_443_lauscht(monkeypatch):
    install()
    tls.mark_verified(DOMAIN)
    monkeypatch.setattr(tls, "https_listening", lambda: False)
    item = [i for i in security.collect({}, False, full=False) if i["key"] == "web"][0]
    assert item["level"] == "bad" and "443" in item["todo"]


def test_ausschalten_entfernt_443(tmp_path):
    lego, _, _ = fake_lego(tmp_path)
    nginx = fake_nginx(tmp_path)
    tls_root("setup", DOMAIN, "cloudflare", "a@b.de", stdin=TOKEN, AUSZUGSDRUCK_LEGO=lego,
             AUSZUGSDRUCK_TEST_NGINX_CMD=nginx)
    r = tls_root("off", AUSZUGSDRUCK_TEST_NGINX_CMD=nginx)
    assert json.loads(r.stdout)["ok"]
    conf = Path(str(tls.base().parent.parent) + "/etc/nginx/auszugsdruck/https.conf")
    assert not conf.exists() and not tls.base().exists()
    assert (tmp_path / "nginx.log").read_text().splitlines()[-1] == "-s reload"


def test_renew_ohne_einrichtung_tut_nichts():
    r = tls_root("renew")
    assert r.returncode == 0 and json.loads(r.stdout)["ok"]


def test_dyndns_urls():
    sys.path.insert(0, str(REPO / "scripts"))
    import tls_root as tr
    url, headers = tr.dyndns_request("desec", DOMAIN, TOKEN, "192.168.178.20")
    assert url.startswith("https://update.dedyn.io/?hostname=meier.dedyn.io&myipv4=192.168.178.20")
    assert headers == {"Authorization": f"Token {TOKEN}"} and TOKEN not in url
    url, _ = tr.dyndns_request("duckdns", "meier.duckdns.org", TOKEN, "192.168.178.20")
    assert url.startswith("https://www.duckdns.org/update?domains=meier&")
    assert "ip=192.168.178.20" in url


def test_helper_reicht_nur_gepruefte_argumente_weiter():
    text = (REPO / "scripts/helper").read_text()
    assert 'cd "$APP" && "$PY" -I scripts/tls_root.py setup "$1" "$2" "$3"' in text
    assert "tls-renew | tls-off | tls-nginx-check)" in text
    assert (REPO / "scripts/systemd/auszugsdruck-tls.service").read_text().count(
        "ExecStart=/usr/local/lib/auszugsdruck/helper tls-renew") == 1
