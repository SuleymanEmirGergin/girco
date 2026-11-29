"""The tick loop: poll -> intents -> outbox retries -> human commands -> policy -> gate -> outbox -> refit ->
priority -> panel.

Fail closed: nothing is sent in a tick before its events (opt-outs first) are applied. If polling or event
processing fails, no send happens that tick (no outbox retries, no human messages, no new actions), and a lead
whose answer could not be applied gets no action that tick. Every per-lead step is isolated: a failure is an
incident and never stops the tick. LLM outages degrade to templates and keyword signals; sandbox retryable errors
leave the decision pending in the outbox, re-sent with the stored body after the next tick's events.
"""
import asyncio
from dataclasses import dataclass
from decimal import Decimal
from pathlib import Path

import numpy as np
from psycopg.types.json import Jsonb

from agent import db, evaluate, ledger, matchmaking, memory
from agent.config import Settings
from agent.contracts import (
    Event, ProposedAction, SandboxFatal, SandboxForbidden, SandboxPort, SandboxRetryable,
    SandboxUnprocessable, Signal,
)
from agent.executor import call_result, dispatch, record_pending
from agent.handoff import disposition, handoff_channel, voice_due
from agent.llm.brief import handoff_brief
from agent.llm.call import CallStep, call_step
from agent.llm.extract import extract_signal
from agent.llm.lint import lint_text
from agent.llm.provider import LLM
from agent.llm.templates import fallback_message
from agent.llm.write import (
    BILINGUAL, _fb, bilingual_lang, bilingual_ok, dominant_lang, has_english, pick_lang, thread_lang, write_message,
)
from agent.memory import budget_from
from agent.panel import answer_panel, why_rows
from agent.safety import gatelog
from agent.safety.gate import (
    ONCE_GOALS, POST_SALE_GOALS, PRICE_PLACEHOLDER, REOFFER_GOAL, SOLD_OUT_GOAL, ApprovedAction, Denial, asks_price,
    budget_answer_over_cap, budget_answer_target, check, check_text, fast_reply_target, fill_price, has_question,
    has_urgency, idem_key, nudge_target, over_budget, ungrounded_travel, winback_target,
)
from agent.twin.beliefs import ATTRS, Belief, from_json, prior_for, silence_update, update
from agent.twin.policy import CLOSED_STATUSES, Decision, PolicyConfig, channel_key, choose, follow_up_goal
from agent.twin.priority import top_leads
from agent.twin.response_model import MIN_REFIT, OfferFeatures, ResponseModel, brier, event_offer_features, features

ROOT = Path(__file__).resolve().parent.parent
MAX_CALL_TURNS = 8
QUOTE_BACKOFF_S = (0.5, 1.0)  # seconds between same-key quote retries; short because a lead job waits on it
TOP_BRIEFS = 3
IDLE_S = 30.0
# question/other answers are replies that neither accept nor reject: scored as "maybe"
OUTCOME = {"yes": "yes", "maybe": "maybe", "no": "no", "opt_out": "opt_out", "question": "maybe", "other": "maybe"}
FIRST = {"opt_out": 0, "no": 1}  # safety-relevant intents are applied before anything else in the batch
TEXT_CHANNELS = ("whatsapp", "email")
FAILED = object()  # _step's result when the step raised
SOLD_OUT = object()  # _new_quote(tier=...): the server refused that tier as sold out / not eligible, nothing recorded
NO_FIT = object()  # _budget_quote: no tier fits the budget (by list price, or every quote sold out / above it)


@dataclass
class Ctx:
    settings: Settings
    pool: object
    port: SandboxPort
    llm: LLM
    model: ResponseModel
    cfg: PolicyConfig
    offer: OfferFeatures
    policies: dict
    sim_day: int
    leads_day: int = -1  # sim day of the last full lead refresh in this process (-1: refresh on boot)


@dataclass
class TickStats:
    events: int = 0
    actions: int = 0
    denied: int = 0
    orders: int = 0
    skipped: bool = False


def kill_path(settings: Settings) -> Path:
    p = Path(settings.KILL_FILE)
    return p if p.is_absolute() else ROOT / p


def _list_price_mean(policies: dict) -> float:
    prices = [float(t["list_price"]) for t in policies.get("ticket_types") or [] if t.get("list_price")]
    return sum(prices) / len(prices) if prices else 1.0


def _ticket_type(policies: dict, interested: str | None = None, sold_out: set[str] = frozenset()) -> str:
    """The lead's own interested tier when it needs no organizer approval, else the first listed one; a tier the
    server called sold out is skipped while a no-approval tier is left."""
    # shortcut: the default is the first listed type (the adapter puts no-approval, cheapest first)
    types = policies.get("ticket_types") or [{"ticket_type": "general"}]
    open_ = [t for t in types if t["ticket_type"] not in sold_out and not t.get("requires_approval")]
    types = open_ or types
    own = [t for t in types if t["ticket_type"] == interested and not t.get("requires_approval")]
    return (own or types)[0]["ticket_type"]


async def _tier(ctx: "Ctx", conn, lead_id: str) -> str:
    tier = await _default_tier(ctx, conn, lead_id)
    s = ctx.settings
    if not (s.BUDGET_ALL or (s.BUDGET_TIER and s.FAST_REPLY)):
        return tier
    # design butce-katman 4: a lead whose latest stated budget is below the default tier's list price is offered
    # the tier its budget reply quoted, else the dearest tier whose list price fits (never probed here)
    b = await _cap(ctx, conn, lead_id) if s.BUDGET_ALL else (await memory.lead_memory(conn, lead_id))["budget_usd"]
    lp = _list_price(ctx.policies, tier)
    if b is None or lp is None or Decimal(str(b)) >= lp:
        return tier
    q = await db.latest_quote(conn, lead_id)
    if await _valid_quote(ctx, conn, lead_id) and Decimal(str(q[0].price)) <= Decimal(str(b)):
        return q[0].ticket_type
    fit = (await _budget_fit(ctx, conn, lead_id, Decimal(str(b))))[1]
    return fit[0]["ticket_type"] if fit else tier


async def _cap(ctx: "Ctx", conn, lead_id: str) -> Decimal | None:
    """BUDGET_ALL: db.budget_cap, else None (flag off: no query)."""
    return await db.budget_cap(conn, lead_id) if ctx.settings.BUDGET_ALL else None


async def _answer_due(ctx: "Ctx", conn, lead_id: str) -> Decimal | None:
    """BUDGET_ALL: the cap when the lead's latest quote is priced above it AND some tier fits it by list price
    (_budget_fit), else None. Shared by _act (pre-filter) and _budget_answer."""
    cap = await _cap(ctx, conn, lead_id)
    q = await db.latest_quote(conn, lead_id)
    if cap is None or q is None or Decimal(str(q[0].price)) <= cap:
        return None
    return cap if (await _budget_fit(ctx, conn, lead_id, cap))[1] else None


async def _above_cap(ctx: "Ctx", conn, lead_id: str) -> bool:
    """BUDGET_ALL: the valid latest quote is priced above the cap (never to be said again)."""
    cap = await _cap(ctx, conn, lead_id)
    q = await db.latest_quote(conn, lead_id) if cap is not None and await _valid_quote(ctx, conn, lead_id) else None
    return q is not None and Decimal(str(q[0].price)) > cap


async def _price_ok(ctx: "Ctx", conn, lead_id: str, cap: Decimal) -> bool:
    """BUDGET_ALL call turn: the valid latest quote, else the list price of the tier a new quote would ask, fits cap."""
    if await _valid_quote(ctx, conn, lead_id):
        return Decimal(str((await db.latest_quote(conn, lead_id))[0].price)) <= cap
    lp = _list_price(ctx.policies, await _tier(ctx, conn, lead_id))
    return lp is not None and lp <= cap


async def _no_fit_today(conn, lead_id: str, sim_day: int) -> bool:
    row = await (await conn.execute("select 1 from decisions where lead_id = %s and sim_day = %s"
                                    " and deny_reason = 'budget: no fit' limit 1", (lead_id, sim_day))).fetchone()
    return row is not None


async def _default_tier(ctx: "Ctx", conn, lead_id: str) -> str:
    row = await (await conn.execute("select persona->>'interested_tier' from leads where lead_id = %s",
                                    (lead_id,))).fetchone()
    want = row[0] if row else None
    sold = await db.sold_out_tiers(conn)
    if want and want not in sold and await _eligible(conn, lead_id, want):
        return want  # the organizer approved this approval-required tier for this lead
    return _ticket_type(ctx.policies, want, sold)


def _list_price(policies: dict, tier: str) -> Decimal | None:
    t = next((t for t in policies.get("ticket_types") or [] if t["ticket_type"] == tier), None)
    return Decimal(str(t["list_price"])) if t and t.get("list_price") is not None else None


async def _budget_fit(ctx: "Ctx", conn, lead_id: str, budget: Decimal) -> tuple[list[dict], list[dict]]:
    """(candidates, fit): the tiers this lead may buy (no approval needed, or approved for it), and those whose list
    price is within the budget, dearest first. The server's final price never exceeds the list price."""
    cands = [t for t in ctx.policies.get("ticket_types") or [] if t.get("list_price") is not None
             and (not t.get("requires_approval") or await _eligible(conn, lead_id, t["ticket_type"]))]
    fit = [t for t in cands if Decimal(str(t["list_price"])) <= budget]
    return cands, sorted(fit, key=lambda t: Decimal(str(t["list_price"])), reverse=True)


async def _eligible(conn, lead_id: str, tier: str) -> bool:
    row = await (await conn.execute(
        "select payload->'raw'->>'event_type' from events where lead_id = %s and type = 'eligibility'"
        " and coalesce(payload->'raw'->'payload'->>'tier_id', payload->'raw'->'data'->>'tier_id') = %s"
        " order by created_at desc limit 1", (lead_id, tier))).fetchone()
    return bool(row) and row[0] == "eligibility.approved"


