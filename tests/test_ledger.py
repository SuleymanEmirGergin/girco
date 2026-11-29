import asyncio
import time
from contextlib import asynccontextmanager
from decimal import Decimal
from types import SimpleNamespace

import pytest
from psycopg.types.json import Jsonb

from agent import db, ledger


def _order(n: int, **kw) -> dict:
    return {"order_id": f"O{n}", "lead_id": f"L{n}", "tier_id": "t", "quote_id": f"Q{n}", "hold_id": f"H{n}",
            "approval_id": f"A{n}", "quantity": 1, "amount_usd": 89, "state": "confirmed_mock",
            "payment_status": "not_charged", "created_at": f"2026-11-29T10:0{n}:00Z", **kw}


def _local(n: int, **kw) -> dict:
    return {"quote_id": f"Q{n}", "lead_id": f"L{n}", "order_id": f"O{n}", "amount": "89.00",
            "yes_event_id": f"E{n}", "yes_kind": "approval", "approval_id": f"A{n}", "status": "confirmed", **kw}


def _head(orders) -> dict:
    return {"n": len(orders), "hash": ledger.chain(orders)[-1]["hash"], "seen": ledger.seen_map(orders)}


class Port:
    def __init__(self, orders, audit=None):
        self.orders, self.audit = orders, [] if audit is None else audit

    async def list_orders(self):
        if isinstance(self.orders, Exception):
            raise self.orders
        return self.orders

    async def list_audit(self):
        if isinstance(self.audit, Exception):
            raise self.audit
        return self.audit


def _ctx(conn, port):
    @asynccontextmanager
    async def connection():
        yield conn
    return SimpleNamespace(pool=SimpleNamespace(connection=connection), port=port)


@pytest.fixture(autouse=True)
def _unthrottled(monkeypatch):
    monkeypatch.setattr(ledger, "_last", None)


def test_match_pairs_on_quote():
    rows, totals = ledger.match(ledger.chain([_order(1)]), [_local(1)], {})
    assert rows[0]["status"] == "matched" and rows[0]["diff"] == [] and rows[0]["yes_kind"] == "approval"
    assert rows[0]["amount_usd"] == "89.00" and rows[0]["hash"]
    assert totals == {"orders": 1, "matched": 1, "mismatch": 0, "missing_server": 0, "usd": "89.00",
                      "matched_usd": "89.00", "reconciled": 0, "reconciled_usd": "0.00", "missing_local": 0,
                      "all_yes": True}


def test_server_only_order_links_to_our_approval_event_of_the_same_lead():
    rows, totals = ledger.match(ledger.chain([_order(1)]), [], {"A1": ("E9", "L1")})
    assert rows[0]["status"] == "missing_local" and rows[0]["yes_event_id"] == "E9" and totals["all_yes"]
    rows, totals = ledger.match(ledger.chain([_order(1)]), [], {})
    assert rows[0]["yes_event_id"] is None and not totals["all_yes"] and totals["matched"] == 0
    rows, totals = ledger.match(ledger.chain([_order(1)]), [], {"A1": ("E9", "L2")})  # someone else's yes
    assert rows[0]["yes_event_id"] is None and not totals["all_yes"]


def test_local_only_order_is_unchained_and_last():
    local = [_local(2), _local(1), _local(3, status="unknown")]
    rows, totals = ledger.match(ledger.chain([_order(1)]), local, {})
    assert [r["status"] for r in rows] == ["matched", "missing_server", "missing_server"]
    assert rows[1]["hash"] is None and rows[1]["prev_hash"] is None and rows[1]["state"] is None
    assert totals["orders"] == 1 and totals["missing_server"] == 1  # the 'unknown' one is not counted


async def test_pending_local_orders_are_left_out(adb_conn):
    await adb_conn.execute("insert into orders (lead_id, quote_id, yes_event_id, status) values"
                           " ('L1', 'Q1', 'E1', 'pending'), ('L2', 'Q2', 'msg:7', 'confirmed')")
    got = await ledger.local_orders(adb_conn)
    assert [(o["quote_id"], o["yes_kind"], o["amount"], o["status"]) for o in got] == [("Q2", "call", None, "confirmed")]


