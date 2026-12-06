"""Setup assistant and status page. Server-rendered; wizard state lives only in server memory."""

import base64
import copy
import hashlib
import hmac
import ipaddress
import json
import logging
import os
import re
import secrets as pysecrets
import socket
import threading
import time
from collections import deque
from datetime import datetime
from pathlib import Path
from urllib.parse import urlsplit

from fints.exceptions import FinTSClientPINError
from flask import (
    Blueprint,
    Flask,
    abort,
    current_app,
    redirect,
    render_template,
    request,
    session,
    url_for,
)
from flask.sessions import SecureCookieSessionInterface
from werkzeug.security import check_password_hash, generate_password_hash

from assistant import blz, security, system
from common import config, paths, status, tls
from common import secrets as secrets_store
from printer import discover
from sync import fints_client, lock, tan

log = logging.getLogger("assistant")
bp = Blueprint("main", __name__)

STEPS = ["wlan", "bank", "zugang", "tan", "drucker", "passwort", "fertig"]
TITLES = {"wlan": "WLAN", "bank": "Bank", "zugang": "Zugang", "tan": "TAN",
          "drucker": "Drucker", "passwort": "Passwort", "fertig": "Fertig"}
MODE_STEPS = {"setup": STEPS, "creds": ["zugang", "tan"], "tan": ["tan"], "wlan": ["wlan"]}
QUEUE_NAME = "auszugsbox"
HOSTS = {"auszugsbox.local", "auszugsbox"}
FINTS_TTL = 15 * 60       # pickled dialog data contains secrets: drop it early
WIZARD_TTL = 60 * 60      # abandoned wizards are forgotten
SECRET_TTL = 15 * 60      # ... sooner while a PIN or WLAN password is in memory
MAX_WIZARDS, PRUNE_EVERY = 20, 60
FLAG_MAX_AGE = 2 * 60 * 60  # a stale setup flag must not keep the box open forever
BUTTON_FLAG_MAX_AGE = 24 * 60 * 60  # GPIO flag: help may take a day, not forever
CLAIM_IDLE = 30 * 60      # the open setup window belongs to one browser until it is idle this long
MIN_PASSWORD = 10
THROTTLE = 10             # seconds between WLAN scans/tests and printer searches per wizard
ADMIN_IDLE, ADMIN_MAX = 15 * 60, 2 * 60 * 60
GLOBAL_FAILS = 50         # failed logins per hour from all addresses together
SWITCH_DELAY = 2          # let the response reach the phone before the hotspot goes down
LOCK_AFTER, LOCK_SECONDS = 5, 300  # per remote address
BUSY = "Die Box ist gerade beschäftigt. Bitte versuchen Sie es in einer Minute noch einmal."
BANK_FAIL = ("Die Verbindung zur Bank hat nicht geklappt. Bitte versuchen Sie es später "
             "noch einmal.")
REFRESH_TEXT = ("Diese Seite lädt alle 15 Sekunden von selbst neu. Sehen Sie eine Fehlerseite, "
                "warten Sie eine Minute und laden Sie die Seite neu.")
PIN_FAIL = "Anmeldename oder PIN falsch. Bitte prüfen Sie Ihre Eingabe."


# ---------- helpers ----------

def flag_path():
    return paths.STATE_DIR / "setup-mode"


def setup_flag():
    """Content of the setup flag ("button" = GPIO reset at boot, "admin" = admin action), or
    None. A flag older than FLAG_MAX_AGE (button: BUTTON_FLAG_MAX_AGE) is ignored."""
    try:
        content = flag_path().read_text().strip()
        age = time.time() - flag_path().stat().st_mtime
    except OSError:
        return None
    return content if age < (BUTTON_FLAG_MAX_AGE if content == "button" else FLAG_MAX_AGE) \
        else None


def setup_mode():
    return not paths.CONFIG.exists() or setup_flag() is not None


def hotspot_marker():
    return Path(os.environ.get("AUSZUGSDRUCK_ROOT", "") + "/run/auszugsdruck/hotspot-active")


def hotspot_phase():
    if not hotspot_marker().exists():
        return False
    net = os.environ.get("AUSZUGSDRUCK_HOTSPOT_NET", "10.42.0.0/24")  # NetworkManager default
    try:
        return ipaddress.ip_address(request.remote_addr or "") in ipaddress.ip_network(net)
    except ValueError:
        return False


def claim_path():
    return paths.STATE_DIR / "setup-claim"


def claimed_elsewhere():
    """The open setup window (first install, GPIO reset) belongs to the first browser that
    uses it, so nobody else on the LAN can take the box over meanwhile. The claim lapses
    after CLAIM_IDLE without activity, or when the reset button is pressed again. The
    hotspot phase (WLAN step only) is not claimed: the phone continues on the home
    network in a new browser context afterwards."""
    if hotspot_phase():
        return False
    mine = session.get("setup_claim")
    digest = lambda t: hashlib.sha256(t.encode()).hexdigest()  # noqa: E731
    try:
        held = claim_path().read_text().strip()
        mtime = claim_path().stat().st_mtime
    except OSError:
        held, mtime = "", 0
    try:
        button_at = flag_path().stat().st_mtime if setup_flag() == "button" else 0
    except OSError:
        button_at = 0
    stale = not held or time.time() - mtime > CLAIM_IDLE or mtime < button_at
    if not stale and isinstance(mine, str) and hmac.compare_digest(held, digest(mine)):
        os.utime(claim_path())  # still active
        return False
    if not stale:
        return True
    mine = pysecrets.token_urlsafe(24)
    paths.STATE_DIR.mkdir(parents=True, exist_ok=True)
    claim_path().write_text(digest(mine))
    session["setup_claim"] = mine
    return False


def needs_admin():
    """Re-running the assistant on a configured box must not hand it to anyone on the LAN:
    only physical presence (GPIO reset) or the admin password opens it. The hotspot is no
    exception: someone in radio range must not re-point the box to their own WLAN. While
    the box is open (first install, GPIO reset) only the claiming browser gets in."""
    if setup_flag() == "button":
        return claimed_elsewhere()
    try:
        return bool(config.load()["admin"].get("password_hash"))
    except FileNotFoundError:
        return claimed_elsewhere()
    except (OSError, ValueError):
        return True  # unreadable config: fail closed


def is_admin():
    token = session.get("admin")
    with current_app.lock:
        a = current_app.admins.get(token) if isinstance(token, str) else None
        now = time.time()
        if a and now - a["seen"] < ADMIN_IDLE and now - a["at"] < ADMIN_MAX:
            a["seen"] = now
            return True
        current_app.admins.pop(token, None) if isinstance(token, str) else None
    return False


