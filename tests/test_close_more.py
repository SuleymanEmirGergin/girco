"""TRUST_NUDGE and BUDGET_WINBACK (design 2026-11-29 daha-cok-satis) in the loop, on the fake sandbox's tiers
(student 49 approval, community 149, founder 289 with EARLY20 -> 231.2, investor 690 approval)."""
import os

os.environ.setdefault("FAKE_ADMIN", "1")  # before fake_sandbox.app is imported (test_loop's e2e uses /admin/reset)

import re  # noqa: E402

import pytest  # noqa: E402

from agent import db, loop  # noqa: E402
from agent.contracts import Lead, ProposedAction, Quote, SandboxRetryable, Signal  # noqa: E402
from agent.safety.gate import price_text  # noqa: E402
from agent.sandbox.client import DEAL_STAGE  # noqa: E402
from agent.twin.policy import Decision  # noqa: E402
from tests.test_budget_tier import TierPort, approval, eligibility, latest  # noqa: E402
from tests.test_loop import Router, boot, env, ev, message_of, rows, sure_signal  # noqa: E402,F401 (env: fixture)

# the live extractor labelled these refusals "no" (the keyword fallback reads some of them as "maybe")
REFUSALS = ("şimdilik almayı düşünmüyorum", "Şu an için karar vermeyeceğim", "Hayır, şimdilik istemiyorum")
POSITIVE = "garanti olmadığını açıkça belirtmeniz güven verdi."


def signal(kw):
    if message_of(kw) in REFUSALS:
        return Signal(intent="no", intent_confidence=0.95, attrs=[])
    return sure_signal(kw)


def flags(ctx, nudge=False, winback=False, fast=False):
    ctx.settings = ctx.settings.model_copy(update={"TRUST_NUDGE": nudge, "BUDGET_WINBACK": winback,
                                                   "FAST_REPLY": fast})


async def offered(env, interest="pass_founder", events=(), **kw):
    """Tick 1: the offer of the lead's default tier (one quote, close_asked)."""
    port = TierPort([Lead(lead_id="L1", region="EU", channels=["whatsapp"],
                          persona={"lang": "tr", "interested_tier": interest})], batches=[list(events)], **kw)
    ctx = await boot(env, port, Router(Signal=signal))
    await loop.tick(ctx)
    assert len(port.sent_to("L1")) == 1 and len(port.quotes()) == 1
    return ctx, port


async def say(ctx, port, text, eid, *extra):
    port.batches = [[ev(eid, "L1", text, channel="whatsapp", day=0), *extra]]
    await loop.tick(ctx)


async def ticks(ctx, port, n=2, day=None):
    for _ in range(n):
        if day is not None:
            ctx.sim_day = day
        port.batches = [[]]
        await loop.tick(ctx)


def status(env):
    return rows(env.conn, "select status from leads where lead_id = 'L1'")[0][0]


def goal_rows(env, goal):
    return rows(env.conn, "select status, deny_reason from decisions where goal = %s order by id", goal)


def latest_quote(env):
    qid, tier, price = latest(env)
    return Quote(quote_id=qid, lead_id="L1", ticket_type=tier, price=price, currency="USD", expires_day=30, raw={})


def assert_clean(text, q):
    """No question, no number but the quote's own price."""
    assert price_text(q) in text and "?" not in text and "{" not in text
    assert not re.search(r"\d", text.replace(price_text(q), ""))


# B: BUDGET_WINBACK ---------------------------------------------------------------------------------------------------

async def refused(env, budget="~$180", refusal=REFUSALS[0], interest="pass_founder", events=(), **kw):
    """Offer, a budget below the price heard, a soft refusal; the win-back flag on. Still day 0 (MIN_GAP)."""
    ctx, port = await offered(env, interest, events, **kw)
    flags(ctx, winback=True)
    await say(ctx, port, budget, "e1")
    await say(ctx, port, refusal, "e2")
    assert status(env) == "refused" and len(port.sent_to("L1")) == 1
    assert goal_rows(env, "budget_winback") == []  # the refusal is fresh: MIN_GAP holds it back, no try used
    return ctx, port