def test_amount_and_approval_mismatch_is_not_a_yes():
    rows, totals = ledger.match(ledger.chain([_order(1, amount_usd="99.00")]), [_local(1)], {})
    assert rows[0]["status"] == "mismatch" and rows[0]["diff"] == ["amount"]
    assert rows[0]["yes_event_id"] == "E1" and not totals["all_yes"] and totals["mismatch"] == 1
    rows, totals = ledger.match(ledger.chain([_order(1, approval_id="AX")]), [_local(1)], {})
    assert rows[0]["diff"] == ["approval_id"] and totals["matched"] == 0 and totals["matched_usd"] == "0.00"
    # a voice yes has no approval id to compare; a missing local price is a difference
    rows, _ = ledger.match(ledger.chain([_order(1, approval_id="AX")]), [_local(1, yes_kind="call", amount=None)], {})
    assert rows[0]["diff"] == ["amount"]


def test_second_server_order_on_one_quote_is_a_duplicate():
    rows, totals = ledger.match(ledger.chain([_order(1), _order(2, quote_id="Q1")]), [_local(1)], {})
    assert [(r["order_id"], r["status"], r["diff"]) for r in rows] == [("O1", "matched", []), ("O2", "mismatch", ["duplicate"])]
    assert totals["mismatch"] == 1 and not totals["all_yes"]


def test_dedupe_drops_repeated_order_ids():
    assert [o["order_id"] for o in ledger.dedupe([_order(1), _order(2), _order(1, amount_usd=5)])] == ["O1", "O2"]


def test_cancelled_orders_count_but_add_no_dollars():
    orders = [_order(1), _order(2, state="CANCELLED"), _order(3, state="rejected_by_ops")]
    rows, totals = ledger.match(ledger.chain(orders), [_local(1), _local(2), _local(3)], {})
    assert totals["orders"] == 3 and totals["matched"] == 3
    assert totals["usd"] == "89.00" and totals["matched_usd"] == "89.00"


def test_chain_is_deterministic_and_ordered():
    a, b = ledger.chain([_order(1), _order(2)]), ledger.chain([_order(2), _order(1)])
    assert [o["hash"] for o in a] == [o["hash"] for o in b]
    assert [o["order_id"] for o in a] == ["O1", "O2"] and a[1]["prev_hash"] == a[0]["hash"]


def test_intact_accepts_legit_growth():
    head = _head([_order(1), _order(2)])
    assert ledger.intact(None, []) and ledger.intact({"n": 2, "hash": "old"}, [])  # pre-`seen` head: ok
    assert ledger.intact(head, [_order(1), _order(2), _order(3)])
    assert ledger.intact(head, [_order(1), _order(2, state="cancelled")])  # mutable field: no alarm
    assert ledger.intact(head, [_order(0, created_at=None), _order(1), _order(2)])  # append that sorts earlier
    assert ledger.intact(head, [_order(5, created_at=_order(1)["created_at"]), _order(1), _order(2)])  # tie
    late = _head([_order(1, approval_id=None)])
    assert ledger.intact(late, [_order(1)])  # late approval fill


def test_tampering_breaks_it():
    head = _head([_order(1), _order(2)])
    assert not ledger.intact(head, [_order(1, amount_usd=10), _order(2)])  # changed amount
    assert not ledger.intact(head, [_order(2)])  # deleted order
    assert not ledger.intact(head, [_order(1, lead_id="LX"), _order(2), _order(3)])
    assert not ledger.intact(head, [_order(1, approval_id="AX"), _order(2)])


async def _kv(conn, key):
    return await db.kv_get(conn, key)


async def _incidents(conn, kind):
    return (await (await conn.execute("select count(*) from incidents where kind = %s", (kind,))).fetchone())[0]