async def _eligibility(ctx: "Ctx", conn) -> None:
    """Once per lead that wants an approval-required tier (Student, Investor): ask the organizer. The answer arrives
    as eligibility.approved/rejected a few seconds later; until then, or if rejected, _tier offers a no-approval tier."""
    need = [t["ticket_type"] for t in ctx.policies.get("ticket_types", []) if t.get("requires_approval")]
    if not need:
        return
    asked = _asked(await db.kv_get(conn, "eligibility_asked", {}))  # lead_id -> sim_day asked
    rows = [r for r in await (await conn.execute(
        "select lead_id, persona->>'interested_tier' from leads where persona->>'interested_tier' = any(%s)"
        " and status <> all(%s) and owner = 'agent'", (need, sorted(CLOSED_STATUSES)))).fetchall()
        if r[0] not in asked]
    allowed = _canary(ctx, [r[0] for r in await (await conn.execute("select lead_id from leads")).fetchall()])
    rows = [r for r in rows if r[0] in allowed]
    sem = asyncio.Semaphore(ctx.settings.CONCURRENCY)

    async def ask(lead_id: str, tier: str) -> None:
        async with sem:
            try:
                await ctx.port.request_eligibility(lead_id, tier, idem_key(lead_id, f"eligibility:{tier}", 0))
            except SandboxRetryable:
                return  # asked again next tick, with the same key
            except Exception as e:  # 4xx: asking again would get the same answer
                await db.incident(conn, lead_id, "eligibility_failed", {"tier": tier, "error": repr(e)[:500]})
            asked[lead_id] = ctx.sim_day

    await asyncio.gather(*(ask(lid, tier) for lid, tier in rows))
    await db.kv_set(conn, "eligibility_asked", asked)


def _canary(ctx: "Ctx", lead_ids) -> set[str]:
    """CANARY_LEADS > 0: the agent touches only the first N leads (by id), so a live start stays small."""
    ids = sorted(lead_ids)
    return set(ids[:ctx.settings.CANARY_LEADS] if ctx.settings.CANARY_LEADS > 0 else ids)


def _asked(v) -> dict:
    return dict.fromkeys(v, 0) if isinstance(v, list) else dict(v or {})  # an older list format: asked on day 0


async def _awaiting_eligibility(ctx: "Ctx", conn) -> set[str]:
    """Leads whose eligibility answer has not come yet: their offer waits (at most a day) so it can name their tier."""
    asked = _asked(await db.kv_get(conn, "eligibility_asked", {}))
    if not asked:
        return set()
    answered = {r[0] for r in await (await conn.execute(
        "select distinct lead_id from events where type = 'eligibility' and lead_id = any(%s)", (list(asked),))).fetchall()}
    return {lid for lid, day in asked.items() if lid not in answered and ctx.sim_day - int(day) < 1}


async def _paused(ctx: Ctx, conn) -> bool:
    v = await db.kv_get(conn, "paused")  # the web writes a bare jsonb boolean; {"paused": true} is accepted too
    return kill_path(ctx.settings).exists() or v is True or (isinstance(v, dict) and v.get("paused") is True)


async def boot(settings: Settings, pool, port: SandboxPort, llm: LLM) -> Ctx:
    """Nothing here sends: outbox retries happen in the first tick, after its events and pause checks."""
    async with pool.connection() as conn:
        bad = []
        dup = await (await conn.execute(
            "select lead_id from orders group by lead_id having count(*) > 1")).fetchall()
        if dup:
            bad.append(f"leads with more than one order: {[r[0] for r in dup]}")
        if not await gatelog.verify(conn):
            bad.append("gate_log hash chain does not verify")
        if bad:
            await db.kv_set(conn, "paused", True)
            await db.incident(conn, None, "invariant_violation", {"problems": bad})
        await conn.execute("update panel_queries set status = 'new' where status = 'running'")  # crashed mid-answer
        policies = None
        for _ in range(5):
            try:
                policies = await port.get_policies()
                break
            except Exception as e:
                await db.incident(conn, None, "policies_failed", {"error": repr(e)[:500]})
                await asyncio.sleep(1)
        if policies is None:  # keep running on the last known policies
            row = await (await conn.execute("select body from policies order by id desc limit 1")).fetchone()
            policies = row[0] if row else {}
        else:
            await conn.execute("insert into policies (body) values (%s)", (Jsonb(policies),))
        m = await db.kv_get(conn, "response_model")
        cfg = PolicyConfig(margin=_list_price_mean(policies), c_opt=settings.C_OPT, c_touch=settings.C_TOUCH,
                           max_touches=settings.MAX_TOUCHES, min_gap_days=settings.MIN_GAP_DAYS,
                           sim_days=settings.SIM_DAYS)
        return Ctx(settings, pool, port, llm, ResponseModel.from_json(m) if m else ResponseModel.default(), cfg,
                   event_offer_features(policies), policies, int(await db.kv_get(conn, "sim_day", 0)))


async def run_forever(settings: Settings) -> None:
    """Tick until the simulation's last day, then idle (still answering panel queries) instead of exiting,
    so a `restart: unless-stopped` container neither crash-loops nor re-fetches policies forever."""
    from agent.sandbox.client import HttpSandbox

    pool = await db.pool(settings)
    port = HttpSandbox(settings.SANDBOX_BASE_URL, settings.SANDBOX_API_KEY, settings.CONCURRENCY,
                       settings.SANDBOX_EPOCH or None, settings.DAY_SECONDS, settings.APPLY_CAMPAIGNS)
    llm = LLM(settings, pool.connection)  # one instance per process: the cost cap's in-memory counter lives here
    try:
        ctx = await boot(settings, pool, port, llm)
        while True:
            try:
                await ledger.refresh(ctx)
                if ctx.sim_day >= settings.SIM_DAYS:
                    async with pool.connection() as conn:
                        await _step(conn, "panel_failed", _panel(ctx, conn))
                    await asyncio.sleep(IDLE_S)
                    continue
                stats = await tick(ctx)
                print(f"day {ctx.sim_day}: {stats}", flush=True)
                await asyncio.sleep(max(1.0, settings.TICK_INTERVAL_S) if stats.skipped else settings.TICK_INTERVAL_S)
            except Exception as e:  # e.g. the database is briefly unreachable: back off, never exit
                print(f"tick failed: {e!r}", flush=True)
                await asyncio.sleep(5)
    finally:
        await port.aclose()
        await pool.close()


async def _step(conn, kind: str, coro):
    """Run one tick step; a failure is an incident (and FAILED), never the end of the tick."""
    try:
        return await coro
    except Exception as e:
        await db.incident(conn, None, kind, {"error": repr(e)[:1000]})
        return FAILED


async def tick(ctx: Ctx) -> TickStats:
    st = TickStats()
    async with ctx.pool.connection() as conn:
        if await _paused(ctx, conn):
            st.skipped = True
            return st
        polled = await _step(conn, "poll_failed", _poll(ctx, conn, st))
        await _step(conn, "leads_failed", _refresh_leads(ctx, conn))
        await _step(conn, "eligibility_failed", _eligibility(ctx, conn))
        got = await _step(conn, "events_failed", _process_events(ctx, conn))
        if polled is not FAILED and got is not FAILED:  # fail closed: never send on unapplied opt-outs
            yes_leads, blocked = got
            await _step(conn, "resume_failed", _resume(ctx, conn, blocked))
            again = await _step(conn, "events_failed", _process_events(ctx, conn))  # replies resumed calls got
            if again is not FAILED:
                blocked |= again[1]
                await _step(conn, "commands_failed", _human_commands(ctx, conn, st, blocked))
                if ctx.settings.MATCHMAKING:
                    await _step(conn, "matchmaking_failed", matchmaking.run(ctx, conn, blocked))
                await _step(conn, "act_failed", _act(ctx, conn, yes_leads, blocked, st))
                if ctx.settings.POST_SALE:
                    await _step(conn, "post_sale_failed", _post_sale(ctx, conn, blocked, st))
        await _step(conn, "silence_failed", _mark_silence(ctx, conn))
        await _step(conn, "refit_failed", _refit(ctx, conn))
        await _step(conn, "priority_failed", _priority(ctx, conn))
        await _step(conn, "panel_failed", _panel(ctx, conn))
        if ctx.settings.EVAL_SNAPSHOTS:
            await _step(conn, "evaluate_failed", evaluate.run(ctx, conn))
    return st


# 1. events ---------------------------------------------------------------------------------------------------------

async def _poll(ctx: Ctx, conn, st: TickStats) -> None:
    events, cursor = await ctx.port.poll_events(await db.kv_get(conn, "cursor"))
    st.events = len(await db.insert_events(conn, events))
    await db.kv_set(conn, "cursor", cursor)  # after the insert: a crash in between only re-polls duplicates
    # events alone cannot move the day: with every lead in its wait gap none arrive, and the agent would stall
    ctx.sim_day = max([ctx.sim_day, await ctx.port.clock_day(), *(e.sim_day for e in events)])
    await db.kv_set(conn, "sim_day", ctx.sim_day)


async def _refresh_leads(ctx: Ctx, conn) -> None:
    unlocked = await (await conn.execute(
        "select event_id from events where type = 'lead_unlocked' and processed_at is null")).fetchall()
    known = (await (await conn.execute("select count(*) from leads")).fetchone())[0]
    # also once per sim day and on boot: new leads, deal stages and permissions change on the server
    if unlocked or not known or ctx.leads_day != ctx.sim_day:
        await db.upsert_leads(conn, await ctx.port.list_leads())  # on failure the events stay unprocessed: retried
        if ctx.settings.CHANNEL_OPTOUT:  # after the sync: only a channel the server still permits counts as open
            await db.reopen_channel_stops(conn)
        ctx.leads_day = ctx.sim_day
        await conn.execute("update events set processed_at = now() where event_id = any(%s)", ([r[0] for r in unlocked],))
    # every tick, not only on a refresh: a DB filled before this rule existed is fixed too (cheap, indexed by status)
    # an order closes a lead, not the stage: booked alone closes only while the order list is unknown
    await conn.execute(
        "update leads set status = 'won', updated_at = now() where status <> 'won' and (persona->'has_order' = 'true'"
        " or (persona->>'deal_stage' = 'booked' and persona->'has_order' is null"
        " and status not in ('refused', 'opted_out', 'frozen')))")  # unknown order list must not erase a refusal
    # undo the old stage-only rule: won + booked + no server order + no local order row is only ever its doing
    await conn.execute(
        "update leads l set status = case when close_asked then 'offered' else 'new' end, updated_at = now()"
        " where status = 'won' and persona->>'deal_stage' = 'booked' and persona->'has_order' = 'false'"
        " and not exists (select 1 from orders o where o.lead_id = l.lead_id)"
        # a no or opt-out heard while it sat as won keeps it closed: apply_intent leaves a won status untouched
        " and not exists (select 1 from events e where e.lead_id = l.lead_id"
        " and e.payload->'signal'->>'intent' in ('no', 'opt_out'))"
        # nor any incident: a freeze (403/422) left one, and the old rule may have turned that frozen lead won
        " and not exists (select 1 from incidents i where i.lead_id = l.lead_id)")