def throttled(w, key):
    now = time.time()
    if now - w.get("t_" + key, 0) < THROTTLE:
        return True
    w["t_" + key] = now
    return False


SEC_TTL = 60
_sec_cache = {"t": 0.0, "v": None}
_sec_lock = threading.Lock()


def public_security():
    """Overall rating for the unauthenticated status page: cached, so visitors cannot make
    the box spawn nmcli/ip/systemctl on every request."""
    with _sec_lock:
        if _sec_cache["v"] is None or time.monotonic() - _sec_cache["t"] > SEC_TTL:
            _sec_cache["v"] = security.overall(
                security.collect(base_cfg(), hotspot_marker().exists(), full=False))
            _sec_cache["t"] = time.monotonic()
        return _sec_cache["v"]


def pending_network():
    """Rating of the WLAN entered in the hotspot phase (config.yaml does not exist yet)."""
    f = paths.STATE_DIR / "network.json"
    try:
        if time.time() - f.stat().st_mtime > FLAG_MAX_AGE:  # leftover of an abandoned setup
            return None
        net = json.loads(f.read_text())
    except (OSError, ValueError):
        return None
    return net if isinstance(net, dict) else None


def network_known():
    return bool(pending_network() or (base_cfg().get("network") or {}).get("wifi")
                or not security.has_wifi_device())  # cable-only PC/VM: no WLAN step


def own_ip():
    """Address of the box as seen from the visitor (no packet is sent)."""
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            s.connect((request.remote_addr or "", 9))
            ip = s.getsockname()[0]
    except (OSError, ValueError):
        return ""
    return "" if ip.startswith("127.") else ip


def schedule_time():
    try:
        m = re.search(r"\b(\d{1,2}):(\d{2})", base_cfg()["sync"]["schedule"])
    except (KeyError, TypeError):
        m = None
    return f"um {int(m[1])}:{m[2]} Uhr" if m else "zur eingestellten Zeit"


def prune(store, now):
    for k, w in list(store.items()):
        secret = (w.get("secrets") or {}).get("pin") or w.get("wifi")
        if now - w["seen"] > (SECRET_TTL if secret else WIZARD_TTL):
            del store[k]
        elif w.get("fints_at") and now - w["fints_at"] > FINTS_TTL:
            drop_challenge(w)
            w["expired"] = True


class TooBusy(Exception):
    pass


def is_busy(w):
    return bool(w.get("fints") or w.get("challenge") or (w.get("job") and not w["job"]["done"]))


def prune_forever(app):
    """Expire PINs and WLAN passwords even if nobody sends a request."""
    with app.lock:
        prune(app.wizards, time.time())
    timer = threading.Timer(PRUNE_EVERY, prune_forever, (app,))
    timer.daemon = True
    timer.start()


def wizard(create=True):
    app, now = current_app, time.time()
    with app.lock:
        store = app.wizards
        if now - app.last_prune > PRUNE_EVERY:
            app.last_prune = now
            prune(store, now)
        w = store.get(session.get("wid"))
        if w is not None and now - w["seen"] > (
                SECRET_TTL if (w.get("secrets") or {}).get("pin") or w.get("wifi")
                else WIZARD_TTL):
            del store[session["wid"]]
            w = None
        if w is None and create:
            while len(store) >= MAX_WIZARDS:  # evict the least recently used idle wizard
                idle = [k for k in store if not is_busy(store[k])]
                if not idle:
                    raise TooBusy
                del store[min(idle, key=lambda k: store[k]["seen"])]
            session["wid"] = pysecrets.token_urlsafe(24)
            if hotspot_phase():  # a new wizard before WLAN is chosen: an old rating is stale
                (paths.STATE_DIR / "network.json").unlink(missing_ok=True)
            # the WLAN step comes first, unless it is already done (hotspot phase, old config)
            w = store[session["wid"]] = {"mode": "setup", "reached": int(network_known())}
        if w is not None:
            w["seen"] = now
            if w.get("fints_at") and now - w["fints_at"] > FINTS_TTL:
                drop_challenge(w)
                w["expired"] = True
            elif w.get("fints_at"):
                w["fints_at"] = now  # the time limit counts from the last page view
    return w


def trusted_wizard():
    """A wizard opened by someone allowed to (first install, GPIO reset, admin, hotspot)
    stays usable after config.yaml appears at the end of the wizard."""
    w = wizard()
    w["trusted"] = True
    return w


def refresh_claim():
    """Keep the setup claim alive while its browser is active."""
    mine = session.get("setup_claim")
    if not isinstance(mine, str):
        return
    try:
        if hmac.compare_digest(claim_path().read_text().strip(),
                               hashlib.sha256(mine.encode()).hexdigest()):
            os.utime(claim_path())
    except OSError:
        pass


def end_wizard():
    with current_app.lock:
        current_app.wizards.pop(session.pop("wid", None), None)


def drop_challenge(w):
    for k in ("challenge", "fints", "fints_at"):
        w.pop(k, None)


def start_job(w, fn, *args):
    """Starts fn in a thread unless a job of this wizard is still running."""
    with current_app.lock:
        if w.get("job") and not w["job"]["done"]:
            return w["job"]
        job = w["job"] = {"done": False, "ok": False, "value": None}

    def work():
        try:
            job["value"], job["ok"] = fn(*args), True
        except Exception as e:  # reported on the page; never log arguments (PIN, PSK)
            log.error("job %s failed: %s", fn.__name__, type(e).__name__)
            job["value"] = e
        job["done"] = True

    threading.Thread(target=work, daemon=True).start()
    return job


def base_cfg():
    try:
        return config.load()
    except (FileNotFoundError, ValueError):
        return copy.deepcopy(config.DEFAULTS)


def wizard_cfg(w):
    cfg = base_cfg()
    bank = cfg.setdefault("bank", {})
    if w.get("bank"):
        bank.update(blz=w["bank"]["blz"], name=w["bank"]["name"],
                    fints_url=w["bank"]["fints_url"])
    bank.setdefault("accounts", [])
    bank.setdefault("tan_medium", "")
    # shortcut: the FinTS product ID comes from an existing config or the environment;
    # upgrade to a wizard field if users ever have to enter it themselves
    bank["product_id"] = bank.get("product_id") or os.environ.get("AUSZUGSDRUCK_PRODUCT_ID", "")
    if w.get("mechanism"):
        bank["tan_mechanism"] = w["mechanism"]
    if "medium" in w:  # "" = the bank asks for none: drop a stale name from an old config
        bank["tan_medium"] = w["medium"]
    return cfg


