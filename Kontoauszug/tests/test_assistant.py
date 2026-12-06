import logging
import os
import re
import subprocess
import time
from pathlib import Path
from unittest.mock import MagicMock

import pytest
import yaml
from fints.exceptions import FinTSClientPINError
from flask.testing import FlaskClient
from werkzeug.security import generate_password_hash

from assistant import app as appmod
from assistant import blz, security, system
from common import config, paths
from common import secrets as secrets_store

FIXTURE = Path(__file__).parent / "fixtures" / "blz_sample.csv"
PIN = "pin-7Q93XK"
HOTSPOT = {"REMOTE_ADDR": "10.42.0.23"}
VALID_IBAN = "DE89 3704 0044 0532 0130 00"  # well-known example IBAN, BLZ 37040044


def make_iban(blz_code, account="0000012345"):
    bban = blz_code + account
    check = 98 - int("".join(str(int(c, 36)) for c in bban + "DE00")) % 97
    return f"DE{check:02d}{bban}"


@pytest.fixture(autouse=True)
def env(monkeypatch):
    monkeypatch.setenv("AUSZUGSDRUCK_BLZ_CSV", str(FIXTURE))
    monkeypatch.setenv("AUSZUGSDRUCK_PRODUCT_ID", "TESTPRODUCT")
    monkeypatch.setattr(appmod, "SWITCH_DELAY", 0)
    monkeypatch.setattr(appmod, "THROTTLE", 0)
    monkeypatch.setattr(security, "_run", lambda *a: None)  # never ask the test machine
    monkeypatch.setattr(security, "has_wifi_device", lambda: True)
    monkeypatch.setitem(appmod._sec_cache, "v", None)  # public rating cache starts empty
    # keep the real secrets crypto, but never ask the Pi's OTP
    monkeypatch.setattr(secrets_store, "_device_key", lambda: None)


@pytest.fixture
def hotspot(root):
    marker = root / "run/auszugsdruck/hotspot-active"
    marker.parent.mkdir(parents=True)
    marker.touch()
    return marker


def login(c, pw="geheim-123"):
    return c.post("/admin", data={"pw": pw, "csrf": csrf(c, "/admin")})


@pytest.fixture
def helper(monkeypatch):
    calls = []

    def run(action, arg=None, psk=None, timeout=120):
        calls.append((action, arg, psk))
        if action == "wifi-test":
            if not (psk or "").startswith("richtig123"):
                raise system.HelperError(action)
            return "192.168.178.50\n"
        return ""

    monkeypatch.setattr(system, "run", run)
    monkeypatch.setattr(system, "wifi_scan", lambda: [
        {"ssid": "Zuhause", "signal": 80, "security": "WPA2"},
        {"ssid": "Nachbar", "signal": 20, "security": "WPA2"}])
    return calls


def client(base="http://auszugsbox.local", **env):
    app = appmod.create_app()
    app.test_client_class = HostClient
    c = app.test_client()
    c.base, c.environ_base = base, dict(c.environ_base, **env)
    return c


class HostClient(FlaskClient):
    def open(self, *args, **kw):
        if not args or isinstance(args[0], str):
            kw.setdefault("base_url", self.base)
        return super().open(*args, **kw)


def csrf(c, url="/"):
    html = c.get(url, follow_redirects=True).get_data(as_text=True)
    return re.search(r'name="csrf" value="([^"]+)"', html).group(1)


def write_config(**admin):
    cfg = {"version": 1, "bank": {"blz": "10020030", "name": "Beispielbank Nord",
                                  "fints_url": "https://x.example", "product_id": "P",
                                  "tan_mechanism": "912"},
           "printer": {"queue": "auszugsbox", "uri": "ipp://p", "driver": "everywhere"},
           "network": {"wifi": "ok", "wifi_type": "wpa2", "wifi_psk": "gut"},
           "admin": {"password_hash": generate_password_hash("geheim-123", method="scrypt"),
                     "ssh_enabled": False, **admin}}
    config.save(dict(config.DEFAULTS, **cfg))


def wait(c, url, until, tries=100):
    for _ in range(tries):
        r = c.get(url)
        if until not in r.get_data(as_text=True):
            return r
        time.sleep(0.02)
    raise AssertionError("job did not finish")


# ---------- BLZ ----------

def test_blz_by_code_and_iban():
    assert blz.resolve("10020030")["name"] == "Beispielbank Nord"
    r = blz.resolve(" ".join(make_iban("20030040")[i:i + 4] for i in range(0, 22, 4)))
    assert r["blz"] == "20030040" and r["fints_url"].startswith("https://")
    assert blz.iban_ok(VALID_IBAN.replace(" ", ""))


def test_blz_errors():
    bad = make_iban("10020030")
    bad = bad[:-1] + str((int(bad[-1]) + 1) % 10)
    with pytest.raises(blz.BlzError, match="IBAN stimmt nicht"):
        blz.resolve(bad)
    with pytest.raises(blz.BlzError, match="kennen wir nicht"):
        blz.resolve("99999999")
    with pytest.raises(blz.BlzError, match="erlaubt keinen automatischen Abruf"):
        blz.resolve(make_iban("30040050"))
    with pytest.raises(blz.BlzError):
        blz.resolve("hallo")


# ---------- system helper ----------

def test_helper_psk_on_stdin_not_argv(monkeypatch):
    seen = {}

    def fake_run(args, **kw):
        seen["args"], seen["input"] = args, kw.get("input")
        return subprocess.CompletedProcess(args, 0, "10.0.0.5\n", "")

    monkeypatch.setattr(system.subprocess, "run", fake_run)
    assert system.run("wifi-test", "Zuhause", psk="geheimesWLAN") == "10.0.0.5\n"
    assert seen["args"] == system.HELPER + ["wifi-test", "Zuhause"]
    assert "geheimesWLAN" not in " ".join(seen["args"]) and seen["input"] == "geheimesWLAN"


