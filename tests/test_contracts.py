import pytest
from pydantic import ValidationError

from agent.contracts import ProposedAction


def test_proposed_action_rejects_unknown_type():
    with pytest.raises(ValidationError):
        ProposedAction(lead_id="L1", action_type="spam", channel="email", goal="x",
                       ticket_type=None, source="agent", text=None, decision_id=None)


def test_schema_has_unique_order_per_lead(db_conn):
    cur = db_conn.execute("select indexdef from pg_indexes where tablename='orders'")
    assert any("UNIQUE" in r[0] and "lead_id" in r[0] for r in cur.fetchall())


async def test_async_fixture_connects(adb_conn):
    cur = await adb_conn.execute("select 1")
    assert (await cur.fetchone())[0] == 1