def msg(title, text, button=None, links=(), refresh=None, big=False, step=None, code=200,
        back=True):
    """Generic one-message page. text: str or list of paragraphs; button: (url, label)."""
    return render_template("message.html", title=title,
                           paras=[text] if isinstance(text, str) else text, button=button,
                           links=links, refresh=refresh, big=big,
                           p=step if back or not step else dict(step, back=None)), code


def progress(w, name):
    steps = MODE_STEPS[w["mode"]]
    i = steps.index(name)
    back = None
    if w["mode"] != "setup":
        back = url_for(".step", name=steps[i - 1]) if i else url_for(".admin")
    elif i > 1:
        back = url_for(".step", name=steps[i - 1])
    return {"n": i + 1, "of": len(steps), "title": TITLES[name], "back": back}


def advance(w, name):
    w["reached"] = STEPS.index(name) + 1


def signal_word(sig):
    return "sehr gut" if sig >= 70 else "gut" if sig >= 40 else "schwach"


def read_status(component):
    try:
        return json.loads((paths.STATUS_DIR / f"{component}.json").read_text())
    except (OSError, ValueError):
        return {}


def fmt_time(iso):
    if not iso:
        return "noch nie"
    try:
        return datetime.fromisoformat(iso).strftime("%d.%m.%Y um %H:%M Uhr")
    except ValueError:
        return "unbekannt"


# ---------- HTTPS ----------

_tls_cache = {"at": 0.0, "v": None}
_https_cache = {"at": 0.0, "v": False}


def _https_probe():
    """nginx listens on 443 only with a valid certificate that `nginx -t` accepted
    (scripts/tls_root.py writes that config). Nothing there: HTTPS does not work."""
    return tls.https_listening()


def https_up():
    """Without a working HTTPS, HTTP is never redirected or restricted (no lockout)."""
    now = time.monotonic()
    if now - _https_cache["at"] > 10:
        _https_cache.update(at=now, v=_https_probe())
    return _https_cache["v"]


def tls_state():
    """common.tls.status(), cached for a few seconds (it parses the certificate)."""
    now = time.monotonic()
    if _tls_cache["v"] is None or now - _tls_cache["at"] > 10:
        _tls_cache.update(at=now, v=tls.status())
    return _tls_cache["v"]


def http_allowed():
    """Plain HTTP stays usable where HTTPS cannot work: the setup hotspot (no internet, the
    name does not resolve) and a setup started with the reset button (someone is at the box)."""
    return hotspot_phase() or setup_flag() == "button"


class SessionInterface(SecureCookieSessionInterface):
    def get_cookie_secure(self, app):
        return request.is_secure  # Secure flag on HTTPS; HTTP only where http_allowed()


# ---------- request hooks ----------

@bp.before_app_request
def checks():
    st = tls_state()
    if not hotspot_phase():  # captive portal probes in the hotspot use arbitrary hosts
        try:
            host = urlsplit("//" + (request.host or "")).hostname or ""
        except ValueError:
            host = ""
        try:
            ipaddress.ip_address(host)
        except ValueError:
            if (host not in HOSTS and host != st["domain"]
                    and time.monotonic() - _tls_cache["at"] > 1):
                # certificate just installed: do not refuse its name for up to 10 s
                _tls_cache["v"] = None
                st = tls_state()
            if host not in HOSTS and host != st["domain"]:  # DNS rebinding guard
                abort(403)
        if (st["active"] and request.is_secure and host == st["domain"] and not st["verified"]
                and is_admin()):
            # the owner, signed in via the certificate's name: from now on HTTPS only.
            # Not by any request: a device in the LAN could otherwise switch the box over.
            tls.mark_verified(st["domain"])
            _tls_cache["v"] = None
            st = tls_state()
    else:
        host = ""
    if st["verified"] and not request.is_secure and not http_allowed() and https_up():
        target = f"https://{st['domain']}{request.full_path.rstrip('?')}"
        if request.method in ("GET", "HEAD") and host == st["domain"]:
            return redirect(target, 302)
        if request.method in ("GET", "HEAD"):
            # auszugsbox.local / IP: the name may not resolve (router rebind protection,
            # internet down, new address); a page with ways in instead of a dead redirect
            return msg("Bitte die sichere Adresse benutzen", [
                "Diese Box nimmt Passwort und PIN nur noch verschlüsselt an.",
                "Klappt der Link nicht, blockiert oft der Router den Namen (DNS-Rebind-Schutz) "
                "oder die Internetverbindung fehlt. Dann geht https://<Adresse der Box> mit "
                "einer Zertifikatswarnung des Browsers, oder die Reset-Taste an der Box "
                "(10 Sekunden) startet die Einrichtung ohne Verschlüsselung."],
                links=[(target, "Sichere Seite öffnen")])
        # never accept a form (password, PIN) over plain HTTP once HTTPS works
        return msg("Bitte die sichere Adresse benutzen",
                   f"Diese Box ist jetzt nur noch verschlüsselt erreichbar: https://{st['domain']}",
                   links=[(f"https://{st['domain']}/", "Sichere Seite öffnen")], code=403)
    if request.method == "POST":
        sent = request.form.get("csrf", "")
        if not sent or not hmac.compare_digest(sent.encode(), session.get("csrf", "").encode()):
            abort(400)


@bp.app_context_processor
def inject():
    if "csrf" not in session:
        session["csrf"] = pysecrets.token_urlsafe(32)
    return {"csrf": session["csrf"]}


@bp.after_app_request
def headers(resp):
    resp.headers["Content-Security-Policy"] = (
        "default-src 'self'; img-src 'self' data:; frame-ancestors 'none'; form-action 'self'")
    resp.headers["X-Content-Type-Options"] = "nosniff"
    resp.headers["Referrer-Policy"] = "no-referrer"
    resp.headers["Cache-Control"] = "no-store"
    if request.is_secure:
        resp.headers["Strict-Transport-Security"] = "max-age=31536000"
    return resp


@bp.app_errorhandler(TooBusy)
def too_busy(e):
    return msg("Bitte kurz warten", BUSY, links=[("/", "Zur Startseite")], code=503)


@bp.app_errorhandler(404)
def not_found(e):
    if setup_mode():  # captive portal: every probe URL and unknown path leads to the assistant
        return redirect("/", 302)
    return msg("Seite nicht gefunden", "Diese Seite gibt es nicht.",
               links=[("/", "Zur Startseite")], code=404)


@bp.app_errorhandler(400)
def bad_request(e):
    return msg("Bitte noch einmal", "Die Seite war veraltet. Bitte laden Sie sie neu.",
               links=[("/", "Zur Startseite")], code=400)