async def _belief(conn, lead_id: str) -> Belief:
    row = await (await conn.execute(
        "select (select beliefs from twin_snapshots t where t.lead_id = l.lead_id order by t.id desc limit 1),"
        " l.persona, l.region from leads l where l.lead_id = %s", (lead_id,))).fetchone()
    if row is None:
        raise ValueError(f"unknown lead {lead_id}")
    return from_json(row[0]) if row[0] else prior_for(row[1], row[2])


def _best_channel(b: Belief, consents: dict, among=ATTRS["channel"]) -> str | None:
    ok = [c for c in among if consents.get(c) == "ok"]
    return max(ok, key=lambda c: channel_key(b, c)) if ok else None


async def _consents(conn, lead_id: str) -> dict:
    return dict(await (await conn.execute("select channel, state from consents where lead_id = %s", (lead_id,))).fetchall())


async def _p_yes(ctx: Ctx, conn, lead_id: str, b: Belief) -> float:
    chan = _best_channel(b, await _consents(conn, lead_id)) or ATTRS["channel"][int(np.argmax(b["channel"]))]
    touches = (await (await conn.execute("select touches from leads where lead_id = %s", (lead_id,))).fetchone())
    return ctx.model.predict(b, "offer", chan, ctx.offer, touches[0] if touches else 0)["yes"]


async def _lang(ctx: Ctx, conn, lead_id: str) -> str:
    row = await (await conn.execute("select persona->>'lang' from leads where lead_id = %s", (lead_id,))).fetchone()
    return (row and row[0]) or ctx.settings.DEFAULT_LANG


async def _learn(ctx: Ctx, conn, lead_id: str, sig: Signal, cause: str) -> None:
    """Score the open prediction and move the twin after one inbound answer."""
    await db.score_prediction(conn, lead_id, OUTCOME[sig.intent])
    b = update(await _belief(conn, lead_id), sig)
    await db.save_snapshot(conn, lead_id, ctx.sim_day, b, await _p_yes(ctx, conn, lead_id, b), cause)


def _call_event(message_id: int, lead_id: str, text: str, sim_day: int) -> Event:
    """A spoken reply the executor stored with its call turn, as an inbound event for the intent pipeline."""
    return Event(event_id=f"msg:{message_id}", lead_id=lead_id, type="reply", channel="voice", text=text,
                 sim_day=sim_day, payload={db.CALL_MESSAGE_KEY: message_id})


async def _process_events(ctx: Ctx, conn) -> tuple[set[str], set[str]]:
    """Apply every unprocessed answer: sandbox events and call replies stored by the outbox (marked processed
    via messages.event_id). Returns (leads whose latest event answer is yes, leads whose answer failed to apply)."""
    approved = {r[0] for r in await (await conn.execute(
        "select distinct lead_id from events where processed_at is null and type = 'approval'"
        " and lead_id is not null")).fetchall()}
    await conn.execute("update events set processed_at = now() where processed_at is null"
                       " and type not in ('reply', 'opt_out', 'lead_unlocked')")
    rows = await (await conn.execute(
        "select event_id, lead_id, type, channel, text, sim_day, payload from events where processed_at is null"
        " and type in ('reply', 'opt_out') and lead_id is not null order by created_at, event_id")).fetchall()
    evs = [Event(event_id=r[0], lead_id=r[1], type=r[2], channel=r[3], text=r[4], sim_day=r[5], payload=r[6])
           for r in rows]
    calls = await (await conn.execute(
        "select id, lead_id, text from messages where direction = 'in' and decision_id is not null"
        " and event_id is null and text is not null order by id")).fetchall()
    evs += [_call_event(mid, lid, text, ctx.sim_day) for mid, lid, text in calls]
    sem = asyncio.Semaphore(ctx.settings.CONCURRENCY)
    langs = dict(await (await conn.execute(
        "select lead_id, persona->>'lang' from leads where lead_id = any(%s)", ([e.lead_id for e in evs],))).fetchall())

    async def signal(e: Event) -> Signal:
        if e.type == "opt_out":
            return Signal(intent="opt_out", intent_confidence=1.0, attrs=[])
        async with sem:
            return await extract_signal(ctx.llm, e.text or "", e.channel or "email",
                                        langs.get(e.lead_id) or ctx.settings.DEFAULT_LANG)

    sigs = await asyncio.gather(*(signal(e) for e in evs))
    blocked: set[str] = set()
    for e, s in sorted(zip(evs, sigs), key=lambda p: FIRST.get(p[1].intent, 2)):  # stable: same-rank keep order
        try:
            await db.apply_intent(conn, e.lead_id, e, s, ctx.settings.CHANNEL_OPTOUT)
        except Exception as ex:  # consent state unknown for this lead: no action for it this tick
            blocked.add(e.lead_id)
            await db.incident(conn, e.lead_id, "event_failed", {"event_id": e.event_id, "error": repr(ex)[:1000]})
            continue
        try:
            await _learn(ctx, conn, e.lead_id, s, e.event_id)
        except Exception as ex:
            await db.incident(conn, e.lead_id, "learn_failed", {"event_id": e.event_id, "error": repr(ex)[:1000]})
    last: dict[str, str] = {}
    for e, s in zip(evs, sigs):  # chronological; call replies confirm only inside their own priced call
        if db.CALL_MESSAGE_KEY not in e.payload:
            last[e.lead_id] = s.intent
    return {lid for lid, intent in last.items() if intent == "yes"} | approved, blocked


async def _mark_silence(ctx: Ctx, conn) -> None:
    """A contact unanswered for MIN_GAP_DAYS is scored as silence and cools the twin's channel and readiness."""
    rows = await (await conn.execute(
        "select id, lead_id, coalesce(channel, 'voice'), predicted from decisions where status = 'done'"
        " and actual is null and predicted <> '{}' and sim_day <= %s order by id",
        (ctx.sim_day - ctx.settings.MIN_GAP_DAYS,))).fetchall()
    for did, lead_id, channel, predicted in rows:
        await conn.execute("update decisions set actual = 'silence', brier = %s, updated_at = now() where id = %s",
                           (brier(predicted, "silence"), did))
        b = silence_update(await _belief(conn, lead_id), channel)
        await db.save_snapshot(conn, lead_id, ctx.sim_day, b, await _p_yes(ctx, conn, lead_id, b), None)


# gate + outbox -----------------------------------------------------------------------------------------------------

async def _resume(ctx: Ctx, conn, blocked: set[str]) -> None:
    """The executor's resume_pending at the current day, minus blocked leads; after a lead's call turn is sent,
    its other rows wait for the next tick, when the turn's reply (maybe a STOP) has been applied."""
    rows = await (await conn.execute(
        "select id, lead_id, action_type from decisions where status = 'pending'"
        " and coalesce(next_attempt_at, now()) <= now() order by id")).fetchall()
    heard = set()  # leads whose call turn just went out: its reply may be a STOP not yet applied
    for did, lead_id, action_type in rows:
        if lead_id in blocked or lead_id in heard:
            continue  # stays pending: the next tick re-checks it after the reply is applied
        if await dispatch(conn, ctx.port, did, ctx.sim_day) == "done" and action_type == "call":
            heard.add(lead_id)


async def _gate(ctx: Ctx, conn, a: ProposedAction, **override) -> ApprovedAction | None:
    gctx = await db.gate_context(conn, a.lead_id, ctx.sim_day, kill_path(ctx.settings).exists())
    verdict = check(a, gctx.model_copy(update=override), ctx.settings)
    if isinstance(verdict, Denial):
        async with conn.transaction():
            await conn.execute("update decisions set status = 'denied', deny_reason = %s, updated_at = now()"
                               " where id = %s and status is null", (f"{verdict.rule}: {verdict.reason}"[:500],
                                                                      a.decision_id))
            await gatelog.append(conn, a.decision_id, a.lead_id, "denied", verdict.rule, verdict.reason)
        return None
    return verdict


async def _send(ctx: Ctx, conn, a: ApprovedAction, request: dict, crm: bool = True) -> str:
    await record_pending(conn, a, request)
    status = await dispatch(conn, ctx.port, a.decision_id, ctx.sim_day)
    if status == "done" and crm:
        await _crm(ctx, conn, a)
    return status


async def _crm(ctx: Ctx, conn, a: ApprovedAction, detail: str = "") -> None:
    status = (await (await conn.execute("select status from leads where lead_id = %s", (a.lead_id,))).fetchone())[0]
    note = f"day {ctx.sim_day}: {a.action_type} via {a.channel or '-'} ({a.goal}), status {status}"
    if a.quote:
        note += f", quote {a.quote.quote_id} {a.quote.ticket_type}"
    if detail:
        note += f" | {detail}"
    kind = "call_summary" if a.action_type == "call" else "touchpoint"
    fields = None
    if ctx.settings.CRM_FIELDS:
        try:
            mem = await memory.lead_memory(conn, a.lead_id)
            last_in = next((h["text"] for h in reversed(mem["history"]) if h["dir"] == "in"), "")
            fields = memory.crm_fields(mem, await _belief(conn, a.lead_id), note.split(" | ")[0],
                                       pick_lang({"last_message": last_in}, None))
        except Exception as e:  # the note and stage still go, without the structured fields
            await db.incident(conn, a.lead_id, "crm_fields_failed", {"error": repr(e)[:500]})
    try:
        await ctx.port.upsert_crm(a.lead_id, status, note, a.quote.quote_id if a.quote else None, f"{a.idem_key}|crm",
                                  kind, fields=fields)
        synced = True
    except Exception as e:
        # shortcut: a failed CRM sync is not retried (the note stays unsynced); move it into the outbox if it matters
        await db.incident(conn, a.lead_id, "crm_sync_failed", {"decision_id": a.decision_id, "error": repr(e)[:500]})
        synced = False
    await conn.execute("insert into crm_notes (lead_id, kind, body, synced_at) values (%s, 'auto', %s,"
                       " case when %s then now() end)", (a.lead_id, note, synced))