@pytest.mark.parametrize("budget, refusal, interest, events, tier, price, name", [
    ("~$180", REFUSALS[0], "pass_founder", (), "pass_community", "149.00", "Community Pass"),
    ("bütçem yaklaşık $450", REFUSALS[1], "pass_investor", (eligibility("pass_investor"),), "pass_founder", "231.20",
     "Founder Pass")])
async def test_one_winback_after_a_soft_refusal(env, budget, refusal, interest, events, tier, price, name):
    ctx, port = await refused(env, budget, refusal, interest, events)
    await ticks(ctx, port, day=2)
    sends = port.sent_to("L1")
    assert len(sends) == 2 and sends[1][2] == "whatsapp"
    q = latest_quote(env)
    assert (q.ticket_type, str(q.price)) == (tier, price)
    assert name in sends[1][3] and "bütçe" in sends[1][3]
    assert_clean(sends[1][3], q)
    assert goal_rows(env, "budget_winback") == [("done", None)]
    assert status(env) == "offered"
    crm = port.sent_to("L1", "crm")[-1]
    assert crm[2] == "offered" and DEAL_STAGE[crm[2]] != "not_interested"
    # once: later ticks, a fresh process, a second soft refusal
    await ticks(ctx, port, day=5)
    ctx = await boot(env, port, Router(Signal=signal))
    flags(ctx, winback=True)
    await ticks(ctx, port, day=6)
    await say(ctx, port, REFUSALS[0], "e3")
    assert status(env) == "refused"
    await ticks(ctx, port, day=9)
    assert len(port.sent_to("L1")) == 2 and len(goal_rows(env, "budget_winback")) == 1


async def test_yes_after_the_winback_orders_once(env):
    ctx, port = await refused(env)
    await ticks(ctx, port, day=2)
    qid = latest(env)[0]
    await say(ctx, port, "evet alıyorum", "e3", approval(qid, "ap1"))
    [confirm] = port.sent_to("L1", "confirm")
    assert confirm[2] == qid and status(env) == "won"
    assert rows(env.conn, "select count(*) from orders where lead_id = 'L1'") == [(1,)]


async def test_no_after_the_winback_closes_it_for_good(env):
    ctx, port = await refused(env)
    await ticks(ctx, port, day=2)
    qid = latest(env)[0]
    await say(ctx, port, "hayır", "e3")
    assert status(env) == "refused"
    await say(ctx, port, "evet alıyorum", "e4", approval(qid, "ap1"))
    await ticks(ctx, port, day=6)
    assert port.sent_to("L1", "confirm") == [] and status(env) == "refused" and len(port.sent_to("L1")) == 2


@pytest.mark.parametrize("block", ["hard_no", "consent", "touch_cap", "flag_off", "nudge_only"])
async def test_no_winback(env, block):
    ctx, port = await refused(env, refusal=REFUSALS[2] if block == "hard_no" else REFUSALS[0])
    if block == "consent":
        env.conn.execute("update consents set state = 'opted_out' where lead_id = 'L1'")
    elif block == "touch_cap":
        env.conn.execute("update leads set touches = %s where lead_id = 'L1'", (ctx.settings.MAX_TOUCHES,))
    elif block == "flag_off":
        flags(ctx)
    elif block == "nudge_only":
        flags(ctx, nudge=True)
    await ticks(ctx, port, day=2)
    assert len(port.sent_to("L1")) == 1 and goal_rows(env, "budget_winback") == [] and port.quotes() == ["pass_founder"]


@pytest.mark.parametrize("restart", [False, True])
async def test_a_fresh_no_stops_a_pending_winback(env, restart):
    """A win-back send that failed (503) or was cut by a crash is not resumed once the lead has written again."""
    ctx, port = await refused(env)
    port.send_errors = [SandboxRetryable(503, "busy")]
    await ticks(ctx, port, n=1, day=2)
    assert goal_rows(env, "budget_winback") == [("pending", "503: busy")] and len(port.sent_to("L1")) == 2
    env.conn.execute("update decisions set next_attempt_at = now() where status = 'pending'")  # backoff elapsed
    if restart:  # a fresh process resumes the outbox
        ctx = await boot(env, port, Router(Signal=signal))
        flags(ctx, winback=True)
        ctx.sim_day = 2
    await say(ctx, port, REFUSALS[2], "e9")  # applied before the outbox resumes
    await ticks(ctx, port, n=2, day=3)
    assert len(port.sent_to("L1")) == 2  # the failed try only
    assert goal_rows(env, "budget_winback") == [("denied", "stale_approval: lead is refused")]
    assert status(env) == "refused"


