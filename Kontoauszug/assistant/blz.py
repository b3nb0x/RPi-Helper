"""Resolve an IBAN or BLZ to the bank's FinTS data from data/blz.csv (generated at image build)."""

import csv
import os
import re
from pathlib import Path

from common.config import validate_fints_url

DEFAULT_CSV = Path(__file__).parent / "data" / "blz.csv"


class BlzError(ValueError):
    """Message is meant for the user."""


def _csv_path():
    return Path(os.environ.get("AUSZUGSDRUCK_BLZ_CSV") or DEFAULT_CSV)


def iban_ok(iban):
    """ISO 13616: move country+check digits to the end, letters -> 10..35, mod 97 == 1."""
    moved = iban[4:] + iban[:4]
    return int("".join(str(int(c, 36)) for c in moved)) % 97 == 1


def to_blz(text):
    s = re.sub(r"\s+", "", text or "").upper()
    if re.fullmatch(r"\d{8}", s):
        return s
    if re.fullmatch(r"DE\d{20}", s):
        if not iban_ok(s):
            raise BlzError("Diese IBAN stimmt nicht. Bitte prüfen Sie jede Ziffer.")
        return s[4:12]
    if s.startswith("DE"):
        raise BlzError("Eine deutsche IBAN hat 22 Zeichen: DE und 20 Ziffern.")
    raise BlzError("Bitte geben Sie Ihre IBAN (beginnt mit DE) oder Ihre Bankleitzahl "
                   "(8 Ziffern) ein.")


def _url_ok(url):
    try:
        validate_fints_url((url or "").strip())
        return True
    except ValueError:
        return False


def resolve(text):
    """Returns {blz, name, bic, fints_url} or raises BlzError."""
    blz = to_blz(text)
    try:
        with open(_csv_path(), newline="", encoding="utf-8") as f:
            rows = [r for r in csv.DictReader(f, delimiter=";") if r.get("blz") == blz]
    except FileNotFoundError:
        raise BlzError("Das Bankverzeichnis fehlt auf der Box. Bitte Vertrauensperson "
                       "fragen.") from None
    if not rows:
        raise BlzError("Diese Bankleitzahl kennen wir nicht. Bitte prüfen Sie die Eingabe.")
    # the Bundesbank file lists branches too; any row with a FinTS URL will do
    row = next((r for r in rows if _url_ok(r.get("fints_url"))), None)
    if row is None:
        raise BlzError("Ihre Bank erlaubt keinen automatischen Abruf von Kontoauszügen. "
                       "Die Box kann mit dieser Bank leider nicht arbeiten.")
    return {k: (row.get(k) or "").strip() for k in ("blz", "name", "bic", "fints_url")}