async def _new_quote(ctx: Ctx, conn, lead_id: str, decision_id: int, tier: str | None = None, store: bool = True):
    """An offer is gated with its quote: ask the sandbox first and store it as the lead's newest quote.
    None if refused: 403/422 freeze the lead like the executor does. A retryable error (e.g. a 500 after the write
    was applied) is retried with the SAME key, so the sandbox replays the stored quote instead of making a second
    one; it happens before the gate, outside the outbox, so the backoff is short and in-line. Then dead.
    tier (budget reply): exactly that tier, no fallback; sold out / not eligible is SOLD_OUT, the decision untouched.
    store=False: the caller stores the quote (_store_quote) if it keeps it."""
    key = idem_key(lead_id, "quote", decision_id)
    try:
        for wait in (*QUOTE_BACKOFF_S, None):
            try:
                want = tier or await _tier(ctx, conn, lead_id)
                try:
                    q = await ctx.port.create_quote(lead_id, want, f"{key}|b:{tier}" if tier else key)
                except SandboxFatal as e:  # sold out or not eligible: offer the cheapest other no-approval tier
                    alt = [t["ticket_type"] for t in ctx.policies.get("ticket_types", [])
                           if t["ticket_type"] != want and not t.get("requires_approval")]
                    if getattr(e, "code", None) not in ("TIER_SOLD_OUT", "ELIGIBILITY_NOT_MET"):
                        raise
                    if tier:
                        return SOLD_OUT
                    if not alt:
                        raise
                    q = await ctx.port.create_quote(lead_id, alt[0], f"{key}|alt")
                    if (cap := await _cap(ctx, conn, lead_id)) is not None and Decimal(str(q.price)) > cap:
                        await _no_answer(conn, decision_id, "budget: no fit")  # never stored, so never re-offered
                        return None
                break
            except SandboxRetryable:
                if wait is None:
                    raise
                await asyncio.sleep(wait)
    except (SandboxForbidden, SandboxUnprocessable) as e:
        await db.freeze_lead(conn, lead_id, decision_id, f"SANDBOX_{e.status}", str(e),
                             {"status": e.status, "body": e.body[:2000]})
        return None
    except Exception as e:  # retries used up, or fatal: the next decision asks again with its own key
        await conn.execute("update decisions set status = 'dead', deny_reason = %s, updated_at = now()"
                           " where id = %s and status is null", (f"quote failed: {e!r}"[:500], decision_id))
        await db.incident(conn, lead_id, "quote_failed", {"decision_id": decision_id, "error": repr(e)[:1000]})
        return None
    if store:
        await _store_quote(conn, q, decision_id)
    return q


async def _store_quote(conn, q, decision_id: int) -> None:
    await conn.execute(
        "insert into quotes (quote_id, lead_id, ticket_type, price, currency, expires_day, raw, decision_id)"
        " values (%s, %s, %s, %s, %s, %s, %s, %s) on conflict (quote_id) do nothing",
        (q.quote_id, q.lead_id, q.ticket_type, q.price, q.currency, q.expires_day, Jsonb(q.raw), decision_id))


async def _budget_quote(ctx: Ctx, conn, lead_id: str, decision_id: int, budget: Decimal):
    """Design butce-katman 3: (quote, tier) of the dearest tier the budget fits, stored as the lead's newest quote;
    NO_FIT when no list price fits (nothing asked) or every quote asked was sold out or above the budget;
    None when refused (frozen, or the decision dead).
    At most one campaign probe, first: the cheapest tier above the budget, only when another unexpired quote shows
    a campaign brings it within the budget. A quote above the budget (a probe without the campaign, or a server
    price above the list price) is never stored, so it cannot become the latest quote; it is noted in the
    decision's values (budget_over) and the next tier is asked."""
    cands, fit = await _budget_fit(ctx, conn, lead_id, budget)
    if not fit:
        return NO_FIT
    probe = None
    above = min((t for t in cands if Decimal(str(t["list_price"])) > budget),
                key=lambda t: Decimal(str(t["list_price"])), default=None)
    if ctx.settings.APPLY_CAMPAIGNS and above is not None:
        cur = await db.latest_quote(conn, lead_id) if await _valid_quote(ctx, conn, lead_id) else None
        if (cur is None or cur[0].ticket_type != above["ticket_type"]) and await (await conn.execute(
                "select 1 from quotes where ticket_type = %s and expires_day >= %s and price <= %s limit 1",
                (above["ticket_type"], ctx.sim_day, budget))).fetchone():
            probe = above
    over = []
    for t in ([probe] if probe else []) + fit[:2]:  # at most 3 quotes per message: 1 probe + 2 base
        q = await _new_quote(ctx, conn, lead_id, decision_id, tier=t["ticket_type"], store=False)
        if q is None:
            return None
        if q is SOLD_OUT:
            continue
        if Decimal(str(q.price)) > budget:
            over.append({"quote_id": q.quote_id, "ticket_type": q.ticket_type, "price": str(q.price)})
            await conn.execute('update decisions set "values" = "values" || %s where id = %s',
                               (Jsonb({"budget_over": over}), decision_id))
            continue
        await _store_quote(conn, q, decision_id)
        return q, t
    return NO_FIT


async def _lead_ctx(ctx: Ctx, conn, lead_id: str, thread: bool = False) -> dict:
    b = await _belief(conn, lead_id)
    region, last = (await (await conn.execute(
        "select region, (select text from messages m where m.lead_id = l.lead_id and m.direction = 'in'"
        " order by m.id desc limit 1) from leads l where lead_id = %s", (lead_id,))).fetchone())
    top = {a: ATTRS[a][int(np.argmax(b[a]))] for a in ("motivation", "obstacle", "price_sens", "readiness")}
    out = {"lead_id": lead_id, "region": region, "last_message": last or "", **top}
    if ctx.settings.LEAD_MEMORY:  # each extra is optional: on failure the writer gets the context without it
        try:
            out = {**memory.writer_view(await memory.lead_memory(conn, lead_id)), **out}
        except Exception as e:
            await db.incident(conn, lead_id, "lead_memory_failed", {"error": repr(e)[:500]})
    if ctx.settings.MATCHMAKING:
        try:
            if (fact := await matchmaking.fact_for(conn, lead_id)) is not None:
                out["matchmaking"] = fact
        except Exception as e:
            await db.incident(conn, lead_id, "matchmaking_fact_failed", {"error": repr(e)[:500]})
    if ctx.settings.FAST_REPLY or thread:  # design 4.1: the thread's language, not the last line's
        persona_lang, texts = (await (await conn.execute(
            "select persona->>'lang', array(select m.text from messages m where m.lead_id = l.lead_id"
            " and m.direction = 'in' order by m.id desc limit 5) from leads l where lead_id = %s", (lead_id,))).fetchone())
        if (lang := thread_lang(texts, persona_lang)) is not None:
            out["dominant_lang"] = lang
    if ctx.settings.BILINGUAL_MODE:
        if bl := await _bilingual(ctx, conn, lead_id):
            out["dominant_lang"] = bl
        elif out.get("dominant_lang") == "mixed":  # so every bilingual message carries one buy question
            out["dominant_lang"] = BILINGUAL
    return out


async def _bilingual(ctx: Ctx, conn, lead_id: str) -> str | None:
    """BILINGUAL_MODE: "bilingual", or the one language the lead asked for, else None (flag off: always None)."""
    if not ctx.settings.BILINGUAL_MODE:
        return None
    persona_lang, also_speaks, texts = (await (await conn.execute(
        "select persona->>'lang', persona->'also_speaks', array(select m.text from messages m"
        " where m.lead_id = l.lead_id and m.direction = 'in' order by m.id desc limit 50)"
        " from leads l where lead_id = %s", (lead_id,))).fetchone())
    return bilingual_lang(texts, persona_lang or ctx.settings.DEFAULT_LANG, also_speaks)


async def _text(ctx: Ctx, lead_ctx: dict, goal: str, action_type: str, channel: str, lang: str) -> str:
    """write -> check_text -> lint, one rewrite, then the approved template (which is never linted)."""
    fb = _fb(goal, action_type, channel, pick_lang(lead_ctx, lang))
    for _ in range(2):
        text = await write_message(ctx.llm, goal, action_type, lead_ctx, channel, lang, ctx.policies.get("facts", ""))
        if text == fb:
            return fb
        # a fast reply asks nothing, and names the price (via the placeholder) exactly when it has a quote for it
        fast_bad = goal.startswith("fast_reply") and (
            has_question(text) or (PRICE_PLACEHOLDER in text) != (goal in ("fast_reply:price", "fast_reply:budget")))
        # a nudge asks nothing, pushes nothing and always names the price (design daha-cok-satis 7)
        fast_bad = fast_bad or goal in ONCE_GOALS and action_type == "follow_up" and (
            has_question(text) or PRICE_PLACEHOLDER not in text or has_urgency(text))
        fast_bad = fast_bad or goal == REOFFER_GOAL and has_urgency(text)  # a second ask never pushes
        fast_bad = fast_bad or pick_lang(lead_ctx, lang) == BILINGUAL and not bilingual_ok(text, action_type)
        if not fast_bad and check_text(text) is None and ungrounded_travel(
                text, ctx.policies.get("facts", "")) is None and (await lint_text(ctx.llm, text, ctx.policies))[0]:
            return text
    return fb


async def _message(ctx: Ctx, conn, lead_id: str, d: Decision, may_quote: bool = True) -> str:
    if d.goal == "fast_reply":
        return await _fast_reply(ctx, conn, lead_id, d, may_quote)
    if d.goal == "trust_nudge":
        return await _trust_nudge(ctx, conn, lead_id, d, may_quote)
    offer = d.action_type == "offer"
    ticket = await _tier(ctx, conn, lead_id) if offer else None
    cap = await _cap(ctx, conn, lead_id)  # None when the flag is off
    fit_b = None
    if offer and cap is not None:
        if await _no_fit_today(conn, lead_id, ctx.sim_day):
            return "wait"  # at most one dead no-fit offer decision a day
        lp = _list_price(ctx.policies, await _default_tier(ctx, conn, lead_id))
        if lp is not None and cap < lp:  # the lead's own tier is over budget
            if not (await _budget_fit(ctx, conn, lead_id, cap))[1]:
                return "wait"  # NO_FIT: no decision, no quote, no message
            fit_b = cap
    did = await db.new_decision(conn, lead_id, ctx.sim_day, d, ticket_type=ticket)
    if offer and fit_b is not None:
        got = await _budget_quote(ctx, conn, lead_id, did, fit_b)  # existing ladder incl. the campaign probe
        if got is NO_FIT:
            return await _no_answer(conn, did, "budget: no fit")
        if got is None:
            return "denied"
        ticket = got[0].ticket_type
        await conn.execute("update decisions set ticket_type = %s where id = %s", (ticket, did))
    elif offer and await _new_quote(ctx, conn, lead_id, did) is None:
        return "wait" if await _no_fit_today(conn, lead_id, ctx.sim_day) else "denied"
    a = await _gate(ctx, conn, ProposedAction(lead_id=lead_id, action_type=d.action_type, channel=d.channel,
                                              goal=d.goal, ticket_type=ticket, source="agent", text=None,
                                              decision_id=did))
    if a is None:
        return "denied"
    lead_ctx, lang = await _lead_ctx(ctx, conn, lead_id), await _lang(ctx, conn, lead_id)
    text = (fallback_message(d.goal, d.channel, pick_lang(lead_ctx, lang)) if d.goal == SOLD_OUT_GOAL  # fixed text
            else await _text(ctx, lead_ctx, d.goal, d.action_type, d.channel, lang))
    # the gate saw no text here: a written {{price}} above the cap falls back to the price-free template
    if cap is not None and not offer and PRICE_PLACEHOLDER in text and a.quote and Decimal(str(a.quote.price)) > cap:
        text = _fb(d.goal, d.action_type, d.channel, pick_lang(lead_ctx, lang))
    req = {"lead_id": lead_id, "channel": a.channel, "text": fill_price(text, a.quote)}
    if d.action_type == "offer" and a.quote:
        req["quote"] = a.quote.model_dump(mode="json")
    return await _send(ctx, conn, a, req)


