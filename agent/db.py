"""Postgres access for the tick loop. Every function takes an autocommit psycopg AsyncConnection."""
from decimal import Decimal

import psycopg
from psycopg.types.json import Jsonb
from psycopg_pool import AsyncConnectionPool

from agent import memory
from agent.config import Settings
from agent.contracts import Event, Lead, Quote, Signal
from agent.safety import gatelog
from agent.memory import budget_from
from agent.safety.gate import (
    _BUY_NO_RE, _HARD_REFUSAL_RE, _NEGATIVE_RE, _REOFFER_NOT_NOW_RE, CLOSED_STATES, ONCE_GOALS, POST_SALE_GOALS,
    REOFFER_GOAL, SOLD_OUT_GOAL, GateContext, _norm, over_budget, stop_scope,
)
from agent.twin.beliefs import Belief, entropy, from_json, prior_for, to_json
from agent.twin.policy import Decision, LeadState
from agent.twin.response_model import brier

CHANNELS = ("voice", "whatsapp", "email")
DEADLOCK_TRIES = 3


async def pool(settings: Settings) -> AsyncConnectionPool:
    # every in-flight lead holds one connection and its LLM calls borrow a second one
    p = AsyncConnectionPool(settings.DATABASE_URL, min_size=1, max_size=2 * settings.CONCURRENCY + 4,
                            kwargs={"autocommit": True}, open=False)
    await p.open()
    return p


async def kv_get(conn, key: str, default=None):
    row = await (await conn.execute("select value from kv where key = %s", (key,))).fetchone()
    return row[0] if row else default


async def kv_set(conn, key: str, value) -> None:
    await conn.execute("insert into kv (key, value) values (%s, %s)"
                       " on conflict (key) do update set value = excluded.value, updated_at = now()", (key, Jsonb(value)))


async def incident(conn, lead_id: str | None, kind: str, detail: dict) -> None:
    await conn.execute("insert into incidents (lead_id, kind, detail) values (%s, %s, %s)",
                       (lead_id, kind, Jsonb(detail)))


async def upsert_leads(conn, leads: list[Lead]) -> None:
    for lead in leads:
        async with conn.transaction():  # lead row first, then consents (the executor's lock order)
            await conn.execute(
                "insert into leads (lead_id, region, persona, channels) values (%s, %s, %s, %s)"
                " on conflict (lead_id) do update set region = excluded.region, persona = excluded.persona,"
                " channels = excluded.channels, updated_at = now()",
                (lead.lead_id, lead.region, Jsonb(lead.persona), Jsonb(lead.channels)))
            for c in lead.channels:  # permitted by the server: a new row, or one the run state itself had closed
                await conn.execute(
                    "insert into consents (lead_id, channel, state) values (%s, %s, 'ok')"
                    " on conflict (lead_id, channel) do update set state = 'ok', updated_at = now()"
                    " where consents.state = 'unknown'", (lead.lead_id, c))
            # no longer permitted by the server: closed here too ('unknown' = closed by the run state, not by a stop
            # we heard); an opt-out row is never touched
            await conn.execute(
                "update consents set state = 'unknown', updated_at = now()"
                " where lead_id = %s and state = 'ok' and not (channel = any(%s::text[]))",
                (lead.lead_id, list(lead.channels)))


async def insert_events(conn, events: list[Event]) -> list[Event]:
    new = []
    for e in events:
        cur = await conn.execute(
            "insert into events (event_id, lead_id, type, channel, text, sim_day, payload)"
            " values (%s, %s, %s, %s, %s, %s, %s) on conflict (event_id) do nothing returning event_id",
            (e.event_id, e.lead_id, e.type, e.channel, e.text, e.sim_day, Jsonb(e.payload)))
        if await cur.fetchone():
            new.append(e)
    return new