@bp.app_errorhandler(403)
def forbidden(e):
    return msg("Nicht erlaubt", "Bitte öffnen Sie http://auszugsbox.local", code=403)


# ---------- start / status ----------

@bp.route("/")
def index():
    if setup_mode():
        w = wizard(create=False)
        if w and w["mode"] != "setup":  # leftover admin wizard from before the restart
            end_wizard()
            w = None
        if hotspot_phase():
            return redirect(url_for(".step", name="wlan"))
        if not (w and w.get("trusted")) and needs_admin() and not is_admin():
            return redirect(url_for(".admin"))
        w = w or trusted_wizard()
        refresh_claim()
        return redirect(url_for(".step", name=STEPS[w["reached"]]))
    state = status.overall()
    sync_st, printer_st = read_status("sync"), read_status("printer")
    message = status.MESSAGES[state]
    if state != "ok":  # the component's own message is more specific ("Zugangsdaten prüfen")
        for st in (read_status("network"), sync_st, printer_st):
            if st.get("state") == state and st.get("message"):
                message = st["message"]
                break
    try:
        queued = len(list(paths.QUEUE.glob("*.pdf")))
    except OSError:
        queued = 0
    sec = public_security()
    return render_template(
        "status.html", state=state, sec=sec, message=message, queued=queued,
        weak_key=secrets_store.using_fallback_key(),
        last_sync=fmt_time(sync_st.get("detail", {}).get("last_sync")),
        last_print=fmt_time(printer_st.get("detail", {}).get("last_print")),
        level="ok" if state == "ok" else "warn" if state in ("tan_required", "no_printer")
        else "bad")


# ---------- wizard ----------

def guard(name):
    """Returns (wizard, None) or (None, redirect response)."""
    if name not in STEPS:
        abort(404)
    if not setup_mode():
        w = wizard(create=False)
        if w and w["mode"] == "setup" and name == "fertig" and w.get("job_kind") == "finish":
            return w, None  # `apply` ended setup mode; still show the result page once
        if not (is_admin() and w and name in MODE_STEPS[w["mode"]]
                and w["mode"] != "setup"):
            return None, redirect("/")
        return w, None
    w = wizard(create=False)
    if not (w and w.get("trusted")):
        if needs_admin() and not is_admin():
            return None, redirect(url_for(".admin"))
        w = trusted_wizard()
    refresh_claim()
    if w["mode"] != "setup":
        return None, redirect("/")
    if hotspot_phase() and name != "wlan":
        return None, redirect("/")
    if STEPS.index(name) > w["reached"]:
        return None, redirect(url_for(".step", name=STEPS[w["reached"]]))
    return w, None


@bp.route("/schritt/<name>", methods=["GET", "POST"])
def step(name):
    w, resp = guard(name)
    if resp:
        return resp
    return globals()[f"step_{name}"](w, progress(w, name))


def step_wlan(w, p):
    hot = hotspot_phase()
    if request.args.get("kein") and w["mode"] == "setup" and not hot:
        return no_wlan(w, p)
    if request.args.get("anders"):
        w.pop("job", None)
        w["wifi_ok"] = False
    job = w.get("job") if w.get("job_kind") == "wifi" else None
    if request.method == "POST":
        if request.form.get("rechner") and w["mode"] == "setup" and not hot:
            return no_wlan(w, p)
        if request.form.get("umschalten") and w.get("wifi_ok"):
            if w.get("wifi"):
                return wifi_save(w, p, hot)
            return redirect(url_for(".step", name=STEPS[w["reached"]]))  # repeated click
        ssid = (request.form.get("ssid_manual") if request.form.get("ssid") == "__andere"
                else request.form.get("ssid")) or ""
        ssid, psk = ssid.strip(), request.form.get("psk", "")
        errors = {}
        if not ssid or len(ssid.encode()) > 32:
            errors["ssid"] = "Bitte wählen Sie Ihr WLAN aus."
        # shortcut: WPA2 networks only (the helper writes wpa-psk profiles), no open WLANs
        if not (8 <= len(psk) <= 63 or re.fullmatch(r"[0-9A-Fa-f]{64}", psk)):
            errors["psk"] = "Ein WLAN-Passwort hat 8 bis 63 Zeichen."
        if not errors and throttled(w, "wifi-test"):
            errors["psk"] = "Bitte warten Sie einen Moment und versuchen Sie es dann noch einmal."
        if errors:
            return wlan_form(w, p, errors, hot)
        # rated now: the password itself is never stored, only this rating
        known = next((n["security"] for n in w.get("networks", []) if n["ssid"] == ssid), None)
        w["net_pending"] = {"wifi": "ok", "wifi_type": security.wifi_type(known),
                            "wifi_psk": security.psk_strength(psk)}
        w["wifi"], w["job_kind"], w["wifi_ok"] = {"ssid": ssid, "psk": psk}, "wifi", False
        start_job(w, system.run, "wifi-test", ssid, psk)
        return redirect(url_for(".step", name="wlan"))
    if job and not job["done"]:
        return msg("Einen Moment bitte", [
            "Die Box prüft jetzt die Verbindung zu Ihrem WLAN.",
            *(["Ihr Handy verliert dabei kurz die Verbindung zur Box. Das ist normal."]
              if hot else []),
            REFRESH_TEXT],
            links=[(url_for(".step", name="wlan"), "Neu laden")], refresh=15, step=p)
    if job and job["ok"] and w.get("wifi"):
        w["wifi_ok"] = True
        ip = next(iter(str(job["value"] or "").split()), "")
        return render_template("wlan_ok.html", p=p, ssid=w["wifi"]["ssid"], ip=ip, hot=hot)
    errors = {}
    if job:
        w.pop("job", None)
        errors["psk"] = ("Das hat nicht geklappt. Ist das Passwort richtig? "
                         "Bitte versuchen Sie es noch einmal.")
    return wlan_form(w, p, errors, hot)


