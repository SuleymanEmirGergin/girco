"""BUDGET_TIER (design 2026-11-29 butce-katman): the budget fast reply in the loop, on the fake sandbox's tiers
(student 49 approval, community 149, founder 289 with EARLY20 -> 231.2, investor 690 approval)."""
import os

os.environ.setdefault("FAKE_ADMIN", "1")  # before fake_sandbox.app is imported (test_loop's e2e uses /admin/reset)

import re  # noqa: E402
from decimal import Decimal  # noqa: E402

import pytest  # noqa: E402

from agent import loop  # noqa: E402
from agent.contracts import Event, Lead, Quote, SandboxRetryable  # noqa: E402
from agent.llm.lint import LintOut  # noqa: E402
from agent.llm.write import WriterOut  # noqa: E402
from agent.safety.gate import price_text  # noqa: E402
from agent.sandbox.errors import error_for  # noqa: E402
from fake_sandbox import app as fake  # noqa: E402
from tests.test_loop import Router, StubPort, boot, ev, rows, sure_signal, env  # noqa: E402,F401 (env: fixture)

# the same mapping and order as HttpSandbox.get_policies
POLICIES = {"banned_claims": [], "ticket_types": sorted(
    [{"ticket_type": t["id"], "name": t["name"], "list_price": float(t["price_usd"]), "currency": "USD",
      "requires_approval": t["requires_approval"]} for t in fake.TIERS],
    key=lambda t: (t["requires_approval"], t["list_price"]))}


class TierPort(StubPort):
    """StubPort quoting like the fake sandbox: list price, then its best campaign when campaigns is on.
    prices: a server final price per tier that overrides that (e.g. above a stale list price)."""

    def __init__(self, leads, campaigns=True, prices=None, **kw):
        super().__init__(leads, **kw)
        self.campaigns, self.prices = campaigns, prices or {}

    async def get_policies(self):
        return POLICIES

    async def create_quote(self, lead_id, ticket_type, idem_key):
        self.writes.append(("quote", lead_id, idem_key, ticket_type))
        if self.quote_errors and (e := self.quote_errors.pop(0)):
            raise e
        price = Decimal(str(next(t["price_usd"] for t in fake.TIERS if t["id"] == ticket_type)))
        pct = max(fake._campaigns(ticket_type).values(), default=0) if self.campaigns else 0
        price -= (price * Decimal(str(pct))).quantize(Decimal("0.01"))
        price = Decimal(self.prices.get(ticket_type, price))
        return Quote(quote_id=f"Q{len(self.writes)}-{ticket_type}", lead_id=lead_id, ticket_type=ticket_type,
                     price=price, currency="USD", expires_day=30, raw={})

    def quotes(self, lead_id="L1"):
        return [w[3] for w in self.sent_to(lead_id, "quote")]


def eligibility(tier, ok=True, eid=None):
    return Event(event_id=eid or f"el-{tier}", lead_id="L1", type="eligibility", channel=None, text=None, sim_day=0,
                 payload={"raw": {"event_type": f"eligibility.{'approved' if ok else 'rejected'}",
                                  "payload": {"tier_id": tier}}})


def approval(quote_id, eid):
    return Event(event_id=eid, lead_id="L1", type="approval", channel=None, text=None, sim_day=0,
                 payload={"raw": {"event_type": "customer.approval_recorded",
                                  "payload": {"quote_id": quote_id, "approval_id": f"appr-{eid}"}}})


def flags(ctx, budget=True, campaigns=True):
    ctx.settings = ctx.settings.model_copy(update={"FAST_REPLY": True, "BUDGET_TIER": budget,
                                                   "APPLY_CAMPAIGNS": campaigns})


async def offered(env, interest, events=(), campaigns=True, port_campaigns=None, budget=True, client=None, **kw):
    """Tick 1: the offer of the lead's default tier (one quote). Returns ctx, port and the client."""
    port = TierPort([Lead(lead_id="L1", region="EU", channels=["whatsapp"],
                          persona={"lang": "tr", "interested_tier": interest})],
                    campaigns=campaigns if port_campaigns is None else port_campaigns, batches=[list(events)], **kw)
    client = client or Router(Signal=sure_signal)
    ctx = await boot(env, port, client)
    flags(ctx, budget, campaigns)
    await loop.tick(ctx)
    assert len(port.sent_to("L1")) == 1 and len(port.quotes()) == 1
    return ctx, port, client


async def say(ctx, port, text, eid="e1"):
    port.batches = [[ev(eid, "L1", text, channel="whatsapp", day=0)]]
    await loop.tick(ctx)


def latest(env):
    return rows(env.conn, "select quote_id, ticket_type, price from quotes where lead_id = 'L1'"
                          " order by created_at desc, quote_id desc limit 1")[0]


