import psycopg
import pytest


def _insert_decision(conn, status, request):
    conn.execute(
        "insert into decisions (lead_id, sim_day, action_type, status, request) values ('L1', 1, 'ask', %s, %s)",
        (status, request),
    )


def test_new_decision_has_null_status(db_conn):
    db_conn.execute("insert into decisions (lead_id, sim_day, action_type) values ('L1', 1, 'ask')")
    assert db_conn.execute("select status from decisions").fetchone()[0] is None


def test_pending_decision_requires_request(db_conn):
    with pytest.raises(psycopg.errors.CheckViolation):
        _insert_decision(db_conn, "pending", None)
    _insert_decision(db_conn, "pending", '{"text": "hi"}')


def test_gate_log_rejects_forked_chain(db_conn):
    sql = "insert into gate_log (lead_id, verdict, prev_hash, hash) values ('L1', 'denied', 'h0', %s)"
    db_conn.execute(sql, ("h1",))
    with pytest.raises(psycopg.errors.UniqueViolation):
        db_conn.execute(sql, ("h2",))


def test_gate_log_rejects_second_genesis(db_conn):
    sql = "insert into gate_log (lead_id, verdict, prev_hash, hash) values ('L1', 'denied', null, %s)"
    db_conn.execute(sql, ("h1",))
    with pytest.raises(psycopg.errors.UniqueViolation):
        db_conn.execute(sql, ("h2",))