def wifi_save(w, p, hot):
    ssid, psk, net = w["wifi"]["ssid"], w["wifi"]["psk"], w["net_pending"]
    if hot:
        def switch():
            time.sleep(SWITCH_DELAY)
            try:  # the rating is only valid once the switch worked (LAN phase skips WLAN step)
                system.run("wifi-connect", ssid, psk=psk)
                paths.STATE_DIR.mkdir(parents=True, exist_ok=True)
                (paths.STATE_DIR / "network.json").write_text(json.dumps(net))
            except (system.HelperError, OSError) as e:  # helper restores the hotspot itself
                log.warning("WLAN switch failed: %s", type(e).__name__)

        threading.Thread(target=switch, daemon=True).start()
        end_wizard()
        return msg("Die Box schaltet jetzt um", [
            f"Bitte verbinden Sie Ihr Handy wieder mit Ihrem WLAN „{ssid}“.",
            "Öffnen Sie dann: http://auszugsbox.local"], big=True, step=p, back=False)
    try:  # on the LAN the phone keeps its connection: just save and wait for the result
        system.run("wifi-connect", ssid, psk=psk)
        if w["mode"] == "wlan":
            cfg = base_cfg()
            cfg["network"] = net
            config.save(cfg)
    except (system.HelperError, OSError, ValueError):
        w["wifi_ok"] = False
        return wlan_form(w, p, {"psk": "Die Box konnte das WLAN nicht speichern. "
                                       "Bitte versuchen Sie es noch einmal."}, hot)
    w.pop("wifi")  # the password is not needed any more
    if w["mode"] == "wlan":
        end_wizard()
        return msg("WLAN gespeichert", f"Die Box nutzt „{ssid}“ ab jetzt, wenn das Kabel fehlt.",
                   links=[(url_for(".admin"), "Zurück")], big=True)
    w["network"] = net
    advance(w, "wlan")
    return redirect(url_for(".step", name="bank"))


def no_wlan(w, p):
    """Escape for people without WLAN (LAN setup only)."""
    if request.method == "POST" and request.form.get("rechner") in ("ja", "nein"):
        yes = request.form["rechner"] == "ja"
        w["network"] = {"wifi": "none", "computer": yes}
        advance(w, "wlan")
        if not yes:
            return redirect(url_for(".step", name="bank"))
        ip = own_ip()
        return msg("Merken Sie sich die Adresse", [
            "Richten Sie die Box nur an diesem Computer ein und rufen Sie auch später die "
            "Statusseite nur dort auf.",
            "Die Adresse ist: http://auszugsbox.local" + (f" (oder http://{ip})" if ip else ""),
            "Das Kabel muss immer stecken bleiben."],
            links=[(url_for(".step", name="bank"), "Weiter")], big=True, step=p)
    return render_template("wlan_kein.html", p=p)


def wlan_form(w, p, errors, hot):
    scan_error = False
    if "networks" not in w or (request.args.get("neu") and not throttled(w, "scan")):
        try:
            w["networks"] = system.wifi_scan()
        except system.HelperError:
            w["networks"], scan_error = [], True
    nets = [dict(n, word=signal_word(n["signal"])) for n in w["networks"]]
    chosen = (w.get("wifi") or {}).get("ssid")
    return render_template("wlan.html", p=p, nets=nets, errors=errors, chosen=chosen,
                           scan_error=scan_error, hot=hot,
                           can_skip=w["mode"] == "setup" and not hot)


def step_bank(w, p):
    error, value = None, ""
    if request.method == "POST":
        if request.form.get("bestaetigt") and w.get("bank"):
            advance(w, "bank")
            return redirect(url_for(".step", name="zugang"))
        value = request.form.get("iban", "")[:64]
        try:
            w["bank"] = blz.resolve(value)
            return render_template("bank_ok.html", p=p, bank=w["bank"])
        except blz.BlzError as e:
            error = str(e)
    return render_template("bank.html", p=p, error=error, value=value)


def step_zugang(w, p):
    errors = {}
    user_id = (w.get("secrets") or {}).get("user_id", "")
    customer_id = (w.get("secrets") or {}).get("customer_id", "")
    if request.method == "POST":
        user_id = request.form.get("user_id", "").strip()[:64]
        customer_id = request.form.get("customer_id", "").strip()[:64]
        pin = request.form.get("pin", "")
        if not user_id:
            errors["user_id"] = "Bitte geben Sie Ihren Anmeldenamen ein."
        if not pin or len(pin) > 64:
            errors["pin"] = "Bitte geben Sie Ihre PIN ein."
        if not errors:
            w["secrets"] = {"user_id": user_id, "pin": pin, "customer_id": customer_id}
            for k in ("mechs", "mechanism", "media", "medium"):
                w.pop(k, None)
            drop_challenge(w)
            advance(w, "zugang")
            return redirect(url_for(".step", name="tan"))
    return render_template("zugang.html", p=p, errors=errors, user_id=user_id,
                           customer_id=customer_id)


def tan_error(w, p, text, retry=True):
    drop_challenge(w)
    links = [(url_for(".step", name="tan"), "Nochmal versuchen")] if retry else []
    if w["mode"] != "tan":
        links.append((url_for(".step", name="zugang"), "Anmeldename und PIN ändern"))
    return msg("Das hat nicht geklappt", text, links=links, step=p)


def bank_call(w, p, fn, *args):
    """Runs a bank call; returns (result, None) or (None, error page)."""
    try:
        return fn(*args), None
    except lock.Busy:
        return None, msg("Bitte kurz warten", BUSY,
                         links=[(url_for(".step", name="tan"), "Nochmal versuchen")], step=p)
    except FinTSClientPINError:
        if w.get("old_secrets"):  # a typo must not destroy working credentials
            secrets_store.save(w["old_secrets"])
        elif w["mode"] in ("setup", "creds"):
            paths.SECRETS.unlink(missing_ok=True)
        w["secrets"].pop("pin", None)
        return None, tan_error(w, p, PIN_FAIL, retry=False)
    except fints_client.ConfigError:
        end_wizard()
        return None, msg("Das hat nicht geklappt", "Der Box fehlt eine Einstellung. "
                         "Bitte Vertrauensperson fragen.",
                         links=[("/", "Zur Startseite")], step=p, back=False)
    except Exception as e:
        log.error("bank call %s failed: %s", fn.__name__, type(e).__name__)
        return None, tan_error(w, p, BANK_FAIL)


def fetch_mechanisms(cfg, secrets):
    with lock.locked(tan.LOCK_TIMEOUT):
        client = fints_client.make_client(cfg, secrets)
        client.fetch_tan_mechanisms()
        return tan.list_tan_mechanisms(client)


def fetch_media(cfg, secrets):
    with lock.locked(tan.LOCK_TIMEOUT):
        client = fints_client.make_client(cfg, secrets)
        client.fetch_tan_mechanisms()
        return tan.list_tan_media(client)


