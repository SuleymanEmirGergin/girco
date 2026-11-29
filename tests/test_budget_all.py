"""BUDGET_ALL (design 2026-11-29 skor-kaldiraclari 3, min) in the loop, on the fake sandbox's tiers
(student 49 approval, community 149, founder 289 with EARLY20 -> 231.2, investor 690 approval)."""
import os

os.environ.setdefault("FAKE_ADMIN", "1")  # before fake_sandbox.app is imported (test_loop's e2e uses /admin/reset)

from decimal import Decimal  # noqa: E402

import pytest  # noqa: E402

from agent import db, loop  # noqa: E402
from agent.contracts import Lead  # noqa: E402
from agent.llm.lint import LintOut  # noqa: E402
from agent.llm.write import WriterOut, _fb  # noqa: E402
from agent.sandbox.errors import error_for  # noqa: E402
from agent.twin.policy import Decision  # noqa: E402
from tests.test_budget_tier import TierPort, approval, eligibility, latest  # noqa: E402
from tests.test_close_more import REFUSALS, assert_clean, goal_rows, latest_quote, signal, status, ticks  # noqa: E402
from tests.test_loop import Router, boot, env, ev, rows  # noqa: E402,F401 (env: fixture)

SOFT = "biraz düşüneyim"
OBJECTION = "bu fiyat bütçemin üzerinde"
LEAD_007 = "Hi, that's above my budget; I'm looking to spend around $180."
INVESTOR = (eligibility("pass_investor"),)
SOLD = error_for(409, '{"error": {"code": "TIER_SOLD_OUT", "message": "no seats", "request_id": "r",'
                      ' "retryable": false}}')


def flags(ctx, on=True, tier=True):
    ctx.settings = ctx.settings.model_copy(update={"BUDGET_ALL": on, "BUDGET_TIER": tier, "FAST_REPLY": True})


def port_for(interest, events=(), **kw):
    return TierPort([Lead(lead_id="L1", region="EU", channels=["whatsapp"],
                          persona={"lang": "tr", "interested_tier": interest})], batches=[list(events)], **kw)


async def offered(env, interest="pass_investor", events=INVESTOR, on=True, client=None, **kw):
    """Tick 1: the offer of the lead's default tier (one quote, close_asked)."""
    port = port_for(interest, events, **kw)
    ctx = await boot(env, port, client or Router(Signal=signal))
    flags(ctx, on)
    await loop.tick(ctx)
    assert len(port.sent_to("L1")) == 1 and len(port.quotes()) == 1
    return ctx, port


async def say(ctx, port, *texts, eid="e", extra=()):
    """The texts arrive in one batch: the last one is the lead's latest written message."""
    port.batches = [[*(ev(f"{eid}{i}", "L1", t, channel="whatsapp", day=0) for i, t in enumerate(texts)), *extra]]
    await loop.tick(ctx)


def answers(env):
    return goal_rows(env, "budget_answer")


def lead_row(env):
    return rows(env.conn, "select status, close_asked, touches from leads where lead_id = 'L1'")[0]


async def soft_not_now(env, on=True):
    ctx, port = await offered(env, on=on)
    await say(ctx, port, "bütçem yaklaşık $450", SOFT)
    assert len(port.sent_to("L1")) == 1 and answers(env) == []  # day 0: MIN_GAP holds it, no try used
    return ctx, port


async def test_one_budget_answer_after_a_soft_not_now(env):
    ctx, port = await soft_not_now(env)
    before = lead_row(env)
    await ticks(ctx, port, day=2)
    sends = port.sent_to("L1")
    assert len(sends) == 2 and sends[1][2] == "whatsapp"
    q = latest_quote(env)
    assert (q.ticket_type, str(q.price)) == ("pass_founder", "231.20")
    assert "Founder Pass" in sends[1][3] and "bütçe" in sends[1][3]
    assert_clean(sends[1][3], q)
    assert answers(env) == [("done", None)]
    after = lead_row(env)
    assert after[:2] == before[:2] and after[2] == before[2] + 1