def test_helper_failure(monkeypatch):
    monkeypatch.setattr(system.subprocess, "run",
                        lambda args, **kw: subprocess.CompletedProcess(args, 1, "", "x"))
    with pytest.raises(system.HelperError):
        system.run("apply")


# ---------- modes, portal, security ----------

def test_setup_mode_switch(root):
    c = client()
    assert c.get("/").headers["Location"].endswith("/schritt/wlan")
    write_config()
    assert "So geht es Ihrer Box" in client().get("/").get_data(as_text=True)
    (paths.STATE_DIR / "setup-mode").touch()
    assert client().get("/").status_code == 302


@pytest.mark.parametrize("path", ["/generate_204", "/gen_204", "/hotspot-detect.html",
                                  "/library/test/success.html", "/connecttest.txt",
                                  "/ncsi.txt", "/redirect", "/irgendwas"])
def test_captive_portal(path, hotspot):
    r = client("http://connectivitycheck.gstatic.com", **HOTSPOT).get(path)
    assert r.status_code == 302 and r.headers["Location"] == "/"


def test_no_portal_redirect_in_normal_mode():
    write_config()
    assert client().get("/generate_204").status_code == 404


def test_host_header_check():
    write_config()
    assert client("http://evil.example").get("/").status_code == 403
    assert client("http://192.168.1.9").get("/").status_code == 200
    assert client("http://auszugsbox").get("/").status_code == 200
    # setup mode outside the hotspot is checked too
    (paths.STATE_DIR / "setup-mode").write_text("button")
    assert client("http://evil.example").get("/").status_code == 403
    # client in the hotspot range without an active hotspot: checked
    assert client("http://evil.example", **HOTSPOT).get("/").status_code == 403


def test_hotspot_allows_any_host(hotspot):
    write_config()
    paths.STATE_DIR.mkdir(parents=True, exist_ok=True)
    (paths.STATE_DIR / "setup-mode").write_text("admin")
    r = client("http://captive.apple.com", **HOTSPOT).get("/hotspot-detect.html")
    assert r.status_code == 302 and r.headers["Location"] == "/"


def test_csrf_non_ascii_is_400():
    c = client()
    csrf(c, "/schritt/bank")
    assert c.post("/schritt/bank", data={"csrf": "äöü", "iban": "x"}).status_code == 400


def test_csrf_rejected():
    write_config()
    c = client()
    assert c.post("/admin", data={"pw": "geheim-123"}).status_code == 400
    csrf(c, "/admin")
    assert c.post("/admin", data={"pw": "geheim-123", "csrf": "falsch"}).status_code == 400


def test_security_headers():
    r = client().get("/schritt/bank")
    assert "frame-ancestors 'none'" in r.headers["Content-Security-Policy"]
    assert r.headers["X-Content-Type-Options"] == "nosniff"
    assert r.headers["Referrer-Policy"] == "no-referrer"


def test_secret_key_persisted_0600():
    client()
    key = paths.STATE_DIR / "flask.key"
    assert key.stat().st_mode & 0o777 == 0o600
    before = key.read_bytes()
    client()
    assert key.read_bytes() == before


# ---------- admin ----------

def test_admin_login_and_lockout():
    write_config()
    c = client()
    token = csrf(c, "/admin")
    for _ in range(5):
        r = c.post("/admin", data={"pw": "falsch", "csrf": token})
    assert "Zu viele falsche Versuche" in r.get_data(as_text=True)
    r = c.post("/admin", data={"pw": "geheim-123", "csrf": token})
    assert "Zu viele falsche Versuche" in r.get_data(as_text=True)  # correct pw, still locked
    other = c.application.test_client()  # lock is per address: another device may log in
    other.base = "http://auszugsbox.local"
    other.environ_base["REMOTE_ADDR"] = "192.168.1.77"
    t2 = re.search(r'name="csrf" value="([^"]+)"',
                   other.get("/admin", base_url="http://auszugsbox.local").get_data(as_text=True))
    r = other.post("/admin", data={"pw": "geheim-123", "csrf": t2[1]},
                   base_url="http://auszugsbox.local")
    assert r.status_code == 302
    c.application.fails["ip"].clear()  # lock expired
    r = c.post("/admin", data={"pw": "geheim-123", "csrf": token}, follow_redirects=True)
    assert "Neue TAN-Freischaltung" in r.get_data(as_text=True)


def test_admin_actions(helper):
    write_config()
    c = client()
    token = csrf(c, "/admin")
    r = c.post("/admin", data={"pw": "geheim-123", "csrf": token})
    cookie = r.headers["Set-Cookie"]
    assert "HttpOnly" in cookie and "SameSite=Strict" in cookie
    token = csrf(c, "/admin")
    c.post("/admin/ssh", data={"csrf": token})
    assert config.load()["admin"]["ssh_enabled"] is True and ("apply", None, None) in helper
    c.post("/admin/neustart", data={"csrf": token})
    c.post("/admin/assistent", data={"csrf": token})
    assert [a for a, *_ in helper] == ["apply", "reboot", "setup-mode"]
    assert c.application.admins == {}  # entering setup mode ends admin sessions


def test_admin_actions_need_login(helper):
    write_config()
    c = client()
    token = csrf(c, "/admin")
    assert c.post("/admin/neustart", data={"csrf": token}).status_code == 302
    assert helper == []


# ---------- wizard ----------

