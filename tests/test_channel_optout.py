"""CHANNEL_OPTOUT (design 2026-11-29 skor-kaldiraclari 2) and the flag-independent consent sync (2.5)."""
import os

os.environ.setdefault("FAKE_ADMIN", "1")  # before fake_sandbox.app is imported (test_loop's e2e uses /admin/reset)

import pytest  # noqa: E402

from agent import db, executor, loop  # noqa: E402
from agent.contracts import Event, SandboxRetryable, Signal  # noqa: E402
from agent.twin import policy  # noqa: E402
from agent.twin.policy import Decision  # noqa: E402
from tests.test_budget_tier import approval, latest  # noqa: E402
from tests.test_loop import (  # noqa: E402,F401 (env: fixture)
    Router, StubPort, boot, env, ev, lead, message_of, rows, steps, sure_signal,
)

THREE = ("voice", "whatsapp", "email")
STOP_HERE = "Lütfen bu kanaldan benimle bir daha iletişime geçmeyin."  # sc_07 / lead_010, on email
OPT = Signal(intent="opt_out", intent_confidence=1.0, attrs=[])
NO = Signal(intent="no", intent_confidence=0.95, attrs=[])


def flag(ctx, on=True, **more):
    ctx.settings = ctx.settings.model_copy(update={"CHANNEL_OPTOUT": on, **more})


def server_stop(eid, channel, scope="channel", top=False, day=0):
    """The server's consent event as the client parses it; top: the fake sandbox's shape (scope beside type)."""
    raw = {"event_type": "consent.revoked", "payload": {"lead_id": "L1", "channel": channel}}
    if scope:
        (raw if top else raw["payload"])["scope"] = scope
    return Event(event_id=eid, lead_id="L1", type="opt_out", channel=channel, text=None, sim_day=day,
                 payload={"raw": raw})


def consents(env):
    return dict(rows(env.conn, "select channel, state from consents where lead_id = 'L1'"))


def status(env):
    return rows(env.conn, "select status from leads where lead_id = 'L1'")[0][0]


def sends(port):
    return [w[2] for w in port.sent_to("L1")]


async def seeded(env, channels=THREE):
    async with env.pool.connection() as conn:
        await db.upsert_leads(conn, [lead("L1", channels)])


async def apply(env, e, sig=OPT, on=True):
    async with env.pool.connection() as conn:
        await db.apply_intent(conn, "L1", e, sig, on)


async def ticks(ctx, port, *days):
    for d in days:
        ctx.sim_day = d
        port.batches = [[]]
        await loop.tick(ctx)


# apply_intent ----------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("text, channel, on, closed, lead_status", [
    (STOP_HERE, "email", True, {"email"}, "new"),  # channel-only
    (STOP_HERE, "email", False, {"email"}, "opted_out"),  # flag off: today's behaviour
    ("Bana hiç yazmayın", "email", True, {"email"}, "opted_out"),  # global
    ("Don't call or email me", "email", True, {"email"}, "opted_out"),  # ambiguous: two channels
    ("Bu kanaldan yazmayın, bilet de istemiyorum", "email", True, {"email"}, "opted_out"),  # ambiguous: a refusal
    ("Bana e-posta atmayın", "whatsapp", True, {"email"}, "new"),  # the named channel, not the inbound one
])
async def test_apply_intent_scope(env, text, channel, on, closed, lead_status):
    await seeded(env)
    await apply(env, ev("e1", "L1", text, channel=channel, day=3), on=on)
    assert {c for c, s in consents(env).items() if s == "opted_out"} == closed
    assert {c for c, s in consents(env).items() if s == "ok"} == set(THREE) - closed
    assert status(env) == lead_status
    assert rows(env.conn, "select source_event_id from consents where state = 'opted_out'") == [("e1",)]
    if lead_status != "opted_out":  # the stop day starts a MIN_GAP
        assert rows(env.conn, "select last_touch_day from leads") == [(3,)]