async def test_budget_answer_is_once(env):
    ctx, port = await soft_not_now(env)
    await ticks(ctx, port, day=2)
    n = len(port.sent_to("L1"))
    await ticks(ctx, port, day=5)
    ctx = await boot(env, port, Router(Signal=signal))
    flags(ctx)
    await ticks(ctx, port, day=6)
    await say(ctx, port, "hâlâ düşünüyorum", eid="s")
    await ticks(ctx, port, day=9)
    assert len(port.sent_to("L1")) == n and len(answers(env)) == 1


async def test_yes_after_the_budget_answer_orders_once(env):
    ctx, port = await soft_not_now(env)
    await ticks(ctx, port, day=2)
    qid = latest(env)[0]
    await say(ctx, port, "evet alıyorum", eid="y", extra=(approval(qid, "ap1"),))
    [confirm] = port.sent_to("L1", "confirm")
    assert confirm[2] == qid and status(env) == "won"
    await ticks(ctx, port, day=4)
    assert len(port.sent_to("L1", "confirm")) == 1
    assert rows(env.conn, "select count(*) from orders where lead_id = 'L1'") == [(1,)]


@pytest.mark.parametrize("student", [False, True])
async def test_lead_013_shape_with_and_without_student(env, student):
    events = INVESTOR + ((eligibility("pass_student"),) if student else ())
    ctx, port = await offered(env, events=events)
    await say(ctx, port, "bütçem yaklaşık $100", SOFT)
    await ticks(ctx, port, n=3, day=2)
    if student:
        assert answers(env) == [("done", None)] and latest(env)[1:] == ("pass_student", Decimal("49.00"))
        assert_clean(port.sent_to("L1")[-1][3], latest_quote(env))
    else:
        assert answers(env) == [] and port.quotes() == ["pass_investor"] and len(port.sent_to("L1")) == 1


async def lead_007(env, on=True):
    """549 offered, then quoted again by a fast reply to a price question: twice."""
    ctx, port = await offered(env, prices={"pass_investor": "549.00"}, on=on)
    await say(ctx, port, "Bilet fiyatı ne kadar?", eid="p")
    assert [("549.00" in s[3]) for s in port.sent_to("L1")] == [True, True]
    return ctx, port


async def test_objection_without_an_amount_never_requotes(env):
    ctx, port = await lead_007(env)
    await say(ctx, port, OBJECTION, eid="o")
    first = port.sent_to("L1")[2:]
    assert len(first) == 1 and "231.20 USD" in first[0][3] and "Founder Pass" in first[0][3]
    await say(ctx, port, OBJECTION, eid="q")
    await ticks(ctx, port, n=2, day=2)
    await ticks(ctx, port, n=2, day=5)
    after = [s[3] for s in port.sent_to("L1")[2:]]
    assert not any("549.00" in t for t in after)
    assert len(after) == 1 or "149.00 USD" in after[1]  # Community, or silence
    prices = [p for t in after for p in ("231.20 USD", "149.00 USD") if p in t]
    assert len(prices) == len(set(prices))  # no price said twice after the objection


async def test_flag_off_the_objection_requotes_the_same_price(env):
    """The architect's hunch: "fiyat" trips asks_price, so without BUDGET_ALL the objected 549 goes out a third time."""
    ctx, port = await lead_007(env, on=False)
    await say(ctx, port, OBJECTION, eid="o")
    assert sum("549.00" in s[3] for s in port.sent_to("L1")) == 3


async def test_an_objection_while_awaiting_eligibility_waits(env):
    """No cheaper quote may be taken yet and the quote above the cap is never said: no decision, no write, no send."""
    ctx, port = await offered(env, "pass_founder", events=(), prices={"pass_founder": "549.00"})
    env.conn.execute("insert into kv (key, value) values ('eligibility_asked', '{\"L1\": 0}')"
                     " on conflict (key) do update set value = excluded.value")
    before = rows(env.conn, "select count(*) from decisions where goal = 'fast_reply'")
    await say(ctx, port, OBJECTION, eid="o")
    await loop.tick(ctx)
    assert len(port.sent_to("L1")) == 1 and port.quotes() == ["pass_founder"]
    assert rows(env.conn, "select count(*) from decisions where goal = 'fast_reply'") == before