@pytest.fixture
def bank(monkeypatch):
    """Mock everything bank-side; sync.tan's real persist contract: merge fints_state into the
    saved secrets file."""
    from sync import fints_client, tan
    calls = {"send": []}
    flicker = ["10000", "00000", "11111", "01111", "11111", "01111", "11111", "11101", "01101"]

    def start_dialog(cfg, secrets):
        calls["start_cfg"] = cfg
        return "CH1", {"dialog": "secret-pickle"}

    def send_tan(cfg, secrets, data, code):
        calls["send"].append(code)
        stored = secrets_store.load()
        secrets_store.save(dict(stored, fints_state="STATE"))
        return None, None

    def describe(ch):
        return {"kind": "flicker", "text": "Bitte TAN", "flicker": flicker,
                "image": None, "start_code": "87654321"}

    monkeypatch.setattr(fints_client, "make_client", lambda cfg, s: MagicMock())
    monkeypatch.setattr(tan, "list_tan_mechanisms",
                        lambda c: [("942", "pushTAN"), ("912", "Smart-TAN plus (chipTAN)")])
    calls["media"] = []  # tests set this to what the bank reports
    monkeypatch.setattr(tan, "list_tan_media", lambda c: calls["media"])
    monkeypatch.setattr(tan, "start_dialog", start_dialog)
    monkeypatch.setattr(tan, "send_tan", send_tan)
    monkeypatch.setattr(tan, "describe_challenge", describe)
    monkeypatch.setattr(tan, "supports_statements", lambda c: True)
    return calls


@pytest.fixture
def printers(monkeypatch):
    from printer import discover
    calls = []
    monkeypatch.setattr(discover, "find_printers", lambda: [
        {"name": "Laser im Flur", "uri": "ipp://192.168.178.20/ipp/print",
         "ip": "192.168.178.20", "source": "ipp"}])
    monkeypatch.setattr(discover, "hplip_usb", lambda: [
        {"name": "HP DeskJet", "uri": "hp:/usb/HP_DeskJet?serial=1", "ip": None,
         "source": "hplip"}])
    monkeypatch.setattr(discover, "setup_queue", lambda q, u, d: calls.append((q, u, d)))
    monkeypatch.setattr(discover, "print_test_page", lambda q: calls.append(q))
    return calls


def test_wlan_step_wrong_then_right_password(helper, hotspot):
    c = client("http://10.42.0.1", **HOTSPOT)
    page = c.get("/", follow_redirects=True).get_data(as_text=True)
    assert "Schritt 1 von 7" in page and "Zuhause" in page and "sehr gut" in page
    assert "schwach" in page
    token = csrf(c, "/schritt/wlan")
    c.post("/schritt/wlan", data={"csrf": token, "ssid": "Zuhause", "psk": "falsch123"})
    page = wait(c, "/schritt/wlan", "Einen Moment").get_data(as_text=True)
    assert "Ist das Passwort richtig?" in page and 'role="alert"' in page
    assert "falsch123" not in page
    c.post("/schritt/wlan", data={"csrf": token, "ssid": "__andere",
                                  "ssid_manual": "Zuhause", "psk": "richtig123"})
    page = wait(c, "/schritt/wlan", "Einen Moment").get_data(as_text=True)
    assert "Verbunden!" in page and "http://192.168.178.50" in page and "„Zuhause“" in page
    page = c.post("/schritt/wlan", data={"csrf": token, "umschalten": "1"}).get_data(
        as_text=True)
    assert "schaltet jetzt um" in page
    for _ in range(100):
        if helper[-1][0] == "wifi-connect":
            break
        time.sleep(0.02)
    assert helper[-1] == ("wifi-connect", "Zuhause", "richtig123")


def test_lan_setup_starts_with_wlan_and_blocks_bank(helper):
    c = client()
    assert c.get("/").headers["Location"].endswith("/schritt/wlan")
    assert c.get("/schritt/bank").headers["Location"].endswith("/schritt/wlan")
    page = c.get("/schritt/wlan").get_data(as_text=True)
    assert "Schritt 1 von 7" in page and "Ich habe kein WLAN" in page
    assert "Auszugsbox-Setup" not in page  # that notice is only for the hotspot phase


def test_lan_wlan_saved_without_switching_and_rated(helper):
    c = client()
    token = csrf(c, "/schritt/wlan")
    c.get("/schritt/wlan")
    c.post("/schritt/wlan", data={"csrf": token, "ssid": "Zuhause", "psk": "richtig123"})
    page = wait(c, "/schritt/wlan", "Einen Moment").get_data(as_text=True)
    assert "Verbunden!" in page and "Handy" not in page and "richtig123" not in page
    r = c.post("/schritt/wlan", data={"csrf": token, "umschalten": "1"})
    assert r.headers["Location"].endswith("/schritt/bank")
    assert ("wifi-connect", "Zuhause", "richtig123") in helper
    (w,) = c.application.wizards.values()
    assert w["network"] == {"wifi": "ok", "wifi_type": "wpa2", "wifi_psk": "mittel"}
    assert "richtig123" not in repr(w)


def test_hotspot_phase_leaves_rating_for_the_lan_phase(helper, hotspot):
    c = client("http://10.42.0.1", **HOTSPOT)
    token = csrf(c, "/schritt/wlan")
    page = c.get("/schritt/wlan").get_data(as_text=True)
    assert "Ich habe kein WLAN" not in page
    c.post("/schritt/wlan", data={"csrf": token, "ssid": "Zuhause", "psk": "richtig123"})
    wait(c, "/schritt/wlan", "Einen Moment")
    c.post("/schritt/wlan", data={"csrf": token, "umschalten": "1"})
    for _ in range(100):  # written by the switch thread after wifi-connect succeeded
        if (paths.STATE_DIR / "network.json").exists() and \
                (paths.STATE_DIR / "network.json").stat().st_size:
            break
        time.sleep(0.02)
    assert yaml.safe_load((paths.STATE_DIR / "network.json").read_text()) == {
        "wifi": "ok", "wifi_type": "wpa2", "wifi_psk": "mittel"}
    hotspot.unlink()
    assert client().get("/").headers["Location"].endswith("/schritt/bank")


