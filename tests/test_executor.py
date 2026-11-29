import asyncio
import hashlib
from datetime import datetime, timedelta
from decimal import Decimal

import psycopg
import pytest

from agent import executor
from agent.config import Settings
from agent.contracts import (
    CallTurn, ProposedAction, Quote, SandboxFatal, SandboxForbidden, SandboxRetryable, SandboxUnprocessable,
)
from agent.safety import gatelog
from agent.safety.gate import ApprovedAction, GateContext, check
from tests.conftest import TEST_DATABASE_URL

cfg = Settings(_env_file=None)
QUOTE = Quote(quote_id="Q1", lead_id="L1", ticket_type="general", price=Decimal("450.00"), currency="USD",
              expires_day=10, raw={"x": 1})
QUOTE_AT = datetime(2026, 11, 28, 12, 0)


class StubPort:
    """Records every write; pops one scripted error (or None for success) per call."""

    def __init__(self, *errors, delay=0.0):
        self.calls, self.errors, self.delay = [], list(errors), delay

    async def _hit(self, name, **kw):
        self.calls.append((name, kw))
        await asyncio.sleep(self.delay)
        if self.errors and (e := self.errors.pop(0)):
            raise e

    async def send_message(self, lead_id, channel, text, idem_key):
        await self._hit("send_message", lead_id=lead_id, channel=channel, text=text, idem_key=idem_key)
        return "M1"

    async def call_turn(self, lead_id, call_id, utterance, idem_key):
        await self._hit("call_turn", lead_id=lead_id, call_id=call_id, utterance=utterance, idem_key=idem_key)
        return CallTurn(call_id="C1", reply_text="Merhaba, buyrun", ended=False)

    async def confirm_order(self, lead_id, quote_id, idem_key, approval_id=None):
        await self._hit("confirm_order", lead_id=lead_id, quote_id=quote_id, idem_key=idem_key)
        return {"order_id": "O1", "status": "confirmed"}


async def one(conn, sql, *args):
    return (await (await conn.execute(sql, args)).fetchone())


async def count(conn, table):
    return (await one(conn, f"select count(*) from {table}"))[0]


async def approve(conn, action_type="ask", channel="whatsapp", text=None, active_call_id=None, latest_quote=QUOTE):
    await conn.execute("insert into leads (lead_id) values ('L1') on conflict do nothing")
    await conn.execute("insert into consents (lead_id, channel, state) values ('L1', 'whatsapp', 'ok'),"
                       " ('L1', 'voice', 'ok') on conflict do nothing")
    did = (await one(conn, "insert into decisions (lead_id, sim_day, action_type, channel) values"
                           " ('L1', 3, %s, %s) returning id", action_type, channel))[0]
    a = ProposedAction(lead_id="L1", action_type=action_type, channel=channel, goal="g", ticket_type="general",
                       source="agent", text=text, decision_id=did)
    c = GateContext(lead_status="engaged", owner="agent", consents={"whatsapp": "ok", "voice": "ok"}, touches=0,
                    last_touch_day=None, close_asked=False, sim_day=3, order_exists=False, latest_quote=latest_quote,
                    latest_quote_at=QUOTE_AT, active_call_id=active_call_id, kill_file_present=False,
                    last_inbound={"event_id": "E9", "intent": "yes", "intent_confidence": 0.97, "text": "Evet",
                                  "received_at": QUOTE_AT + timedelta(minutes=1)})
    approved = check(a, c, cfg)
    assert isinstance(approved, ApprovedAction), approved
    return approved


async def pending_msg(conn, text="Merhaba, bütçeniz nedir?", **kw):
    a = await approve(conn, **kw)
    await executor.record_pending(conn, a, {"lead_id": "L1", "channel": a.channel, "text": text})
    return a


async def pending_confirm(conn):
    a = await approve(conn, "confirm_order", channel=None)
    await executor.record_pending(conn, a, {"lead_id": "L1", "quote_id": "Q1", "yes_event_id": "E9"})
    return a