@pytest.mark.parametrize("flag", ["nudge", "winback"])
async def test_a_new_flag_alone_makes_no_fast_reply(env, flag):
    ctx, port = await offered(env)
    flags(ctx, **{flag: True})  # FAST_REPLY off
    env.conn.execute("update quotes set expires_day = -1 where lead_id = 'L1'")
    writes = len([c for c in ctx.llm._client.calls if c["text_format"].__name__ == "WriterOut"])
    await say(ctx, port, "Bilet fiyatı ne kadar?", "e1")
    await ticks(ctx, port, n=3)
    assert goal_rows(env, "fast_reply") == [] and port.quotes() == ["pass_founder"] and len(port.sent_to("L1")) == 1
    assert len([c for c in ctx.llm._client.calls if c["text_format"].__name__ == "WriterOut"]) == writes


async def test_no_nudge_above_a_stated_budget(env):
    ctx, port = await offered(env)  # founder 231.20
    ctx.settings = ctx.settings.model_copy(update={"FAST_REPLY": True, "BUDGET_TIER": True, "TRUST_NUDGE": True})
    await say(ctx, port, "bütçem $100", "e1")
    sent = len(port.sent_to("L1"))
    await say(ctx, port, POSITIVE, "e2")
    await ticks(ctx, port)
    assert len(port.sent_to("L1")) == sent and nudges(env) == []


async def test_no_fitting_tier_sends_nothing_and_records_nothing(env):
    ctx, port = await refused(env, "~$100", interest="pass_student", events=(eligibility("pass_student", ok=False),))
    await ticks(ctx, port, n=3, day=2)
    assert len(port.sent_to("L1")) == 1 and goal_rows(env, "budget_winback") == []
    assert port.quotes() == ["pass_community"]
    port.batches = [[eligibility("pass_student", eid="el-2")]]  # approved later: now a tier fits (lead_013/015)
    await loop.tick(ctx)
    assert goal_rows(env, "budget_winback") == [("done", None)] and latest(env)[1] == "pass_student"


async def test_a_server_price_above_the_budget_is_not_stored_and_sends_nothing(env):
    ctx, port = await refused(env, prices={"pass_community": "199.00"})  # list price 149
    old = latest(env)
    await ticks(ctx, port, n=3, day=2)
    assert port.quotes() == ["pass_founder", "pass_community"]  # asked once, never again
    assert latest(env) == old and len(port.sent_to("L1")) == 1
    assert goal_rows(env, "budget_winback") == [("dead", "budget_winback: no fit")]


async def test_a_lead_that_saw_a_fitting_quote_gets_nothing(env):
    ctx, port = await refused(env, "~$260")  # the founder offer was 231.20
    await ticks(ctx, port, n=2, day=2)
    assert len(port.sent_to("L1")) == 1 and goal_rows(env, "budget_winback") == [] and len(port.quotes()) == 1


async def test_any_other_action_to_a_refused_lead_is_denied(env):
    ctx, port = await refused(env, refusal=REFUSALS[2])
    ctx.settings = ctx.settings.model_copy(update={"FAST_REPLY": True, "BUDGET_TIER": True, "TRUST_NUDGE": True})
    await say(ctx, port, "Etkinlik nerede?", "e3")  # a question a fast reply would answer
    await say(ctx, port, POSITIVE, "e4")  # a message a nudge would answer
    await ticks(ctx, port, day=4)
    assert len(port.sent_to("L1")) == 1 and status(env) == "refused"
    async with env.pool.connection() as conn:
        for action, goal, text in [("offer", "offer", None), ("follow_up", "fast_reply", "Merkezde."),
                                   ("follow_up", "trust_nudge", "Fiyat {{price}}."), ("ask", "motivation", None)]:
            d = Decision(action_type=action, channel="whatsapp", goal=goal, values={}, predicted={})
            did = await db.new_decision(conn, "L1", ctx.sim_day, d)
            assert await loop._gate(ctx, conn, ProposedAction(
                lead_id="L1", action_type=action, channel="whatsapp", goal=goal, ticket_type=None, source="agent",
                text=text, decision_id=did)) is None
    assert {r[0].split(":")[0] for r in rows(env.conn, "select deny_reason from decisions where status = 'denied'")} \
        == {"LEAD_STATE"}