def test_no_wlan_escape_asks_about_computer(helper, monkeypatch):
    monkeypatch.setattr(appmod, "CLAIM_IDLE", -1)  # two browsers in turn (see test_setup_claim)
    c = client()
    page = c.get("/schritt/wlan?kein=1").get_data(as_text=True)
    assert "Computer, der per Kabel am Router hängt?" in page and "Reset-Taste" in page
    token = csrf(c, "/schritt/wlan")
    r = c.post("/schritt/wlan", data={"csrf": token, "rechner": "ja"})
    assert "http://auszugsbox.local" in r.get_data(as_text=True)
    assert "/schritt/bank" in r.get_data(as_text=True)
    (w,) = c.application.wizards.values()
    assert w["network"] == {"wifi": "none", "computer": True}
    assert c.get("/schritt/bank").status_code == 200
    c = client()
    token = csrf(c, "/schritt/wlan")
    r = c.post("/schritt/wlan", data={"csrf": token, "rechner": "nein"})
    assert r.headers["Location"].endswith("/schritt/bank")
    (w,) = c.application.wizards.values()
    assert w["network"] == {"wifi": "none", "computer": False}
    r = c.post("/schritt/wlan", data={"csrf": token, "rechner": "vielleicht"})
    assert "Kein WLAN?" in r.get_data(as_text=True)


def test_admin_changes_wlan_in_lan(helper):
    write_config()
    c = client()
    login(c)
    token = csrf(c, "/admin")
    assert "WLAN ändern" in c.get("/admin").get_data(as_text=True)
    r = c.post("/admin/wlan", data={"csrf": token})
    assert r.headers["Location"].endswith("/schritt/wlan")
    c.post("/schritt/wlan", data={"csrf": token, "ssid": "Zuhause",
                                  "psk": "richtig123-Und-sehr-lang"})
    wait(c, "/schritt/wlan", "Einen Moment")
    page = c.post("/schritt/wlan", data={"csrf": token, "umschalten": "1"}).get_data(
        as_text=True)
    assert "WLAN gespeichert" in page
    assert config.load()["network"]["wifi_psk"] == "gut"
    assert ("wifi-connect", "Zuhause", "richtig123-Und-sehr-lang") in helper
    assert c.application.wizards == {}


def test_admin_wlan_needs_login(helper):
    write_config()
    assert client().post("/admin/wlan", data={"csrf": "x"}).status_code in (302, 400)
    assert not any(h[0] == "wifi-connect" for h in helper)


def test_wifi_connect_failure_in_lan_shows_error(monkeypatch, helper):
    write_config()
    c = client()
    login(c)
    token = csrf(c, "/admin")
    c.post("/admin/wlan", data={"csrf": token})
    c.post("/schritt/wlan", data={"csrf": token, "ssid": "Zuhause", "psk": "richtig123"})
    wait(c, "/schritt/wlan", "Einen Moment")

    def boom(*a, **kw):
        raise system.HelperError("wifi-connect")

    monkeypatch.setattr(system, "run", boom)
    page = c.post("/schritt/wlan", data={"csrf": token, "umschalten": "1"}).get_data(
        as_text=True)
    assert "nicht speichern" in page and 'role="alert"' in page


def test_security_shown_on_status_and_admin(monkeypatch):
    write_config(ssh_enabled=True)
    monkeypatch.setattr(security, "_run", lambda *a: "active\n" if a[0] == "systemctl" else None)
    c = client()
    assert "Sicherheit: mittel" in c.get("/").get_data(as_text=True)  # ssh on, printer plain
    login(c)
    page = c.get("/admin").get_data(as_text=True)
    assert "Sicherheit: mittel" in page and "Fernzugang (SSH): Eingeschaltet" in page
    assert "unverschlüsselt (HTTP)" in page and "Was tun?" in page
    assert "Stark" in page and "psk" not in page.lower()


def go_to_tan(c):
    token = csrf(c, "/schritt/wlan")
    c.post("/schritt/wlan", data={"csrf": token, "rechner": "nein"})  # LAN, no WLAN
    token = csrf(c, "/schritt/bank")
    page = c.post("/schritt/bank", data={"csrf": token, "iban": make_iban("10020030")})
    assert "Beispielbank Nord" in page.get_data(as_text=True)
    c.post("/schritt/bank", data={"csrf": token, "bestaetigt": "1"})
    r = c.post("/schritt/zugang", data={"csrf": token, "user_id": "max", "pin": PIN})
    assert r.headers["Location"].endswith("/schritt/tan")
    return token


def test_wizard_happy_path(helper, bank, printers, monkeypatch, caplog):
    caplog.set_level(logging.DEBUG)
    from sync import run
    monkeypatch.setattr(run, "main", lambda wait=0: 0)
    c = client()
    bodies = []

    def get(url):
        r = c.get(url, follow_redirects=True)
        bodies.append(r.get_data(as_text=True))
        return bodies[-1]

    def post(url, **data):
        r = c.post(url, data=dict(data, csrf=token), follow_redirects=True)
        bodies.append(r.get_data(as_text=True))
        return bodies[-1]

    token = go_to_tan(c)
    page = get("/schritt/tan")
    assert "Schritt 4 von 7" in page and "Vertrauensperson hinzuziehen" in page
    assert re.search(r'value="912" checked', page)  # chipTAN preselected
    page = post("/schritt/tan", aktion="start", mechanism="912")
    assert bank["start_cfg"]["bank"]["tan_mechanism"] == "912"
    assert bank["start_cfg"]["bank"]["product_id"] == "TESTPRODUCT"
    assert 'data-frames="10000,00000,11111' in page and "87654321" in page
    assert 'autocomplete="one-time-code"' in page and 'inputmode="numeric"' in page
    assert "secret-pickle" not in page
    page = post("/schritt/tan", aktion="antwort", tan="123456")
    assert bank["send"] == ["123456"] and "Ihr Drucker" in page
    assert secrets_store.load() == {"user_id": "max", "pin": PIN, "customer_id": "",
                                    "fints_state": "STATE"}
    assert "Laser im Flur" in page and "192.168.178.20" in page
    page = post("/schritt/drucker", printer="1")
    assert printers == [("auszugsbox", "hp:/usb/HP_DeskJet?serial=1", "hplip"), "auszugsbox"]
    assert "Ist eine Seite herausgekommen?" in page
    page = post("/schritt/drucker", ok="1")
    assert "Passwort für die Vertrauensperson" in page
    page = post("/schritt/passwort", pw="kurz", pw2="kurz")
    assert "mindestens 10 Zeichen" in page and 'aria-invalid="true"' in page
    page = post("/schritt/passwort", pw="lang-genug", pw2="lang-genug")
    assert "Fast geschafft" in page and "Schritt 7 von 7" in page
    page = post("/schritt/fertig")
    if "Einen Moment" in page:  # the job may already be done when the redirect is followed
        page = wait(c, "/schritt/fertig", "Einen Moment").get_data(as_text=True)
        bodies.append(page)
    assert "Alles eingerichtet" in page and "jeden Tag um 8:30 Uhr" in page
    cfg = yaml.safe_load(paths.CONFIG.read_text())
    assert cfg["bank"]["blz"] == "10020030" and cfg["printer"]["driver"] == "hplip"
    assert cfg["admin"]["password_hash"].startswith("scrypt:")
    assert cfg["network"] == {"wifi": "none", "computer": False}
    assert ("apply", None, None) in helper
    assert not (paths.STATE_DIR / "setup-mode").exists()
    assert c.application.wizards == {}  # PIN and fints data forgotten
    # PIN never echoed or logged
    assert all(PIN not in b for b in bodies)
    assert PIN not in caplog.text
    assert "So geht es Ihrer Box" in get("/")


