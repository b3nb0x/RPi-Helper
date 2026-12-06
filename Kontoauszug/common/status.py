import json
from datetime import datetime, timedelta

from common import atomic, paths

MESSAGES = {
    "ok": "Alles gut",
    "no_wifi": "WLAN fehlt",
    "bank_unreachable": "Bank nicht erreichbar",
    "tan_required": "Neue TAN nötig – bitte Vertrauensperson fragen",
    "no_printer": "Kein Drucker gefunden",
    "setup": "Einrichtung nötig",
}
COMPONENTS = ("network", "sync", "printer")
WORST_FIRST = ("setup", "no_wifi", "bank_unreachable", "tan_required", "no_printer", "ok")
# Mon..Fri schedule: Friday to Monday is 72 h. Older than this, a stored "ok" no longer means
# that statements are being fetched (sync hangs, unit failed, timer gone).
SYNC_MAX_AGE = timedelta(hours=96)


def _stale(doc):
    try:
        updated = datetime.fromisoformat(doc["updated"])
    except (KeyError, TypeError, ValueError):
        return True
    return datetime.now().astimezone() - updated > SYNC_MAX_AGE


def write(component, state, message=None, detail=None):
    if component not in COMPONENTS or state not in MESSAGES:
        raise ValueError(f"bad component/state: {component!r}/{state!r}")
    doc = {
        "state": state,
        "message": message or MESSAGES[state],
        "updated": datetime.now().astimezone().isoformat(timespec="seconds"),
        "detail": detail or {},
    }
    atomic.write(paths.STATUS_DIR / f"{component}.json", json.dumps(doc).encode(), 0o644)


def overall():
    if not paths.CONFIG.exists():
        return "setup"
    states = set()
    for c in COMPONENTS:
        try:
            doc = json.loads((paths.STATUS_DIR / f"{c}.json").read_text())
            state = doc["state"]
            if c == "sync" and state == "ok" and _stale(doc):
                state = "bank_unreachable"
            states.add(state)
        except FileNotFoundError:
            pass
        except (ValueError, KeyError, TypeError):
            states.add("bank_unreachable" if c == "sync" else "no_printer" if c == "printer"
                       else "no_wifi")  # unreadable status counts as that component failing
    return next((s for s in WORST_FIRST if s in states), "ok")