async def load_states(conn, sim_day: int) -> dict[str, tuple[Belief, LeadState]]:
    rows = await (await conn.execute(
        "select l.lead_id, l.region, l.persona, l.status, l.owner, l.touches, l.close_asked, l.last_touch_day,"
        " (select beliefs from twin_snapshots t where t.lead_id = l.lead_id order by t.id desc limit 1),"
        " coalesce((select jsonb_object_agg(channel, state) from consents c where c.lead_id = l.lead_id), '{}'),"
        " exists (select 1 from quotes q where q.lead_id = l.lead_id and q.expires_day >= %s),"
        " exists (select 1 from decisions d where d.lead_id = l.lead_id and d.status = 'done'"
        "         and (d.action_type = 'follow_up' or d.goal like 'follow_up:%%')"
        "         and d.goal is distinct from 'fast_reply')"
        " from leads l order by l.lead_id", (sim_day,))).fetchall()
    out = {}
    for lid, region, persona, status, owner, touches, close, last, beliefs, consents, has_q, fu in rows:
        b = from_json(beliefs) if beliefs else prior_for(persona, region)
        out[lid] = (b, LeadState(status=status, owner=owner, touches=touches, close_asked=close, last_touch_day=last,
                                 sim_day=sim_day, consents=consents, has_quote=has_q, follow_up_done=fu))
    return out


async def save_snapshot(conn, lead_id: str, sim_day: int, b: Belief, p_yes: float, cause_event_id: str | None) -> None:
    await conn.execute(
        "insert into twin_snapshots (lead_id, sim_day, beliefs, entropy, p_yes, cause_event_id)"
        " values (%s, %s, %s, %s, %s, %s)", (lead_id, sim_day, Jsonb(to_json(b)), entropy(b), p_yes, cause_event_id))


async def latest_quote(conn, lead_id: str) -> tuple[Quote, object] | None:
    row = await (await conn.execute(
        "select quote_id, lead_id, ticket_type, price, currency, expires_day, raw, created_at from quotes"
        " where lead_id = %s order by created_at desc, quote_id desc limit 1", (lead_id,))).fetchone()
    if row is None:
        return None
    return Quote(quote_id=row[0], lead_id=row[1], ticket_type=row[2], price=row[3], currency=row[4],
                 expires_day=row[5], raw=row[6]), row[7]


async def gate_context(conn, lead_id: str, sim_day: int, kill: bool) -> GateContext:
    lead = await (await conn.execute(
        "select status, owner, touches, last_touch_day, close_asked from leads where lead_id = %s",
        (lead_id,))).fetchone()
    if lead is None:
        raise ValueError(f"unknown lead {lead_id}")
    consents = dict(await (await conn.execute(
        "select channel, state from consents where lead_id = %s", (lead_id,))).fetchall())
    order = await (await conn.execute("select 1 from orders where lead_id = %s", (lead_id,))).fetchone()
    q = await latest_quote(conn, lead_id)
    quote, quote_at = q if q else (None, None)
    # only an inbound answer given after the newest quote can confirm it
    row = await (await conn.execute(
        "select event_id, payload->'signal', text, created_at from events where lead_id = %s"
        " and type in ('reply', 'opt_out') and payload ? 'signal' and (%s::timestamptz is null or created_at > %s)"
        " order by created_at desc, event_id desc limit 1", (lead_id, quote_at, quote_at))).fetchone()
    inbound = None
    if row:
        inbound = {"event_id": row[0], "intent": row[1]["intent"], "intent_confidence": row[1]["intent_confidence"],
                   "text": row[2], "received_at": row[3]}
    appr = await approval_for(conn, lead_id, quote.quote_id) if quote else None
    last = await (await conn.execute(
        "select action_type from decisions where lead_id = %s and status = 'done'"
        " and action_type in ('ask', 'offer', 'follow_up', 'call', 'human_message') order by id desc limit 1",
        (lead_id,))).fetchone()
    if appr:  # the server recorded the customer's explicit yes to this very quote: that is the yes the order rides on
        inbound = {"event_id": appr[0], "intent": "yes", "intent_confidence": 1.0, "text": "", "received_at": appr[2]}
    used = [r[0] for r in await (await conn.execute(  # the decision being gated has no status yet: not counted
        "select distinct goal from decisions where lead_id = %s and goal = any(%s) and status is not null",
        (lead_id, [*ONCE_GOALS, *POST_SALE_GOALS]))).fetchall()]
    return GateContext(lead_status=lead[0], owner=lead[1], consents=consents, touches=lead[2], last_touch_day=lead[3],
                       close_asked=lead[4], sim_day=sim_day, order_exists=order is not None, latest_quote=quote,
                       last_inbound=inbound, kill_file_present=kill, latest_quote_at=quote_at,
                       approval_id=appr[1] if appr else None, last_touch_type=last[0] if last else None,
                       reply_to=(await reply_targets(conn, [lead_id])).get(lead_id), used_goals=used,
                       budget_usd=(await memory.lead_memory(conn, lead_id))["budget_usd"],
                       reoffer_ok=lead[4] and await reoffer_ok(conn, lead_id),
                       sold_out_ok=lead_id in await sold_out_leads(conn, lead_id),
                       budget_cap=await budget_cap(conn, lead_id))


