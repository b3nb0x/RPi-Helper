import json
import logging
from datetime import datetime
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import pytest
import requests
from fints.client import NeedTANResponse
from fints.exceptions import (
    FinTSClientError,
    FinTSClientPINError,
    FinTSClientTemporaryAuthError,
    FinTSConnectionError,
    FinTSDialogInitError,
    FinTSUnsupportedOperation,
)
from fints.formals import StatementFormat

from common import config, paths
from common import secrets as secrets_store
from sync import fints_client, run, store

IBAN = "DE89370400440532013000"


def _cfg(**bank):
    return {"version": 1, "bank": {"blz": "12345678", "fints_url": "https://x.example",
                                   "product_id": "P", "accounts": [], "tan_mechanism": "912",
                                   **bank},
            "sync": {"schedule": "*-*-* 08:30:00"}, "printer": {"driver": "everywhere"},
            "admin": {"ssh_enabled": False}, "reset_button": {"gpio": 17}}


@pytest.fixture
def setup(monkeypatch):
    secrets_store.save({"user_id": "u", "pin": "123456", "customer_id": "", "fints_state": None})
    config.save(_cfg())


def _client(statements=((1, 2026),), accounts=(IBAN,), pdf=b"%PDF-1"):
    c = MagicMock()
    c.__exit__.return_value = False
    c.init_tan_response = None
    c.deconstruct.return_value = b"state"
    c.get_sepa_accounts.return_value = [SimpleNamespace(iban=i) for i in accounts]
    c.get_statements.return_value = [
        SimpleNamespace(statement_number=n, year=y, collection_possible=True) for n, y in statements
    ]
    c.get_statement.return_value = SimpleNamespace(data=pdf)
    return c


def _run(client):
    with patch.object(fints_client, "make_client", return_value=client):
        return run.main()


def _status():
    return json.loads((paths.STATUS_DIR / "sync.json").read_text())


def test_success_writes_pdf_marks_and_status(setup):
    c = _client(statements=((1, 2026), (12, 2026)))
    assert _run(c) == 0
    assert sorted(p.name for p in paths.QUEUE.iterdir()) == [
        f"2026-001_{store.statement_id(IBAN, 2026, 1)[:12]}.pdf",
        f"2026-012_{store.statement_id(IBAN, 2026, 12)[:12]}.pdf"]
    sid1 = store.statement_id(IBAN, 2026, 1)
    assert (paths.QUEUE / f"2026-001_{sid1[:12]}.pdf").read_bytes() == b"%PDF-1"
    assert store.is_processed(store.statement_id(IBAN, 2026, 12))
    c.get_statement.assert_any_call(c.get_sepa_accounts()[0], 1, 2026, StatementFormat.PDF)
    st = _status()
    assert st["state"] == "ok" and st["detail"]["new_statements"] == 2 and st["detail"]["last_sync"]
    assert secrets_store.load()["fints_state"]  # state persisted


def test_second_run_has_no_duplicates(setup):
    _run(_client())
    c = _client()
    assert _run(c) == 0
    c.get_statement.assert_not_called()
    assert _status()["detail"]["new_statements"] == 0
    assert len(list(paths.QUEUE.iterdir())) == 1


def test_need_tan_on_statement_exits_2_without_blocking(setup):
    c = _client()
    c.get_statement.return_value = MagicMock(spec=NeedTANResponse)
    assert _run(c) == 2
    assert _status()["state"] == "tan_required"
    assert not paths.QUEUE.exists() or not list(paths.QUEUE.iterdir())
    c.send_tan.assert_not_called()
    assert not secrets_store.load()["fints_state"]  # per-statement TAN: state not advanced


def test_need_tan_at_login_exits_2(setup):
    c = _client()
    c.init_tan_response = MagicMock(spec=NeedTANResponse)
    assert _run(c) == 2
    c.get_sepa_accounts.assert_not_called()


@pytest.mark.parametrize("exc", [FinTSConnectionError("x"), requests.ConnectionError("x"),
                                 ConnectionError("x")])
def test_connection_error_is_bank_unreachable(setup, exc):
    c = _client()
    c.get_sepa_accounts.side_effect = exc
    assert _run(c) == 1
    assert _status()["state"] == "bank_unreachable"


def _network():
    return json.loads((paths.STATUS_DIR / "network.json").read_text())["state"]


def test_offline_reports_no_wifi(setup, monkeypatch):
    def no_dns(*a, **k):
        raise OSError("no network")
    monkeypatch.setattr(run.socket, "getaddrinfo", no_dns)
    c = _client()
    c.get_sepa_accounts.side_effect = requests.ConnectionError("x")
    assert _run(c) == 1
    assert _network() == "no_wifi"


def test_success_reports_network_ok(setup):
    assert _run(_client()) == 0
    assert _network() == "ok"


def test_no_statement_support(setup):
    c = _client()
    c.get_statements.side_effect = FinTSUnsupportedOperation("no HIKAUS")
    assert _run(c) == 1
    st = _status()
    assert st["state"] == "bank_unreachable"
    assert st["message"] == "Ihre Bank bietet keine elektronischen Kontoauszüge an"
    assert "no HIKAUS" in st["detail"]["error"]