def step_tan(w, p):
    if not (w.get("secrets") or {}).get("pin"):
        return redirect(url_for(".step", name="zugang"))
    if w.pop("expired", False):
        return tan_error(w, p, "Die Freigabe hat zu lange gedauert. Bitte starten Sie neu.")
    action = request.form.get("aktion") if request.method == "POST" else None
    if request.args.get("hilfe") in ("an", "aus"):
        w["help"] = request.args["hilfe"] == "an"
    if action == "neu":
        drop_challenge(w)
        return redirect(url_for(".step", name="tan"))
    cfg = wizard_cfg(w)
    if action == "start":
        mech = request.form.get("mechanism", "")
        if mech not in dict(w.get("mechs") or []):
            return redirect(url_for(".step", name="tan"))
        if mech != w.get("mechanism"):  # the media belong to the mechanism
            for k in ("media", "medium"):
                w.pop(k, None)
        w["mechanism"] = cfg["bank"]["tan_mechanism"] = mech
        if "media" not in w:
            media, err = bank_call(w, p, fetch_media, cfg, w["secrets"])
            if err:
                return err
            w["media"] = media
        chosen = request.form.get("medium")
        if chosen in w["media"]:
            w["medium"] = chosen
        elif len(w["media"]) < 2:
            w["medium"] = "".join(w["media"])  # one: automatic, none: no question
        else:
            return render_template("tan_medium.html", p=p, mech=mech, media=w["media"],
                                   pre=w.get("medium"), help=w.get("help", True))
        cfg["bank"]["tan_medium"] = w["medium"]
        # tan.start_dialog merges its state into the saved secrets, so they must exist first
        secrets_store.save(w["secrets"])
        res, err = bank_call(w, p, tan.start_dialog, cfg, w["secrets"])
        return err or tan_result(w, p, cfg, *res)
    if action == "antwort" and w.get("fints"):
        code = request.form.get("tan", "").strip()
        decoupled = w["challenge"]["kind"] == "decoupled"
        if not decoupled and not (code.isalnum() and len(code) <= 32):
            return render_template("tan_challenge.html", p=p, ch=w["challenge"],
                                   help=w.get("help", True),
                                   error="Bitte geben Sie die TAN ein.")
        res, err = bank_call(w, p, tan.send_tan, cfg, w["secrets"], w["fints"],
                             "" if decoupled else code)
        if err:
            return err
        if res[0] is not None and decoupled:
            set_challenge(w, *res)
            return render_template("tan_challenge.html", p=p, ch=w["challenge"],
                                   help=w.get("help", True),
                                   error="Noch nicht bestätigt. Bitte bestätigen Sie in Ihrer "
                                         "Banking-App und tippen Sie dann erneut.")
        return tan_result(w, p, cfg, *res)
    if w.get("challenge"):
        return render_template("tan_challenge.html", p=p, ch=w["challenge"],
                               help=w.get("help", True))
    if not w.get("mechs"):
        mechs, err = bank_call(w, p, fetch_mechanisms, cfg, w["secrets"])
        if err:
            return err
        w["mechs"] = mechs
    pre = w.get("mechanism") or next(
        (sf for sf, n in w["mechs"] if "chiptan" in (n or "").lower()),
        w["mechs"][0][0] if w["mechs"] else None)
    return render_template("tan.html", p=p, mechs=w["mechs"], pre=pre, help=w.get("help", True))


def set_challenge(w, ch, data):
    d = tan.describe_challenge(ch)
    if d.get("image"):
        mime, raw = d["image"]
        mime = mime if mime in ("image/png", "image/jpeg", "image/gif") else "image/png"
        d["image"] = f"data:{mime};base64,{base64.b64encode(raw).decode()}"
    if d.get("flicker"):
        d["flicker"] = ",".join(d["flicker"])
    w["challenge"], w["fints"], w["fints_at"] = d, data, time.time()


def tan_result(w, p, cfg, ch, data):
    if ch is not None:
        set_challenge(w, ch, data)
        return redirect(url_for(".step", name="tan"))
    drop_challenge(w)
    w["secrets"] = secrets_store.load()  # now includes the persisted fints_state
    try:
        supported = tan.supports_statements(fints_client.make_client(cfg, w["secrets"]))
    except Exception as e:
        log.error("supports_statements failed: %s", type(e).__name__)
        supported = True  # unknown: the first sync will tell
    if not supported:
        end_wizard()
        return msg("Das geht leider nicht", [
            "Ihre Bank bietet keine elektronischen Kontoauszüge an.",
            "Die Box kann deshalb leider keine Auszüge für Sie drucken."], big=True, step=p,
            back=False)
    if w["mode"] != "setup":
        start_job(w, run_sync)
        end_wizard()
        return msg("Freischaltung erfolgreich", "Die Box holt Ihre Kontoauszüge jetzt wieder "
                   "automatisch ab.", links=[("/", "Zur Startseite")], big=True)
    w["secrets"] = {"user_id": w["secrets"].get("user_id", "")}  # PIN is on disk now
    advance(w, "tan")
    return redirect(url_for(".step", name="drucker"))


def step_drucker(w, p):
    error, asked = None, request.args.get("nein")
    if request.method == "POST" and request.form.get("ok") and w.get("printer"):
        advance(w, "drucker")
        return redirect(url_for(".step", name="passwort"))
    if "printers" not in w or (request.args.get("neu") and not throttled(w, "printers")):
        try:
            w["printers"] = discover.find_printers() + discover.hplip_usb()
        except Exception as e:
            log.error("printer search failed: %s", type(e).__name__)
            w["printers"] = []
    if request.method == "POST":
        try:
            prn = w["printers"][int(request.form.get("printer", ""))]
        except (ValueError, IndexError):
            error = "Bitte wählen Sie einen Drucker aus."
        else:
            driver = "hplip" if prn["uri"].startswith("hp:") else "everywhere"
            try:
                discover.setup_queue(QUEUE_NAME, prn["uri"], driver)
                discover.print_test_page(QUEUE_NAME)
            except (RuntimeError, ValueError) as e:
                log.error("printer setup failed: %s", type(e).__name__)
                error = ("Der Drucker konnte nicht eingerichtet werden. Ist er eingeschaltet? "
                         "Sie können es noch einmal versuchen oder einen anderen wählen.")
            else:
                w["printer"] = {"queue": QUEUE_NAME, "uri": prn["uri"], "driver": driver,
                                "index": w["printers"].index(prn)}
                return render_template("drucker_ok.html", p=p, name=prn["name"])
    chosen = (w.get("printer") or {}).get("index")
    return render_template("drucker.html", p=p, printers=w["printers"], error=error,
                           chosen=chosen, asked=asked)