def fast_rows(env):
    return rows(env.conn, "select status, deny_reason from decisions where goal = 'fast_reply' order by id")


def hint(env, price="231.20"):
    """Another lead's unexpired Founder quote within the budget: the server's proof a campaign can make it fit."""
    env.conn.execute("insert into quotes (quote_id, lead_id, ticket_type, price, currency, expires_day)"
                     " values ('QH', 'L2', 'pass_founder', %s, 'USD', 30)", (price,))


def over_prices(env):
    """The prices of the quotes the budget reply asked for and did not keep (above the budget)."""
    [(over,)] = rows(env.conn, """select "values"->'budget_over' from decisions where goal = 'fast_reply'"""
                               " and \"values\" ? 'budget_over'")
    return [o["price"] for o in over]


def assert_none_reply(env, port):
    text = port.sent_to("L1")[-1][3]
    assert not re.search(r"\d", text) and "?" not in text and "bütçeye uyan bir bilet seçeneğimiz yok" in text
    assert fast_rows(env)[-1] == ("done", None)


async def quiet_ticks(ctx, port, env, n=3):
    """n more ticks without events: the message stays answered, no quote, no decision, no send."""
    before = (port.quotes(), fast_rows(env), len(port.sent_to("L1")))
    for _ in range(n):
        port.batches = [[]]
        await loop.tick(ctx)
    assert (port.quotes(), fast_rows(env), len(port.sent_to("L1"))) == before


def assert_budget_reply(env, port, tier, price, name):
    qid, got_tier, got_price = latest(env)
    assert (got_tier, got_price) == (tier, Decimal(price))
    text = port.sent_to("L1")[-1][3]
    q = Quote(quote_id=qid, lead_id="L1", ticket_type=tier, price=got_price, currency="USD", expires_day=30, raw={})
    assert price_text(q) in text and name in text and "?" not in text and "{" not in text
    assert fast_rows(env)[-1] == ("done", None)
    return qid


# design 7 table ----------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("campaigns, price", [(True, "231.20"), (False, "289.00")])
async def test_450_with_an_investor_quote_gets_the_founder_pass(env, campaigns, price):
    ctx, port, _ = await offered(env, "pass_investor", [eligibility("pass_investor")], campaigns=campaigns)
    assert port.quotes() == ["pass_investor"]
    await say(ctx, port, "bütçem yaklaşık $450")
    assert port.quotes() == ["pass_investor", "pass_founder"]  # no probe: the investor price is already known
    assert_budget_reply(env, port, "pass_founder", price, "Founder Pass")


async def test_450_again_with_the_founder_quote_does_not_trigger(env):
    ctx, port, client = await offered(env, "pass_founder")
    assert latest(env)[1:] == ("pass_founder", Decimal("231.20"))
    touches = rows(env.conn, "select touches from leads where lead_id = 'L1'")
    writes = len([c for c in client.calls if c["text_format"].__name__ == "WriterOut"])
    await say(ctx, port, "bütçem yaklaşık $450")
    assert len(port.sent_to("L1")) == 1 and port.quotes() == ["pass_founder"]
    assert fast_rows(env) == [("dead", "fast_reply: no answer")]
    assert len([c for c in client.calls if c["text_format"].__name__ == "WriterOut"]) == writes  # writer not asked
    assert rows(env.conn, "select touches from leads where lead_id = 'L1'") == touches
    await loop.tick(ctx)  # answered: not tried again
    assert len(fast_rows(env)) == 1


async def test_180_with_the_founder_quote_gets_community(env):
    ctx, port, _ = await offered(env, "pass_founder")
    hint(env)  # even with a hint: the cheapest tier above 180 is the current quote's tier
    await say(ctx, port, "~$180")
    assert port.quotes() == ["pass_founder", "pass_community"]
    assert_budget_reply(env, port, "pass_community", "149.00", "Community Pass")


async def test_260_without_a_quote_probes_the_founder_campaign(env):
    ctx, port, _ = await offered(env, "pass_founder")
    env.conn.execute("update quotes set expires_day = -1 where lead_id = 'L1'")  # no valid quote
    hint(env)
    await say(ctx, port, "~$260")
    assert port.quotes() == ["pass_founder", "pass_founder"]  # community is never asked for
    assert_budget_reply(env, port, "pass_founder", "231.20", "Founder Pass")


@pytest.mark.parametrize("campaigns, with_hint", [(False, True), (True, False)])
async def test_260_without_campaigns_or_hint_gets_community(env, campaigns, with_hint):
    ctx, port, _ = await offered(env, "pass_founder", campaigns=campaigns)
    env.conn.execute("update quotes set expires_day = -1 where lead_id = 'L1'")
    if with_hint:
        hint(env)
    await say(ctx, port, "~$260")
    assert port.quotes() == ["pass_founder", "pass_community"]
    assert_budget_reply(env, port, "pass_community", "149.00", "Community Pass")