async def _fast_reply(ctx: Ctx, conn, lead_id: str, d: Decision, may_quote: bool) -> str:
    """Design 3: answer the lead's open question now. The text is written before the gate, which checks it has no
    question; a price question gets the server's price via a valid quote (reused, or created if may_quote)."""
    did = await db.new_decision(conn, lead_id, ctx.sim_day, d)
    r = (await db.reply_targets(conn, [lead_id])).get(lead_id)
    priced, goal, chosen = False, None, None
    budget = budget_from(r["text"] or "") if ctx.settings.BUDGET_TIER and r else None
    # BUDGET_ALL: an objection without an amount ("bu fiyat bütçemin üzerinde") never re-sends the objected price
    t = (r["text"] or "") if r else ""
    if ctx.settings.BUDGET_ALL and r and (budget is not None or asks_price(t) or over_budget(t)):
        budget = await _cap(ctx, conn, lead_id)
    if budget is not None and may_quote:  # design butce-katman 2: a budget below the price the lead would see
        b = Decimal(str(budget))
        q = await db.latest_quote(conn, lead_id) if await _valid_quote(ctx, conn, lead_id) else None
        ref = Decimal(str(q[0].price)) if q else _list_price(ctx.policies, await _default_tier(ctx, conn, lead_id))
        if ref is not None and b < ref:
            got = await _budget_quote(ctx, conn, lead_id, did, b)
            if got is NO_FIT:
                goal = "fast_reply:budget_none"
            elif got is not None:
                goal, chosen = "fast_reply:budget", got
            elif await _frozen(conn, lead_id):
                return "denied"
            else:  # that decision is dead (quote failed): close the message, never the price branch or a requote
                return await _no_answer(conn, await db.new_decision(conn, lead_id, ctx.sim_day, d))
        if goal is None and not fast_reply_target(r):  # only the budget made it a target, and nothing to say
            return await _no_answer(conn, did)
    if goal is None:
        if r and asks_price(r["text"] or ""):
            priced = await _valid_quote(ctx, conn, lead_id)
            if not priced and may_quote:
                priced = await _new_quote(ctx, conn, lead_id, did) is not None
                if not priced:
                    if await _frozen(conn, lead_id):
                        return "denied"
                    did = await db.new_decision(conn, lead_id, ctx.sim_day, d)  # that one is dead: no price then
        goal = "fast_reply:price" if priced else "fast_reply"
    lead_ctx, lang = await _lead_ctx(ctx, conn, lead_id), await _lang(ctx, conn, lead_id)
    if chosen:
        lead_ctx["budget_tier"] = chosen[1].get("name") or chosen[1]["ticket_type"]
    text = await _text(ctx, lead_ctx, goal, d.action_type, d.channel, lang)
    if goal == "fast_reply" and text == _fb(goal, d.action_type, d.channel, pick_lang(lead_ctx, lang)):
        # the numberless template answers nothing: no touch for it, and reply_targets counts the message answered
        return await _no_answer(conn, did)
    if chosen:
        text = text.replace("{tier}", lead_ctx["budget_tier"])  # the template's slot; the writer never has one
    a = await _gate(ctx, conn, ProposedAction(lead_id=lead_id, action_type=d.action_type, channel=d.channel,
                                              goal=d.goal, ticket_type=None, source="agent", text=text,
                                              decision_id=did))
    if a is None:
        return "denied"
    if chosen and (a.quote is None or a.quote.quote_id != chosen[0].quote_id):  # another quote became the latest
        await db.incident(conn, lead_id, "budget_quote_replaced", {"decision_id": did, "quote_id": chosen[0].quote_id})
        return await _no_answer(conn, did)  # answered: no requote for this message
    return await _send(ctx, conn, a, {"lead_id": lead_id, "channel": a.channel, "text": fill_price(text, a.quote)})


async def _no_answer(conn, decision_id: int, reason: str = "fast_reply: no answer") -> str:
    await conn.execute("update decisions set status = 'dead', deny_reason = %s,"
                       " updated_at = now() where id = %s and status is null", (reason, decision_id))
    return "dead"


async def _trust_nudge(ctx: Ctx, conn, lead_id: str, d: Decision, may_quote: bool) -> str:
    """Design daha-cok-satis 3: one question-free answer to the lead's positive message, with the price of a valid
    quote (re-quoted the usual way if it expired) and how to go ahead. Never a price above a stated budget: no
    decision then (the gate denies it too)."""
    q = await db.latest_quote(conn, lead_id)
    b = (await _cap(ctx, conn, lead_id) if ctx.settings.BUDGET_ALL
         else (await memory.lead_memory(conn, lead_id))["budget_usd"])
    if q and b is not None and Decimal(str(q[0].price)) > Decimal(str(b)):
        return "wait"
    did = await db.new_decision(conn, lead_id, ctx.sim_day, d)
    if not await _valid_quote(ctx, conn, lead_id) and (
            not may_quote or await _new_quote(ctx, conn, lead_id, did) is None):
        return await _no_answer(conn, did, "trust_nudge: no quote")  # a failed quote already closed it
    return await _nudge_send(ctx, conn, lead_id, d, did, None)


async def _winback(ctx: Ctx, conn, lead_id: str, d: Decision) -> str:
    """Design daha-cok-satis 4: one message to a softly refused lead, only for a tier that fits its stated budget
    and that it never saw a fitting quote for. No fit by list price: no decision at all, judged again next tick."""
    b = (await memory.lead_memory(conn, lead_id))["budget_usd"]
    if b is None:
        return "wait"
    b = Decimal(str(b))
    if await (await conn.execute("select 1 from quotes where lead_id = %s and price <= %s limit 1",
                                 (lead_id, b))).fetchone():
        return "wait"  # it already saw a fitting price: nothing new to say
    if not (await _budget_fit(ctx, conn, lead_id, b))[1]:
        return "wait"  # an eligibility approval may still add a tier that fits
    did = await db.new_decision(conn, lead_id, ctx.sim_day, d)
    got = await _budget_quote(ctx, conn, lead_id, did, b)
    if got is NO_FIT:  # every server price was sold out or above the budget: the try is used up
        return await _no_answer(conn, did, "budget_winback: no fit")
    if got is None:  # refused: the lead is frozen or the decision dead
        return "denied"
    return await _nudge_send(ctx, conn, lead_id, d, did, got)


async def _budget_answer(ctx: Ctx, conn, lead_id: str, d: Decision) -> str:
    """Design skor-kaldiraclari 3 (min): one question-free message to an open lead whose latest quote is above its
    budget, naming the tier that fits at the server's price. Once per lead; never to a closed lead."""
    b = await _answer_due(ctx, conn, lead_id)
    if b is None:
        return "wait"
    did = await db.new_decision(conn, lead_id, ctx.sim_day, d)
    got = await _budget_quote(ctx, conn, lead_id, did, b)
    if got is NO_FIT:
        return await _no_answer(conn, did, "budget_answer: no fit")  # the try is used up
    if got is None:
        return "denied"
    return await _nudge_send(ctx, conn, lead_id, d, did, got)


async def _nudge_send(ctx: Ctx, conn, lead_id: str, d: Decision, did: int, chosen) -> str:
    """Text -> gate -> send for the ONCE_GOALS; chosen: _budget_quote's (quote, tier) the message must ride on."""
    lead_ctx = await _lead_ctx(ctx, conn, lead_id, thread=True)
    if chosen:
        lead_ctx["budget_tier"] = chosen[1].get("name") or chosen[1]["ticket_type"]
    lang = await _lang(ctx, conn, lead_id)
    text = (fallback_message("budget_answer", d.channel, pick_lang(lead_ctx, lang)) if d.goal == "budget_answer"
            else await _text(ctx, lead_ctx, d.goal, d.action_type, d.channel, lang))  # budget_answer: template only
    if chosen:
        text = text.replace("{tier}", lead_ctx["budget_tier"])  # the template's slot; the writer never has one
    a = await _gate(ctx, conn, ProposedAction(lead_id=lead_id, action_type=d.action_type, channel=d.channel,
                                              goal=d.goal, ticket_type=None, source="agent", text=text,
                                              decision_id=did))
    if a is None:
        return "denied"
    if chosen and (a.quote is None or a.quote.quote_id != chosen[0].quote_id):  # another quote became the latest
        await db.incident(conn, lead_id, "budget_quote_replaced", {"decision_id": did, "quote_id": chosen[0].quote_id})
        return await _no_answer(conn, did, "budget_winback: quote replaced")
    return await _send(ctx, conn, a, {"lead_id": lead_id, "channel": a.channel, "text": fill_price(text, a.quote)})


async def _frozen(conn, lead_id: str) -> bool:
    return (await (await conn.execute("select status from leads where lead_id = %s",
                                      (lead_id,))).fetchone())[0] == "frozen"