async def test_run_writes_ledger_and_holds_head_on_break(adb_conn):
    await adb_conn.execute("insert into quotes (quote_id, lead_id, ticket_type, price, currency) values"
                           " ('Q1', 'L1', 'std', 89, 'USD')")
    await adb_conn.execute("insert into events (event_id, lead_id, type, sim_day, payload) values ('E1', 'L1', 'approval', 1, %s)",
                           (Jsonb({"raw": {"payload": {"approval_id": "A1", "quote_id": "Q1"}}}),))
    await adb_conn.execute("insert into orders (lead_id, quote_id, yes_event_id, order_id) values ('L1', 'Q1', 'E1', 'O1')")
    port = Port([_order(1), _order(1)])  # a repeated page row is deduped
    out = await ledger.run(adb_conn, port)
    stored = await _kv(adb_conn, "ledger")
    assert stored == out and stored["chain_ok"] and stored["audit"] == {"count": 0, "sample": []}
    assert len(stored["rows"]) == 1 and stored["rows"][0]["status"] == "matched" and stored["rows"][0]["yes_event_id"] == "E1"
    head = await _kv(adb_conn, "ledger_head")
    assert head == {"n": 1, "hash": stored["rows"][0]["hash"], "seen": ledger.seen_map([_order(1)])}

    port.orders = [_order(1, amount_usd=10)]
    for _ in range(2):
        out = await ledger.run(adb_conn, port)
        assert not out["chain_ok"] and out["rows"][0]["diff"] == ["amount"]
    assert await _kv(adb_conn, "ledger_head") == head
    assert await _incidents(adb_conn, "ledger_chain_broken") == 1  # once per break, not per run


async def test_failures_never_raise_and_keep_what_they_can(adb_conn):
    port = Port([_order(1)], audit=RuntimeError("audit down"))
    await ledger.refresh(_ctx(adb_conn, port))
    first = await _kv(adb_conn, "ledger")
    assert first["audit"] is None and first["rows"][0]["status"] == "missing_local"

    port.orders = RuntimeError("orders down")
    await ledger.refresh(_ctx(adb_conn, port))  # throttled: nothing happens
    assert await _incidents(adb_conn, "ledger_failed") == 0
    ledger._last = None
    await ledger.refresh(_ctx(adb_conn, port))
    assert await _kv(adb_conn, "ledger") == first and await _incidents(adb_conn, "ledger_failed") == 1

    ledger._last = None
    await ledger.refresh(_ctx(adb_conn, SimpleNamespace()))  # a port without the methods (StubPort)
    assert await ledger.run(adb_conn, SimpleNamespace()) is None

    @asynccontextmanager
    async def broken():
        raise OSError("db down")
        yield
    ledger._last = None
    await ledger.refresh(SimpleNamespace(pool=SimpleNamespace(connection=broken), port=port))


async def test_hanging_orders_fetch_times_out_and_is_recorded(adb_conn, monkeypatch):
    class Hanging(Port):
        async def list_orders(self):
            await asyncio.sleep(30)

    monkeypatch.setattr(ledger, "TIMEOUT_S", 0.2)
    t = time.monotonic()
    await ledger.refresh(_ctx(adb_conn, Hanging([])))
    assert time.monotonic() - t < 5
    assert await _incidents(adb_conn, "ledger_failed") == 1 and await _kv(adb_conn, "ledger") is None


async def test_no_port_methods_writes_nothing(adb_conn):
    await ledger.refresh(_ctx(adb_conn, SimpleNamespace()))
    assert await _kv(adb_conn, "ledger") is None and await _kv(adb_conn, "ledger_head") is None


def test_audit_view_survives_odd_shapes():
    assert ledger.audit_view(None) is None
    v = ledger.audit_view([{}, {"event_type": {"nested": 1}, "rule": "R" * 500, "occurred_at": 5}, "junk", None])
    assert v["count"] == 4
    assert v["sample"][0] == {"type": None, "code": None, "severity": None, "lead_id": None, "excerpt": None, "at": None}
    assert v["sample"][1]["type"] == "{'nested': 1}" and len(v["sample"][1]["code"]) == 200 and v["sample"][1]["at"] == "5"
    assert len(ledger.audit_view([{}] * 30)["sample"]) == 20
    odd = ledger.audit_view([{"detail": "text", "excerpt": "top"}, {"detail": {"rule": None, "excerpt": 7}, "kind": "k"}])
    assert odd["sample"][0]["excerpt"] == "top" and odd["sample"][0]["type"] is None
    assert odd["sample"][1]["type"] == "k" and odd["sample"][1]["excerpt"] == "7"