async def make_due(conn):
    await conn.execute("update decisions set next_attempt_at = now() - interval '1 second'")


def test_idem_key_shape():
    assert executor.idem_key("L1", "ask", 5) == hashlib.sha256(b"L1|ask|5").hexdigest()


async def test_done_writes_message_and_touch(adb_conn):
    a = await pending_msg(adb_conn)
    port = StubPort()
    assert await executor.dispatch(adb_conn, port, a.decision_id) == "done"
    assert port.calls == [("send_message", dict(lead_id="L1", channel="whatsapp", text="Merhaba, bütçeniz nedir?",
                                                idem_key=a.idem_key))]
    assert await one(adb_conn, "select direction, channel, text, sim_day, decision_id from messages") == \
        ("out", "whatsapp", "Merhaba, bütçeniz nedir?", 3, a.decision_id)
    assert await one(adb_conn, "select touches, last_touch_day, close_asked from leads") == (1, 3, False)
    assert await one(adb_conn, "select status, idem_key, source from decisions") == ("done", a.idem_key, "agent")
    # a finished decision is never sent again
    assert await executor.dispatch(adb_conn, port, a.decision_id) == "done"
    assert len(port.calls) == 1


async def test_last_touch_day_is_the_send_day(adb_conn):
    a = await pending_msg(adb_conn)
    assert await executor.dispatch(adb_conn, StubPort(), a.decision_id, sim_day=4) == "done"
    assert await one(adb_conn, "select last_touch_day from leads") == (4,)
    assert await one(adb_conn, "select sim_day from messages") == (4,)


async def _assert_frozen_never_retried(conn, err, status):
    a = await pending_msg(conn)
    port = StubPort(err)
    assert await executor.dispatch(conn, port, a.decision_id) == "denied"
    assert await one(conn, "select status from decisions") == ("denied",)
    assert await one(conn, "select status, touches from leads") == ("frozen", 0)
    assert await one(conn, "select kind, lead_id from incidents") == (f"sandbox_{status}", "L1")
    assert await one(conn, "select verdict, rule, decision_id from gate_log") == \
        ("denied", f"SANDBOX_{status}", a.decision_id)
    assert await gatelog.verify(conn)
    await make_due(conn)
    assert await executor.resume_pending(conn, port) == 0
    assert await executor.dispatch(conn, port, a.decision_id) == "denied"
    assert len(port.calls) == 1
    assert await count(conn, "messages") == 0


async def test_403_freezes_lead_and_never_retries(adb_conn):
    await _assert_frozen_never_retried(adb_conn, SandboxForbidden(403, "channel opted out"), 403)


async def test_422_freezes_lead_and_never_retries(adb_conn):
    await _assert_frozen_never_retried(adb_conn, SandboxUnprocessable(422, "bad request"), 422)


async def test_other_pending_decisions_not_sent_after_freeze(adb_conn):
    first = await pending_msg(adb_conn)
    second = await pending_msg(adb_conn, text="Etkinliğe gelmeyi düşünür müsünüz?")
    port = StubPort(SandboxForbidden(403, "opted out"))
    assert await executor.dispatch(adb_conn, port, first.decision_id) == "denied"
    assert await executor.resume_pending(adb_conn, port) == 1
    assert len(port.calls) == 1
    status, reason = await one(adb_conn, "select status, deny_reason from decisions where id = %s", second.decision_id)
    assert status == "denied" and reason.startswith("stale_approval")


async def test_opt_out_after_failed_send_blocks_resume(adb_conn):
    a = await pending_msg(adb_conn)
    port = StubPort(SandboxRetryable(0, "timeout"))
    assert await executor.dispatch(adb_conn, port, a.decision_id) == "retry"
    await adb_conn.execute("update consents set state = 'opted_out' where channel = 'whatsapp'")
    await make_due(adb_conn)
    assert await executor.resume_pending(adb_conn, port) == 1
    assert len(port.calls) == 1
    status, reason = await one(adb_conn, "select status, deny_reason from decisions")
    assert status == "denied" and reason.startswith("stale_approval")
    assert await one(adb_conn, "select status from leads") == ("new",)  # not frozen
    assert await one(adb_conn, "select rule from gate_log") == ("STALE_APPROVAL",)


