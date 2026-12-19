"""Integration tests for Postgres-enforced audit immutability and hash-chain linkage (ADR-004).

Skipped automatically when PostgreSQL is not reachable (e.g. plain `pytest` outside Docker).
Run via `make test` after `make migrate`.
"""
import hashlib
import json
import os
import uuid

import psycopg
import pytest

DSN = os.getenv("DATABASE_URL", "postgresql://auv:auv_local_pass@localhost:5432/au_vaani").replace(
    "postgresql+asyncpg://", "postgresql://"
)


@pytest.fixture()
def cur():
    try:
        conn = psycopg.connect(DSN, autocommit=True, connect_timeout=2)
    except Exception:  # noqa: BLE001
        pytest.skip("PostgreSQL not reachable")
    c = conn.cursor()
    try:
        c.execute("SELECT to_regclass('audit_events')")
        if c.fetchone()[0] is None:
            pytest.skip("migration 0002 not applied")
    except Exception:  # noqa: BLE001
        pytest.skip("schema unavailable")
    yield c
    conn.close()


def _h(prev: str, seq: int) -> str:
    return hashlib.sha256((prev + "|" + json.dumps({"seq": seq}, sort_keys=True, separators=(",", ":"))).encode()).hexdigest()


def _new_interaction(cur) -> str:
    iid = f"AUV-20261212-{uuid.uuid4().int % 100000:05d}"
    cur.execute("INSERT INTO interactions (interaction_id) VALUES (%s) ON CONFLICT DO NOTHING", (iid,))
    return iid


def _append(cur, iid, seq, prev):
    h = _h(prev, seq)
    cur.execute(
        "INSERT INTO audit_events (interaction_id, seq, event_type, actor, prev_hash, event_hash) "
        "VALUES (%s, %s, 'TEST', 'SYSTEM', %s, %s)",
        (iid, seq, prev, h),
    )
    return h


def test_valid_chain_is_accepted(cur):
    iid = _new_interaction(cur)
    h0 = _append(cur, iid, 0, "0" * 64)
    _append(cur, iid, 1, h0)


def test_chain_break_and_gap_are_rejected(cur):
    iid = _new_interaction(cur)
    h0 = _append(cur, iid, 0, "0" * 64)
    with pytest.raises(psycopg.Error):
        _append(cur, iid, 1, "f" * 64)  # wrong prev_hash
    with pytest.raises(psycopg.Error):
        _append(cur, iid, 5, h0)  # seq gap
    with pytest.raises(psycopg.Error):
        _append(cur, _new_interaction(cur), 0, "a" * 64)  # bad genesis


@pytest.mark.parametrize("sql", ["UPDATE audit_events SET event_type = 'X'", "DELETE FROM audit_events", "TRUNCATE audit_events"])
def test_audit_events_are_append_only(cur, sql):
    iid = _new_interaction(cur)
    _append(cur, iid, 0, "0" * 64)
    with pytest.raises(psycopg.Error):
        cur.execute(sql)