async def _confirm(ctx: Ctx, conn, lead_id: str, **override) -> str:
    q = await db.latest_quote(conn, lead_id)
    if q is None or not await db.approval_for(conn, lead_id, q[0].quote_id):
        # the server answers 422 (and we would freeze the lead) without its recorded approval; it arrives as a
        # customer.approval_recorded event, which puts the lead back into this path on a later tick
        return "awaiting_approval"
    override.pop("last_inbound", None)  # the recorded approval is the yes (gate_context), not our reading of it
    d = Decision(action_type="confirm_order", channel=None, goal="yes", values={}, predicted={})
    did = await db.new_decision(conn, lead_id, ctx.sim_day, d)
    a = await _gate(ctx, conn, ProposedAction(lead_id=lead_id, action_type="confirm_order", channel=None, goal="yes",
                                              ticket_type=None, source="agent", text=None, decision_id=did), **override)
    if a is None:
        return "denied"
    return await _send(ctx, conn, a, {"lead_id": lead_id, "quote_id": a.quote.quote_id, "yes_event_id": a.yes_event_id,
                                      "approval_id": a.approval_id})


async def _call_reply(ctx: Ctx, conn, lead_id: str, decision_id: int, lang: str) -> dict | None:
    """The lead's spoken answer to this turn (stored by the executor), applied now, as a last_inbound for the gate.
    If the process dies before this runs, _process_events applies the same unmarked reply next tick."""
    row = await (await conn.execute(
        "select id, text, created_at from messages where decision_id = %s and direction = 'in' and event_id is null"
        " order by id desc limit 1", (decision_id,))).fetchone()
    if row is None:
        return None
    sig = await extract_signal(ctx.llm, row[1], "voice", lang)
    e = _call_event(row[0], lead_id, row[1], ctx.sim_day)
    await db.apply_intent(conn, lead_id, e, sig, ctx.settings.CHANNEL_OPTOUT)
    await _learn(ctx, conn, lead_id, sig, e.event_id)
    return {"event_id": e.event_id, "intent": sig.intent, "intent_confidence": sig.intent_confidence, "text": row[1],
            "received_at": row[2]}


async def _instead_of_call(ctx: Ctx, conn, lead_id: str, d: Decision) -> str:
    """The call agent is unavailable: never dial just to say "someone will contact you". Write, or wait."""
    chan = _best_channel(await _belief(conn, lead_id), await _consents(conn, lead_id), TEXT_CHANNELS)
    return await _message(ctx, conn, lead_id, d.model_copy(update={"channel": chan})) if chan else "wait"


async def _call(ctx: Ctx, conn, lead_id: str, d: Decision, st: TickStats | None = None) -> str:
    """Up to MAX_CALL_TURNS turns; each turn and each quote/confirm proposal passes the gate on its own.

    The price is said only in a turn with {{price}}; the quote is created right before the first such turn.
    An order is proposed only on a yes that directly answers the latest priced turn (and the gate still requires
    it to be newer than the quote). close_asked is set before a priced turn is sent. Outside the offer call, a turn
    that wants the price after the buy question was already asked is replaced by the closing template.
    """
    base, lead_ctx = await _lang(ctx, conn, lead_id), await _lead_ctx(ctx, conn, lead_id)
    lang = base  # the persona's language; the extractor always gets it
    goal = f"{d.action_type}:{d.goal}"  # the first turn keeps the policy's action, e.g. offer:investor
    lead_ctx["goal"] = goal
    closing = CallStep(utterance=fallback_message("human", "voice", lang), propose="end")
    call_id, transcript, last_in, last_in_turn, priced_turn = None, [], None, -1, None
    status, first_a, last_a = "done", None, None
    for turn in range(MAX_CALL_TURNS):
        if ctx.settings.BILINGUAL_MODE:  # a spoken English answer or "Türkçe konuşalım" changes the next turn
            if bl := await _bilingual(ctx, conn, lead_id):
                lead_ctx["dominant_lang"] = bl  # the context agrees with the language line
            lang = bl or base
            closing = CallStep(utterance=fallback_message("human", "voice", lang), propose="end")
        step = await call_step(ctx.llm, transcript, lead_ctx, lang, ctx.policies.get("facts", ""))
        if check_text(step.utterance) or ungrounded_travel(step.utterance, ctx.policies.get("facts", "")):
            step = closing
        wants_price = step.propose == "quote" or PRICE_PLACEHOLDER in step.utterance
        if wants_price and d.action_type != "offer" and await _close_asked(conn, lead_id):
            step, wants_price = closing, False  # the buy question is asked once, in calls too
        if wants_price and (cap := await _cap(ctx, conn, lead_id)) is not None and not await _price_ok(
                ctx, conn, lead_id, cap):
            step, wants_price = closing, False  # turn 0 -> _instead_of_call (text path); later -> hang up
        if turn == 0 and step == closing:
            return await _instead_of_call(ctx, conn, lead_id, d)
        if step == closing:  # hang up instead: the template has no sales value, and the reply may be a missed opt-out
            break
        # only the answer to the priced turn itself: a later "Evet" may answer anything (an email offer, the
        # closing template), and the extractor never sees the question
        priced_yes = (priced_turn is not None and last_in is not None and last_in_turn == priced_turn
                      and last_in["intent"] == "yes")
        if step.propose == "confirm":
            if priced_yes:
                status = await _confirm(ctx, conn, lead_id, last_inbound=last_in)
                break
            step = step.model_copy(update={"propose": "none"})  # no yes to a price yet: just keep talking
        first = turn == 0
        dec = (d.model_copy(update={"action_type": "call", "goal": goal}) if first else
               Decision(action_type="call", channel="voice", goal="call", values={}, predicted={}))
        did = await db.new_decision(conn, lead_id, ctx.sim_day, dec)
        if wants_price and not await _valid_quote(ctx, conn, lead_id) and await _new_quote(
                ctx, conn, lead_id, did) is None:
            status = "denied"
            break
        a = await _gate(ctx, conn, ProposedAction(lead_id=lead_id, action_type="call", channel="voice", goal=dec.goal,
                                                  ticket_type=None, source="agent", text=step.utterance,
                                                  decision_id=did), active_call_id=call_id)
        if a is None:
            status = "denied"
            break
        if PRICE_PLACEHOLDER in step.utterance:  # fail safe: set before sending (the executor marks text offers only)
            await conn.execute("update leads set close_asked = true, updated_at = now(), status = case when status"
                               " in ('new', 'engaged') then 'offered' else status end where lead_id = %s", (lead_id,))
        status = await _send(ctx, conn, a, {"lead_id": lead_id, "call_id": call_id,
                                            "utterance": fill_price(step.utterance, a.quote)}, crm=first)
        if status != "done":
            break
        first_a, last_a = first_a or a, a
        if PRICE_PLACEHOLDER in step.utterance:
            priced_turn = turn
        res = await call_result(conn, did)
        call_id = res.call_id
        transcript += [{"role": "agent", "text": step.utterance}, {"role": "lead", "text": res.reply_text}]
        intent = None
        if res.reply_text and (got := await _call_reply(ctx, conn, lead_id, did, base)):
            last_in, last_in_turn, intent = got, turn, got["intent"]
        if intent in ("no", "opt_out"):
            break
        if res.ended or step.propose == "end":
            if turn == priced_turn and intent == "yes":
                status = await _confirm(ctx, conn, lead_id, last_inbound=last_in)
            break
    if last_a is not None and last_a is not first_a:  # CRM on the first and the last turn only
        said = " / ".join(f"{t['role']}: {t['text']}" for t in transcript[-6:] if t.get("text"))
        await _crm(ctx, conn, last_a, said[:1500])
    if call_id is not None and status != "retry" and ctx.settings.CALL_HANDOFF:  # a queued turn still needs the call
        await _handoff(ctx, conn, lead_id, call_id, f"{last_a.idem_key}|end", status, last_in and last_in["intent"], st)
    return status


async def _handoff(ctx: Ctx, conn, lead_id: str, call_id: str, key: str, status: str, intent: str | None,
                   st: TickStats | None) -> None:
    """Design 4.4: close the call with its disposition; after a call that went fine, one same-day text handoff."""
    try:
        ch = handoff_channel(await _consents(conn, lead_id))
        closed = (await (await conn.execute("select status from leads where lead_id = %s",
                                            (lead_id,))).fetchone())[0] in CLOSED_STATUSES
        will = bool(status == "done" and ch and intent not in ("no", "opt_out") and not closed)
        try:
            await ctx.port.end_call(lead_id, call_id, disposition(intent, will), key)
        except Exception as e:  # the sandbox times the call out by itself
            await db.incident(conn, lead_id, "end_call_failed", {"call_id": call_id, "error": repr(e)[:500]})
        if will:
            sent = await _message(ctx, conn, lead_id, Decision(action_type="follow_up", channel=ch, goal="call_handoff",
                                                               values={}, predicted={}))
            if st is not None:
                _tally(st, sent)
    except Exception as e:
        await db.incident(conn, lead_id, "call_handoff_failed", {"call_id": call_id, "error": repr(e)[:500]})


async def _close_asked(conn, lead_id: str) -> bool:
    return (await (await conn.execute("select close_asked from leads where lead_id = %s", (lead_id,))).fetchone())[0]


async def _valid_quote(ctx: Ctx, conn, lead_id: str) -> bool:
    q = await db.latest_quote(conn, lead_id)
    return q is not None and q[0].expires_day is not None and q[0].expires_day >= ctx.sim_day


async def _incident_somehow(ctx: Ctx, lead_id: str | None, kind: str, detail: dict) -> None:
    try:
        async with ctx.pool.connection() as conn:
            await db.incident(conn, lead_id, kind, detail)
    except Exception:
        pass  # nowhere left to record it; the lead is skipped this tick either way


async def _on_lead(ctx: Ctx, sem: asyncio.Semaphore, lead_id: str, fn, *args) -> str:
    try:
        async with sem, ctx.pool.connection() as conn:
            try:
                return await fn(ctx, conn, lead_id, *args)
            except Exception as e:
                await db.incident(conn, lead_id, "lead_failed", {"step": fn.__name__, "error": repr(e)[:1000]})
                return "error"
    except Exception as e:  # pool timeout, or the incident insert failed
        await _incident_somehow(ctx, lead_id, "lead_failed", {"step": fn.__name__, "error": repr(e)[:1000]})
        return "error"


def _tally(st: TickStats, status: str, is_order: bool = False) -> None:
    if status == "done":
        st.actions += 1
        st.orders += is_order
    elif status in ("denied", "dead"):
        st.denied += 1


# 4. human commands -------------------------------------------------------------------------------------------------

async def _command_decision(ctx: Ctx, conn, cid: int, lead_id: str, channel: str | None) -> int:
    """The command's one decision: created once with its kv link in one transaction, reused after a crash."""
    key = f"human_command:{cid}"
    async with conn.transaction():
        if (did := await db.kv_get(conn, key)) is None:
            d = Decision(action_type="human_message", channel=channel, goal="human", values={}, predicted={})
            did = await db.new_decision(conn, lead_id, ctx.sim_day, d, source="human")
            await db.kv_set(conn, key, did)
    return int(did)