def test_single_tan_medium_is_chosen_automatically(bank):
    bank["media"] = ["Mein Handy"]
    c = client()
    token = go_to_tan(c)
    c.get("/schritt/tan")
    page = c.post("/schritt/tan", data={"csrf": token, "aktion": "start", "mechanism": "942"},
                  follow_redirects=True).get_data(as_text=True)
    assert "TAN-Medium" not in page and "87654321" in page
    assert bank["start_cfg"]["bank"]["tan_medium"] == "Mein Handy"


def test_no_tan_medium_skips_the_question(bank):
    c = client()
    token = go_to_tan(c)
    c.get("/schritt/tan")
    c.post("/schritt/tan", data={"csrf": token, "aktion": "start", "mechanism": "942"})
    assert bank["start_cfg"]["bank"]["tan_medium"] == ""


def test_several_tan_media_ask_and_store_the_choice(bank, printers, helper, monkeypatch):
    from sync import run
    monkeypatch.setattr(run, "main", lambda wait=0: 0)
    bank["media"] = ["Handy Anna", "Handy <b>Ben</b>"]
    c = client()
    token = go_to_tan(c)
    c.get("/schritt/tan")
    data = {"csrf": token, "aktion": "start", "mechanism": "942"}
    page = c.post("/schritt/tan", data=data).get_data(as_text=True)
    assert "Welches TAN-Medium" in page and "start_cfg" not in bank
    assert page.count('type="radio"') == 2 and "&lt;b&gt;Ben" in page and "<b>Ben" not in page
    # a name the bank did not offer is refused
    page = c.post("/schritt/tan", data=dict(data, medium="Fremdes")).get_data(as_text=True)
    assert "Welches TAN-Medium" in page and "start_cfg" not in bank
    page = c.post("/schritt/tan", data=dict(data, medium="Handy Anna"),
                  follow_redirects=True).get_data(as_text=True)
    assert bank["start_cfg"]["bank"]["tan_medium"] == "Handy Anna" and "87654321" in page
    c.post("/schritt/tan", data={"csrf": token, "aktion": "antwort", "tan": "123456"})
    for name, form in (("drucker", {"printer": "0"}), ("drucker", {"ok": "1"}),
                       ("passwort", {"pw": "lang-genug", "pw2": "lang-genug"})):
        c.post(f"/schritt/{name}", data=dict(form, csrf=token))
    c.post("/schritt/fertig", data={"csrf": token})
    assert yaml.safe_load(paths.CONFIG.read_text())["bank"]["tan_medium"] == "Handy Anna"


def test_decoupled_challenge(bank, monkeypatch):
    from sync import tan
    monkeypatch.setattr(tan, "describe_challenge", lambda ch: {
        "kind": "decoupled", "text": "Auftrag in App freigeben", "flicker": None,
        "image": None, "start_code": None})
    pending = iter([("CH2", {"dialog": "x"}), (None, None)])
    real_send = tan.send_tan

    def send(cfg, secrets, data, code):
        nxt = next(pending)
        return nxt if nxt[0] else real_send(cfg, secrets, data, code)

    monkeypatch.setattr(tan, "send_tan", send)
    c = client()
    token = go_to_tan(c)
    c.get("/schritt/tan")
    page = c.post("/schritt/tan", data={"csrf": token, "aktion": "start", "mechanism": "942"},
                  follow_redirects=True).get_data(as_text=True)
    assert "Bitte bestätigen Sie in Ihrer Banking-App" in page and "Ich habe bestätigt" in page
    page = c.post("/schritt/tan", data={"csrf": token, "aktion": "antwort"}).get_data(
        as_text=True)
    assert "Noch nicht bestätigt" in page
    r = c.post("/schritt/tan", data={"csrf": token, "aktion": "antwort"})
    assert r.headers["Location"].endswith("/schritt/drucker")
    assert bank["send"] == [""]  # decoupled polls with an empty TAN


def test_image_challenge(bank, monkeypatch):
    from sync import tan
    monkeypatch.setattr(tan, "describe_challenge", lambda ch: {
        "kind": "image", "text": "Scannen", "flicker": None,
        "image": ("image/png", b"\x89PNG"), "start_code": None})
    c = client()
    token = go_to_tan(c)
    c.get("/schritt/tan")
    page = c.post("/schritt/tan", data={"csrf": token, "aktion": "start", "mechanism": "942"},
                  follow_redirects=True).get_data(as_text=True)
    assert 'src="data:image/png;base64,iVBORw==' in page and 'alt="' in page


def test_statements_unsupported(bank, monkeypatch):
    from sync import tan
    monkeypatch.setattr(tan, "supports_statements", lambda c: False)
    c = client()
    token = go_to_tan(c)
    c.get("/schritt/tan")
    c.post("/schritt/tan", data={"csrf": token, "aktion": "start", "mechanism": "912"})
    page = c.post("/schritt/tan", data={"csrf": token, "aktion": "antwort", "tan": "111"},
                  follow_redirects=True).get_data(as_text=True)
    assert "keine elektronischen Kontoauszüge" in page
    assert c.application.wizards == {}  # terminal page forgets PIN and fints data