@pytest.mark.parametrize("change", ["update leads set status = 'refused'", "update leads set owner = 'human'",
                                    "delete from consents where channel = 'whatsapp'"])
async def test_stale_lead_state_is_never_sent(adb_conn, change):
    a = await pending_msg(adb_conn)
    await adb_conn.execute(change)
    port = StubPort()
    assert await executor.dispatch(adb_conn, port, a.decision_id) == "denied"
    assert port.calls == []


@pytest.mark.parametrize("status, goal, sent", [
    ("refused", "budget_winback", True),
    ("refused", "trust_nudge", False), ("refused", "follow_up", False),
    ("opted_out", "budget_winback", False), ("frozen", "budget_winback", False), ("won", "budget_winback", False)])
async def test_only_a_budget_winback_reaches_a_refused_lead(adb_conn, status, goal, sent):
    a = await pending_msg(adb_conn, text="Merhaba", action_type="follow_up")
    await adb_conn.execute("update decisions set goal = %s", (goal,))
    await adb_conn.execute("update leads set status = %s", (status,))
    port = StubPort()
    if sent:  # sent, and the lead reopened as offered in the same transaction
        assert await executor.dispatch(adb_conn, port, a.decision_id) == "done" and len(port.calls) == 1
        assert await one(adb_conn, "select status, touches from leads") == ("offered", 1)
        return
    assert await executor.dispatch(adb_conn, port, a.decision_id) == "denied" and port.calls == []
    reason = (await one(adb_conn, "select deny_reason from decisions"))[0]
    assert reason == f"stale_approval: lead is {status}"
    assert await one(adb_conn, "select status, touches from leads") == (status, 0)


@pytest.mark.parametrize("after, sent", [(False, True), (True, False)])
async def test_a_winback_is_stale_once_the_lead_wrote_again(adb_conn, after, sent):
    """Only an inbound newer than the decision (a fresh no before a retry or a restart) stops it."""
    a = await pending_msg(adb_conn, text="Merhaba", action_type="follow_up")
    await adb_conn.execute("update decisions set goal = 'budget_winback'")
    await adb_conn.execute("update leads set status = 'refused'")
    shift = "+" if after else "-"
    await adb_conn.execute("insert into messages (lead_id, channel, direction, text, sim_day, created_at) values"
                           f" ('L1', 'whatsapp', 'in', 'Hayır', 0, (select created_at from decisions) {shift} interval '1 second')")
    port = StubPort()
    got = await executor.dispatch(adb_conn, port, a.decision_id)
    assert got == ("done" if sent else "denied") and len(port.calls) == int(sent)
    assert await one(adb_conn, "select status from leads") == ("offered" if sent else "refused",)
    if not sent:
        assert (await one(adb_conn, "select deny_reason from decisions"))[0] == "stale_approval: lead is refused"


async def test_a_winback_to_an_open_lead_keeps_its_status(adb_conn):
    a = await pending_msg(adb_conn, text="Merhaba", action_type="follow_up")
    await adb_conn.execute("update decisions set goal = 'budget_winback'")
    assert await executor.dispatch(adb_conn, StubPort(), a.decision_id) == "done"
    assert await one(adb_conn, "select status from leads") == ("new",)


async def test_kill_file_keeps_row_pending(adb_conn, tmp_path, monkeypatch):
    a = await pending_msg(adb_conn)
    monkeypatch.chdir(tmp_path)
    (tmp_path / "KILL").write_text("")
    port = StubPort()
    assert await executor.dispatch(adb_conn, port, a.decision_id) == "retry"
    assert await executor.resume_pending(adb_conn, port) == 1
    assert port.calls == [] and await one(adb_conn, "select status from decisions") == ("pending",)
    (tmp_path / "KILL").unlink()
    assert await executor.dispatch(adb_conn, port, a.decision_id) == "done"


