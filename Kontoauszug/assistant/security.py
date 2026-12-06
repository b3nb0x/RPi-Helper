"""Security overview, read-only: the WLAN rating is computed when the password is entered
(the password itself is never stored), everything else is looked up live. No scans."""

import re
import subprocess
from datetime import UTC, datetime
from pathlib import Path

ORDER = {"ok": 0, "info": 0, "note": 0, "warn": 1, "bad": 2}  # "note" = shown, not rated


def wifi_type(security):
    """From the SECURITY column of the scan. None (SSID typed by hand): the helper only
    writes WPA2 profiles, so assume that."""
    if security is None:
        return "wpa2"
    s = security.upper()
    if "WPA2" in s:
        return "wpa2"  # also WPA2/WPA3 mixed mode
    if "WPA3" in s:
        return "wpa3"
    return "alt" if "WPA" in s or "WEP" in s else "offen"


def psk_strength(psk):
    if re.fullmatch(r"[0-9A-Fa-f]{64}", psk):
        return "gut"
    classes = sum(bool(re.search(p, psk)) for p in ("[a-z]", "[A-Z]", "[0-9]", r"[^A-Za-z0-9]"))
    if len(psk) >= 20 or (len(psk) >= 12 and classes >= 3):
        return "gut"
    return "mittel" if len(psk) >= 8 else "schwach"


def _run(*args):
    try:
        r = subprocess.run(args, capture_output=True, text=True, timeout=5)
    except (OSError, subprocess.TimeoutExpired):
        return None
    return r.stdout if r.returncode == 0 or args[0] == "systemctl" else None


def _connection():
    out = _run("nmcli", "-t", "-f", "TYPE,STATE", "device")
    up = {ln.split(":")[0] for ln in (out or "").splitlines() if ln.endswith(":connected")}
    return "Per Kabel" if "ethernet" in up else "Per WLAN" if "wifi" in up else None


def _devices():
    out = _run("ip", "-4", "neigh")
    return None if out is None else sum(
        bool(re.search(r"\b(REACHABLE|STALE)\b", ln)) for ln in out.splitlines())


SYS_NET = Path("/sys/class/net")


def has_wifi_device():
    """Any Wi-Fi card at all? A cable-only PC/VM has nothing to fall back to."""
    return any(SYS_NET.glob("*/wireless"))


def _item(key, level, label, text, todo=""):
    return {"key": key, "level": level, "label": label, "text": text, "todo": todo}


def _wifi_items(net):
    if not net.get("wifi") and not has_wifi_device():
        return [_item("wifi", "info", "WLAN-Rückfall", "Kein WLAN-Gerät, nur Kabel")]
    if net.get("wifi") == "none":
        return [_item("wifi", "warn", "WLAN-Rückfall", "Kein WLAN-Rückfall",
                      "Fehlt das Kabel, kann die Box nichts drucken. Im Bereich für "
                      "Vertrauenspersonen können Sie ein WLAN eintragen.")]
    if net.get("wifi") != "ok":
        return []
    t, p = net.get("wifi_type"), net.get("wifi_psk")
    items = [
        _item("wifi_type", "ok", "WLAN-Verschlüsselung", "Modern (WPA3)" if t == "wpa3"
              else "Gut (WPA2)") if t in ("wpa2", "wpa3") else
        _item("wifi_type", "bad", "WLAN-Verschlüsselung", "Veraltet oder keine",
              "Stellen Sie Ihren Router auf WPA2 oder WPA3 um und tragen Sie das WLAN neu ein.")]
    items.append({
        "gut": _item("wifi_psk", "ok", "WLAN-Passwort", "Stark"),
        "mittel": _item("wifi_psk", "warn", "WLAN-Passwort", "Mittel",
                        "Ein längeres WLAN-Passwort am Router wäre sicherer."),
    }.get(p) or _item("wifi_psk", "bad", "WLAN-Passwort", "Schwach",
                      "Wählen Sie am Router ein längeres WLAN-Passwort "
                      "(mindestens 12 Zeichen) und tragen Sie das WLAN neu ein."))
    return items