def test_empty_product_id_is_clear_error():
    with pytest.raises(fints_client.ConfigError, match="product_id"):
        fints_client.make_client(_cfg(product_id=""), {"user_id": "u", "pin": "1"})


def test_product_id_from_environment(monkeypatch):
    monkeypatch.setenv("AUSZUGSDRUCK_PRODUCT_ID", "ENVID")
    with patch.object(fints_client, "FinTS3PinTanClient") as cls:
        fints_client.make_client(_cfg(product_id=""), {"user_id": "u", "pin": "1"})
    assert cls.call_args.kwargs["product_id"] == "ENVID"


def test_product_version_is_ours_not_python_fints():
    import tomllib  # noqa: PLC0415
    want = tomllib.loads((Path(fints_client.__file__).parents[1] / "pyproject.toml").read_text())
    with patch.object(fints_client, "FinTS3PinTanClient") as cls:
        fints_client.make_client(_cfg(), {"user_id": "u", "pin": "1"})
    sent = cls.call_args.kwargs["product_version"]
    assert sent == want["project"]["version"]
    assert 0 < len(sent) <= 5  # FinTS: an..5; a longer version must be shortened by hand, not cut


def test_product_version_fallback_logs(tmp_path, monkeypatch, caplog):
    monkeypatch.setattr(fints_client, "__file__", str(tmp_path / "sync" / "fints_client.py"))
    assert fints_client.app_version() == "0"
    assert "Produktversion=0" in caplog.text


def test_empty_product_id_status(setup):
    config.save(_cfg(product_id=""))
    assert run.main() == 1
    assert _status()["state"] == "bank_unreachable"


def test_make_client_passes_settings_and_state():
    with patch.object(fints_client, "FinTS3PinTanClient") as cls:
        client = fints_client.make_client(
            _cfg(tan_medium="Gen"),
            {"user_id": "u", "pin": "1", "customer_id": "c", "fints_state": "c3RhdGU="})
    args, kw = cls.call_args
    assert args == ("12345678", "u", "1", "https://x.example")
    assert kw == {"customer_id": "c", "tan_medium": "Gen", "product_id": "P",
                  "product_version": fints_client.app_version(),
                  "from_data": b"state"}
    client.set_tan_mechanism.assert_called_once_with("912")


def test_accounts_filter(setup):
    config.save(_cfg(accounts=["DE02120300000000202051"]))
    c = _client(accounts=(IBAN, "DE02120300000000202051"))
    assert _run(c) == 0
    sid = store.statement_id("DE02120300000000202051", 2026, 1)
    assert [p.name for p in paths.QUEUE.iterdir()] == [f"2026-001_{sid[:12]}.pdf"]


def test_no_partial_file_visible_during_write(setup):
    seen = []
    orig = run.atomic.write

    def spy(path, data, mode):
        orig(path, data, mode)
        if path.parent == paths.QUEUE:
            seen.extend(p.name for p in path.parent.iterdir())

    with patch.object(run.atomic, "write", spy):
        _run(_client())
    # temp file already renamed
    assert seen == [f"2026-001_{store.statement_id(IBAN, 2026, 1)[:12]}.pdf"]


def test_logs_never_contain_pin(setup, caplog):
    caplog.set_level(logging.DEBUG)
    c = _client()
    c.get_sepa_accounts.side_effect = FinTSConnectionError("boom")
    _run(c)
    _run(_client())
    assert "123456" not in caplog.text
    assert "123456" not in json.dumps(_status())


def test_undecryptable_secrets_mean_setup(setup):
    with patch.object(secrets_store, "load", side_effect=secrets_store.SecretsError("x")):
        assert run.main() == 1
    assert _status()["state"] == "setup"


@pytest.mark.parametrize("exc", [FinTSClientPINError("x"), FinTSClientTemporaryAuthError("x"),
                                 FinTSDialogInitError("x")])
def test_auth_failure_sets_marker_and_blocks_retries(setup, exc):
    c = _client()
    c.get_sepa_accounts.side_effect = exc
    assert _run(c) == 1
    st = _status()
    assert st["state"] == "setup"
    assert st["message"] == "Zugangsdaten prüfen – bitte Vertrauensperson fragen"
    assert (paths.STATE_DIR / "auth_failed").exists()
    with patch.object(fints_client, "make_client") as mk:
        assert run.main() == 1
    mk.assert_not_called()


def test_unexpected_exception_is_contained_and_not_logged_in_detail(setup, caplog):
    c = _client()
    c.get_sepa_accounts.side_effect = KeyError("secret-detail")
    assert _run(c) == 1
    st = _status()
    assert st["state"] == "bank_unreachable" and st["detail"] == {"error": "KeyError"}
    assert "secret-detail" not in caplog.text


def test_missing_secrets_file_means_setup(root):
    config.save(_cfg())
    assert run.main() == 1
    assert _status()["state"] == "setup"