def step_passwort(w, p):
    errors = {}
    if request.method == "POST":
        pw, pw2 = request.form.get("pw", ""), request.form.get("pw2", "")
        if len(pw) < MIN_PASSWORD:
            errors["pw"] = f"Das Passwort braucht mindestens {MIN_PASSWORD} Zeichen."
        elif pw != pw2:
            errors["pw2"] = "Die beiden Passwörter sind nicht gleich. Bitte noch einmal."
        else:
            w["admin_hash"] = generate_password_hash(pw, method="scrypt")
            advance(w, "passwort")
            return redirect(url_for(".step", name="fertig"))
    return render_template("passwort.html", p=p, errors=errors)


SYNC_WAIT = 10 * 60  # setup waits for a scheduled sync instead of reporting success


def run_sync():
    from sync import run
    return run.main(wait=SYNC_WAIT)


def finish(skip_sync):
    rc = 0 if skip_sync else run_sync()
    if rc == 0:
        system.run("apply")
        flag_path().unlink(missing_ok=True)
        claim_path().unlink(missing_ok=True)
        (paths.STATE_DIR / "network.json").unlink(missing_ok=True)
    return rc


def step_fertig(w, p):
    job = w.get("job") if w.get("job_kind") == "finish" else None
    if request.method == "POST" and not (job and not job["done"]):
        cfg = wizard_cfg(w)
        cfg["printer"] = {k: w["printer"][k] for k in ("queue", "uri", "driver")}
        cfg["admin"]["password_hash"] = w["admin_hash"]
        net = w.get("network") or pending_network()
        if net:
            cfg["network"] = net
        # stay in setup mode until `apply` succeeded, even though config.yaml now exists
        paths.STATE_DIR.mkdir(parents=True, exist_ok=True)
        if setup_flag() is None:  # keep a "button" flag as it is
            flag_path().write_text("wizard")
        try:
            config.save(cfg)
        except (OSError, ValueError) as e:
            log.error("config save failed: %s", type(e).__name__)
            return msg("Das hat nicht geklappt", "Die Einstellungen konnten nicht gespeichert "
                       "werden. Bitte Vertrauensperson fragen.", step=p)
        w["job_kind"] = "finish"
        start_job(w, finish, bool(request.form.get("ohne_abruf")))
        return redirect(url_for(".step", name="fertig"))
    if not job:
        return msg("Fast geschafft", [
            "Jetzt speichert die Box alles und holt zum ersten Mal Ihre Kontoauszüge ab.",
            "Das kann ein paar Minuten dauern."],
            button=(url_for(".step", name="fertig"), "Einrichtung abschließen"), step=p)
    if not job["done"]:
        return msg("Einen Moment bitte", [
            "Die Box holt jetzt zum ersten Mal Ihre Kontoauszüge ab.",
            REFRESH_TEXT],
            links=[(url_for(".step", name="fertig"), "Neu laden")], refresh=15, step=p)
    w.pop("job")
    if job["ok"] and job["value"] == 0:
        end_wizard()
        return msg("Alles eingerichtet", [
            "Neue Kontoauszüge werden ab jetzt automatisch gedruckt — jeden Tag "
            f"{schedule_time()}.",
            "Sie können diese Seite jetzt schließen."], big=True, step=p, back=False)
    if job["ok"] and job["value"] == 3:
        return msg("Die Box ist gerade beschäftigt", "Die Box ruft gerade schon Kontoauszüge ab. "
                   "Bitte versuchen Sie es in ein paar Minuten noch einmal.",
                   button=(url_for(".step", name="fertig"), "Nochmal versuchen"), step=p)
    if job["ok"] and job["value"] == 2:
        # The PIN is already saved on disk: reload it instead of asking the user again.
        try:
            w["secrets"] = secrets_store.load()
            target = "tan"
        except (OSError, ValueError, secrets_store.SecretsError):
            target = "zugang"
        w["reached"] = STEPS.index(target)
        return msg("Die Bank möchte eine TAN", "Die Bank möchte noch einmal eine TAN. "
                   "Bitte tippen Sie auf „Weiter“.",
                   links=[(url_for(".step", name=target), "Weiter")], step=p)
    if not job["ok"]:
        return msg("Das hat nicht geklappt", "Die Box konnte die Einrichtung nicht abschließen. "
                   "Bitte versuchen Sie es noch einmal.",
                   button=(url_for(".step", name="fertig"), "Nochmal versuchen"), step=p)
    return render_template("fertig_fehler.html", p=p, when=schedule_time())


# ---------- admin ----------

LOCKED = "Zu viele falsche Versuche. Bitte warten Sie 5 Minuten."


def login_blocked(ip, now):
    f = current_app.fails
    while f["global"] and now - f["global"][0] > 3600:
        f["global"].popleft()
    return f["ip"].get(ip, [0, 0])[1] > now or len(f["global"]) >= GLOBAL_FAILS


def login_failed(ip, now):
    f = current_app.fails
    f["global"].append(now)
    entry = f["ip"].setdefault(ip, [0, 0])
    entry[0] += 1
    if entry[0] >= LOCK_AFTER:
        entry[:] = [0, now + LOCK_SECONDS]
        return True
    return False


@bp.route("/admin", methods=["GET", "POST"])
def admin():
    if is_admin():
        if setup_mode():
            return redirect("/")
        cfg = base_cfg()
        items = security.collect(cfg, hotspot_marker().exists())
        return render_template("admin.html", ssh=cfg["admin"].get("ssh_enabled"), items=items,
                               sec=security.overall(items), tls=tls_state(),
                               providers=tls.PROVIDERS, errors={}, form={})
    if setup_mode() and not needs_admin():
        return redirect("/")
    if setup_mode() and not (base_cfg()["admin"].get("password_hash") or ""):
        # open window, but another browser holds it - there is no password to log in with
        return msg("Einrichtung läuft schon", "Die Box wird gerade in einem anderen Browser "
                   "eingerichtet. Bitte dort weitermachen. Ist dort niemand mehr, geht es hier "
                   "nach 30 Minuten ohne Aktivität weiter, oder sofort nach einem Druck auf die "
                   "Reset-Taste.", links=[("/", "Neu laden")], code=409)
    error, ip, now = None, request.remote_addr or "", time.time()
    with current_app.lock:
        blocked = login_blocked(ip, now)
    if blocked:
        error = LOCKED
    elif request.method == "POST":
        stored = base_cfg()["admin"].get("password_hash") or ""
        if stored and check_password_hash(stored, request.form.get("pw", "")):
            token = pysecrets.token_urlsafe(32)
            with current_app.lock:
                current_app.fails["ip"].pop(ip, None)
                current_app.admins[token] = {"at": now, "seen": now}
            session.clear()  # drop anything from before the login
            session.permanent = True
            session["admin"] = token
            return redirect(url_for(".admin"))
        with current_app.lock:
            error = LOCKED if login_failed(ip, now) else "Das Passwort stimmt nicht."
    return render_template("login.html", error=error)