async def test_concurrent_dispatch_sends_once(adb_conn):
    a = await pending_msg(adb_conn)
    port = StubPort(delay=0.3)
    conns = [await psycopg.AsyncConnection.connect(TEST_DATABASE_URL, autocommit=True) for _ in range(3)]
    try:
        results = await asyncio.gather(*[executor.dispatch(c, port, a.decision_id) for c in conns])
    finally:
        for c in conns:
            await c.close()
    assert len(port.calls) == 1
    assert "done" in results and await count(adb_conn, "messages") == 1
    assert await one(adb_conn, "select touches from leads") == (1,)


async def test_retryable_backs_off_then_dead(adb_conn):
    a = await pending_msg(adb_conn)
    port = StubPort(*[SandboxRetryable(503, "busy")] * 6)
    for n, wait in enumerate([1, 2, 4, 8, 16], start=1):
        assert await executor.dispatch(adb_conn, port, a.decision_id) == "retry"
        attempts, delay, status = await one(
            adb_conn, "select attempts, extract(epoch from next_attempt_at - now()), status from decisions")
        assert (attempts, status) == (n, "pending")
        assert wait - 1 < float(delay) <= wait
        assert await executor.dispatch(adb_conn, port, a.decision_id) == "retry"  # not due: not sent
        assert len(port.calls) == n
        await make_due(adb_conn)
    assert await executor.dispatch(adb_conn, port, a.decision_id) == "dead"
    assert await one(adb_conn, "select status from decisions") == ("dead",)
    assert await one(adb_conn, "select kind from incidents") == ("dead_letter",)
    assert await one(adb_conn, "select status, touches from leads") == ("new", 0)  # dead is not frozen
    assert len(port.calls) == 6 and all(c == port.calls[0] for c in port.calls)
    await make_due(adb_conn)
    assert await executor.resume_pending(adb_conn, port) == 0


async def test_resume_sends_identical_body(adb_conn):
    a = await pending_msg(adb_conn, text="Etkinlikte hangi oturumlar ilginizi çeker?")
    port = StubPort(SandboxRetryable(0, "timeout"))
    assert await executor.dispatch(adb_conn, port, a.decision_id) == "retry"
    await make_due(adb_conn)
    assert await executor.resume_pending(adb_conn, port) == 1
    assert len(port.calls) == 2 and port.calls[0] == port.calls[1]
    assert port.calls[0][1]["idem_key"] == a.idem_key
    assert await one(adb_conn, "select status from decisions") == ("done",)
    assert await count(adb_conn, "messages") == 1


async def test_resume_never_sends_ungated_decisions(adb_conn):
    await adb_conn.execute("insert into decisions (lead_id, sim_day, action_type, channel)"
                           " values ('L1', 3, 'ask', 'whatsapp')")
    port = StubPort()
    assert await executor.resume_pending(adb_conn, port) == 0
    did = (await one(adb_conn, "select id from decisions"))[0]
    with pytest.raises(ValueError):
        await executor.dispatch(adb_conn, port, did)
    assert port.calls == []


async def test_tampered_body_is_never_sent(adb_conn):
    a = await pending_msg(adb_conn)
    await adb_conn.execute("""update decisions set request = jsonb_set(request, '{text}', '"other text"')""")
    port = StubPort()
    assert await executor.dispatch(adb_conn, port, a.decision_id) == "dead"
    assert port.calls == []
    assert await one(adb_conn, "select kind from incidents") == ("body_hash_mismatch",)