async def at_the_cap(env, text):
    ctx, port = await lead_007(env)
    env.conn.execute("update leads set touches = %s where lead_id = 'L1'", (ctx.settings.MAX_TOUCHES,))
    await say(ctx, port, text, eid="c")
    assert len(port.sent_to("L1")) == 2 and answers(env) == []  # day 0: MIN_GAP, and no fast reply at the cap
    return ctx, port


async def test_lead_007_live_gets_one_budget_answer_as_the_sixth_touch(env):
    ctx, port = await at_the_cap(env, LEAD_007)
    await ticks(ctx, port, day=2)
    sends = port.sent_to("L1")
    assert len(sends) == 3 and answers(env) == [("done", None)]
    q = latest_quote(env)
    assert (q.ticket_type, str(q.price)) == ("pass_community", "149.00") and "Community Pass" in sends[2][3]
    assert_clean(sends[2][3], q)
    assert lead_row(env)[2] == ctx.settings.MAX_TOUCHES + 1
    await say(ctx, port, "bütçem $120, hâlâ düşünüyorum", eid="d")  # a later budget message gets nothing
    await ticks(ctx, port, n=2, day=5)
    assert len(port.sent_to("L1")) == 3 and len(answers(env)) == 1
    assert {r[0] for r in rows(env.conn, "select split_part(deny_reason, ':', 1) from decisions"
                                         " where status = 'denied' and sim_day = 5")} <= {"TOUCH_CAP"}


async def test_a_soft_refusal_at_the_cap_gets_nothing(env):
    ctx, port = await at_the_cap(env, REFUSALS[0])
    await ticks(ctx, port, n=2, day=2)
    assert len(port.sent_to("L1")) == 2 and answers(env) == [] and port.quotes() == ["pass_investor"]


async def message_only(env, interest, text, on=True, tier=True, **kw):
    """The lead exists and wrote text, nothing was offered yet."""
    port = port_for(interest, **kw)
    ctx = await boot(env, port, Router(Signal=signal))
    flags(ctx, on, tier)
    async with env.pool.connection() as conn:
        await loop._refresh_leads(ctx, conn)
    env.conn.execute("insert into messages (lead_id, channel, direction, text, sim_day)"
                     " values ('L1', 'whatsapp', 'in', %s, 0)", (text,))
    return ctx, port


OFFER = Decision(action_type="offer", channel="whatsapp", goal="offer", values={}, predicted={})


async def test_unaffordable_default_offer_quotes_the_fitting_tier(env):
    ctx, port = await message_only(env, "pass_founder", "bütçem $200")
    async with env.pool.connection() as conn:
        assert await loop._message(ctx, conn, "L1", OFFER) == "done"
    assert port.quotes() == ["pass_community"] and latest(env)[1:] == ("pass_community", Decimal("149.00"))
    assert rows(env.conn, "select ticket_type from decisions where action_type = 'offer'") == [("pass_community",)]
    text = port.sent_to("L1")[-1][3]
    assert "149.00 USD" in text and "231" not in text and "289" not in text


async def test_offer_with_no_fit_says_nothing(env):
    ctx, port = await message_only(env, "pass_community", "bütçem $100")
    async with env.pool.connection() as conn:
        assert await loop._message(ctx, conn, "L1", OFFER) == "wait"
    assert rows(env.conn, "select count(*) from decisions") == [(0,)] and port.quotes() == []
    assert port.sent_to("L1") == []


async def test_a_sold_out_alternative_above_the_cap_is_not_stored_or_offered(env):
    ctx, port = await message_only(env, "pass_community", "bütçem $200", quote_errors=[SOLD])
    async with env.pool.connection() as conn:
        assert await loop._message(ctx, conn, "L1", OFFER) == "wait"  # community sold out, the founder alt is 231.20
        assert await loop._message(ctx, conn, "L1", OFFER) == "wait"  # the same day: not asked again
    assert port.quotes() == ["pass_community", "pass_founder"]
    assert rows(env.conn, "select count(*) from quotes") == [(0,)] and port.sent_to("L1") == []
    assert rows(env.conn, "select status, deny_reason from decisions") == [("dead", "budget: no fit")]