def logout_all():
    with current_app.lock:
        current_app.admins.clear()


@bp.route("/admin/<action>", methods=["POST"])
def admin_action(action):
    if setup_mode() or not is_admin():
        return redirect("/")
    if action == "abmelden":
        with current_app.lock:
            current_app.admins.pop(session.get("admin"), None)
        session.clear()
        return redirect("/")
    if action in ("tan", "zugang", "wlan"):
        old = None
        try:
            old = secrets_store.load() if action != "wlan" else None  # WLAN needs no secrets
        except (OSError, ValueError, secrets_store.SecretsError):
            pass
        if action == "tan" and not old:
            return msg("Das geht nicht", "Es sind keine Zugangsdaten gespeichert. Bitte geben "
                       "Sie sie neu ein.", links=[(url_for(".admin"), "Zurück")])
        end_wizard()
        w = wizard()
        w["mode"] = {"tan": "tan", "zugang": "creds", "wlan": "wlan"}[action]
        if action == "tan":
            w["secrets"] = old
        elif action == "zugang":
            w["old_secrets"] = old
        return redirect(url_for(".step", name=MODE_STEPS[w["mode"]][0]))
    if action == "https":
        return https_setup()
    try:
        if action == "https-aus":
            system.run("tls-off")
            tls.clear_verified()
            _tls_cache["v"] = None
            return msg("HTTPS ist ausgeschaltet", "Die Box startet die Weboberfläche neu und ist "
                       "danach wieder unter http://auszugsbox.local erreichbar.",
                       links=[("http://auszugsbox.local/", "Zur Startseite")])
        if action == "assistent":
            system.run("setup-mode")
            logout_all()  # the wizard asks for the password again in the home network
            session.clear()
            return msg("Der Assistent startet", [
                "Öffnen Sie die Startseite der Box (http://auszugsbox.local) in Ihrem "
                "Heimnetz und melden Sie sich mit dem Passwort an."],
                big=True)
        if action == "ssh":
            cfg = base_cfg()
            cfg["admin"]["ssh_enabled"] = not cfg["admin"].get("ssh_enabled")
            config.save(cfg)
            system.run("apply")
            return redirect(url_for(".admin"))
        if action == "neustart":
            system.run("reboot")
            return msg("Die Box startet neu", "Das dauert etwa zwei Minuten.",
                       links=[("/", "Zur Startseite")])
    except (system.HelperError, OSError, ValueError):
        return msg("Das hat nicht geklappt", "Bitte versuchen Sie es noch einmal.",
                   links=[(url_for(".admin"), "Zurück")])
    abort(404)


def https_setup():
    f = {k: (request.form.get(k) or "").strip() for k in ("domain", "provider", "email")}
    f["domain"] = f["domain"].lower().rstrip(".")
    token = (request.form.get("token") or "").strip()
    errors = {}
    if not tls.valid_domain(f["domain"]):
        errors["domain"] = "Bitte den vollständigen Namen eingeben, zum Beispiel meier.dedyn.io."
    if f["provider"] not in tls.PROVIDERS:
        errors["provider"] = "Bitte einen Anbieter auswählen."
    if not tls.TOKEN_RE.fullmatch(token):
        errors["token"] = "Bitte den Zugangsschlüssel (Token) vom DNS-Anbieter einfügen."
    if not tls.EMAIL_RE.fullmatch(f["email"]):
        errors["email"] = "Bitte eine gültige E-Mail-Adresse angeben (Let's Encrypt verlangt sie)."
    if not errors:
        ok, error = system.tls_setup(f["domain"], f["provider"], f["email"], token)
        _tls_cache["v"] = None
        if ok:
            tls.clear_verified()
            return msg("Zertifikat erhalten", [
                f"Die Box hat ein Zertifikat für {f['domain']} von Let's Encrypt.",
                "In etwa einer Minute ist sie verschlüsselt erreichbar. Öffnen Sie dann die "
                "sichere Adresse. Sobald das einmal geklappt hat, nimmt die Box Passwörter und "
                "PINs nur noch verschlüsselt an.",
                "Klappt der Link nicht, blockiert oft der Router solche Namen "
                "(„DNS-Rebind-Schutz“, z. B. bei der FRITZ!Box): Tragen Sie den Namen dort als "
                "Ausnahme ein."],
                links=[(f"https://{f['domain']}/admin", "Sichere Adresse öffnen")], big=True)
        errors["token"] = error or "Das hat nicht geklappt."
    cfg = base_cfg()
    items = security.collect(cfg, hotspot_marker().exists())
    return render_template("admin.html", ssh=cfg["admin"].get("ssh_enabled"), items=items,
                           sec=security.overall(items), tls=tls_state(), providers=tls.PROVIDERS,
                           errors=errors, form=f), 400


# ---------- app ----------

def secret_key():
    path = paths.STATE_DIR / "flask.key"
    path.parent.mkdir(parents=True, exist_ok=True)
    try:
        key = path.read_bytes()
        if len(key) == 32:
            return key
        log.warning("flask.key has %d bytes, regenerating (sessions are reset)", len(key))
    except FileNotFoundError:
        pass
    # A power cut must not leave a short key behind: write a temp file, fsync, rename.
    tmp = path.with_name(f".flask.key.{os.getpid()}")
    fd = os.open(tmp, os.O_CREAT | os.O_TRUNC | os.O_WRONLY, 0o600)
    with os.fdopen(fd, "wb") as f:
        f.write(os.urandom(32))
        f.flush()
        os.fsync(f.fileno())
    try:
        os.link(tmp, path)          # first writer wins if two processes race on a fresh box
    except FileExistsError:
        if len(path.read_bytes()) != 32:
            os.replace(tmp, path)
    finally:
        tmp.unlink(missing_ok=True)
    dfd = os.open(path.parent, os.O_RDONLY)
    try:
        os.fsync(dfd)
    finally:
        os.close(dfd)
    return path.read_bytes()


def create_app():
    app = Flask(__name__)
    app.secret_key = secret_key()
    app.config.update(SESSION_COOKIE_HTTPONLY=True, SESSION_COOKIE_SAMESITE="Strict",
                      MAX_CONTENT_LENGTH=64 * 1024,
                      PERMANENT_SESSION_LIFETIME=4 * 60 * 60)
    app.session_interface = SessionInterface()
    app.lock = threading.RLock()
    app.wizards, app.last_prune, app.admins = {}, 0.0, {}
    app.fails = {"ip": {}, "global": deque()}
    app.register_blueprint(bp)
    prune_forever(app)
    return app