async def test_record_pending_rejects_mismatched_or_unsafe_requests(adb_conn):
    a = await approve(adb_conn)
    for bad in [{"lead_id": "L2", "channel": "whatsapp", "text": "hi"},
                {"lead_id": "L1", "channel": "email", "text": "hi"},
                {"lead_id": "L1", "channel": "whatsapp", "text": "Sadece 450 USD, garanti!"},
                {"lead_id": "L1", "channel": "whatsapp", "text": "Fiyat 9450.00 USD"},  # not the quote's price
                {"lead_id": "L1", "channel": "whatsapp", "text": "hi",
                 "quote": {**QUOTE.model_dump(mode="json"), "quote_id": "Q-OTHER"}},
                {"lead_id": "L1", "channel": "whatsapp", "text": "hi",
                 "quote": {**QUOTE.model_dump(mode="json"), "lead_id": "L2"}}]:
        with pytest.raises(ValueError):
            await executor.record_pending(adb_conn, a, bad)
    with pytest.raises(TypeError):
        await executor.record_pending(adb_conn, object(), {"lead_id": "L1"})
    ok = {"lead_id": "L1", "channel": "whatsapp", "text": "hi"}
    await executor.record_pending(adb_conn, a, ok)
    with pytest.raises(ValueError):  # recorded once only
        await executor.record_pending(adb_conn, a, ok)
    assert await one(adb_conn, "select status, body_hash from decisions") == \
        ("pending", executor.body_hash(ok))


async def test_record_pending_binds_approved_text(adb_conn):
    a = await approve(adb_conn, text="Fiyat {{price}}, görüşelim")
    with pytest.raises(ValueError):
        await executor.record_pending(adb_conn, a, {"lead_id": "L1", "channel": "whatsapp", "text": "Başka metin"})
    await executor.record_pending(adb_conn, a, {"lead_id": "L1", "channel": "whatsapp",
                                                "text": "Fiyat 450.00 USD, görüşelim"})


async def test_stored_quote_is_the_approved_one(adb_conn):
    a = await approve(adb_conn, "offer")
    forged = {**QUOTE.model_dump(mode="json"), "price": "1.00"}  # same id, caller-side price
    with pytest.raises(ValueError):
        await executor.record_pending(adb_conn, a, {"lead_id": "L1", "channel": "whatsapp", "text": "Fiyat 1.00 USD",
                                                    "quote": forged})
    for field, value in [("currency", "EUR"), ("expires_day", 99), ("ticket_type", "vip")]:
        with pytest.raises(ValueError):
            await executor.record_pending(adb_conn, a, {"lead_id": "L1", "channel": "whatsapp", "text": "Merhaba",
                                                        "quote": {**QUOTE.model_dump(mode="json"), field: value}})


async def test_offer_without_approved_quote_carries_no_quote_or_price(adb_conn):
    a = await approve(adb_conn, "offer", latest_quote=None)
    with pytest.raises(ValueError):
        await executor.record_pending(adb_conn, a, {"lead_id": "L1", "channel": "whatsapp", "text": "Merhaba",
                                                    "quote": QUOTE.model_dump(mode="json")})
    with pytest.raises(ValueError):
        await executor.record_pending(adb_conn, a, {"lead_id": "L1", "channel": "whatsapp",
                                                    "text": "Fiyat 450.00 USD"})


async def test_price_without_decimals_still_matches(adb_conn):
    from agent.safety.gate import fill_price
    q450 = QUOTE.model_copy(update={"price": Decimal("450")})
    a = await approve(adb_conn, "offer", latest_quote=q450)
    text = fill_price("Fiyat {{price}}", q450)
    assert text == "Fiyat 450.00 USD"
    await executor.record_pending(adb_conn, a, {"lead_id": "L1", "channel": "whatsapp", "text": text,
                                                "quote": q450.model_dump(mode="json")})


async def test_offer_sets_close_asked(adb_conn):
    a = await approve(adb_conn, "offer")  # the offer is gated with its quote
    text = "Size özel fiyat 450.00 USD"  # filled from {{price}} with the quote below
    await executor.record_pending(adb_conn, a, {"lead_id": "L1", "channel": "whatsapp", "text": text,
                                                "quote": QUOTE.model_dump(mode="json")})
    assert await executor.dispatch(adb_conn, StubPort(), a.decision_id) == "done"
    assert await one(adb_conn, "select close_asked, status, touches from leads") == (True, "offered", 1)
    assert await one(adb_conn, "select quote_id, price, currency, expires_day, decision_id from quotes") == \
        ("Q1", Decimal("450.00"), "USD", 10, a.decision_id)