def test_persist_failure_is_handled(setup):
    with patch.object(fints_client, "persist", side_effect=OSError("disk")):
        assert _run(_client()) == 1
    assert _status()["state"] == "bank_unreachable"


def test_year_none_uses_current_year_fallback(setup):
    c = _client(statements=((5, None),))
    assert _run(c) == 0
    year = datetime.now().year
    assert c.get_statement.call_args.args[1:3] == (5, year)
    assert _status()["detail"]["new_statements"] == 1


def test_year_none_uses_year_of_fetched_statement(setup):
    c = _client(statements=((5, None),))
    c.get_statement.return_value = SimpleNamespace(data=b"x", statement_year=2020)
    assert _run(c) == 0
    assert next(paths.QUEUE.iterdir()).name.startswith("2020-005_")


def test_year_none_unfetchable_is_counted(setup):
    c = _client(statements=((5, None),))
    c.get_statement.side_effect = FinTSClientError("no")
    assert _run(c) == 0
    d = _status()["detail"]
    assert d["skipped_no_year"] == 1 and d["new_statements"] == 0


def test_login_tan_message_and_dialog_left_first(setup):
    c = _client()
    c.init_tan_response = MagicMock(spec=NeedTANResponse)
    order = []
    c.__exit__.side_effect = lambda *a: order.append("exit") or False
    assert _run(c) == 2
    st = _status()
    assert st["message"] == "Neue TAN nötig – bitte Vertrauensperson fragen"
    assert st["detail"] == {}
    assert order == ["exit"]


def test_login_tan_survives_failing_dialog_end(setup):
    c = _client()
    c.init_tan_response = MagicMock(spec=NeedTANResponse)
    c.__exit__.side_effect = FinTSConnectionError("HKEND failed")
    assert _run(c) == 2
    assert _status()["state"] == "tan_required"


def test_per_statement_tan_message_and_no_persist(setup):
    c = _client()
    c.get_statement.return_value = MagicMock(spec=NeedTANResponse)
    with patch.object(fints_client, "persist") as persist:
        assert _run(c) == 2
    persist.assert_not_called()
    st = _status()
    assert st["detail"] == {"reason": "per_statement_tan"}
    assert st["message"].startswith("Ihre Bank verlangt für jeden Kontoauszug eine TAN")


def test_locked_run_exits_busy_without_bank_contact(setup):
    from sync import lock

    with lock.locked(0), patch.object(fints_client, "make_client") as mk:
        assert run.main() == run.BUSY
    mk.assert_not_called()


def test_persist_reloads_secrets_and_only_replaces_state(setup):
    secrets_store.save({"user_id": "u", "pin": "123456", "customer_id": "", "fints_state": None,
                        "extra": "changed-meanwhile"})
    stale = {"user_id": "old", "pin": "old"}
    fints_client.persist(_client(), stale)
    got = secrets_store.load()
    assert got["extra"] == "changed-meanwhile" and got["user_id"] == "u" and got["fints_state"]


def test_db_is_not_world_readable(setup):
    store.is_processed("x")
    assert paths.STATE_DB.stat().st_mode & 0o777 == 0o640


def test_make_client_rejects_bad_url():
    with pytest.raises(fints_client.ConfigError, match="fints_url"):
        fints_client.make_client(_cfg(fints_url="https://10.0.0.1/x"), {"user_id": "u", "pin": "1"})


def test_make_client_disables_redirects():
    with patch.object(fints_client, "FinTS3PinTanClient"):
        client = fints_client.make_client(_cfg(), {"user_id": "u", "pin": "1"})
    assert client.connection.session.max_redirects == 0


def test_redirect_to_other_host_is_refused():
    import requests
    from fints.connection import FinTSHTTPSConnection
    s = FinTSHTTPSConnection("https://bank.example/fints").session
    s.max_redirects = 0
    resp = requests.Response()
    resp.status_code, resp.headers["Location"] = 302, "https://evil.example/"
    resp.url, resp.request = "https://bank.example/fints", requests.Request("POST", "https://bank.example/fints").prepare()
    with pytest.raises(requests.TooManyRedirects):
        list(s.resolve_redirects(resp, resp.request))


def test_first_run_fetches_only_newest_statements(setup):
    c = _client(statements=[(n, 2025) for n in range(1, 13)] + [(1, 2026)])
    assert _run(c) == 0
    fetched = [call.args[1:3] for call in c.get_statement.call_args_list]
    assert sorted(fetched) == [(1, 2026), (12, 2025)]
    assert len(list(paths.QUEUE.iterdir())) == run.FIRST_RUN_STATEMENTS
    assert store.is_processed(store.statement_id(IBAN, 2025, 1))  # old ones are marked
    # next run: a really new statement is fetched, nothing old comes back
    c2 = _client(statements=[(n, 2025) for n in range(1, 13)] + [(1, 2026), (2, 2026)])
    assert _run(c2) == 0
    assert [call.args[1:3] for call in c2.get_statement.call_args_list] == [(2, 2026)]