async def _human_message(ctx: Ctx, conn, cid: int, lead_id: str, channel: str | None, text: str) -> tuple[str, str]:
    did = await _command_decision(ctx, conn, cid, lead_id, channel)
    status, reason = (await (await conn.execute(
        "select status, deny_reason from decisions where id = %s", (did,))).fetchone())
    if status is None:  # not gated yet (first run, or a crash before the gate)
        a = await _gate(ctx, conn, ProposedAction(lead_id=lead_id, action_type="human_message", channel=channel,
                                                  goal="human", ticket_type=None, source="human", text=text,
                                                  decision_id=did))
        if a is None:
            return "denied", (await (await conn.execute(
                "select deny_reason from decisions where id = %s", (did,))).fetchone())[0]
        sent = await _send(ctx, conn, a, {"lead_id": lead_id, "channel": channel, "text": fill_price(text, a.quote)})
    elif status == "pending":  # recorded before a crash: the outbox sends the stored body
        sent = await dispatch(conn, ctx.port, did, ctx.sim_day)
    else:
        sent = status
    return ("denied" if sent in ("denied", "dead") else "done"), (reason if sent == "denied" and reason else sent)


async def _human_commands(ctx: Ctx, conn, st: TickStats, blocked: set[str]) -> None:
    rows = await (await conn.execute(
        "select id, lead_id, kind, channel, text from human_commands where status = 'new' order by id")).fetchall()
    for cid, lead_id, kind, channel, text in rows:
        if lead_id in blocked:
            continue  # stays new: retried next tick
        try:
            status, result = "done", kind
            if kind == "take":
                await conn.execute("update leads set owner = 'human', handoff = true, handoff_at = now(),"
                                   " updated_at = now() where lead_id = %s", (lead_id,))
                await _ensure_brief(ctx, conn, lead_id)
            elif kind == "release":
                await conn.execute("update leads set owner = 'agent', handoff = false, updated_at = now()"
                                   " where lead_id = %s", (lead_id,))
            else:
                status, result = await _human_message(ctx, conn, cid, lead_id, channel, text)
                _tally(st, status)
        except Exception as e:
            status, result = "denied", f"error: {e!r}"[:500]
            await db.incident(conn, lead_id, "command_failed", {"command_id": cid, "error": repr(e)[:1000]})
        await conn.execute("update human_commands set status = %s, result = %s where id = %s", (status, result, cid))


async def _ensure_brief(ctx: Ctx, conn, lead_id: str) -> None:
    if await (await conn.execute("select 1 from crm_notes where lead_id = %s and kind = 'handoff_brief'",
                                 (lead_id,))).fetchone():
        return
    lc = await _lead_ctx(ctx, conn, lead_id)
    body = await handoff_brief(ctx.llm, {"lead_id": lead_id, "motivation": lc["motivation"], "obstacle": lc["obstacle"],
                                         "consent": await _consents(conn, lead_id), "top_objection": lc["last_message"],
                                         "do_not_say": ctx.policies.get("banned_claims", [])})
    await conn.execute("insert into crm_notes (lead_id, kind, body) values (%s, 'handoff_brief', %s)", (lead_id, body))


# 5-6. policy and actions -------------------------------------------------------------------------------------------

async def _voice_candidates(conn) -> set[str]:
    """Leads that answered in writing and were never called; any call decision, even a denied one, counts."""
    return {r[0] for r in await (await conn.execute(
        "select lead_id from messages where direction = 'in' and channel in ('whatsapp', 'email')"
        " except select lead_id from decisions where action_type = 'call'")).fetchall()}


async def _act(ctx: Ctx, conn, yes_leads: set[str], blocked: set[str], st: TickStats) -> None:
    avg = (await (await conn.execute("select avg(price) from quotes")).fetchone())[0]
    if avg:  # real quotes replace the list-price margin as they arrive
        ctx.cfg = ctx.cfg.model_copy(update={"margin": float(avg)})
    states = await db.load_states(conn, ctx.sim_day)
    busy = {r[0] for r in await (await conn.execute(
        "select distinct lead_id from decisions where status = 'pending'")).fetchall()}  # outbox owns these
    sem = asyncio.Semaphore(ctx.settings.CONCURRENCY)
    waiting = await _awaiting_eligibility(ctx, conn)
    due = await _voice_candidates(conn) if ctx.settings.VOICE_ROTATION else set()
    s = ctx.settings
    replies = (await db.reply_targets(conn, list(states))
               if s.FAST_REPLY or s.TRUST_NUDGE or s.BUDGET_WINBACK or s.BUDGET_ALL else {})
    used = (await db.once_used(conn)
            if s.TRUST_NUDGE or s.BUDGET_WINBACK or s.BUDGET_ALL or s.CHANNEL_OPTOUT else {})
    sold_out = await db.sold_out_leads(conn)
    jobs = []
    allowed = _canary(ctx, states)
    for lead_id, (b, ls) in states.items():
        if lead_id not in allowed or ls.owner != "agent" or lead_id in busy or lead_id in blocked:
            continue
        if ls.status in CLOSED_STATUSES:
            r = replies.get(lead_id)  # design daha-cok-satis 4: the one closed lead that may get a message
            if (s.BUDGET_WINBACK and ls.status == "refused" and ls.close_asked and winback_target(r)
                    and ls.consents.get(r["channel"]) == "ok" and ls.touches < s.MAX_TOUCHES
                    # MIN_GAP checked here too, so a gate MIN_GAP denial never uses up the one try
                    and (ls.last_touch_day is None or ctx.sim_day - ls.last_touch_day >= s.MIN_GAP_DAYS)
                    and "budget_winback" not in used.get(lead_id, ()) and lead_id not in waiting):
                d = Decision(action_type="follow_up", channel=r["channel"], goal="budget_winback", values={},
                             predicted={})
                jobs.append((lead_id, False, _on_lead(ctx, sem, lead_id, _winback, d)))
            continue
        if lead_id in yes_leads and ls.has_quote:
            jobs.append((lead_id, True, _on_lead(ctx, sem, lead_id, _confirm)))
            continue
        if lead_id in sold_out and (chan := _best_channel(b, ls.consents, TEXT_CHANNELS)):
            # sc_06: the lead's yes failed because its tier sold out: one offer of another tier, in writing
            d = Decision(action_type="offer", channel=chan, goal=SOLD_OUT_GOAL, values={},
                         predicted=ctx.model.predict(b, "offer", chan, ctx.offer, ls.touches))
            jobs.append((lead_id, False, _on_lead(ctx, sem, lead_id, _message, d, True)))
            continue
        try:
            d = choose(b, ls, ctx.cfg, ctx.model, ctx.offer)  # single-step policy for the live run
        except Exception as e:
            await db.incident(conn, lead_id, "choose_failed", {"error": repr(e)[:1000]})
            continue
        if d.action_type == "offer" and lead_id in waiting:
            continue  # the organizer answers within seconds; offering now would quote the wrong tier
        r = replies.get(lead_id)  # design 3: only where the policy waits; its own contact answers the message too
        if (s.BUDGET_ALL and d.action_type in ("wait", "follow_up") and ls.close_asked
                and ls.status in ("offered", "maybe") and budget_answer_target(r)
                # a fast reply that can still go answers first; at the touch cap it cannot, the budget_answer can
                and not (s.FAST_REPLY and fast_reply_target(r, s.BUDGET_TIER) and ls.touches < s.MAX_TOUCHES)
                and ls.consents.get(r["channel"]) == "ok"
                and ls.touches < s.MAX_TOUCHES + (1 if budget_answer_over_cap(r) else 0)
                # MIN_GAP checked here too, so a gate denial never uses up the one try
                and (ls.last_touch_day is None or ctx.sim_day - ls.last_touch_day >= s.MIN_GAP_DAYS)
                and "budget_answer" not in used.get(lead_id, ()) and lead_id not in waiting
                and await _answer_due(ctx, conn, lead_id) is not None):  # design skor-kaldiraclari 3 (min)
            d = Decision(action_type="follow_up", channel=r["channel"], goal="budget_answer", values={}, predicted={})
            jobs.append((lead_id, False, _on_lead(ctx, sem, lead_id, _budget_answer, d)))
            continue
        if (d.action_type == "wait" and ctx.settings.FAST_REPLY and fast_reply_target(r, ctx.settings.BUDGET_TIER)
                and ls.consents.get(r["channel"]) == "ok"
                and ls.touches < ctx.settings.MAX_TOUCHES - (0 if ls.close_asked else 1)):  # one kept for the offer
            if lead_id in waiting and ((ctx.settings.BUDGET_TIER and budget_from(r["text"] or "") is not None)
                                       or await _above_cap(ctx, conn, lead_id)):
                continue  # a budget waits for the eligibility answer, which may add a tier that fits
            d = Decision(action_type="follow_up", channel=r["channel"], goal="fast_reply", values={}, predicted={})
        elif (d.action_type == "wait" and s.TRUST_NUDGE and ls.close_asked and ls.status in ("offered", "maybe")
              and nudge_target(r) and ls.consents.get(r["channel"]) == "ok" and ls.touches < s.MAX_TOUCHES
              and lead_id not in used and (ls.has_quote or lead_id not in waiting)):  # design daha-cok-satis 3
            d = Decision(action_type="follow_up", channel=r["channel"], goal="trust_nudge", values={}, predicted={})
        elif (d.action_type == "wait" and not d.goal and s.CHANNEL_OPTOUT and ls.close_asked and ls.status == "offered"
              and not ls.follow_up_done and "opted_out" in ls.consents.values()
              and (chan := _best_channel(b, ls.consents))):
            # design skor-kaldiraclari 2: after a channel-only stop the one follow-up goes on a channel still open
            d = Decision(action_type="follow_up", channel=chan, goal=follow_up_goal(b), values={},
                         predicted=ctx.model.predict(b, "follow_up", chan, ctx.offer, ls.touches))
        elif ((d.action_type == "follow_up" or (d.action_type == "wait" and not d.goal)) and s.CHANNEL_OPTOUT
              and ls.close_asked and REOFFER_GOAL not in used.get(lead_id, ()) and lead_id not in waiting
              and not (s.FAST_REPLY and fast_reply_target(r, s.BUDGET_TIER))  # an open question is answered first
              and (chan := _best_channel(b, ls.consents, TEXT_CHANNELS)) and await db.reoffer_ok(conn, lead_id)):
            # design skor-kaldiraclari 2: the first offer's channel was closed by a channel-only stop: one more offer
            d = Decision(action_type="offer", channel=chan, goal=REOFFER_GOAL, values={},
                         predicted=ctx.model.predict(b, "offer", chan, ctx.offer, ls.touches))
        if d.action_type != "wait":
            # a post-maybe follow_up stays text: the call's own handoff would be a second follow_up
            if (lead_id in due and d.channel != "voice" and d.action_type != "follow_up" and d.goal != REOFFER_GOAL
                    and voice_due(ls.consents, ls.touches, ctx.cfg.max_touches)):
                d = d.model_copy(update={"channel": "voice", "predicted": ctx.model.predict(
                    b, d.action_type, "voice", ctx.offer, ls.touches)})  # the Brier score must judge the channel we used
            job = _on_lead(ctx, sem, lead_id, _call, d, st) if d.channel == "voice" else _on_lead(
                ctx, sem, lead_id, _message, d, lead_id not in waiting)  # awaiting eligibility: no new quote
            jobs.append((lead_id, False, job))
    # orders first: the sandbox allows ~1 request/s, so a full tick takes minutes and a yes must not wait behind it
    jobs = _job_order(jobs, states)
    n = sum(1 for j in jobs if j[1])
    results = (await asyncio.gather(*(j for _, _, j in jobs[:n]), return_exceptions=True)
               + await asyncio.gather(*(j for _, _, j in jobs[n:]), return_exceptions=True))
    for (lead_id, is_order, _), r in zip(jobs, results):
        if isinstance(r, BaseException):
            await db.incident(conn, lead_id, "lead_failed", {"error": repr(r)[:1000]})
        else:
            _tally(st, r, is_order)


