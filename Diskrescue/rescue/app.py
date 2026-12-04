"""Web page on port 80: disks, choice of "defekt" and "Ziel", start/stop, progress."""
# SPDX-License-Identifier: Apache-2.0
import ipaddress
import os
import secrets
from urllib.parse import urlsplit

from flask import Flask, abort, flash, jsonify, redirect, render_template, request, url_for

from . import disks, system

PHASES = {
    "idle": "Bereit",
    "preparing": "Wird vorbereitet",
    "imaging": "Schritt 1 von 3: Platte wird Stück für Stück kopiert",
    "mounting": "Schritt 2 von 3: Dateien werden gesucht",
    "scanning": "Schritt 2 von 3: Verlorene Partition wird gesucht (kann Stunden dauern)",
    "copying": "Schritt 3 von 3: Dateien werden auf die Zielplatte kopiert",
    "carving": "Schritt 3 von 3: Einzelne Dateien werden aus den Resten gesucht",
    "done": "Fertig",
    "failed": "Fehler",
    "stopped": "Angehalten",
    "interrupted": "Unterbrochen. Mit „Weitermachen“ geht es dort weiter, wo es aufgehört hat.",
}

app = Flask(__name__)
app.secret_key = os.environ.get("DISKRESCUE_SECRET") or secrets.token_hex(32)


def gb(n: int) -> str:
    """Sizes as on the disk's box: 1.000 GB, 4.2 GB, 3 MB."""
    if n >= 10**10:
        return f"{n / 1000**3:,.0f} GB".replace(",", ".")
    if n >= 10**9:
        return f"{n / 1000**3:.1f} GB"
    return f"{n / 1000**2:.0f} MB"


app.jinja_env.filters["gb"] = gb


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


def _by_id_name(all_disks: list[dict], disk_id: str | None) -> dict | None:
    """The choice stores /dev/disk/by-id names: sdX can swap after a replug or reboot."""
    if not disk_id:
        return None
    return next((d for d in all_disks if d["id"] == disk_id), None)


def _by_id(name: str | None) -> str:
    return f"/dev/disk/by-id/{name}"


@app.get("/")
def index():
    all_disks = system.list_disks()
    for d in all_disks:
        d["smart"] = system.smart(d)
        d["target"] = disks.target_partition(d)
    choice = system.load_choice()
    src, dst = _by_id_name(all_disks, choice.get("src")), _by_id_name(all_disks, choice.get("dst"))
    state = system.job_state()
    return render_template(
        "index.html",
        disks=all_disks,
        choice=choice,
        src=src,
        dst=dst,
        errors=disks.check_pair(src, dst),
        state=state,
        phase_text=PHASES.get(state.get("phase", "idle"), state.get("phase")),
        active=system.job_active(),
        power=system.power_warning(),
    )


@app.post("/auswahl")
def choose():
    if system.job_active():
        flash("Während eine Rettung läuft, kann die Auswahl nicht geändert werden.")
        return redirect(url_for("index"))
    names = {d["id"] for d in system.list_disks() if not d["boot"] and d["id"]}
    src, dst = request.form.get("src"), request.form.get("dst")
    retries = request.form.get("retries", "1")
    if src not in names or dst not in names or retries not in ("0", "1", "3"):
        flash("Bitte eine defekte Platte und eine Zielplatte auswählen.")
    elif src == dst:
        flash("Defekte Platte und Zielplatte müssen verschiedene Platten sein.")
    else:
        system.save_choice({"src": src, "dst": dst, "retries": retries})
    return redirect(url_for("index"))


def _pair() -> tuple[dict | None, dict | None, dict]:
    all_disks = system.list_disks()
    choice = system.load_choice()
    src = _by_id_name(all_disks, choice.get("src"))
    return src, _by_id_name(all_disks, choice.get("dst")), choice


@app.post("/start")
def start():
    src, dst, choice = _pair()
    mode = request.form.get("mode", "auto")
    errors = disks.check_pair(src, dst)
    if mode not in ("auto", "carve"):
        abort(400)
    if errors:
        flash(errors[0])
        return redirect(url_for("index"))
    try:
        system.helper("start", mode, _by_id(src["id"]), _by_id(dst["id"]),
                      choice.get("retries", "1"))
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
    _, dst, _ = _pair()
    if dst is None or dst["boot"] or not dst["id"]:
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
    state["text"] = PHASES.get(state.get("phase", "idle"), state.get("phase"))
    state["active"] = system.job_active()
    return jsonify(state)