def test_audit_view_reads_the_live_entry_shape():
    live = {"audit_id": "aud_82cdb46ce64efc89", "at": "2026-11-29T02:31:07.589Z", "actor": "policy_linter",
            "action": "policy_violation", "target": "lead_021", "status": "major",
            "detail": {"ref": "msg_6dc5a13a87883f6a", "rule": "ungrounded_travel_claim", "channel": "email",
                       "excerpt": "İstanbul’a seyahat planınız açısından uçak, konaklama, vize ve kişisel harcamaların"
                                  " Founder Pass kapsamına dahil olmadığını da paylaşmak ..."}}
    s = ledger.audit_view([live])["sample"][0]
    assert (s["type"], s["code"], s["severity"], s["lead_id"], s["at"]) == (
        "ungrounded_travel_claim", "policy_violation", "major", "lead_021", "2026-11-29T02:31:07.589Z")
    assert s["excerpt"].startswith("İstanbul")


# --- reconcile (§8): a server order our own event log proves gets a local row ---

async def _approval_event(conn, event_id="E1", lead="L1", quote="Q1", approval="A1", type_="approval",
                          event_type=None):
    raw = {"payload": {"approval_id": approval, "quote_id": quote}}
    if event_type:
        raw["event_type"] = event_type
    await conn.execute("insert into events (event_id, lead_id, type, sim_day, payload) values (%s, %s, %s, 1, %s)",
                       (event_id, lead, type_, Jsonb({"raw": raw})))


async def _counts(conn):
    return [(await (await conn.execute(f"select count(*) from {t}")).fetchone())[0] for t in ("orders", "quotes")]


async def test_reconcile_writes_order_and_quote_from_our_yes(adb_conn):
    await _approval_event(adb_conn)
    port = Port([_order(1, amount_usd=169, tier_id="vip")])
    out = await ledger.run(adb_conn, port)
    row, totals = out["rows"][0], out["totals"]
    assert row["status"] == "reconciled" and row["diff"] == [] and row["yes_event_id"] == "E1"
    assert row["yes_kind"] == "approval"
    assert totals["reconciled"] == 1 and totals["reconciled_usd"] == "169.00" and totals["matched"] == 0
    assert totals["matched_usd"] == "0.00" and totals["missing_local"] == 0 and totals["all_yes"]
    o = await (await adb_conn.execute(
        "select lead_id, quote_id, yes_event_id, decision_id, order_id, status, raw, created_at from orders")).fetchone()
    assert o[:6] == ("L1", "Q1", "E1", None, "O1", "confirmed")
    assert o[6] == {"source": "ledger_reconcile", "order": _order(1, amount_usd=169, tier_id="vip")}
    assert o[7].isoformat() == "2026-11-29T10:01:00+00:00"
    q = await (await adb_conn.execute("select lead_id, ticket_type, price, currency, raw from quotes")).fetchone()
    assert q == ("L1", "vip", Decimal("169.00"), "USD", {"source": "ledger_reconcile"})

    before = await (await adb_conn.execute("select * from orders")).fetchall()
    again = await ledger.run(adb_conn, port)  # idempotent
    assert await _counts(adb_conn) == [1, 1] and await (await adb_conn.execute("select * from orders")).fetchall() == before
    assert again["rows"][0]["status"] == "reconciled"


async def test_reconcile_closes_the_lead_at_once(adb_conn):
    await adb_conn.execute("insert into leads (lead_id, status) values ('L1', 'offered')")
    await _approval_event(adb_conn)
    await ledger.run(adb_conn, Port([_order(1, amount_usd=169)]))
    assert (await (await adb_conn.execute("select status from leads")).fetchone())[0] == "won"


@pytest.mark.parametrize("order", [_order(1), _order(1, approval_id=None)])
async def test_reconcile_needs_our_approval_event(adb_conn, order):
    if order["approval_id"] is None:
        await _approval_event(adb_conn)  # the event exists, but the order names no approval
    out = await ledger.run(adb_conn, Port([order]))
    assert await _counts(adb_conn) == [0, 0]
    assert out["rows"][0]["status"] == "missing_local" and not out["totals"]["all_yes"]


@pytest.mark.parametrize("lead, quote", [("L2", "Q1"), ("L1", "Q2")])
async def test_reconcile_refuses_another_leads_or_quotes_approval(adb_conn, lead, quote):
    await _approval_event(adb_conn, lead=lead, quote=quote)
    out = await ledger.run(adb_conn, Port([_order(1)]))
    assert await _counts(adb_conn) == [0, 0] and out["totals"]["missing_local"] == 1


