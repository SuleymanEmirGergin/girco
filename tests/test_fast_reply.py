"""FAST_REPLY (design 2026-11-29 hizli-cevap): reply targets in the DB, and the loop's fast reply end to end."""
import re

import pytest

from agent import db, loop
from agent.contracts import Lead, Signal
from agent.llm.lint import LintOut
from agent.llm.write import WriterOut
from tests.test_loop import Router, StubPort, boot, env, ev, lead, rows, steps, sure_signal  # noqa: F401 (env: fixture)


# db ----------------------------------------------------------------------------------------------------------------

async def _inbound(conn, event_id, text, channel="whatsapp", intent="question"):
    e = ev(event_id, "L1", text, channel=channel, day=0)
    await db.insert_events(conn, [e])
    await db.apply_intent(conn, "L1", e, Signal(intent=intent, intent_confidence=0.9, attrs=[]))


async def _decision(conn, status="done", goal="offer", action_type="offer"):
    await conn.execute("insert into decisions (lead_id, sim_day, action_type, channel, goal, status, request)"
                       " values ('L1', 0, %s, 'whatsapp', %s, %s, '{}')", (action_type, goal, status))


async def test_gate_context_reply_to_and_answered(adb_conn):
    await db.upsert_leads(adb_conn, [lead("L1")])
    await _decision(adb_conn)  # before the message: does not answer it
    await _inbound(adb_conn, "e1", "Etkinlik nerede?")
    r = (await db.gate_context(adb_conn, "L1", 0, False)).reply_to
    assert {k: v for k, v in r.items() if k != "message_id"} == {
        "channel": "whatsapp", "intent": "question", "text": "Etkinlik nerede?", "answered": False}
    await _decision(adb_conn, status="dispatched")  # in flight counts as answered
    assert (await db.gate_context(adb_conn, "L1", 0, False)).reply_to["answered"] is True


@pytest.mark.parametrize("goal, req, reason, want", [
    ("fast_reply", None, "quote failed: boom", False),     # its replacement decision may still answer
    ("fast_reply", None, "fast_reply: no answer", True),   # nothing to say: not tried again every tick
    ("fast_reply", "{}", "dispatch failed", True),         # sent once already: never again with a new key
    ("follow_up", "{}", "dispatch failed", False),         # other dead contacts: unchanged
])
async def test_dead_fast_replies_that_answer(adb_conn, goal, req, reason, want):
    await db.upsert_leads(adb_conn, [lead("L1")])
    await _inbound(adb_conn, "e1", "How much is it?")
    await adb_conn.execute("insert into decisions (lead_id, sim_day, action_type, channel, goal, status, request,"
                           " deny_reason) values ('L1', 0, 'follow_up', 'whatsapp', %s, 'dead', %s, %s)",
                           (goal, req, reason))
    assert (await db.reply_targets(adb_conn, ["L1"]))["L1"]["answered"] is want


async def test_call_reply_is_not_a_reply_target(adb_conn):
    await db.upsert_leads(adb_conn, [lead("L1", channels=("voice", "whatsapp"))])
    await adb_conn.execute("insert into messages (lead_id, channel, direction, text, sim_day, decision_id)"
                           " values ('L1', 'voice', 'in', 'Ne kadar?', 0, 1)")
    assert (await db.gate_context(adb_conn, "L1", 0, False)).reply_to is None
    await _inbound(adb_conn, "e1", "Etkinlik nerede?")
    await adb_conn.execute("insert into messages (lead_id, channel, direction, text, sim_day, decision_id)"
                           " values ('L1', 'voice', 'in', 'Ne kadar?', 0, 2)")
    assert (await db.reply_targets(adb_conn, ["L1"]))["L1"]["channel"] == "whatsapp"  # the latest written one


async def test_a_fast_reply_is_not_the_maybe_follow_up(adb_conn):
    await db.upsert_leads(adb_conn, [lead("L1")])
    await _decision(adb_conn, goal="fast_reply", action_type="follow_up")
    assert (await db.load_states(adb_conn, 0))["L1"][1].follow_up_done is False
    await _decision(adb_conn, goal="follow_up", action_type="follow_up")
    assert (await db.load_states(adb_conn, 0))["L1"][1].follow_up_done is True


# loop --------------------------------------------------------------------------------------------------------------

def fast_on(ctx, on=True):
    ctx.settings = ctx.settings.model_copy(update={"FAST_REPLY": on})