def test_wrong_pin_and_busy(bank, monkeypatch):
    from sync import lock, tan

    def bad(cfg, s):
        raise FinTSClientPINError("PIN falsch " + s["pin"])

    monkeypatch.setattr(tan, "start_dialog", bad)
    c = client()
    token = go_to_tan(c)
    c.get("/schritt/tan")
    page = c.post("/schritt/tan", data={"csrf": token, "aktion": "start", "mechanism": "912"})
    page = page.get_data(as_text=True)
    assert "Anmeldename oder PIN falsch" in page and PIN not in page

    def busy(cfg, s):
        raise lock.Busy()

    monkeypatch.setattr(tan, "start_dialog", busy)
    assert not paths.SECRETS.exists()  # wrong PIN in first setup: nothing kept on disk
    (w,) = c.application.wizards.values()
    assert "pin" not in w["secrets"]
    c.post("/schritt/zugang", data={"csrf": token, "user_id": "max", "pin": PIN})
    c.get("/schritt/tan")
    page = c.post("/schritt/tan", data={"csrf": token, "aktion": "start", "mechanism": "912"})
    assert "gerade beschäftigt" in page.get_data(as_text=True)


def test_fints_data_expires(bank, monkeypatch):
    c = client()
    token = go_to_tan(c)
    c.get("/schritt/tan")
    c.post("/schritt/tan", data={"csrf": token, "aktion": "start", "mechanism": "912"})
    (w,) = c.application.wizards.values()
    w["fints_at"] -= appmod.FINTS_TTL + 1
    page = c.get("/schritt/tan").get_data(as_text=True)
    assert "zu lange gedauert" in page and "fints" not in w


def test_first_sync_needs_tan_goes_back(helper, bank, printers, monkeypatch):
    from sync import run
    monkeypatch.setattr(run, "main", lambda wait=0: 2)
    c = client()
    token = go_to_tan(c)
    c.get("/schritt/tan")
    c.post("/schritt/tan", data={"csrf": token, "aktion": "start", "mechanism": "912"})
    c.post("/schritt/tan", data={"csrf": token, "aktion": "antwort", "tan": "1"})
    c.get("/schritt/drucker")
    c.post("/schritt/drucker", data={"csrf": token, "printer": "0"})
    c.post("/schritt/drucker", data={"csrf": token, "ok": "1"})
    c.post("/schritt/passwort", data={"csrf": token, "pw": "abcdefghij", "pw2": "abcdefghij"})
    c.post("/schritt/fertig", data={"csrf": token})
    page = wait(c, "/schritt/fertig", "Einen Moment").get_data(as_text=True)
    assert "Die Bank möchte eine TAN" in page
    assert c.get("/schritt/drucker").headers["Location"].endswith("/schritt/tan")
    assert c.get("/schritt/tan").status_code == 200  # saved PIN reloaded, no re-entry
    assert ("apply", None, None) not in helper


def test_admin_tan_only(helper, bank, monkeypatch):
    from sync import run
    monkeypatch.setattr(run, "main", lambda wait=0: 0)
    write_config()
    secrets_store.save({"user_id": "max", "pin": PIN, "customer_id": ""})
    c = client()
    token = csrf(c, "/admin")
    c.post("/admin", data={"pw": "geheim-123", "csrf": token})
    token = csrf(c, "/admin")
    r = c.post("/admin/tan", data={"csrf": token}, follow_redirects=True)
    page = r.get_data(as_text=True)
    assert "Freigabe mit TAN" in page and "Schritt 1 von 1" in page
    c.post("/schritt/tan", data={"csrf": token, "aktion": "start", "mechanism": "912"})
    page = c.post("/schritt/tan", data={"csrf": token, "aktion": "antwort", "tan": "5"})
    assert "Freischaltung erfolgreich" in page.get_data(as_text=True)
    assert c.get("/schritt/zugang").status_code == 302


def test_admin_reenter_credentials(helper, bank):
    write_config()
    secrets_store.save({"user_id": "alt", "pin": "altpin", "customer_id": ""})
    c = client()
    token = csrf(c, "/admin")
    c.post("/admin", data={"pw": "geheim-123", "csrf": token})
    token = csrf(c, "/admin")
    page = c.post("/admin/zugang", data={"csrf": token}, follow_redirects=True)
    assert "Schritt 1 von 2" in page.get_data(as_text=True)
    r = c.post("/schritt/zugang", data={"csrf": token, "user_id": "neu", "pin": PIN})
    assert r.headers["Location"].endswith("/schritt/tan")
    page = c.get("/schritt/tan").get_data(as_text=True)
    assert "Schritt 2 von 2" in page


# ---------- security regressions ----------

def set_flag(content, age=0):
    flag = paths.STATE_DIR / "setup-mode"
    flag.parent.mkdir(parents=True, exist_ok=True)
    flag.write_text(content)
    if age:
        t = time.time() - age
        os.utime(flag, (t, t))


def test_reentered_setup_needs_admin():
    write_config()
    set_flag("admin")
    c = client()
    assert c.get("/").headers["Location"].endswith("/admin")
    assert c.get("/schritt/bank").headers["Location"].endswith("/admin")
    login(c)
    assert c.get("/").headers["Location"].endswith("/schritt/bank")
    assert c.get("/schritt/bank").status_code == 200


def test_button_flag_means_physical_presence():
    write_config()
    set_flag("button", age=5 * 3600)  # stays valid until the wizard is done
    c = client()
    assert c.get("/").headers["Location"].endswith("/schritt/bank")


def test_stale_admin_flag_ignored():
    write_config()
    set_flag("admin", age=3 * 3600)
    assert "So geht es Ihrer Box" in client().get("/").get_data(as_text=True)