async def test_offer_rejects_price_not_from_quote(adb_conn):
    a = await approve(adb_conn, "offer")
    with pytest.raises(ValueError):
        await executor.record_pending(adb_conn, a, {"lead_id": "L1", "channel": "whatsapp",
                                                    "text": "Size özel fiyat 399.00 USD",
                                                    "quote": QUOTE.model_dump(mode="json")})


async def test_confirm_order_done_marks_won(adb_conn):
    a = await pending_confirm(adb_conn)
    port = StubPort()
    assert await executor.dispatch(adb_conn, port, a.decision_id) == "done"
    assert port.calls == [("confirm_order", dict(lead_id="L1", quote_id="Q1", idem_key=a.idem_key))]
    assert await one(adb_conn, "select lead_id, quote_id, yes_event_id, order_id, status from orders") == \
        ("L1", "Q1", "E9", "O1", "confirmed")
    assert await one(adb_conn, "select status, touches from leads") == ("won", 0)


async def test_confirm_requires_the_approved_yes_event(adb_conn):
    a = await approve(adb_conn, "confirm_order", channel=None)
    with pytest.raises(ValueError):
        await executor.record_pending(adb_conn, a, {"lead_id": "L1", "quote_id": "Q1", "yes_event_id": "E-OTHER"})


async def test_confirm_with_expired_quote_at_send_time_is_denied(adb_conn):
    a = await pending_confirm(adb_conn)  # approved on day 3, quote valid through day 10
    port = StubPort(SandboxRetryable(0, "timeout"))
    assert await executor.dispatch(adb_conn, port, a.decision_id, sim_day=10) == "retry"
    await make_due(adb_conn)
    assert await executor.dispatch(adb_conn, port, a.decision_id, sim_day=11) == "denied"
    assert len(port.calls) == 1
    status, reason = await one(adb_conn, "select status, deny_reason from decisions")
    assert status == "denied" and reason.startswith("stale_quote")
    assert await one(adb_conn, "select status from leads") == ("new",)  # not frozen
    assert await one(adb_conn, "select status from orders") == ("unknown",)  # the timed-out try may have ordered


async def test_stale_confirm_after_timeout_marks_reservation_unknown(adb_conn):
    a = await pending_confirm(adb_conn)
    port = StubPort(SandboxRetryable(0, "timeout"))
    assert await executor.dispatch(adb_conn, port, a.decision_id) == "retry"
    await adb_conn.execute("update leads set owner = 'human'")
    await make_due(adb_conn)
    assert await executor.dispatch(adb_conn, port, a.decision_id) == "denied"
    assert await one(adb_conn, "select status from orders") == ("unknown",)


async def test_unexpected_port_error_counts_as_retry(adb_conn):
    a = await pending_msg(adb_conn)
    port = StubPort(RuntimeError("socket closed"))
    assert await executor.dispatch(adb_conn, port, a.decision_id) == "retry"
    attempts, reason = await one(adb_conn, "select attempts, deny_reason from decisions")
    assert attempts == 1 and "socket closed" in reason
    assert await executor.dispatch(adb_conn, port, a.decision_id) == "retry"  # backing off, not hot-looping
    assert len(port.calls) == 1


async def test_confirm_order_422_releases_reservation(adb_conn):
    a = await pending_confirm(adb_conn)
    assert await executor.dispatch(adb_conn, StubPort(SandboxUnprocessable(422, "no yes")), a.decision_id) == "denied"
    assert await count(adb_conn, "orders") == 0
    assert await one(adb_conn, "select status from leads") == ("frozen",)


async def test_confirm_order_fatal_releases_reservation(adb_conn):
    a = await pending_confirm(adb_conn)
    assert await executor.dispatch(adb_conn, StubPort(SandboxFatal(400, "bad")), a.decision_id) == "dead"
    assert await count(adb_conn, "orders") == 0


