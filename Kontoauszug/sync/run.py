"""Unattended statement fetch: python -m sync.run. Exit 0 ok, 1 bank problem, 2 TAN needed."""

import logging
import socket
import sys
from datetime import datetime
from urllib.parse import urlparse

import requests
from fints.client import NeedRetryResponse
from fints.exceptions import (
    FinTSClientError,
    FinTSClientPINError,
    FinTSClientTemporaryAuthError,
    FinTSConnectionError,
    FinTSDialogInitError,
    FinTSError,
    FinTSSCARequiredError,
    FinTSUnsupportedOperation,
)
from fints.formals import StatementFormat

from common import atomic, config, paths, status
from common import secrets as secrets_store
from common.logsafe import setup_logging
from sync import fints_client, lock, store

log = logging.getLogger("sync")
# Banks list 12-24 months of statements; the first run must not print them all. Only the newest
# FIRST_RUN_STATEMENTS per account are fetched, older ones are just marked as processed.
FIRST_RUN_STATEMENTS = 2
NO_STATEMENTS = "Ihre Bank bietet keine elektronischen Kontoauszüge an"


AUTH_FAILED = "Zugangsdaten prüfen – bitte Vertrauensperson fragen"
PER_STATEMENT_TAN = (
    "Ihre Bank verlangt für jeden Kontoauszug eine TAN. Automatischer Abruf ist so nicht möglich."
)


class TanRequired(Exception):
    def __init__(self, per_statement=False):
        self.per_statement = per_statement


def _result(value, per_statement=False):
    # Unattended: nobody can enter a TAN, so any challenge ends the run.
    if isinstance(value, NeedRetryResponse):
        raise TanRequired(per_statement)
    return value


def _fetch_account(client, account, queue):
    new = skipped = 0
    # HKEKA needs a year; if the bank omits it, guess the current one.
    statements = _result(client.get_statements(account)) or []
    listed = [(st, st.year or datetime.now().year) for st in statements
              if st.collection_possible is not False]
    old = set()
    if listed and not store.has_account(account.iban):
        listed.sort(key=lambda x: (x[1], x[0].statement_number))
        for st, year in listed[:-FIRST_RUN_STATEMENTS]:
            sid = store.statement_id(account.iban, year, st.statement_number)
            store.mark_fetched(sid, account.iban, f"{year}-{st.statement_number:03d}")
            old.add(sid)
    for st, year in listed:
        number = st.statement_number
        sid = store.statement_id(account.iban, year, number)
        if sid in old:
            continue
        if store.is_processed(sid):
            continue
        try:
            hieka = _result(client.get_statement(account, number, year, StatementFormat.PDF), True)
        except FinTSClientError:
            if st.year is not None:
                raise
            hieka = None
        if not hieka or not hieka.data:
            log.warning("statement %s/%s not fetched", year, number)
            skipped += st.year is None
            continue
        try:
            year = hieka.statement_year or year
        except AttributeError:  # not every HIEKA version carries the year
            pass
        name = f"{year}-{number:03d}_{sid[:12]}.pdf"
        # atomic.write uses a temp name without .pdf, so the print unit never sees half files
        atomic.write(queue / name, hieka.data, 0o640)
        store.mark_fetched(sid, account.iban, f"{year}-{number:03d}")
        new += 1
    return new, skipped


def sync(client, cfg):
    wanted = cfg["bank"].get("accounts") or []
    new = skipped = 0
    login_tan = False
    try:
        with client:
            login_tan = bool(client.init_tan_response)
            if not login_tan:
                for account in _result(client.get_sepa_accounts()):
                    if not wanted or account.iban in wanted:
                        n, s = _fetch_account(client, account, paths.QUEUE)
                        new, skipped = new + n, skipped + s
    except FinTSError:
        if not login_tan:  # ending a dialog that waits for a TAN may fail; that is fine
            raise
    if login_tan:
        raise TanRequired
    return new, skipped


def _fail(state, message, detail=None):
    status.write("sync", state, message, detail)
    return 1


def _online(cfg):
    """Bank host name resolves = the box has a network. shortcut: DNS-only check, enough
    to tell "WLAN fehlt" from "Bank nicht erreichbar"."""
    try:
        socket.getaddrinfo(urlparse(cfg["bank"]["fints_url"]).hostname, 443)
        return True
    except (OSError, KeyError, TypeError, UnicodeError):
        return False


def _run():
    if fints_client.auth_marker().exists():
        log.error("login failed earlier; not retrying until the assistant clears it")
        return 1
    try:
        cfg = config.load()
        secrets = secrets_store.load()
    except (FileNotFoundError, secrets_store.SecretsError) as e:
        log.error("%s", type(e).__name__)
        return _fail("setup", None)
    try:
        client = fints_client.make_client(cfg, secrets)
        if not client.get_tan_mechanisms():
            client.fetch_tan_mechanisms()
            fints_client.select_tan(client, cfg)
        new, skipped = sync(client, cfg)
        fints_client.persist(client, secrets)
    except TanRequired as e:
        if e.per_statement:
            status.write("sync", "tan_required", PER_STATEMENT_TAN, {"reason": "per_statement_tan"})
        else:
            status.write("sync", "tan_required")
            fints_client.persist(client, secrets)
        return 2
    except FinTSSCARequiredError:
        status.write("sync", "tan_required")
        return 2
    except fints_client.ConfigError as e:
        log.error("%s", e)
        return _fail("bank_unreachable", "Produkt-ID fehlt", {"error": str(e)})
    except (FinTSClientPINError, FinTSClientTemporaryAuthError, FinTSDialogInitError) as e:
        # Never retry a rejected login unattended: repeated wrong PINs lock the account.
        log.error("login rejected: %s", type(e).__name__)
        fints_client.auth_marker().parent.mkdir(parents=True, exist_ok=True)
        fints_client.auth_marker().touch()
        return _fail("setup", AUTH_FAILED)
    except FinTSUnsupportedOperation as e:
        log.error("statements not supported: %s", e)
        return _fail("bank_unreachable", NO_STATEMENTS, {"error": str(e)})
    except (FinTSConnectionError, requests.RequestException, OSError, FinTSError) as e:
        log.error("bank error: %s: %s", type(e).__name__, e)
        if not _online(cfg):
            status.write("network", "no_wifi")
        return _fail("bank_unreachable", None, {"error": type(e).__name__})
    except Exception as e:  # last resort: never crash without a status
        log.error("unexpected error: %s", type(e).__name__)
        return _fail("bank_unreachable", None, {"error": type(e).__name__})
    detail = {"last_sync": datetime.now().astimezone().isoformat(timespec="seconds"),
              "new_statements": new}
    if skipped:
        detail["skipped_no_year"] = skipped
    status.write("network", "ok")
    status.write("sync", "ok", detail=detail)
    log.info("sync ok, %d new statements", new)
    return 0


BUSY = 3  # another bank dialog holds the lock: nothing was fetched (not a failure, not "ok")


def main(wait=0):
    setup_logging("sync")
    try:
        with lock.locked(wait):
            return _run()
    except lock.Busy:
        log.info("another bank dialog is running, skipping")
        return BUSY


if __name__ == "__main__":
    sys.exit(main())