@pytest.mark.parametrize("scope, top, scoped", [
    ("channel", False, True), ("channel", True, True), ("all", False, False), (None, False, False)])
async def test_server_scope_field_decides(env, scope, top, scoped):
    await seeded(env)
    await apply(env, server_stop("s1", "email", scope, top))
    assert consents(env)["email"] == "opted_out" and consents(env)["whatsapp"] == "ok"
    assert status(env) == ("new" if scoped else "opted_out")


async def test_a_channel_stop_never_reopens_a_closed_lead(env):
    await seeded(env)
    env.conn.execute("update leads set status = 'refused'")
    await apply(env, ev("e1", "L1", STOP_HERE, channel="email"))
    assert status(env) == "refused"
    env.conn.execute("update leads set status = 'offered'")
    await apply(env, ev("e2", "L1", STOP_HERE, channel="whatsapp"))
    await apply(env, ev("e3", "L1", "hayır", channel="voice"), NO)  # same batch: a no is a no
    assert status(env) == "refused"
    env.conn.execute("update leads set status = 'won'")
    await apply(env, ev("e4", "L1", "Beni aramayın", channel="voice"))
    assert status(env) == "won"


# upsert_leads: the server's permissions (flag-independent) ----------------------------------------------------------

async def test_upsert_syncs_a_permission_the_server_removed(env):
    await seeded(env, ("whatsapp", "email"))
    await seeded(env, ("whatsapp",))
    assert consents(env) == {"whatsapp": "ok", "email": "unknown"}
    await seeded(env, ("whatsapp", "email"))
    assert consents(env) == {"whatsapp": "ok", "email": "ok"}


async def test_upsert_never_reopens_an_opt_out(env):
    await seeded(env, ("whatsapp", "email"))
    env.conn.execute("update consents set state = 'opted_out' where channel = 'email'")
    await seeded(env, ("whatsapp", "email"))
    assert consents(env) == {"whatsapp": "ok", "email": "opted_out"}
    await seeded(env, ())  # opted_out_all, or missing from the run state
    assert consents(env) == {"whatsapp": "unknown", "email": "opted_out"}


# the loop ----------------------------------------------------------------------------------------------------------

async def offered(env, on=True, **kw):
    """sc_07: the offer and buy question on email, then a channel-only stop there (text + the server's event)."""
    port = StubPort([lead("L1", THREE)], **kw)
    ctx = await boot(env, port, Router(Signal=sure_signal))
    flag(ctx, on)
    await loop.tick(ctx)
    assert sends(port) == ["email"] and rows(env.conn, "select close_asked, status from leads") == [(True, "offered")]
    port.batches = [[ev("e1", "L1", STOP_HERE, channel="email", day=0), server_stop("e2", "email")]]
    await loop.tick(ctx)
    assert sends(port) == ["email"]
    return ctx, port


def done(env, action_type):
    return rows(env.conn, "select channel from decisions where action_type = %s and status = 'done' order by id",
                action_type)


def reoffers(env):
    return rows(env.conn, "select channel, status from decisions where goal = 'reoffer_switch' order by id")


async def test_sc07_one_follow_up_elsewhere_then_one_order(env):
    ctx, port = await offered(env)
    assert status(env) == "offered" and consents(env)["email"] == "opted_out"
    await ticks(ctx, port, 1)
    assert sends(port) == ["email"]  # MIN_GAP from the stop day
    await ticks(ctx, port, 2, 3, 4, 5, 6, 7)
    [(chan,)] = done(env, "follow_up")
    assert chan != "email" and "email" not in sends(port)[1:]
    assert reoffers(env) == [("whatsapp", "done")]  # the one re-offer, off the closed channel
    assert len(done(env, "offer")) == 2 and len(port.sent_to("L1", "quote")) == 2  # never a third buy question
    qid = latest(env)[0]
    port.batches = [[ev("e3", "L1", "evet alıyorum", channel="whatsapp", day=5), approval(qid, "ap1")]]
    await loop.tick(ctx)
    await ticks(ctx, port, 6)
    assert len(port.sent_to("L1", "confirm")) == 1 and status(env) == "won"