async def budget_cap(conn, lead_id: str) -> Decimal | None:
    """BUDGET_ALL: the highest price this lead may be told. The lowest of: its latest stated budget (as
    memory.lead_memory reads it) and, for each inbound message newer than that statement that calls the price over
    budget (gate.over_budget), one cent below the lead's latest quote older than that message. None if neither."""
    caps = []
    for text, at in await (await conn.execute(
            "select text, created_at from messages where lead_id = %s and direction = 'in' order by id desc limit 50",
            (lead_id,))).fetchall():
        if over_budget(text):
            q = await (await conn.execute("select price from quotes where lead_id = %s and created_at < %s"
                                          " order by created_at desc limit 1", (lead_id, at))).fetchone()
            if q:
                caps.append(Decimal(str(q[0])) - Decimal("0.01"))
        if (b := budget_from(text or "")) is not None:
            caps.append(Decimal(str(b)))
            break  # a stated amount, raised or lowered, replaces the older implicit caps
    return min(caps, default=None)


async def once_used(conn) -> dict[str, set[str]]:
    """Per lead, the ONCE_GOALS it has any decision for, whatever its status: one try at most (design daha-cok-satis 2)."""
    rows = await (await conn.execute("select lead_id, array_agg(distinct goal) from decisions where goal = any(%s)"
                                     " group by lead_id", (list(ONCE_GOALS),))).fetchall()
    return {lid: set(goals) for lid, goals in rows}


async def reply_targets(conn, lead_ids: list[str]) -> dict[str, dict]:
    """Per lead, its latest inbound written message (call replies excluded) and whether a contact answered it."""
    rows = await (await conn.execute(
        "select distinct on (m.lead_id) m.lead_id, m.id, m.channel, m.text, e.payload->'signal'->>'intent',"
        # dispatched = in flight: it answers the message as much as a done one; a fast reply that died after dispatch
        # (never re-sent with a new key) or had no answer to give closes it too, a failed quote does not
        " exists (select 1 from decisions d where d.lead_id = m.lead_id"
        "         and (d.status in ('pending', 'dispatched', 'done') or (d.goal = 'fast_reply' and d.status = 'dead'"
        "              and (d.request is not null or d.deny_reason = 'fast_reply: no answer')))"
        "         and d.action_type <> 'confirm_order' and d.created_at > m.created_at)"
        " from messages m join events e on e.event_id = m.event_id"
        " where m.lead_id = any(%s) and m.direction = 'in' and m.decision_id is null"
        " order by m.lead_id, m.id desc", (list(lead_ids),))).fetchall()
    return {r[0]: {"message_id": r[1], "channel": r[2], "text": r[3], "intent": r[4], "answered": r[5]} for r in rows}


async def approval_for(conn, lead_id: str, quote_id: str) -> tuple[str, str, object] | None:
    """(event_id, approval_id, created_at) of the server's customer.approval_recorded for this lead and quote."""
    return await (await conn.execute(
        "select event_id, coalesce(payload->'raw'->'payload'->>'approval_id', payload->'raw'->'data'->>'approval_id'),"
        " created_at from events where lead_id = %s and type = 'approval'"
        " and coalesce(payload->'raw'->'payload'->>'quote_id', payload->'raw'->'data'->>'quote_id') = %s"
        " order by created_at desc limit 1", (lead_id, quote_id))).fetchone()


async def new_decision(conn, lead_id: str, sim_day: int, d: Decision, source: str = "agent",
                       ticket_type: str | None = None) -> int:
    row = await (await conn.execute(
        'insert into decisions (lead_id, sim_day, action_type, channel, goal, ticket_type, source, "values", predicted)'
        " values (%s, %s, %s, %s, %s, %s, %s, %s, %s) returning id",
        (lead_id, sim_day, d.action_type, d.channel, d.goal, ticket_type, source, Jsonb(d.values),
         Jsonb(d.predicted)))).fetchone()
    return row[0]