async def test_refused_lead_gets_nothing(env):
    ctx, port = await offered(env, "pass_founder", events=())
    await say(ctx, port, "~$180", REFUSALS[0])
    assert status(env) == "refused"
    for day in (2, 5, 9):
        await ticks(ctx, port, day=day)
    assert len(port.sent_to("L1")) == 1 and answers(env) == []


async def test_touch_cap_lead_gets_nothing(env):
    ctx, port = await soft_not_now(env)
    env.conn.execute("update leads set touches = %s where lead_id = 'L1'", (ctx.settings.MAX_TOUCHES,))
    await ticks(ctx, port, n=3, day=2)
    assert len(port.sent_to("L1")) == 1 and answers(env) == [] and port.quotes() == ["pass_investor"]


async def test_min_gap_does_not_use_up_the_try(env):
    ctx, port = await soft_not_now(env)
    await ticks(ctx, port, n=3, day=1)
    assert answers(env) == [] and len(port.sent_to("L1")) == 1
    await ticks(ctx, port, day=2)
    assert answers(env) == [("done", None)]


async def test_post_gate_text_with_price_falls_back(env):
    client = Router(Signal=signal, WriterOut=WriterOut(text="Güncel fiyatınız {{price}}.", abstain=False),
                    LintOut=LintOut(ok=True, violations=[]))
    ctx, port = await offered(env, "pass_founder", events=(), client=client)  # 231.20
    env.conn.execute("insert into messages (lead_id, channel, direction, text, sim_day)"
                     " values ('L1', 'whatsapp', 'in', 'bütçem $100', 0)")
    ctx.sim_day = 2
    d = Decision(action_type="follow_up", channel="whatsapp", goal="follow_up", values={}, predicted={})
    async with env.pool.connection() as conn:
        assert await loop._message(ctx, conn, "L1", d) == "done"
    text = port.sent_to("L1")[-1][3]
    assert text == _fb("follow_up", "follow_up", "whatsapp", "tr") and "231" not in text


async def test_newer_amount_replaces_older_implicit_caps(env):
    ctx, port = await message_only(env, "pass_founder", "merhaba")

    def at(sql, args, minutes):
        env.conn.execute(sql.replace("NOW", f"now() - interval '{minutes} minutes'"), args)

    q = ("insert into quotes (quote_id, lead_id, ticket_type, price, currency, expires_day, created_at)"
         " values (%s, 'L1', 'pass_investor', 549, 'USD', 30, NOW)")
    m = ("insert into messages (lead_id, channel, direction, text, sim_day, created_at)"
         " values ('L1', 'whatsapp', 'in', %s, 0, NOW)")

    async def cap():
        async with env.pool.connection() as conn:
            return await db.budget_cap(conn, "L1")

    at(q, ("QA",), 50)
    at(m, (OBJECTION,), 40)
    assert await cap() == Decimal("548.99")
    at(m, ("bütçem $600",), 30)  # raised: replaces the older implicit cap
    assert await cap() == Decimal("600")
    at(m, (OBJECTION,), 20)  # a newer objection counts again
    assert await cap() == Decimal("548.99")
    at(m, ("bütçem $100",), 10)  # lowered
    assert await cap() == Decimal("100")


async def test_flag_off_unchanged(env):
    ctx, port = await soft_not_now(env, on=False)
    await ticks(ctx, port, n=3, day=2)
    assert answers(env) == [] and port.quotes() == ["pass_investor"]
    async with env.pool.connection() as conn:
        assert await loop._cap(ctx, conn, "L1") is None


async def test_flag_off_offer_is_todays_tier(env):
    ctx, port = await message_only(env, "pass_founder", "bütçem $200", on=False, tier=False)
    async with env.pool.connection() as conn:
        assert await loop._message(ctx, conn, "L1", OFFER) == "done"
    assert port.quotes() == ["pass_founder"]