async def test_260_probe_that_does_not_fit_is_not_stored(env):
    ctx, port, _ = await offered(env, "pass_founder", port_campaigns=False)  # the server gives no campaign
    env.conn.execute("update quotes set expires_day = -1 where lead_id = 'L1'")
    hint(env)
    await say(ctx, port, "~$260")
    assert port.quotes() == ["pass_founder", "pass_founder", "pass_community"]  # probe, then base: newest on server
    assert rows(env.conn, "select ticket_type, price from quotes where lead_id = 'L1' order by created_at") == [
        ("pass_founder", Decimal("289.00")), ("pass_community", Decimal("149.00"))]  # the probe is not stored
    qid = assert_budget_reply(env, port, "pass_community", "149.00", "Community Pass")
    assert port.sent_to("L1", "quote")[-1][2].endswith("|b:pass_community") and qid.endswith("pass_community")
    assert over_prices(env) == ["289.00"]


async def test_100_without_student_eligibility_says_nothing_fits(env):
    ctx, port, _ = await offered(env, "pass_student", [eligibility("pass_student", ok=False)])
    assert port.quotes() == ["pass_community"]
    await say(ctx, port, "~$100")
    assert port.quotes() == ["pass_community"]  # no quote at all
    assert_none_reply(env, port)
    assert len(fast_rows(env)) == 1


async def test_100_with_student_eligibility_gets_the_student_pass(env):
    ctx, port, _ = await offered(env, "pass_community", [eligibility("pass_student")])
    await say(ctx, port, "~$100")
    assert port.quotes() == ["pass_community", "pass_student"]
    assert_budget_reply(env, port, "pass_student", "49.00", "Student Pass")


# around the table --------------------------------------------------------------------------------------------------

async def test_a_sold_out_base_falls_to_the_next_tier_that_fits(env):
    sold = error_for(409, '{"error": {"code": "TIER_SOLD_OUT", "message": "no seats", "request_id": "r",'
                          ' "retryable": false}}')
    ctx, port, _ = await offered(env, "pass_investor", [eligibility("pass_investor")], quote_errors=[None, sold])
    await say(ctx, port, "bütçem yaklaşık $450")
    assert port.quotes() == ["pass_investor", "pass_founder", "pass_community"]
    assert_budget_reply(env, port, "pass_community", "149.00", "Community Pass")


@pytest.mark.parametrize("written, used", [("Founder Pass bütçenize uyuyor, güncel fiyatı {{price}}.", True),
                                           ("Founder Pass bütçenize uyuyor.", False)])  # no price: the template
async def test_the_writer_text_needs_the_price(env, written, used):
    client = Router(Signal=sure_signal, WriterOut=WriterOut(text=written, abstain=False),
                    LintOut=LintOut(ok=True, violations=[]))
    ctx, port, _ = await offered(env, "pass_investor", [eligibility("pass_investor")], client=client)
    await say(ctx, port, "bütçem yaklaşık $450")
    text = port.sent_to("L1")[-1][3]
    assert "231.20 USD" in text and (text == written.replace("{{price}}", "231.20 USD")) is used


async def test_the_order_rides_on_the_new_budget_quote(env):
    ctx, port, _ = await offered(env, "pass_investor", [eligibility("pass_investor")])
    old = latest(env)[0]
    await say(ctx, port, "bütçem yaklaşık $450")
    new = latest(env)[0]
    assert new != old
    port.batches = [[ev("e2", "L1", "evet alıyorum", channel="whatsapp", day=0), approval(old, "ap1")]]
    await loop.tick(ctx)
    assert port.sent_to("L1", "confirm") == []  # a yes recorded on the old quote orders nothing
    port.batches = [[approval(new, "ap2")]]
    await loop.tick(ctx)
    [confirm] = port.sent_to("L1", "confirm")
    assert confirm[2] == new and confirm[4] == "appr-ap2"


async def test_an_offer_after_the_budget_reply_prices_the_same_tier(env):
    ctx, port, _ = await offered(env, "pass_founder")
    await say(ctx, port, "~$180")
    async with env.pool.connection() as conn:
        assert await loop._tier(ctx, conn, "L1") == "pass_community"  # the budget quote's tier
        env.conn.execute("update quotes set expires_day = -1 where lead_id = 'L1'")
        assert await loop._tier(ctx, conn, "L1") == "pass_community"  # no valid quote: the dearest tier that fits
        ctx.settings = ctx.settings.model_copy(update={"BUDGET_TIER": False})
        assert await loop._tier(ctx, conn, "L1") == "pass_founder"  # flag off: the old answer