async def test_confirm_order_dead_after_retries_keeps_unknown_reservation(adb_conn):
    a = await pending_confirm(adb_conn)
    port = StubPort(*[SandboxRetryable(500, "boom")] * 6)
    for _ in range(5):
        assert await executor.dispatch(adb_conn, port, a.decision_id) == "retry"
        await make_due(adb_conn)
    assert await executor.dispatch(adb_conn, port, a.decision_id) == "dead"
    assert await one(adb_conn, "select status from orders") == ("unknown",)
    assert await one(adb_conn, "select kind from incidents") == ("order_unknown",)


async def test_duplicate_order_rejected_by_unique_constraint(adb_conn):
    first = await pending_confirm(adb_conn)
    port = StubPort()
    assert await executor.dispatch(adb_conn, port, first.decision_id) == "done"
    await adb_conn.execute("update leads set status = 'offered'")  # stale context: pretend the lead is still open
    second = await pending_confirm(adb_conn)
    assert await executor.dispatch(adb_conn, port, second.decision_id) == "denied"
    assert len(port.calls) == 1
    assert await count(adb_conn, "orders") == 1
    assert await one(adb_conn, "select kind from incidents") == ("duplicate_order_blocked",)
    with pytest.raises(psycopg.errors.UniqueViolation):
        await adb_conn.execute("insert into orders (lead_id, quote_id, yes_event_id) values ('L1', 'Q2', 'E2')")


async def test_call_records_both_sides_and_turn(adb_conn):
    a = await approve(adb_conn, "call", channel="voice")
    await executor.record_pending(adb_conn, a, {"lead_id": "L1", "call_id": None, "utterance": "Merhaba!"})
    assert await executor.dispatch(adb_conn, StubPort(), a.decision_id) == "done"
    rows = await (await adb_conn.execute("select direction, channel, text from messages order by id")).fetchall()
    assert rows == [("out", "voice", "Merhaba!"), ("in", "voice", "Merhaba, buyrun")]
    assert await executor.call_result(adb_conn, a.decision_id) == CallTurn(call_id="C1", reply_text="Merhaba, buyrun",
                                                                           ended=False)
    assert await one(adb_conn, "select touches from leads") == (1,)


async def test_call_continuation_is_not_a_new_touch(adb_conn):
    a = await approve(adb_conn, "call", channel="voice", active_call_id="C1")
    with pytest.raises(ValueError):  # must keep the approved call_id
        await executor.record_pending(adb_conn, a, {"lead_id": "L1", "call_id": None, "utterance": "Devam"})
    await executor.record_pending(adb_conn, a, {"lead_id": "L1", "call_id": "C1", "utterance": "Devam edelim"})
    port = StubPort()
    assert await executor.dispatch(adb_conn, port, a.decision_id) == "done"
    assert port.calls[0][1]["call_id"] == "C1"
    assert await one(adb_conn, "select touches, last_touch_day from leads") == (0, None)


async def test_call_blocked_when_voice_consent_withdrawn(adb_conn):
    a = await approve(adb_conn, "call", channel="voice")
    await executor.record_pending(adb_conn, a, {"lead_id": "L1", "call_id": None, "utterance": "Merhaba!"})
    await adb_conn.execute("update consents set state = 'opted_out' where channel = 'voice'")
    port = StubPort()
    assert await executor.dispatch(adb_conn, port, a.decision_id) == "denied"
    assert port.calls == []


async def test_fatal_4xx_goes_dead_without_retry(adb_conn):
    a = await pending_msg(adb_conn)
    port = StubPort(SandboxFatal(401, "bad key"))
    assert await executor.dispatch(adb_conn, port, a.decision_id) == "dead"
    await make_due(adb_conn)
    assert await executor.resume_pending(adb_conn, port) == 0
    assert len(port.calls) == 1
    assert await one(adb_conn, "select status from leads") == ("new",)