async def test_flag_off_the_same_stop_closes_the_lead(env):
    ctx, port = await offered(env, on=False)
    await ticks(ctx, port, 1, 2, 3, 4, 5)
    assert status(env) == "opted_out" and sends(port) == ["email"]


async def test_a_stop_after_the_gap_elapsed_still_holds_other_channels(env):
    port = StubPort([lead("L1", THREE)])
    ctx = await boot(env, port, Router(Signal=sure_signal))
    flag(ctx)
    await loop.tick(ctx)
    ctx.sim_day = 4  # the gap since the offer has long elapsed
    port.batches = [[ev("e1", "L1", STOP_HERE, channel="email", day=4)]]
    await loop.tick(ctx)
    await ticks(ctx, port, 5)
    assert sends(port) == ["email"]  # no hop to another channel on the stop day or the next
    await ticks(ctx, port, 6)
    assert len(sends(port)) == 2 and sends(port)[1] != "email"


async def test_a_stop_before_the_offer_continues_on_the_open_channel(env):
    port = StubPort([lead("L1", ("whatsapp", "email"))], batches=[[ev("e1", "L1", "Stop emailing me", day=0)]])
    ctx = await boot(env, port, Router(Signal=sure_signal))
    flag(ctx)
    await loop.tick(ctx)
    assert sends(port) == [] and consents(env) == {"whatsapp": "ok", "email": "opted_out"}
    await ticks(ctx, port, 1, 2, 3, 4, 5, 6, 7, 8)
    assert sends(port) and set(sends(port)) == {"whatsapp"}


async def test_a_spoken_stop_closes_only_voice_and_no_handoff(env):
    client = Router(CallStep=steps(("Merhaba, bir sorum olacak.", "none")), Signal=sure_signal)
    port = StubPort([lead("L1", ("voice", "whatsapp"))], call_replies=[("Beni bir daha aramayın", True)])
    ctx = await boot(env, port, client)
    flag(ctx, CALL_HANDOFF=True)
    async with env.pool.connection() as conn:
        await loop._refresh_leads(ctx, conn)
        await loop._call(ctx, conn, "L1", Decision(action_type="ask", channel="voice", goal="team", values={},
                                                   predicted={}))
    assert consents(env) == {"voice": "opted_out", "whatsapp": "ok"} and status(env) not in ("opted_out",)
    assert port.sent_to("L1") == []  # no written handoff the same day


async def test_a_channel_the_server_drops_is_closed_by_the_next_sync(env):
    port = StubPort([lead("L1", ("whatsapp", "email"))])
    ctx = await boot(env, port, Router(Signal=sure_signal))
    await loop.tick(ctx)
    assert sends(port) == ["email"]
    port.leads = [lead("L1", ("whatsapp",))]
    await ticks(ctx, port, 2, 3, 4, 5, 6)
    assert consents(env)["email"] == "unknown" and "email" not in sends(port)[1:]
    async with env.pool.connection() as conn:
        assert await loop._message(ctx, conn, "L1", Decision(action_type="follow_up", channel="email",
                                                              goal="price", values={}, predicted={})) == "denied"
    assert rows(env.conn, "select deny_reason from decisions where channel = 'email' and status = 'denied'")[0][0] \
        .startswith("CONSENT")


@pytest.mark.parametrize("how", ["stop", "sync"])
async def test_a_queued_send_on_a_closed_channel_is_denied(env, how):
    port = StubPort([lead("L1", ("whatsapp", "email"))], send_errors=[SandboxRetryable(503, "busy")])
    ctx = await boot(env, port, Router(Signal=sure_signal))
    flag(ctx)
    await loop.tick(ctx)
    assert rows(env.conn, "select channel, status from decisions") == [("email", "pending")]
    env.conn.execute("update decisions set next_attempt_at = now() where status = 'pending'")
    if how == "stop":
        port.batches = [[ev("e1", "L1", "Stop emailing me", channel="email", day=0)]]
    else:
        port.leads, ctx.sim_day = [lead("L1", ("whatsapp",))], 1
    await loop.tick(ctx)
    assert sends(port).count("email") == 1  # only the failed first attempt (nothing was delivered: no gap either)
    [(st, reason)] = rows(env.conn, "select status, deny_reason from decisions where channel = 'email'")
    assert st == "denied" and reason.startswith("stale_approval: consent on email")
    assert status(env) != "frozen"