async def test_flag_off_the_budget_sentence_gets_no_fast_reply(env):
    ctx, port, _ = await offered(env, "pass_founder", budget=False)
    await say(ctx, port, "~$180")
    assert len(port.sent_to("L1")) == 1 and port.quotes() == ["pass_founder"] and fast_rows(env) == []
    async with env.pool.connection() as conn:
        assert await loop._tier(ctx, conn, "L1") == "pass_founder"


async def test_the_budget_reply_does_not_ask_to_buy(env):
    ctx, port, _ = await offered(env, "pass_founder")
    env.conn.execute("update leads set close_asked = false where lead_id = 'L1'")
    await say(ctx, port, "~$180")
    assert_budget_reply(env, port, "pass_community", "149.00", "Community Pass")
    assert rows(env.conn, "select close_asked from leads where lead_id = 'L1'") == [(False,)]


# the budget branch never falls through: a fitting stored quote, budget_none, or the message closed ---------------

async def test_a_server_price_above_the_budget_is_not_stored_and_says_nothing_fits(env):
    ctx, port, _ = await offered(env, "pass_founder", prices={"pass_community": "199.00"})  # list price 149
    old = latest(env)
    await say(ctx, port, "~$180")
    assert port.quotes() == ["pass_founder", "pass_community"]
    assert latest(env) == old and over_prices(env) == ["199.00"]  # the 199 quote is never the lead's latest
    assert_none_reply(env, port)
    await quiet_ticks(ctx, port, env)


async def test_a_price_question_whose_fitting_tiers_are_all_sold_out_says_nothing_fits(env):
    sold = error_for(409, '{"error": {"code": "TIER_SOLD_OUT", "message": "no seats", "request_id": "r",'
                          ' "retryable": false}}')
    ctx, port, _ = await offered(env, "pass_investor", [eligibility("pass_investor")], port_campaigns=False,
                                 quote_errors=[None, None, sold])  # offer; probe 289 (no campaign); community sold out
    old = latest(env)
    hint(env)
    await say(ctx, port, "fiyatı ne kadar, bütçem $260")
    assert port.quotes() == ["pass_investor", "pass_founder", "pass_community"]
    assert latest(env) == old and over_prices(env) == ["289.00"]
    assert_none_reply(env, port)  # not the price branch with the investor quote
    await quiet_ticks(ctx, port, env)


async def test_a_failed_budget_quote_closes_the_message(env, monkeypatch):
    monkeypatch.setattr(loop, "QUOTE_BACKOFF_S", (0, 0))
    ctx, port, _ = await offered(env, "pass_founder", quote_errors=[None] + [SandboxRetryable(500, "busy")] * 3)
    await say(ctx, port, "fiyatı ne kadar, bütçem ~$180")  # a price question: never the founder quote's price
    assert port.quotes() == ["pass_founder"] + ["pass_community"] * 3  # the same key, retries used up
    assert len(port.sent_to("L1")) == 1  # no send, no price branch
    assert [r[0] for r in fast_rows(env)] == ["dead", "dead"] and fast_rows(env)[-1][1] == "fast_reply: no answer"
    assert rows(env.conn, "select status from leads where lead_id = 'L1'") != [("frozen",)]
    await quiet_ticks(ctx, port, env)


async def test_a_budget_price_question_while_awaiting_eligibility_waits(env):
    ctx, port, _ = await offered(env, "pass_founder")
    env.conn.execute("insert into kv (key, value) values ('eligibility_asked', '{\"L1\": 0}')"
                     " on conflict (key) do update set value = excluded.value")
    await say(ctx, port, "fiyatı ne kadar, bütçem ~$180")
    assert fast_rows(env) == [] and len(port.sent_to("L1")) == 1 and port.quotes() == ["pass_founder"]


async def test_a_replaced_budget_quote_closes_the_message(env, monkeypatch):
    ctx, port, _ = await offered(env, "pass_founder")
    lead_ctx = loop._lead_ctx

    async def newer_quote_first(ctx_, conn, lead_id):  # another quote lands between the budget quote and the gate
        await conn.execute("insert into quotes (quote_id, lead_id, ticket_type, price, currency, expires_day)"
                           " values ('QX', 'L1', 'pass_community', 149, 'USD', 30)")
        return await lead_ctx(ctx_, conn, lead_id)

    monkeypatch.setattr(loop, "_lead_ctx", newer_quote_first)
    await say(ctx, port, "~$180")
    monkeypatch.setattr(loop, "_lead_ctx", lead_ctx)
    assert len(port.sent_to("L1")) == 1 and fast_rows(env) == [("dead", "fast_reply: no answer")]
    assert rows(env.conn, "select count(*) from incidents where kind = 'budget_quote_replaced'") == [(1,)]
    await quiet_ticks(ctx, port, env)
