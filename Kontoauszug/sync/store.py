import hashlib
import os
import sqlite3
from contextlib import closing
from datetime import datetime

from common import paths


def statement_id(iban, year, number):
    return hashlib.sha256(f"{iban}|{year}|{number}".encode()).hexdigest()


def _connect():
    paths.STATE_DB.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(paths.STATE_DB)
    conn.execute(
        "CREATE TABLE IF NOT EXISTS processed (id TEXT PRIMARY KEY, account, kind, period,"
        " fetched_at, printed_at)"
    )
    os.chmod(paths.STATE_DB, 0o640)
    return conn


def _now():
    return datetime.now().astimezone().isoformat(timespec="seconds")


def is_processed(id):
    with closing(_connect()) as conn:
        return conn.execute("SELECT 1 FROM processed WHERE id=?", (id,)).fetchone() is not None


def has_account(iban):
    with closing(_connect()) as conn:
        row = conn.execute("SELECT 1 FROM processed WHERE account=?", (iban,)).fetchone()
        return row is not None


def mark_fetched(id, account, period):
    with closing(_connect()) as conn, conn:
        conn.execute(
            "INSERT OR IGNORE INTO processed (id, account, kind, period, fetched_at)"
            " VALUES (?, ?, 'statement', ?, ?)",
            (id, account, period, _now()),
        )


def mark_printed(id):
    with closing(_connect()) as conn, conn:
        conn.execute("UPDATE processed SET printed_at=? WHERE id=?", (_now(), id))