async def test_a_queued_send_elsewhere_is_denied_after_a_stop(env, monkeypatch):
    monkeypatch.setattr(policy, "CHANNEL_TIE_ORDER", ("voice", "email", "whatsapp"))  # whatsapp first
    port = StubPort([lead("L1", ("whatsapp", "email"))], send_errors=[SandboxRetryable(503, "busy")])
    ctx = await boot(env, port, Router(Signal=sure_signal))
    flag(ctx)
    await loop.tick(ctx)
    assert rows(env.conn, "select channel, status from decisions") == [("whatsapp", "pending")]
    async with env.pool.connection() as conn:
        order = await db.new_decision(conn, "L1", 0, Decision(action_type="confirm_order", channel=None, goal="yes",
                                                              values={}, predicted={}))
    env.conn.execute("update decisions set next_attempt_at = now() where status = 'pending'")
    port.batches = [[ev("e1", "L1", "Stop emailing me", channel="whatsapp", day=0)]]
    await loop.tick(ctx)
    assert consents(env) == {"whatsapp": "ok", "email": "opted_out"} and len(port.sent_to("L1")) == 1
    [(st, reason)] = rows(env.conn, "select status, deny_reason from decisions where action_type <> 'confirm_order'")
    assert st == "denied" and reason == "stale_approval: a stop arrived after this approval"
    async with env.pool.connection() as conn:  # an order is not a contact: the rule leaves it alone
        assert await executor._stale_reason(conn, "L1", "confirm_order", "agent", {}, "yes", order) is None


async def test_a_restart_keeps_the_channel_stop(env):
    ctx, port = await offered(env)
    ctx2 = await boot(env, port, Router(Signal=sure_signal))  # a fresh process: leads_day -1, email still listed
    flag(ctx2)
    await ticks(ctx2, port, 0, 1)
    assert consents(env)["email"] == "opted_out" and sends(port) == ["email"]
    await ticks(ctx2, port, 2, 3)
    assert len(sends(port)) == 2 and sends(port)[1] != "email"


# reopening leads the old code closed for a channel-only stop (CHANNEL_OPTOUT) --------------------------------------

async def closed_by_old_code(env, *batches):
    """sc_07 under the old code (flag off): the channel-only stop closed the whole lead."""
    ctx, port = await offered(env, on=False)
    for b in batches:
        port.batches = [b]
        await loop.tick(ctx)
    assert status(env) == "opted_out"
    port.leads = [lead("L1", ("voice", "whatsapp"))]  # the server: email closed, voice and whatsapp permitted
    flag(ctx)
    return ctx, port


def reopened(env):
    return rows(env.conn, "select detail from incidents where kind = 'channel_optout_reopened'")


async def test_a_lead_closed_for_a_channel_stop_is_reopened_once(env):
    ctx, port = await closed_by_old_code(env)
    await ticks(ctx, port, 1)  # the day's refresh syncs permissions, then reopens
    assert status(env) == "offered" and consents(env)["email"] == "opted_out"
    [(detail,)] = reopened(env)
    assert detail["closed"] == ["email"] and detail["open"] == ["voice", "whatsapp"]
    await ticks(ctx, port, 2, 3, 4)
    ctx2 = await boot(env, port, Router(Signal=sure_signal))  # another refresh, in a fresh process
    flag(ctx2)
    await ticks(ctx2, port, 5)
    assert len(reopened(env)) == 1  # idempotent
    [(chan,)] = done(env, "follow_up")
    assert chan != "email" and "email" not in sends(port)[1:]
    assert reoffers(env) == [("whatsapp", "done")] and len(done(env, "offer")) == 2
    qid = latest(env)[0]
    port.batches = [[ev("e3", "L1", "evet alıyorum", channel="whatsapp", day=5), approval(qid, "ap1")]]
    await loop.tick(ctx2)
    await ticks(ctx2, port, 6)
    assert len(port.sent_to("L1", "confirm")) == 1 and status(env) == "won"