# A: TRUST_NUDGE ------------------------------------------------------------------------------------------------------

def nudges(env):
    return goal_rows(env, "trust_nudge")


async def test_happy_path_after_a_fast_reply(env):
    ctx, port = await offered(env)
    flags(ctx, nudge=True, fast=True)
    await say(ctx, port, "Bilet fiyatı ne kadar?", "e1")
    assert len(port.sent_to("L1")) == 2  # the fast reply with the price
    await say(ctx, port, POSITIVE, "e2")
    sends = port.sent_to("L1")
    assert len(sends) == 3 and sends[2][2] == "whatsapp"
    assert_clean(sends[2][3], latest_quote(env))
    assert "231.20 USD" in sends[2][3] and nudges(env) == [("done", None)]
    assert len(port.quotes()) == 1  # the valid quote is reused
    await say(ctx, port, "Teşekkürler, içim rahatladı.", "e3")  # a second positive message
    await ticks(ctx, port, day=3)
    assert len(port.sent_to("L1")) == 3 and len(nudges(env)) == 1


async def test_yes_after_the_nudge_orders(env):
    ctx, port = await offered(env)
    flags(ctx, nudge=True)  # FAST_REPLY off: the nudge works alone
    await say(ctx, port, POSITIVE, "e1")
    assert nudges(env) == [("done", None)] and len(port.sent_to("L1")) == 2
    qid = latest(env)[0]
    await say(ctx, port, "evet alıyorum", "e2", approval(qid, "ap1"))
    [confirm] = port.sent_to("L1", "confirm")
    assert confirm[2] == qid and status(env) == "won"


async def test_an_expired_quote_is_quoted_again_for_the_same_tier(env):
    ctx, port = await offered(env)
    flags(ctx, nudge=True)
    env.conn.execute("update quotes set expires_day = -1 where lead_id = 'L1'")
    old = latest(env)[0]
    await say(ctx, port, POSITIVE, "e1")
    assert port.quotes() == ["pass_founder", "pass_founder"]
    q = latest_quote(env)
    assert q.quote_id != old and str(q.price) == "231.20"
    assert_clean(port.sent_to("L1")[-1][3], q)
    assert nudges(env) == [("done", None)]


@pytest.mark.parametrize("block", ["question", "answered", "hedge", "not_asked", "consent", "touch_cap", "flag_off",
                                   "winback_only"])
async def test_no_nudge(env, block):
    ctx, port = await offered(env)
    flags(ctx, nudge=block not in ("flag_off", "winback_only"), winback=block == "winback_only")
    text = {"question": "Güven verdi, peki etkinlik nerede?", "hedge": "Teşekkürler ama yine de düşüneceğim."}.get(
        block, POSITIVE)
    if block == "not_asked":
        env.conn.execute("update leads set close_asked = false where lead_id = 'L1'")
    elif block == "consent":
        env.conn.execute("update consents set state = 'opted_out' where lead_id = 'L1'")
    elif block == "touch_cap":
        env.conn.execute("update leads set touches = %s where lead_id = 'L1'", (ctx.settings.MAX_TOUCHES,))
    elif block == "answered":  # a contact went out after the message (here: while the flag was off)
        flags(ctx)
        await say(ctx, port, text, "e1")
        env.conn.execute("insert into decisions (lead_id, sim_day, action_type, channel, goal, status, request)"
                         " values ('L1', 0, 'follow_up', 'whatsapp', 'human', 'done', '{}')")
        flags(ctx, nudge=True)
        await ticks(ctx, port)
    if block != "answered":
        await say(ctx, port, text, "e1")
    await ticks(ctx, port)
    assert len(port.sent_to("L1")) == 1 and nudges(env) == []