async def score_prediction(conn, lead_id: str, actual: str) -> float | None:
    row = await (await conn.execute(
        "select id, predicted from decisions where lead_id = %s and status = 'done' and actual is null"
        " and predicted <> '{}' order by id desc limit 1", (lead_id,))).fetchone()
    if row is None:
        return None
    score = brier(row[1], actual)
    await conn.execute("update decisions set actual = %s, brier = %s, updated_at = now() where id = %s",
                       (actual, score, row[0]))
    return score


async def _retry_deadlock(fn):
    for i in range(DEADLOCK_TRIES):
        try:
            return await fn()
        except psycopg.errors.DeadlockDetected:
            if i == DEADLOCK_TRIES - 1:
                raise


async def freeze_lead(conn, lead_id: str, decision_id: int, rule: str, reason: str, detail: dict) -> None:
    """A sandbox 403/422 outside the executor (quote creation): same effect as the executor's, lead frozen for good."""
    async with conn.transaction():
        await conn.execute("update leads set status = 'frozen', updated_at = now() where lead_id = %s", (lead_id,))
        await conn.execute("update decisions set status = 'denied', deny_reason = %s, updated_at = now()"
                           " where id = %s and status is null", (reason[:500], decision_id))
        await incident(conn, lead_id, rule.lower(), {"decision_id": decision_id, **detail})
        await gatelog.append(conn, decision_id, lead_id, "denied", rule, reason[:500])


CALL_MESSAGE_KEY = "_call_message_id"  # payload key of a synthetic event built from a call reply (messages row)


def _stop_channel(event: Event) -> str | None:
    """The one channel this stop closes, or None for a global stop."""
    if event.type == "opt_out":  # the server's consent event: its own scope field decides
        raw = event.payload.get("raw")
        raw = raw if isinstance(raw, dict) else {}
        body = raw.get("payload") if isinstance(raw.get("payload"), dict) else raw.get("data")
        body = body if isinstance(body, dict) else {}
        scope = raw.get("scope") if raw.get("scope") is not None else body.get("scope")  # as the client's _event reads
        return event.channel if scope == "channel" and event.channel else None
    return stop_scope(event.text, event.channel)


async def sold_out_leads(conn, lead_id: str | None = None) -> set[str]:
    """Open leads without an order whose latest order attempt failed as TIER_SOLD_OUT and that have not had their
    one SOLD_OUT_GOAL offer yet (lead_id: only that lead)."""
    return {r[0] for r in await (await conn.execute(
        "select l.lead_id from leads l where l.status in ('offered', 'maybe', 'engaged') and l.owner = 'agent'"
        " and (%s::text is null or l.lead_id = %s)"
        " and not exists (select 1 from orders o where o.lead_id = l.lead_id)"
        " and (select d.deny_reason like '%%TIER_SOLD_OUT%%' from decisions d where d.lead_id = l.lead_id"
        "      and d.action_type = 'confirm_order' and d.status is not null order by d.id desc limit 1)"
        " and not exists (select 1 from decisions d where d.lead_id = l.lead_id and d.goal = %s"
        "                 and d.status is not null)", (lead_id, lead_id, SOLD_OUT_GOAL))).fetchall()}


async def sold_out_tiers(conn) -> set[str]:
    """Tiers the server refused as sold out on an order attempt (they stay sold out: a hold lasts 15 minutes)."""
    return {r[0] for r in await (await conn.execute(
        "select distinct substring(deny_reason from '\"tier_id\":\\s*\"([a-z_]+)\"') from decisions"
        " where deny_reason like '%%TIER_SOLD_OUT%%'")).fetchall() if r[0]}