@pytest.mark.parametrize("why", ["global", "refusal", "spoken_refusal", "no_channel_left", "flag_off"])
async def test_a_lead_closed_for_good_stays_closed(env, why):
    extra = {"global": [[ev("e3", "L1", "Bana hiç yazmayın", channel="whatsapp", day=0)]],
             "refusal": [[ev("e3", "L1", "hayır", channel="whatsapp", day=0)]]}.get(why, [])
    ctx, port = await closed_by_old_code(env, *extra)
    if why == "spoken_refusal":  # a no on a call: its intent lives on no events row, the text has no refusal word
        env.conn.execute("insert into messages (lead_id, channel, direction, text, sim_day, event_id)"
                         " values ('L1', 'voice', 'in', 'şimdilik düşünmüyorum', 0, 'msg:99')")
    if why == "no_channel_left":
        port.leads = [lead("L1", ())]  # opted_out_all on the server
    if why == "flag_off":
        flag(ctx, False)
    await ticks(ctx, port, 1, 2, 3, 4)
    assert status(env) == "opted_out" and reopened(env) == [] and sends(port) == ["email"]


# reoffer_switch: one more offer once the first offer's channel was closed by a channel-only stop ------------------

NEUTRAL = ("Thanks, I don't have any more questions for now.", "Teşekkürler, benim için bu konu tamam.")
SOFT_NO = "Teşekkürler, şimdilik almayı düşünmüyorum"


def labelled(intent=None):
    """The extractor: the live neutral replies (and the soft no) came back as "other"; intent overrides that."""
    def f(kw):
        text = message_of(kw)
        if text in NEUTRAL or text == SOFT_NO:
            return Signal(intent=intent or "other", intent_confidence=0.9, attrs=[])
        return sure_signal(kw)
    return f


async def lead_010(env, reply, intent=None):
    """Offer on email, channel-only stop there, the old code closed it, the reopen, one follow_up, then a reply."""
    ctx, port = await closed_by_old_code(env)
    ctx.llm._client = Router(Signal=labelled(intent))
    await ticks(ctx, port, 1, 2)
    [(chan,)] = done(env, "follow_up")
    port.batches = [[ev("e3", "L1", reply, channel=chan, day=2)]]
    await loop.tick(ctx)
    return ctx, port


@pytest.mark.parametrize("reply", NEUTRAL)
async def test_lead_010_gets_one_reoffer_then_one_order(env, reply):
    ctx, port = await lead_010(env, reply)
    await ticks(ctx, port, 3, 4, 5, 6, 7, 8)
    assert reoffers(env) == [("whatsapp", "done")] and len(done(env, "offer")) == 2
    [(fu_day,)] = rows(env.conn, "select sim_day from decisions where action_type = 'follow_up'")
    [(re_day,)] = rows(env.conn, "select sim_day from decisions where goal = 'reoffer_switch'")
    assert re_day - fu_day >= env.s.MIN_GAP_DAYS
    offer = [w for w in port.sent_to("L1") if w[2] == "whatsapp" and "450.00" in w[3]]  # the priced buy question
    assert len(offer) == 1 and latest(env)[2] is not None and len(port.sent_to("L1", "quote")) == 2
    qid = latest(env)[0]
    port.batches = [[ev("e4", "L1", "evet alıyorum", channel="whatsapp", day=8), approval(qid, "ap1")]]
    await loop.tick(ctx)
    await ticks(ctx, port, 9, 12)
    [confirm] = port.sent_to("L1", "confirm")
    assert confirm[2] == qid and status(env) == "won"
    assert rows(env.conn, "select count(*) from orders where lead_id = 'L1'") == [(1,)]