def test_global_login_cap():
    write_config()
    c = client()
    c.application.fails["global"].extend([time.time()] * appmod.GLOBAL_FAILS)
    assert "Zu viele falsche Versuche" in login(c).get_data(as_text=True)


def test_admin_session_idle_expiry_and_logout():
    write_config()
    c = client()
    login(c)
    (a,) = c.application.admins.values()
    a["seen"] -= appmod.ADMIN_IDLE + 1
    assert "Anmelden" in c.get("/admin").get_data(as_text=True)
    assert c.application.admins == {}
    login(c)
    c.post("/admin/abmelden", data={"csrf": csrf(c, "/admin")})
    assert c.application.admins == {}


def test_wifi_scan_throttled(helper, hotspot, monkeypatch):
    monkeypatch.setattr(appmod, "THROTTLE", 10)
    scans = []
    monkeypatch.setattr(system, "wifi_scan", lambda: scans.append(1) or [])
    c = client("http://10.42.0.1", **HOTSPOT)
    for _ in range(3):
        c.get("/schritt/wlan?neu=1")
    assert len(scans) == 2  # first visit + one rescan, then throttled


def test_wizard_store_capped(monkeypatch):
    monkeypatch.setattr(appmod, "CLAIM_IDLE", -1)  # many browsers in turn (see test_setup_claim)
    app = appmod.create_app()
    for _ in range(appmod.MAX_WIZARDS + 5):
        app.test_client().get("/", base_url="http://auszugsbox.local")
    assert len(app.wizards) == appmod.MAX_WIZARDS


def test_schedule_time(monkeypatch):
    cfg = dict(config.DEFAULTS, sync={"schedule": "Mon..Fri *-*-* 07:05:00"})
    monkeypatch.setattr(appmod, "base_cfg", lambda: cfg)
    assert appmod.schedule_time() == "um 7:05 Uhr"


# ---------- accessibility regressions ----------

def test_flicker_page_accessibility(bank):
    c = client()
    token = go_to_tan(c)
    page = c.get("/schritt/tan").get_data(as_text=True)
    assert "Eine TAN ist eine Zahl" in page  # extra help is on by default
    page = c.post("/schritt/tan", data={"csrf": token, "aktion": "start", "mechanism": "912"},
                  follow_redirects=True).get_data(as_text=True)
    assert page.index('id="manuell"') < page.index('class="flicker" hidden')  # no JS: no box
    assert "Achtung: Diese Grafik blinkt schnell" in page and "Blinken starten" in page
    assert "etwa 15 Minuten Zeit" in page
    page = c.post("/schritt/tan", data={"csrf": token, "aktion": "antwort", "tan": "!"}
                  ).get_data(as_text=True)
    assert page.count('role="alert"') == 1 and page.count('id="tan-error"') == 1
    assert "<title>Fehler: " in page and page.count("autofocus") == 1
    js = (Path(appmod.__file__).parent / "static" / "flicker.js").read_text()
    assert "matchMedia" not in js and js.rstrip().endswith("draw();\n})();")  # no auto-start


def test_error_focus_and_title(bank):
    c = client()
    go_to_tan(c)
    c.application.wizards[next(iter(c.application.wizards))]["reached"] = 5
    token = csrf(c, "/schritt/passwort")
    page = c.get("/schritt/passwort").get_data(as_text=True)
    assert "novalidate" in page and "<title>Fehler" not in page
    page = c.post("/schritt/passwort", data={"csrf": token, "pw": "x", "pw2": "y"}
                  ).get_data(as_text=True)
    assert "<title>Fehler: " in page
    assert re.search(r'id="pw" name="pw"[^>]*autofocus', page) and page.count("autofocus") == 1


def test_blz_skips_bank_without_valid_url(tmp_path, monkeypatch):
    csv = tmp_path / "b.csv"
    csv.write_text("blz;name;bic;fints_url\n12345678;Evil;X;https://10.0.0.1/fints\n"
                   "87654321;Evil2;X;https://user:pw@a.example/\n")
    monkeypatch.setenv("AUSZUGSDRUCK_BLZ_CSV", str(csv))
    for code in ("12345678", "87654321"):
        with pytest.raises(blz.BlzError, match="keinen automatischen Abruf"):
            blz.resolve(code)


def test_status_page_warns_about_fallback_key(root, monkeypatch):
    write_config()
    assert "Ersatzschlüssel" in client().get("/").get_data(as_text=True)
    monkeypatch.setattr(secrets_store, "_device_key", lambda: b"x" * 32)
    assert "Ersatzschlüssel" not in client().get("/").get_data(as_text=True)


# ---------- security round ----------

def test_button_flag_expires_after_24h():
    write_config()
    set_flag("button", age=appmod.BUTTON_FLAG_MAX_AGE + 60)
    assert appmod.setup_flag() is None
    set_flag("button", age=appmod.BUTTON_FLAG_MAX_AGE - 3600)
    assert appmod.setup_flag() == "button"


def test_hotspot_does_not_bypass_admin_password(hotspot):
    write_config()
    set_flag("admin")
    c = client("http://10.42.0.1", **HOTSPOT)
    for url in ("/", "/schritt/wlan"):
        r = c.get(url, follow_redirects=True)
        assert "Anmelden" in r.get_data(as_text=True), url


def test_hotspot_with_button_flag_is_open(helper, hotspot):
    write_config()
    set_flag("button")
    r = client("http://10.42.0.1", **HOTSPOT).get("/schritt/wlan")
    assert r.status_code == 200


def test_needs_admin_fails_closed_on_unreadable_config(root):
    paths.CONFIG.parent.mkdir(parents=True, exist_ok=True)
    app = appmod.create_app()
    with app.test_request_context():
        assert not appmod.needs_admin()  # no config file: first install
        paths.CONFIG.write_text("version: [unclosed")
        assert appmod.needs_admin()


def test_admin_wizard_in_lan_starts_at_bank_step(helper):
    write_config()
    set_flag("admin")  # what the helper's setup-mode action leaves behind
    c = client()
    assert c.get("/").headers["Location"].endswith("/admin")
    login(c)
    assert c.get("/").headers["Location"].endswith("/schritt/bank")