async def offered(env, port, client=None, on=True):
    """Tick 1: the policy contacts the lead (an offer, a touch today). Returns ctx and the lead's state then."""
    ctx = await boot(env, port, client or Router(Signal=sure_signal))
    fast_on(ctx, on)
    await loop.tick(ctx)
    assert len(port.sent_to("L1")) == 1
    return ctx, rows(env.conn, "select touches, close_asked from leads where lead_id = 'L1'")[0]


def fast_rows(env):
    return rows(env.conn, "select status, channel from decisions where goal = 'fast_reply' order by id")


ANSWER = "The venue is in the city centre."


def answering(text=ANSWER):
    """A writer that answers (the numberless template is never sent, design 3)."""
    return Router(Signal=sure_signal, WriterOut=WriterOut(text=text, abstain=False),
                  LintOut=LintOut(ok=True, violations=[]))


@pytest.mark.parametrize("on", [True, False])
async def test_question_after_an_offer_gets_one_fast_reply(env, on):
    port = StubPort([lead("L1", channels=("email",), lang="en")])
    ctx, (touches, close) = await offered(env, port, answering(), on=on)
    port.batches = [[ev("e1", "L1", "Where is the venue?", channel="email", day=0)]]
    await loop.tick(ctx)
    await loop.tick(ctx)  # the same message is answered once
    sends = port.sent_to("L1")
    if not on:
        assert len(sends) == 1 and fast_rows(env) == []
        return
    assert len(sends) == 2 and sends[1][2] == "email" and sends[1][3] == ANSWER
    assert fast_rows(env) == [("done", "email")]
    assert rows(env.conn, "select touches, close_asked from leads where lead_id = 'L1'") == [(touches + 1, close)]


async def test_fast_reply_stays_on_the_inbound_channel_under_voice_rotation(env):
    port = StubPort([lead("L1", channels=("email", "voice"), lang="en")])
    client = answering()
    client.by["CallStep"] = steps(("Hello, may I tell you about the event?", "none"))  # a call would really be placed
    ctx, _ = await offered(env, port, client)
    ctx.settings = ctx.settings.model_copy(update={"VOICE_ROTATION": True, "CALL_HANDOFF": True})
    port.batches = [[ev("e1", "L1", "Where is the venue?", channel="email", day=0)]]
    await loop.tick(ctx)  # a written replier never called: rotation must not turn the fast reply into a call
    assert port.sent_to("L1", "call") == [] and fast_rows(env) == [("done", "email")]


@pytest.mark.parametrize("block", ["opt_out", "touch_cap"])
async def test_no_fast_reply_without_consent_or_touches(env, block):
    port = StubPort([lead("L1", channels=("email", "whatsapp"), lang="en")])
    ctx, _ = await offered(env, port)
    if block == "opt_out":
        env.conn.execute("update consents set state = 'opted_out' where lead_id = 'L1' and channel = 'email'")
    else:
        env.conn.execute("update leads set touches = %s where lead_id = 'L1'", (ctx.settings.MAX_TOUCHES,))
    port.batches = [[ev("e1", "L1", "Where is the venue?", channel="email", day=0)]]
    await loop.tick(ctx)
    assert len(port.sent_to("L1")) == 1 and fast_rows(env) == []


async def test_price_question_reuses_the_valid_quote(env):
    port = StubPort([lead("L1", channels=("email",), lang="en")])
    ctx, (_, close) = await offered(env, port)
    port.batches = [[ev("e1", "L1", "How much is the ticket?", channel="email", day=0)]]
    await loop.tick(ctx)
    text = port.sent_to("L1")[1][3]
    assert "450.00 USD" in text and "?" not in text
    assert len(port.sent_to("L1", "quote")) == 1 and rows(env.conn, "select count(*) from quotes") == [(1,)]
    assert rows(env.conn, "select close_asked from leads where lead_id = 'L1'") == [(close,)]


async def test_price_question_without_a_quote_gets_the_numberless_reply(env):
    port = StubPort([lead("L1", channels=("email",), lang="en")], quote_errors=[None, RuntimeError("boom")])
    ctx, _ = await offered(env, port, answering())
    env.conn.execute("update quotes set expires_day = -1")  # no valid quote left
    port.batches = [[ev("e1", "L1", "The ticket price feels a bit high, how much is it?", channel="email", day=0)]]
    await loop.tick(ctx)
    text = port.sent_to("L1")[1][3]
    assert text == ANSWER and not re.search(r"\d", text)
    assert len(port.sent_to("L1", "quote")) == 2
    # the failed quote's dead decision does not answer the message: its replacement does
    assert fast_rows(env) == [("dead", "email"), ("done", "email")]