def collect(cfg, hotspot, full=True):
    """List of items {key, level (ok|warn|bad|info|note), label, text, todo}.
    full=False skips the info-only live facts (connection, devices): enough for overall()."""
    conn, devices = (_connection(), _devices()) if full else (None, None)
    uri = (cfg.get("printer") or {}).get("uri") or ""
    ssh = (cfg.get("admin") or {}).get("ssh_enabled")
    fw = (_run("systemctl", "is-active", "nftables") or "").strip() == "active"
    items = [_item("connection", "info", "Verbindung jetzt", conn or "Unbekannt")] if full else []
    items += _wifi_items(cfg.get("network") or {})
    items += [
        _item("firewall", "ok", "Firewall", "An") if fw else
        _item("firewall", "bad", "Firewall", "Aus oder nicht erkennbar",
              "Bitte eine Fachperson fragen."),
        _item("ssh", "warn", "Fernzugang (SSH)", "Eingeschaltet",
              "Schalten Sie ihn im Bereich für Vertrauenspersonen aus, wenn er "
              "nicht gebraucht wird.") if ssh else
        _item("ssh", "ok", "Fernzugang (SSH)", "Ausgeschaltet"),
        _item("hotspot", "warn", "Offenes Einrichtungs-WLAN", "Ist gerade an",
              "Schließen Sie die Einrichtung ab oder starten Sie die Box neu.") if hotspot
        else _item("hotspot", "ok", "Offenes Einrichtungs-WLAN", "Aus"),
    ]
    if uri.startswith("ipps://") or uri.startswith(("hp:/usb", "usb:")):
        items.append(_item("printer", "ok", "Drucker", "Verschlüsselt oder per USB"))
    else:
        items.append(_item("printer", "warn", "Drucker", "Im Heimnetz unverschlüsselt",
                           "Ein Drucker mit verschlüsselter Verbindung (ipps) ist sicherer."))
    items += [
        _item("bank", "ok", "Verbindung zur Bank", "Immer verschlüsselt (TLS)"),
        _web_item(),
    ]
    if full:
        items.append(_item("devices", "info", "Geräte im Netz",
                           "Unbekannt" if devices is None else
                           f"{devices} Gerät{'e' if devices != 1 else ''} zuletzt gesehen"))
    return items


def _web_item():
    from common import tls
    st = tls.status()
    if st["domain"] and not st["active"] and not st["eingerichtet"]:
        return _item("web", "note", "Diese Weboberfläche", "Im Heimnetz unverschlüsselt (HTTP)",
                     "Die Einrichtung von HTTPS hat nicht geklappt"
                     + (f" ({st['last_error']})" if st["last_error"] else "")
                     + ". Unten erneut versuchen oder HTTPS ausschalten.")
    if st["domain"] and not st["active"]:
        # set up, but expired or wrong: forms are accepted over HTTP again, so say so loudly
        return _item("web", "bad", "Diese Weboberfläche", "HTTPS eingerichtet, aber Zertifikat "
                     "ungültig oder abgelaufen – Verbindung wieder unverschlüsselt",
                     "Die Erneuerung klappt nicht"
                     + (f" ({st['last_error']})" if st["last_error"] else "")
                     + ". Bitte eine Fachperson fragen.")
    down = tls.down_reason() if st["active"] else ""
    if st["active"] and not down and not tls.https_listening():
        down = "nginx lauscht nicht auf Port 443"
    if down:
        return _item("web", "bad", "Diese Weboberfläche", "HTTPS startet nicht – Verbindung "
                     "unverschlüsselt", f"Fehler: {down}. Bitte eine Fachperson fragen.")
    if st["active"] and st["verified"]:
        until = st["not_after"].strftime("%d.%m.%Y")
        if st["days_left"] < tls.WARN_DAYS:
            return _item("web", "bad" if st["days_left"] < 3 else "warn", "Diese Weboberfläche",
                         f"Zertifikat läuft am {until} ab",
                         "Die automatische Erneuerung klappt nicht"
                         + (f" ({st['last_error']})" if st["last_error"] else "")
                         + ". Bitte eine Fachperson fragen.")
        if st["checked"] is None or (datetime.now(UTC) - st["checked"]).days >= tls.STALE_DAYS:
            return _item("web", "warn", "Diese Weboberfläche",
                         f"Verschlüsselt, Zertifikat bis {until}, aber seit Tagen nicht geprüft",
                         "Die tägliche Erneuerung (auszugsdruck-tls.timer) läuft nicht. "
                         "Bitte eine Fachperson fragen.")
        return _item("web", "ok", "Diese Weboberfläche",
                     f"Verschlüsselt (HTTPS, https://{st['domain']}, Zertifikat bis {until})")
    if st["active"]:
        return _item("web", "warn", "Diese Weboberfläche",
                     "Zertifikat vorhanden, noch nicht benutzt",
                     f"Öffnen Sie einmal https://{st['domain']} – danach ist nur noch die "
                     "verschlüsselte Verbindung erlaubt.")
    return _item("web", "note", "Diese Weboberfläche", "Im Heimnetz unverschlüsselt (HTTP)",
                 "Richten Sie HTTPS mit einem kostenlosen Let's-Encrypt-Zertifikat ein (unten). "
                 "Bis dahin PIN nur im vertrauenswürdigen Netz eingeben.")


def overall(items):
    worst = max(ORDER[i["level"]] for i in items)
    return ("gut", "mittel", "schwach")[worst]