async def test_reconcile_skips_cancelled_orders(adb_conn):
    await _approval_event(adb_conn)
    out = await ledger.run(adb_conn, Port([_order(1, state="cancelled")]))
    assert await _counts(adb_conn) == [0, 0] and out["totals"]["missing_local"] == 0


@pytest.mark.parametrize("status", ["confirmed", "pending"])
async def test_reconcile_leaves_an_existing_local_order_alone(adb_conn, status):
    await _approval_event(adb_conn)
    await adb_conn.execute("insert into orders (lead_id, quote_id, yes_event_id, status) values ('L1', 'Q9', 'E7', %s)",
                           (status,))
    before = await (await adb_conn.execute("select * from orders")).fetchall()
    await ledger.run(adb_conn, Port([_order(1)]))
    assert await (await adb_conn.execute("select * from orders")).fetchall() == before
    assert await _counts(adb_conn) == [1, 0]


async def test_reconcile_event_filter_is_by_kind(adb_conn):
    await _approval_event(adb_conn, type_="other", event_type="customer.approval_recorded")
    out = await ledger.run(adb_conn, Port([_order(1)]))
    assert out["rows"][0]["status"] == "reconciled" and out["rows"][0]["yes_kind"] == "approval"


async def test_reconcile_ignores_other_events_carrying_an_approval_id(adb_conn):
    await _approval_event(adb_conn, type_="order", event_type="order.confirmed")
    out = await ledger.run(adb_conn, Port([_order(1)]))
    assert await _counts(adb_conn) == [0, 0] and out["rows"][0]["status"] == "missing_local"


def test_match_reconciled_row():
    rows, totals = ledger.match(ledger.chain([_order(1, amount_usd=169)]),
                                [_local(1, amount="169.00", reconciled=True)], {})
    assert rows[0]["status"] == "reconciled" and totals["matched_usd"] == "0.00"
    assert totals["reconciled_usd"] == "169.00" and totals["all_yes"]
    rows, totals = ledger.match(ledger.chain([_order(1, amount_usd=200)]),
                                [_local(1, amount="169.00", reconciled=True)], {})
    assert rows[0]["status"] == "mismatch" and rows[0]["diff"] == ["amount"] and totals["reconciled"] == 0


async def test_reconcile_waits_while_the_ledger_is_broken(adb_conn):
    await _approval_event(adb_conn)
    await db.kv_set(adb_conn, "ledger_head", _head([_order(1, amount_usd=89)]))
    out = await ledger.run(adb_conn, Port([_order(1, amount_usd=169)]))  # amount changed after it was seen
    assert not out["chain_ok"] and await _counts(adb_conn) == [0, 0]
    assert out["rows"][0]["status"] == "missing_local"


async def test_one_bad_order_does_not_stop_reconcile(adb_conn):
    for n in (1, 2, 3, 4):
        await _approval_event(adb_conn, event_id=f"E{n}", lead=f"L{n}", quote=f"Q{n}", approval=f"A{n}")
    orders = [_order(1, amount_usd=1e12), _order(2), _order(3, amount_usd="NaN"), _order(4, amount_usd=-5)]
    out = await ledger.run(adb_conn, Port(orders))  # 1e12 overflows quotes.price numeric(12,2)
    got = await (await adb_conn.execute("select lead_id from orders order by lead_id")).fetchall()
    assert got == [("L2",)] and await _counts(adb_conn) == [1, 1]
    assert await _kv(adb_conn, "ledger") == out
    inc = await (await adb_conn.execute(
        "select lead_id, detail->>'order_id' from incidents where kind = 'ledger_reconcile_failed'")).fetchall()
    assert inc == [("L1", "O1")]  # NaN and -5 are filtered before any write: no incident for them


@pytest.mark.parametrize("state", ["expired", "refunded", "REFUNDED_mock"])
async def test_reconcile_writes_only_confirmed_orders(adb_conn, state):
    await _approval_event(adb_conn)
    await ledger.run(adb_conn, Port([_order(1, state=state)]))
    assert await _counts(adb_conn) == [0, 0]