async def test_price_question_while_awaiting_eligibility_creates_no_quote(env):
    port = StubPort([lead("L1", channels=("email",), lang="en")])
    ctx, _ = await offered(env, port, answering())
    env.conn.execute("update quotes set expires_day = -1")  # no valid quote left
    env.conn.execute("insert into kv (key, value) values ('eligibility_asked', '{\"L1\": 0}')"
                     " on conflict (key) do update set value = excluded.value")
    port.batches = [[ev("e1", "L1", "How much is the ticket?", channel="email", day=0)]]
    await loop.tick(ctx)
    assert port.sent_to("L1")[1][3] == ANSWER  # numberless
    assert len(port.sent_to("L1", "quote")) == 1 and fast_rows(env) == [("done", "email")]


async def test_the_numberless_template_spends_no_touch(env):
    port = StubPort([lead("L1", channels=("email",), lang="en")])
    ctx, (touches, _) = await offered(env, port)  # the default writer is down: only templates
    port.batches = [[ev("e1", "L1", "Where is the venue?", channel="email", day=0)]]
    await loop.tick(ctx)
    await loop.tick(ctx)  # not retried every tick
    assert len(port.sent_to("L1")) == 1
    assert rows(env.conn, "select status, deny_reason from decisions where goal = 'fast_reply'") == [
        ("dead", "fast_reply: no answer")]
    assert rows(env.conn, "select touches from leads where lead_id = 'L1'") == [(touches,)]


@pytest.mark.parametrize("left, close, sent", [(1, False, False), (2, False, True), (1, True, True)])
async def test_the_last_touch_before_the_offer_is_kept(env, left, close, sent):
    port = StubPort([lead("L1", channels=("email",), lang="en")])
    ctx, _ = await offered(env, port, answering())
    env.conn.execute("update leads set touches = %s, close_asked = %s where lead_id = 'L1'",
                     (ctx.settings.MAX_TOUCHES - left, close))
    port.batches = [[ev("e1", "L1", "Where is the venue?", channel="email", day=0)]]
    await loop.tick(ctx)
    assert fast_rows(env) == ([("done", "email")] if sent else [])  # not even proposed to the gate


@pytest.mark.parametrize("written, ok", [("The venue is in the city centre.", True),
                                         ("Good question, shall I tell you more?", False),
                                         ("Good question, shall I tell you more？", False),
                                         ("The ticket is {{price}}.", False)])  # no quote asked for: no price
async def test_the_writer_text_is_used_only_without_a_question(env, written, ok):
    port = StubPort([lead("L1", channels=("email",), lang="en")])
    ctx, _ = await offered(env, port, answering(written))
    port.batches = [[ev("e1", "L1", "Where is the venue?", channel="email", day=0)]]
    await loop.tick(ctx)
    sends = port.sent_to("L1")
    # a rejected text falls back to the numberless template, which is not sent
    assert (sends[1][3] == written) if ok else (len(sends) == 1 and fast_rows(env) == [("dead", "email")])


@pytest.mark.parametrize("thread, want", [
    (["Merhaba, etkinlik ne zaman başlıyor?", "Is there an English session for the investors?"], "mixed"),  # sc_08
    (["Merhaba, etkinlik ne zaman?", "Bilet fiyatı nedir?", "Teşekkür ederim, bekliyorum"], "tr")])
async def test_lead_ctx_language_follows_the_thread(env, thread, want):
    port = StubPort([Lead(lead_id="L1", region="EU", channels=["email"], persona={"lang": "en"})])
    ctx = await boot(env, port)
    async with env.pool.connection() as conn:
        await loop._refresh_leads(ctx, conn)
        for t in thread:
            await conn.execute("insert into messages (lead_id, channel, direction, text, sim_day)"
                               " values ('L1', 'email', 'in', %s, 0)", (t,))
        assert "dominant_lang" not in await loop._lead_ctx(ctx, conn, "L1")  # flag off: the old context
        fast_on(ctx)
        assert (await loop._lead_ctx(ctx, conn, "L1"))["dominant_lang"] == want
