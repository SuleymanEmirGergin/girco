"""Append-only, hash-chained log of gate and sandbox denials. Each row hashes its predecessor's hash."""
import hashlib
import json

from psycopg.types.json import Jsonb

_LOCK_KEY = 0x6761_7465  # "gate": serializes appends across connections

HEAD_KEY = "gate_log_head"  # kv copy of the newest hash, so deleting the tail is detectable

_FIELDS = ("decision_id", "lead_id", "verdict", "rule", "reason")


def canonical_json(obj) -> str:
    return json.dumps(obj, sort_keys=True, separators=(",", ":"), ensure_ascii=False, default=str)


def _hash(prev_hash: str | None, row: dict) -> str:
    return hashlib.sha256(((prev_hash or "") + canonical_json(row)).encode()).hexdigest()


async def append(conn, decision_id: int | None, lead_id: str, verdict: str, rule: str, reason: str) -> str:
    row = dict(zip(_FIELDS, (decision_id, lead_id, verdict, rule, reason)))
    async with conn.transaction():
        # the tail must not move between reading it and inserting after it (unique prev_hash is the backstop)
        await conn.execute("select pg_advisory_xact_lock(%s)", (_LOCK_KEY,))
        tail = await (await conn.execute("select hash from gate_log order by id desc limit 1")).fetchone()
        prev = tail[0] if tail else None
        h = _hash(prev, row)
        await conn.execute(
            "insert into gate_log (decision_id, lead_id, verdict, rule, reason, prev_hash, hash)"
            " values (%s, %s, %s, %s, %s, %s, %s)",
            (*row.values(), prev, h),
        )
        await conn.execute(
            "insert into kv (key, value) values (%s, %s)"
            " on conflict (key) do update set value = excluded.value, updated_at = now()",
            (HEAD_KEY, Jsonb({"hash": h})),
        )
    return h


async def verify(conn) -> bool:
    async with conn.transaction():
        # same lock as append: the rows and the kv head are read as one consistent snapshot
        await conn.execute("select pg_advisory_xact_lock(%s)", (_LOCK_KEY,))
        rows = await (await conn.execute(
            f"select {', '.join(_FIELDS)}, prev_hash, hash from gate_log order by id")).fetchall()
        head = await (await conn.execute("select value->>'hash' from kv where key = %s", (HEAD_KEY,))).fetchone()
    prev = None
    for r in rows:
        row = dict(zip(_FIELDS, r[:5]))
        if r[5] != prev or r[6] != _hash(prev, row):
            return False
        prev = r[6]
    return (head[0] if head else None) == prev