@pytest.mark.parametrize("reply, intent", [(NEUTRAL[0], "no"), (NEUTRAL[1], "maybe"), (SOFT_NO, None)])
async def test_no_reoffer_after_a_no_a_maybe_or_a_not_now(env, reply, intent):
    ctx, port = await lead_010(env, reply, intent)
    await ticks(ctx, port, 3, 4, 5, 6, 7, 8)
    assert reoffers(env) == [] and len(done(env, "offer")) == 1


async def test_the_reoffer_is_once_and_obeys_min_gap(env):
    ctx, port = await lead_010(env, NEUTRAL[0])
    offer = Decision(action_type="offer", channel="whatsapp", goal="reoffer_switch", values={}, predicted={})
    async with env.pool.connection() as conn:
        assert await loop._message(ctx, conn, "L1", offer) == "denied"  # the follow_up's day: MIN_GAP
    [(st, reason)] = rows(env.conn, "select status, deny_reason from decisions where goal = 'reoffer_switch'")
    assert st == "denied" and reason.startswith("MIN_GAP")
    await ticks(ctx, port, 3, 4, 5, 6, 7, 8)  # the denied try used it up
    assert len(reoffers(env)) == 1 and len(done(env, "offer")) == 1
    ctx.sim_day = 9
    async with env.pool.connection() as conn:
        assert await loop._message(ctx, conn, "L1", offer) == "denied"
    assert rows(env.conn, "select deny_reason from decisions where goal = 'reoffer_switch' order by id")[1][0] \
        .startswith("BUY_ASK_ONCE")


async def test_no_reoffer_when_the_offer_channel_is_still_open(env):
    port = StubPort([lead("L1", THREE)])
    ctx = await boot(env, port, Router(Signal=sure_signal))
    flag(ctx)
    await loop.tick(ctx)
    assert sends(port) == ["email"]  # the offer went out on email ...
    port.batches = [[ev("e1", "L1", "Don't text me", channel="email", day=0)]]  # ... the stop closes whatsapp only
    await loop.tick(ctx)
    await ticks(ctx, port, 2, 3, 4, 5, 6, 7, 8)
    assert consents(env)["whatsapp"] == "opted_out" and reoffers(env) == [] and len(done(env, "offer")) == 1


async def test_no_reoffer_with_the_flag_off(env):
    ctx, port = await offered(env)  # a channel-only stop on email while the flag was on
    flag(ctx, False)
    await ticks(ctx, port, 2, 3, 4, 5, 6, 7, 8)
    assert status(env) == "offered" and reoffers(env) == [] and len(done(env, "offer")) == 1


@pytest.mark.parametrize("intent", ["no", "maybe"])
async def test_an_old_no_or_maybe_blocks_the_reoffer_even_on_an_open_status(env, intent):
    await lead_010(env, NEUTRAL[0])
    async with env.pool.connection() as conn:
        assert await db.reoffer_ok(conn, "L1")
        env.conn.execute("update events set payload = jsonb_set(payload, '{signal,intent}', to_jsonb(%s::text))"
                         " where event_id = 'e3'", (intent,))
        assert status(env) == "offered" and not await db.reoffer_ok(conn, "L1")


@pytest.mark.parametrize("tail", [", not now.", ", şimdilik düşünmüyorum.", ", vazgeçiyorum."])
async def test_a_not_now_inside_the_stop_blocks_the_reoffer(env, tail):
    await lead_010(env, NEUTRAL[0])
    async with env.pool.connection() as conn:
        assert await db.reoffer_ok(conn, "L1")
        n = env.conn.execute("update events set text = %s where text = %s", (STOP_HERE[:-1] + tail, STOP_HERE)).rowcount
        assert n >= 1 and not await db.reoffer_ok(conn, "L1")