def test_eviction_spares_busy_wizards_and_refuses_when_all_busy(monkeypatch):
    monkeypatch.setattr(appmod, "MAX_WIZARDS", 3)
    monkeypatch.setattr(appmod, "CLAIM_IDLE", -1)  # many browsers in turn (see test_setup_claim)
    app = appmod.create_app()
    now = time.time()
    app.wizards.update({
        "tan": {"seen": now - 300, "challenge": {"x": 1}},
        "job": {"seen": now - 200, "job": {"done": False}},
        "idle": {"seen": now - 100},
    })
    c = app.test_client()
    assert c.get("/", base_url="http://auszugsbox.local").status_code == 302
    assert "idle" not in app.wizards and {"tan", "job"} <= set(app.wizards)
    app.wizards.update({k: dict(v, seen=now) for k, v in app.wizards.items()})
    for w in app.wizards.values():
        w["challenge"] = {"x": 1}
    r = app.test_client().get("/", base_url="http://auszugsbox.local")
    assert r.status_code == 503 and "gerade beschäftigt" in r.get_data(as_text=True)
    assert len(app.wizards) == 3


def test_background_prune_expires_secrets_without_requests(monkeypatch):
    app = appmod.create_app()
    app.wizards["a"] = {"seen": time.time() - appmod.SECRET_TTL - 1, "secrets": {"pin": "1"}}
    app.wizards["b"] = {"seen": time.time(), "secrets": {"pin": "1"}}
    monkeypatch.setattr(appmod, "PRUNE_EVERY", 3600)  # do not leave a fast timer behind
    appmod.prune_forever(app)
    assert list(app.wizards) == ["b"]


def test_creds_mode_wrong_pin_without_old_secrets_deletes_saved(bank):
    from fints.exceptions import FinTSClientPINError
    secrets_store.save({"user_id": "u", "pin": "1"})
    app = appmod.create_app()

    def bad():
        raise FinTSClientPINError("x")

    with app.test_request_context():
        w = {"mode": "creds", "secrets": {"pin": "1"}}
        _, resp = appmod.bank_call(w, appmod.progress(w, "tan"), bad)
    assert resp and not paths.SECRETS.exists()


def test_public_status_is_cached_and_skips_live_facts(monkeypatch):
    write_config()
    calls = []
    monkeypatch.setattr(security, "_run", lambda *a: calls.append(a[0]) or None)
    c = client()
    assert c.get("/").status_code == 200 and c.get("/").status_code == 200
    assert calls == ["systemctl"]  # once, no nmcli / ip neigh
    monkeypatch.setitem(appmod._sec_cache, "t", appmod._sec_cache["t"] - 61)
    c.get("/")
    assert calls == ["systemctl", "systemctl"]


def test_failed_switch_leaves_no_rating(monkeypatch, helper, hotspot):
    def run(action, arg=None, psk=None, timeout=120):
        if action == "wifi-connect":
            raise system.HelperError(action)
        return "192.168.178.50\n"

    monkeypatch.setattr(system, "run", run)
    c = client("http://10.42.0.1", **HOTSPOT)
    token = csrf(c, "/schritt/wlan")
    c.post("/schritt/wlan", data={"csrf": token, "ssid": "Zuhause", "psk": "richtig123"})
    wait(c, "/schritt/wlan", "Einen Moment")
    c.post("/schritt/wlan", data={"csrf": token, "umschalten": "1"})
    time.sleep(0.2)
    assert not (paths.STATE_DIR / "network.json").exists()


def test_stale_rating_removed_by_new_hotspot_wizard_or_age(helper, hotspot):
    paths.STATE_DIR.mkdir(parents=True, exist_ok=True)
    f = paths.STATE_DIR / "network.json"
    f.write_text('{"wifi": "ok"}')
    client().get("/")  # LAN phase after a switch keeps it
    assert appmod.pending_network() == {"wifi": "ok"}
    c = client("http://10.42.0.1", **HOTSPOT)
    c.get("/schritt/wlan")  # new wizard in the hotspot phase drops it
    assert not f.exists()
    f.write_text('{"wifi": "ok"}')
    old = time.time() - appmod.FLAG_MAX_AGE - 5
    os.utime(f, (old, old))
    assert appmod.pending_network() is None and not appmod.network_known()


def test_rechner_post_ignored_in_hotspot_and_admin_mode(helper, hotspot):
    c = client("http://10.42.0.1", **HOTSPOT)
    token = csrf(c, "/schritt/wlan")
    c.post("/schritt/wlan", data={"csrf": token, "rechner": "nein"})
    (w,) = c.application.wizards.values()
    assert "network" not in w and w["reached"] == 0


def test_repeated_umschalten_redirects_instead_of_500(helper):
    c = client()
    token = csrf(c, "/schritt/wlan")
    c.post("/schritt/wlan", data={"csrf": token, "ssid": "Zuhause", "psk": "richtig123"})
    wait(c, "/schritt/wlan", "Einen Moment")
    c.post("/schritt/wlan", data={"csrf": token, "umschalten": "1"})
    r = c.post("/schritt/wlan", data={"csrf": token, "umschalten": "1"})
    assert r.status_code == 302 and r.headers["Location"].endswith("/schritt/bank")


def test_admin_wlan_does_not_load_secrets(monkeypatch, helper):
    write_config()
    c = client()
    login(c)
    token = csrf(c, "/admin")

    def boom():
        raise AssertionError("secrets loaded")

    monkeypatch.setattr(secrets_store, "load", boom)
    r = c.post("/admin/wlan", data={"csrf": token})
    assert r.headers["Location"].endswith("/schritt/wlan")


def test_cable_only_machine_skips_wlan_step(helper, monkeypatch):
    monkeypatch.setattr(security, "has_wifi_device", lambda: False)
    c = client()
    assert c.get("/").headers["Location"].endswith("/schritt/bank")
