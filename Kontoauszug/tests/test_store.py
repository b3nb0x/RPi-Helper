from sync import store


def test_id_is_stable_sha256_of_parts():
    a = store.statement_id("DE00", 2026, 3)
    assert a == store.statement_id("DE00", 2026, 3)
    assert len(a) == 64
    assert a != store.statement_id("DE00", 2026, 4)
    assert a != store.statement_id("DE01", 2026, 3)


def test_fetched_and_printed_roundtrip():
    sid = store.statement_id("DE00", 2026, 1)
    assert not store.is_processed(sid)
    store.mark_fetched(sid, "DE00", "2026-001")
    store.mark_fetched(sid, "DE00", "2026-001")  # idempotent
    assert store.is_processed(sid)
    store.mark_printed(sid)
    import sqlite3

    from common import paths

    db = sqlite3.connect(paths.STATE_DB)
    row = db.execute("SELECT printed_at, kind FROM processed").fetchall()
    assert len(row) == 1 and row[0][0] and row[0][1] == "statement"