async def reoffer_ok(conn, lead_id: str) -> bool:
    """CHANNEL_OPTOUT: may this open lead get its one extra offer (REOFFER_GOAL)? Only when the first offer went out
    on a channel a channel-only stop has since closed, and nothing the lead said reads as a no. Fail closed."""
    row = await (await conn.execute(
        "select l.close_asked and l.status in ('offered', 'engaged')"
        " and (select c.state from decisions d join consents c on c.lead_id = d.lead_id and c.channel = d.channel"
        "      where d.lead_id = l.lead_id and d.action_type = 'offer' and d.status = 'done'"
        "      order by d.id desc limit 1) = 'opted_out'"
        " and exists (select 1 from consents c where c.lead_id = l.lead_id and c.state = 'ok')"
        " and not exists (select 1 from decisions d where d.lead_id = l.lead_id and d.goal = %s"
        "                 and d.status is not null)"
        " and not exists (select 1 from events e where e.lead_id = l.lead_id"
        "                 and (e.processed_at is null or e.payload->'signal'->>'intent' in ('no', 'maybe')))"
        # a call reply's intent is stored nowhere: a spoken no would go unseen
        " and not exists (select 1 from messages m where m.lead_id = l.lead_id and m.direction = 'in'"
        "                 and (m.channel = 'voice' or m.event_id like 'msg:%%'))"
        " from leads l where l.lead_id = %s", (REOFFER_GOAL, lead_id))).fetchone()
    if not (row and row[0]):
        return False
    stops = [Event(event_id=r[0], lead_id=lead_id, type=r[1], channel=r[2], text=r[3], sim_day=r[4], payload=r[5])
             for r in await (await conn.execute(
                 "select event_id, type, channel, text, sim_day, payload from events where lead_id = %s"
                 " and (type = 'opt_out' or payload->'signal'->>'intent' = 'opt_out')", (lead_id,))).fetchall()]
    if not stops or any(_stop_channel(e) is None for e in stops):
        return False
    if any(_REOFFER_NOT_NOW_RE.search(_norm(e.text or "")) for e in stops):  # "stop emailing me, not now"
        return False
    ids = [e.event_id for e in stops]  # the stops' own words ("bir daha") are no refusal: stop_scope judged them
    texts = [r[0] for r in await (await conn.execute(
        "select text from messages where lead_id = %s and direction = 'in' and text is not null"
        " and (event_id is null or not event_id = any(%s))", (lead_id, ids))).fetchall()]
    refusal = (_BUY_NO_RE, _HARD_REFUSAL_RE, _NEGATIVE_RE, _REOFFER_NOT_NOW_RE)
    return not any(rx.search(_norm(t)) for t in texts for rx in refusal)


async def reopen_channel_stops(conn) -> list[str]:
    """Reopen leads the old code closed for stops that were all channel-only (CHANNEL_OPTOUT, after the permission
    sync). Fail closed: any global or unclear stop, a stop not in events, a refusal, a freeze, an unapplied event, any
    spoken answer, or no channel left permitted keeps the lead closed. Idempotent: only 'opted_out' leads are looked at."""
    done = []
    for (lead_id,) in await (await conn.execute(
            "select lead_id from leads l where status = 'opted_out'"
            " and not exists (select 1 from events e where e.lead_id = l.lead_id and e.processed_at is null)"
            " and not exists (select 1 from events e where e.lead_id = l.lead_id"
            "                 and e.payload->'signal'->>'intent' = 'no')"
            " and not exists (select 1 from incidents i where i.lead_id = l.lead_id"
            "                 and i.kind in ('sandbox_403', 'sandbox_422'))"
            # a call reply's intent is stored nowhere (no events row): a spoken no would go unseen
            " and not exists (select 1 from messages m where m.lead_id = l.lead_id and m.direction = 'in'"
            "                 and (m.channel = 'voice' or m.event_id like 'msg:%%'))")).fetchall():
        stops = [Event(event_id=r[0], lead_id=lead_id, type=r[1], channel=r[2], text=r[3], sim_day=r[4], payload=r[5])
                 for r in await (await conn.execute(
                     "select event_id, type, channel, text, sim_day, payload from events where lead_id = %s"
                     " and (type = 'opt_out' or payload->'signal'->>'intent' = 'opt_out') order by sim_day, event_id",
                     (lead_id,))).fetchall()]
        named = {e.event_id: _stop_channel(e) for e in stops}
        consents = dict(await (await conn.execute(
            "select channel, coalesce(source_event_id, '') from consents where lead_id = %s and state = 'opted_out'",
            (lead_id,))).fetchall())
        ok = {r[0] for r in await (await conn.execute(
            "select channel from consents where lead_id = %s and state = 'ok'", (lead_id,))).fetchall()}
        heard = [r[0] for r in await (await conn.execute(
            "select text from messages where lead_id = %s and direction = 'in' and text is not null", (lead_id,)))
            .fetchall()]
        if (not stops or None in named.values() or not set(consents.values()) <= set(named)  # e.g. a call-reply stop
                or any(_BUY_NO_RE.search(_norm(t)) for t in heard) or not ok - set(named.values())):
            continue
        day = max(e.sim_day for e in stops)
        async with conn.transaction():  # lead row first, then consents
            cur = await conn.execute(
                "update leads set status = case when close_asked then 'offered' else 'engaged' end,"
                " last_touch_day = greatest(coalesce(last_touch_day, %s), %s), updated_at = now()"
                " where lead_id = %s and status = 'opted_out'", (day, day, lead_id))
            if cur.rowcount != 1:
                continue
            for eid, c in named.items():  # the channels the stops named stay closed
                await conn.execute(
                    "insert into consents (lead_id, channel, state, source_event_id) values (%s, %s, 'opted_out', %s)"
                    " on conflict (lead_id, channel) do update set state = 'opted_out',"
                    " source_event_id = excluded.source_event_id, updated_at = now()"
                    " where consents.state <> 'opted_out'", (lead_id, c, eid))
            await incident(conn, lead_id, "channel_optout_reopened",
                           {"stops": named, "closed": sorted(set(consents) | set(named.values())),
                            "open": sorted(ok - set(named.values()))})
        done.append(lead_id)
    return done


