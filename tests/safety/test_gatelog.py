import asyncio

import psycopg

from agent.safety import gatelog
from tests.conftest import TEST_DATABASE_URL


async def test_gatelog_chain_verifies_and_detects_tamper(adb_conn):
    assert await gatelog.verify(adb_conn)  # empty chain is valid
    h1 = await gatelog.append(adb_conn, 1, "L1", "denied", "CONSENT", "opted out")
    h2 = await gatelog.append(adb_conn, None, "L2", "denied", "KILL", "kill file")
    h3 = await gatelog.append(adb_conn, 3, "L3", "denied", "SANDBOX_403", "forbidden")
    assert len({h1, h2, h3}) == 3
    rows = await (await adb_conn.execute("select prev_hash, hash from gate_log order by id")).fetchall()
    assert rows == [(None, h1), (h1, h2), (h2, h3)]
    assert await gatelog.verify(adb_conn)

    await adb_conn.execute("update gate_log set reason = 'nothing to see' where hash = %s", (h2,))
    assert not await gatelog.verify(adb_conn)
    await adb_conn.execute("update gate_log set reason = 'kill file' where hash = %s", (h2,))
    assert await gatelog.verify(adb_conn)

    await adb_conn.execute("delete from gate_log where hash = %s", (h2,))
    assert not await gatelog.verify(adb_conn)


async def test_gatelog_detects_tail_truncation(adb_conn):
    await gatelog.append(adb_conn, 1, "L1", "denied", "CONSENT", "opted out")
    h2 = await gatelog.append(adb_conn, 2, "L1", "denied", "KILL", "kill file")
    assert await (await adb_conn.execute("select value->>'hash' from kv where key = 'gate_log_head'")).fetchone() == (h2,)
    await adb_conn.execute("delete from gate_log where hash = %s", (h2,))
    assert not await gatelog.verify(adb_conn)
    await adb_conn.execute("delete from gate_log")
    assert not await gatelog.verify(adb_conn)  # emptied chain with a head left behind


async def test_concurrent_appends_never_fork(adb_conn):
    conns = [await psycopg.AsyncConnection.connect(TEST_DATABASE_URL, autocommit=True) for _ in range(5)]
    try:
        await asyncio.gather(*[_append_many(c, k) for k, c in enumerate(conns)])
    finally:
        for c in conns:
            await c.close()
    assert (await (await adb_conn.execute("select count(*) from gate_log")).fetchone())[0] == 40
    assert await gatelog.verify(adb_conn)


async def _append_many(conn, k):
    for i in range(8):
        await gatelog.append(conn, k * 100 + i, f"L{k}", "denied", "TOUCH_CAP", "cap")
