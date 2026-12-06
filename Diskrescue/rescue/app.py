"""Web page on port 80: disks, choice of "defekt" (one or more) and "Ziel", start/stop."""
# SPDX-License-Identifier: Apache-2.0
import hmac
import ipaddress
import os
import secrets
import threading
import time
from urllib.parse import urlsplit

from flask import Flask, abort, flash, jsonify, redirect, render_template, request, session, url_for

from . import disks, system

PHASES = {
    "idle": "Bereit",
    "preparing": "Wird vorbereitet",
    "imaging": "Schritt 1 von 3: Platte wird Stück für Stück kopiert",
    "mounting": "Schritt 2 von 3: Dateien werden gesucht",
    "scanning": "Schritt 2 von 3: Verlorene Partition wird gesucht (kann Stunden dauern)",
    "assembling": "Schritt 2 von 3: RAID-Verbund wird aus den Kopien zusammengesetzt",
    "repairing": "Schritt 2 von 3: Beschädigtes Inhaltsverzeichnis wird auf einer Kopie repariert",
    "copying": "Schritt 3 von 3: Dateien werden auf die Zielplatte kopiert",
    "carving": "Schritt 3 von 3: Einzelne Dateien werden aus den Resten gesucht",
    "undeleting": "Gelöschte Dateien mit Namen werden gesucht",
    "incomplete": "Kopie fertig, aber der RAID-Verbund lässt sich so noch nicht öffnen",
    "done": "Fertig",
    "failed": "Fehler",
    "stopped": "Angehalten",
    "interrupted": "Unterbrochen. Mit „Weitermachen“ geht es dort weiter, wo es aufgehört hat.",
}

app = Flask(__name__)
app.secret_key = os.environ.get("DISKRESCUE_SECRET") or secrets.token_hex(32)
app.config.update(SESSION_COOKIE_HTTPONLY=True, SESSION_COOKIE_SAMESITE="Strict")

# The box has no password (it is meant to be plugged in and used). So the first browser that
# acts owns it: everyone else on the LAN - curl included - may look, but not start, stop or
# format. The claim lives in memory: rebooting the box (physical presence) releases it, and
# so does CLAIM_IDLE without activity, but never while a rescue is running.
CLAIM: dict = {}
CLAIM_IDLE = 30 * 60
_claim_lock = threading.Lock()
BUSY_ELSEWHERE = ("Die Box wird gerade von einem anderen Gerät bedient. Dort weitermachen, "
                  "oder die Box neu starten (Netzteil kurz ziehen); eine laufende Rettung macht "
                  "danach mit „Weitermachen“ weiter.")


def _mine() -> bool:
    tok = session.get("claim")
    return bool(CLAIM) and isinstance(tok, str) and hmac.compare_digest(tok, CLAIM["token"])


def claim() -> bool:
    """Claim the box for this browser, or refresh its claim. False: someone else has it."""
    with _claim_lock:
        now = time.monotonic()
        if _mine():
            CLAIM["seen"] = now
            return True
        if CLAIM and (now - CLAIM["seen"] < CLAIM_IDLE or system.job_active()):
            return False
        CLAIM.clear()
        CLAIM.update(token=secrets.token_urlsafe(24), seen=now)
        session["claim"] = CLAIM["token"]
        return True


def gb(n: int) -> str:
    """Sizes as on the disk's box: 1.000 GB, 4.2 GB, 3 MB."""
    if n >= 10**10:
        return f"{n / 1000**3:,.0f} GB".replace(",", ".")
    if n >= 10**9:
        return f"{n / 1000**3:.1f} GB"
    return f"{n / 1000**2:.0f} MB"


app.jinja_env.filters["gb"] = gb


def phase_text(state: dict) -> str:
    text = PHASES.get(state.get("phase", "idle"), state.get("phase", ""))
    if state.get("phase") == "imaging" and state.get("members", 1) > 1:
        text += f" (Platte {state.get('member')} von {state['members']})"
    return text


def _hostname(netloc: str) -> str:
    return (urlsplit("//" + netloc).hostname or "").lower()


@app.before_request
def same_origin():
    """Host: diskrescue.local or an IP (no DNS rebinding). POST: Origin/Referer from here."""
    host = _hostname(request.host)
    if host not in ("diskrescue.local", "diskrescue", "localhost"):
        try:
            ipaddress.ip_address(host)
        except ValueError:
            abort(400)
    if request.method == "POST":
        sender = request.headers.get("Origin") or request.headers.get("Referer") or ""
        if _hostname(urlsplit(sender).netloc) != host:
            abort(403)
        if not claim():
            return render_template("besetzt.html", message=BUSY_ELSEWHERE), 403
    return None


@app.after_request
def security_headers(resp):
    resp.headers.setdefault("X-Frame-Options", "DENY")
    resp.headers.setdefault("X-Content-Type-Options", "nosniff")
    resp.headers.setdefault("Referrer-Policy", "no-referrer")
    resp.headers.setdefault("Content-Security-Policy",
                            "default-src 'self'; img-src 'self' data:; style-src 'self' "
                            "'unsafe-inline'; script-src 'self'; "
                            "frame-ancestors 'none'; form-action 'self'; base-uri 'none'")
    return resp