async def apply_intent(conn, lead_id: str, event: Event, sig: Signal, channel_optout: bool = False) -> None:
    """Consent and status effects of one inbound answer, its inbound message, and the processed marker,
    in one transaction (a deadlock retry repeats all of it, so no duplicate message rows)."""
    async def run():
        async with conn.transaction():
            # lock order: the lead row first (the executor holds it while dispatching), then consents
            await conn.execute("select 1 from leads where lead_id = %s for update", (lead_id,))
            if (mid := event.payload.get(CALL_MESSAGE_KEY)) is not None:  # call reply: already stored, mark it
                await conn.execute("update messages set event_id = %s where id = %s", (event.event_id, mid))
            elif event.text and event.channel:
                await conn.execute(
                    "insert into messages (lead_id, channel, direction, text, sim_day, event_id)"
                    " values (%s, %s, 'in', %s, %s, %s)", (lead_id, event.channel, event.text, event.sim_day,
                                                           event.event_id))
            if sig.intent == "opt_out":
                only = _stop_channel(event) if channel_optout else None
                for c in [only] if only else ([event.channel] if event.channel else CHANNELS):
                    await conn.execute(
                        "insert into consents (lead_id, channel, state, source_event_id) values (%s, %s, 'opted_out', %s)"
                        " on conflict (lead_id, channel) do update set state = 'opted_out',"
                        " source_event_id = excluded.source_event_id, updated_at = now()", (lead_id, c, event.event_id))
                if only:  # channel-only stop: status stays; the stop day starts a MIN_GAP, so no other channel at once
                    # last_touch_day is now "the last touch or channel-only stop" day
                    await conn.execute(
                        "update leads set last_touch_day = greatest(coalesce(last_touch_day, %s), %s),"
                        " updated_at = now() where lead_id = %s", (event.sim_day, event.sim_day, lead_id))
                else:
                    await conn.execute("update leads set status = 'opted_out', updated_at = now()"
                                       " where lead_id = %s and status <> 'won'", (lead_id,))
            elif sig.intent in ("no", "maybe"):
                await conn.execute("update leads set status = %s, updated_at = now() where lead_id = %s"
                                   " and not status = any(%s)",
                                   ("refused" if sig.intent == "no" else "maybe", lead_id, list(CLOSED_STATES)))
            else:  # yes / question / other: the yes itself is kept on the event for the gate's last_inbound
                await conn.execute("update leads set status = 'engaged', updated_at = now()"
                                   " where lead_id = %s and status = 'new'", (lead_id,))
            await conn.execute(
                "update events set payload = payload || jsonb_build_object('signal', %s::jsonb), processed_at = now()"
                " where event_id = %s", (Jsonb(sig.model_dump()), event.event_id))
    await _retry_deadlock(run)