def _job_order(jobs: list, states: dict) -> list:
    """Orders first, then first touches (an untouched lead needs time for its reply and follow-up before the run
    ends), then the rest; lead_id order within each group (stable sort)."""
    return sorted(jobs, key=lambda j: (not j[1], states[j[0]][1].touches > 0))


# design satis-sonrasi: one confirmation, then one one-turn welcome call and its written follow-up per won lead

async def _post_sale(ctx: Ctx, conn, blocked: set[str], st: TickStats) -> None:
    rows = await (await conn.execute(
        "select l.lead_id, array(select distinct d.goal from decisions d where d.lead_id = l.lead_id"
        " and d.goal = any(%s)) from leads l where l.status = 'won' and l.owner = 'agent'"
        # a real order only: a seeded 'booked' stage with an unknown order list is won without one
        " and (exists (select 1 from orders o where o.lead_id = l.lead_id) or l.persona->'has_order' = 'true')"
        " and not exists (select 1 from decisions d where d.lead_id = l.lead_id and d.status = 'pending')"
        # a no or a stop since the sale (any at all when there is no local order row) ends the sequence
        " and not exists (select 1 from events e where e.lead_id = l.lead_id"
        " and e.payload->'signal'->>'intent' in ('no', 'opt_out') and e.created_at > coalesce("
        " (select max(o.created_at) from orders o where o.lead_id = l.lead_id), '-infinity'))",
        (list(POST_SALE_GOALS),))).fetchall()
    allowed = _canary(ctx, [r[0] for r in rows])
    sem = asyncio.Semaphore(ctx.settings.CONCURRENCY)
    jobs = [(lid, _on_lead(ctx, sem, lid, _post_sale_lead, set(used), st)) for lid, used in rows
            if lid in allowed and lid not in blocked and "post_sale_call" not in used]
    results = await asyncio.gather(*(j for _, j in jobs), return_exceptions=True)
    for (lead_id, _), r in zip(jobs, results):
        if isinstance(r, BaseException):
            await db.incident(conn, lead_id, "lead_failed", {"error": repr(r)[:1000]})
        else:
            _tally(st, r)


async def _post_sale_lang(ctx: Ctx, conn, lead_id: str) -> str:
    """The lead's explicit language request, else both languages for a thread with English, else its language."""
    persona_lang, also_speaks, texts = (await (await conn.execute(
        "select persona->>'lang', persona->'also_speaks', array(select m.text from messages m"
        " where m.lead_id = l.lead_id and m.direction = 'in' order by m.id desc limit 50)"
        " from leads l where lead_id = %s", (lead_id,))).fetchone())
    p = persona_lang or ctx.settings.DEFAULT_LANG
    bl = bilingual_lang(texts, p, also_speaks)
    if bl in ("tr", "en"):  # the lead's explicit request wins
        return bl
    # under BILINGUAL_MODE a Turkish lead who also speaks English gets both, as its sales messages would
    if thread_lang(texts, p) == "mixed" or (bl == BILINGUAL and (
            ctx.settings.BILINGUAL_MODE or any(t and has_english(t) for t in texts))):
        return BILINGUAL
    return dominant_lang(texts, p) or p[:2].lower()


async def _post_sale_step(ctx: Ctx, conn, lead_id: str, goal: str, channel: str):
    """One fixed-template post-sale touch: (status, approved action or None, decision id). No quote, no LLM."""
    at = POST_SALE_GOALS[goal]
    did = await db.new_decision(conn, lead_id, ctx.sim_day, Decision(action_type=at, channel=channel, goal=goal,
                                                                     values={}, predicted={}))
    text = fallback_message(goal, channel, await _post_sale_lang(ctx, conn, lead_id))
    a = await _gate(ctx, conn, ProposedAction(lead_id=lead_id, action_type=at, channel=channel, goal=goal,
                                              ticket_type=None, source="agent", text=text, decision_id=did))
    if a is None:
        return "denied", None, did
    req = ({"lead_id": lead_id, "call_id": None, "utterance": text} if at == "call"
           else {"lead_id": lead_id, "channel": channel, "text": text})
    return await _send(ctx, conn, a, req, crm=at != "call"), a, did


async def _post_sale_lead(ctx: Ctx, conn, lead_id: str, used: set[str], st: TickStats) -> str:
    cons = await _consents(conn, lead_id)
    if "post_sale_confirm" not in used:  # first tick: the written confirmation only (no written channel: nothing)
        ch = handoff_channel(cons)
        return (await _post_sale_step(ctx, conn, lead_id, "post_sale_confirm", ch))[0] if ch else "wait"
    if cons.get("voice") != "ok":
        return "wait"
    status, a, did = await _post_sale_step(ctx, conn, lead_id, "post_sale_call", "voice")
    if status != "done":
        return status
    res = await call_result(conn, did)
    got = await _call_reply(ctx, conn, lead_id, did, await _lang(ctx, conn, lead_id)) if res.reply_text else None
    intent = got and got["intent"]
    await _crm(ctx, conn, a, f"agent: {a.text} / lead: {res.reply_text or '-'}"[:1500])  # kind call_summary
    ch = handoff_channel(await _consents(conn, lead_id))  # re-read: the spoken reply may be a stop
    try:  # the organizer scores voice_session_completed: "completed" even with a follow-up coming
        await ctx.port.end_call(lead_id, res.call_id, disposition(intent, False), f"{a.idem_key}|end")
    except Exception as e:  # the sandbox times the call out by itself
        await db.incident(conn, lead_id, "end_call_failed", {"call_id": res.call_id, "error": repr(e)[:500]})
    if ch and res.reply_text and intent not in ("no", "opt_out"):
        _tally(st, (await _post_sale_step(ctx, conn, lead_id, "post_sale_follow_up", ch))[0])
    return status


# 7-9. refit, priority, panel ---------------------------------------------------------------------------------------

async def _refit(ctx: Ctx, conn) -> None:
    n = (await (await conn.execute("select count(*) from decisions where actual is not null")).fetchone())[0]
    if n - int(await db.kv_get(conn, "refit_n", 0)) < MIN_REFIT:
        return
    rows = await (await conn.execute(
        "select d.action_type, d.channel, d.goal, d.actual, l.persona, l.region,"
        " (select beliefs from twin_snapshots t where t.lead_id = d.lead_id and t.created_at <= d.created_at"
        "  order by t.id desc limit 1),"
        " (select count(*) from decisions p where p.lead_id = d.lead_id and p.status = 'done'"
        "  and p.predicted <> '{}' and p.id < d.id)"
        " from decisions d join leads l using (lead_id) where d.actual is not null and d.predicted <> '{}'")).fetchall()
    X, y = [], []
    for action, channel, goal, actual, persona, region, beliefs, touches in rows:
        b = from_json(beliefs) if beliefs else prior_for(persona, region)  # the twin as it was when deciding
        kind = goal.split(":")[0] if action == "call" else action
        X.append(features(b, kind, channel or "voice", ctx.offer, touches))
        y.append(actual)
    ctx.model = ctx.model.refit(np.array(X), np.array(y))
    await db.kv_set(conn, "response_model", ctx.model.to_json())
    await db.kv_set(conn, "refit_n", n)


async def _priority(ctx: Ctx, conn) -> None:
    states = await db.load_states(conn, ctx.sim_day)
    open_ = {lid: (b, ls) for lid, (b, ls) in states.items() if ls.status not in CLOSED_STATUSES}
    n_obs = dict(await (await conn.execute("select lead_id, count(*) from twin_snapshots group by lead_id")).fetchall())

    def p_yes(lid, b):
        ls = open_[lid][1]
        chan = _best_channel(b, ls.consents) or ATTRS["channel"][int(np.argmax(b["channel"]))]
        return ctx.model.predict(b, "offer", chan, ctx.offer, ls.touches)["yes"]

    ranked = top_leads(why_rows({lid: b for lid, (b, _) in open_.items()}, ctx.offer, n_obs, p_yes), k=len(open_))
    async with conn.transaction():
        for lid, score, why in ranked:
            await conn.execute("update leads set priority = %s, why_now = %s where lead_id = %s", (score, why, lid))
    for lid, _, _ in ranked[:TOP_BRIEFS]:
        if open_[lid][1].owner == "agent":
            await _ensure_brief(ctx, conn, lid)


async def _panel(ctx: Ctx, conn) -> None:
    for (qid,) in await (await conn.execute(
            "select id from panel_queries where status = 'new' order by id")).fetchall():
        try:
            await answer_panel(conn, ctx.llm, qid)
        except Exception as e:  # the query is already marked failed; keep answering the others
            await db.incident(conn, None, "panel_failed", {"query_id": qid, "error": repr(e)[:1000]})