def _by_id_name(all_disks: list[dict], disk_id: str | None) -> dict | None:
    """The choice stores /dev/disk/by-id names: sdX can swap after a replug or reboot."""
    if not disk_id:
        return None
    return next((d for d in all_disks if d["id"] == disk_id), None)


def _by_id(name: str | None) -> str:
    return f"/dev/disk/by-id/{name}"


def _chosen(all_disks: list[dict] | None = None) -> tuple[list, dict | None, dict]:
    """(source disks, target disk, saved choice); a source not attached is None."""
    all_disks = system.list_disks() if all_disks is None else all_disks
    choice = system.load_choice()
    srcs = [_by_id_name(all_disks, i) for i in choice.get("src", [])]
    return srcs, _by_id_name(all_disks, choice.get("dst")), choice


@app.get("/")
def index():
    all_disks = system.list_disks()
    for d in all_disks:
        d["smart"] = system.smart(d)
        d["target"] = disks.target_partition(d)
    srcs, dst, choice = _chosen(all_disks)
    state = system.job_state()
    former = system.former_sources()
    return render_template(
        "index.html",
        disks=all_disks,
        choice=choice,
        srcs=[s for s in srcs if s],
        dst=dst,
        errors=disks.check_sources(srcs, dst, former),
        former=former,
        hints=disks.raid_hints(srcs, all_disks),
        groups=disks.raid_groups(all_disks),
        state=state,
        phase_text=phase_text(state),
        active=system.job_active(),
        power=system.power_warning(),
        elsewhere=bool(CLAIM) and not _mine(),
    )


@app.post("/auswahl")
def choose():
    if system.job_active():
        flash("Während eine Rettung läuft, kann die Auswahl nicht geändert werden.")
        return redirect(url_for("index"))
    names = {d["id"] for d in system.list_disks() if not d["boot"] and d["id"]}
    # "Alle als defekt markieren" adds a RAID group to whatever is ticked
    srcs = list(dict.fromkeys(request.form.getlist("src") + request.form.get("raid", "").split()))
    dst = request.form.get("dst") or ""
    retries = request.form.get("retries", "1")
    if not srcs or not set(srcs) <= names or retries not in ("0", "1", "3"):
        flash("Bitte mindestens eine defekte Platte auswählen.")
    elif dst and dst not in names:
        flash("Bitte eine Zielplatte auswählen.")
    elif dst in srcs:
        flash("Defekte Platte und Zielplatte müssen verschiedene Platten sein.")
    elif len(srcs) > disks.MAX_SOURCES or len(set(srcs)) != len(srcs):
        flash(f"Bitte höchstens {disks.MAX_SOURCES} verschiedene defekte Platten wählen.")
    else:
        system.save_choice({"src": srcs, "dst": dst, "retries": retries})
    return redirect(url_for("index"))


@app.post("/start")
def start():
    srcs, dst, choice = _chosen()
    mode = request.form.get("mode", "auto")
    if mode not in ("auto", "carve", "deleted"):
        abort(400)
    errors = disks.check_sources(srcs, dst, system.former_sources())
    if errors:
        flash(errors[0])
        return redirect(url_for("index"))
    try:
        system.helper("start", mode, _by_id(dst["id"]), choice.get("retries", "1"),
                      *(_by_id(s["id"]) for s in srcs))
    except system.HelperError as e:
        flash(f"Konnte nicht starten: {e}")
    return redirect(url_for("index"))


@app.post("/stop")
def stop():
    try:
        system.helper("stop")
    except system.HelperError as e:
        flash(f"Konnte nicht anhalten: {e}")
    return redirect(url_for("index"))


@app.post("/formatieren")
def format_target():
    srcs, dst, _ = _chosen()
    if dst is None or dst["boot"] or not dst["id"] or dst in srcs:
        flash("Bitte zuerst eine Zielplatte auswählen.")
    elif request.form.get("confirm", "").strip().upper() != "FORMATIEREN":
        flash("Zur Sicherheit bitte das Wort FORMATIEREN eintippen.")
    elif request.form.get("size") != str(dst["size"]):
        flash("Die Platte hat sich geändert. Bitte die Seite neu laden.")
    else:
        try:
            system.helper("format", _by_id(dst["id"]), str(dst["size"]), timeout=600)
            flash("Die Zielplatte ist jetzt bereit.")
        except system.HelperError as e:
            flash(f"Formatieren fehlgeschlagen: {e}")
    return redirect(url_for("index"))


@app.post("/auswerfen")
def eject():
    try:
        system.helper("eject")
        flash("Sie können die Platten jetzt abziehen.")
    except system.HelperError as e:
        flash(f"Auswerfen nicht möglich: {e}")
    return redirect(url_for("index"))


@app.post("/ausschalten")
def poweroff():
    try:
        system.helper("poweroff")
    except system.HelperError as e:
        flash(f"Ausschalten nicht möglich: {e}")
        return redirect(url_for("index"))
    return render_template("aus.html")


@app.get("/status")
def status():
    state = system.job_state()
    state["text"] = phase_text(state)
    state["active"] = system.job_active()
    return jsonify(state)
