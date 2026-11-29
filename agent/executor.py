"""Outbox executor: the only code that writes to the sandbox, and it only takes gate-approved actions.

`decisions` is the outbox. record_pending stores the exact request body; dispatch sends that stored body, never
a rewritten one, with the decision's Idempotency-Key, so a retry or a resume after a crash is byte-identical.
The sandbox dedups by key, so a resend after a crash between send and commit is safe (at-least-once).

Every send (first, retry, resume) runs in one transaction. An update claims the row (pending and due) and its
row lock, held until commit, makes a second dispatcher of the same row wait and then find it finished or not due.
The lead row is locked too, and the current safety state is re-checked: lead closed, consent on the effective
channel not 'ok', or an agent decision on a human-owned lead → denied as stale_approval, no send (the one closed
lead let through is a refused one's budget_winback follow_up, which reopens it as 'offered' when done); KILL file →
rolled back, row stays pending; confirm_order whose quote expired by today → denied as stale_quote. Decisions of
one lead are therefore sent one after another: after a 403/422 freezes the lead, its other pending decisions are
denied, not sent. Any non-sandbox exception from the port counts as a retryable attempt. Use autocommit connections.

Request body shapes (built by the loop, checked against the ApprovedAction in record_pending):
  ask / offer / follow_up / human_message: {"lead_id", "channel", "text", optional "quote": Quote json}
      an offer is gated WITH its quote (ctx.latest_quote); a request quote must equal the approved quote exactly
  call:           {"lead_id", "call_id": str | None, "utterance"}   (call_id None = first turn = one touch)
  confirm_order:  {"lead_id", "quote_id", "yes_event_id"}  (record_pending adds the approved quote's expiry)

Statuses: pending -> done | denied | dead. "retry" is returned while the row stays pending (backoff, not due,
claimed by another dispatcher, or KILL). 'dispatched' is not used.
"""
import hashlib
import re
from decimal import Decimal
from pathlib import Path

from psycopg.types.json import Jsonb

from agent.config import get_settings
from agent.contracts import (
    CallTurn, Quote, SandboxFatal, SandboxForbidden, SandboxPort, SandboxRetryable, SandboxUnprocessable,
)
from agent.safety import gatelog
from agent.safety.gate import (  # noqa: F401 (idem_key re-export)
    CLOSED_STATES, POST_SALE_GOALS, PRICE_PLACEHOLDER, ApprovedAction, check_text, idem_key, price_text,
)
from agent.safety.gatelog import canonical_json

BACKOFF_S = [1, 2, 4, 8, 16]  # one entry per retry; the failure after the last retry is dead
CLAIM_LEASE_S = 60
MESSAGE_TYPES = {"ask", "offer", "follow_up", "human_message"}


def body_hash(request: dict) -> str:
    return hashlib.sha256(canonical_json(request).encode()).hexdigest()


def _unfill(text: str, quote: Quote | None) -> str:
    """Put the placeholder back where the approved quote's price (as fill_price wrote it) stands as a whole token."""
    if quote is None:
        return text
    price = rf"(?<![\w.,]){re.escape(price_text(quote))}(?!\w)".replace(r"\ ", r"\s+")
    return re.sub(price, PRICE_PLACEHOLDER, text)


def _quote_key(q: Quote) -> tuple:
    return q.quote_id, q.lead_id, q.ticket_type, Decimal(q.price), q.currency, q.expires_day


def _bind_check(a: ApprovedAction, req: dict) -> str | None:
    """Why this request body does not match what the gate approved, or None."""
    if req.get("lead_id") != a.lead_id:
        return "lead_id differs from the approved action"
    # an offer is gated WITH its quote: a request may only carry exactly the approved quote
    if req.get("quote") and (a.quote is None or _quote_key(Quote(**req["quote"])) != _quote_key(a.quote)):
        return "request quote is not the approved quote"
    if a.action_type in MESSAGE_TYPES:
        if req.get("channel") != a.channel or not req.get("text"):
            return "channel differs from the approved action or text is empty"
        text = req["text"]
    elif a.action_type == "call":
        if a.channel != "voice" or req.get("call_id") != a.call_id or not req.get("utterance"):
            return "a call must be voice, keep the approved call_id and have an utterance"
        text = req["utterance"]
    elif a.action_type == "confirm_order":
        if a.quote is None or req.get("quote_id") != a.quote.quote_id:
            return "quote_id differs from the approved quote"
        if not a.yes_event_id or req.get("yes_event_id") != a.yes_event_id:
            return "yes_event_id differs from the approved yes"
        return None
    else:
        return f"action type {a.action_type} has no request"
    if a.text is not None and _unfill(text, a.quote) != a.text:
        return "text differs from the approved text"
    # agent text is written after the gate: only an approved quote's own price may appear in it
    d = check_text(_unfill(text, a.quote))
    return d.reason if d else None


async def record_pending(conn, a: ApprovedAction, request: dict) -> None:
    if not isinstance(a, ApprovedAction):
        raise TypeError("record_pending only takes an ApprovedAction from the gate")
    if why := _bind_check(a, request):
        raise ValueError(f"decision {a.decision_id}: {why}")
    if a.action_type == "confirm_order":  # dispatch re-checks expiry at send time against the approved quote
        request = {**request, "quote_expires_day": a.quote.expires_day}
    cur = await conn.execute(
        "update decisions set request = %s, body_hash = %s, idem_key = %s, source = %s, status = 'pending',"
        " attempts = 0, next_attempt_at = now(), updated_at = now()"
        " where id = %s and lead_id = %s and action_type = %s and status is null",
        (Jsonb(request), body_hash(request), a.idem_key, a.source, a.decision_id, a.lead_id, a.action_type),
    )
    if cur.rowcount != 1:
        raise ValueError(f"decision {a.decision_id} not found, does not match, or was already recorded")


async def _send(port: SandboxPort, action_type: str, req: dict, key: str):
    if action_type in MESSAGE_TYPES:
        return await port.send_message(req["lead_id"], req["channel"], req["text"], key)
    if action_type == "call":
        return await port.call_turn(req["lead_id"], req.get("call_id"), req["utterance"], key)
    if action_type == "confirm_order":
        return await port.confirm_order(req["lead_id"], req["quote_id"], key, req.get("approval_id"))
    raise ValueError(f"action type {action_type} cannot be dispatched")


async def _close(conn, decision_id: int, status: str, reason: str, lead_id: str, incident: str, detail: dict,
                 freeze: bool = False, order: str | None = None) -> bool:
    """Move a pending decision to denied/dead with an incident. order: 'delete' or 'unknown' for its reservation."""
    async with conn.transaction():
        cur = await conn.execute(
            "update decisions set status = %s, deny_reason = %s, updated_at = now() where id = %s and status = 'pending'",
            (status, reason[:500], decision_id))
        if cur.rowcount != 1:
            return False
        await conn.execute("insert into incidents (lead_id, kind, detail) values (%s, %s, %s)",
                           (lead_id, incident, Jsonb({"decision_id": decision_id, **detail})))
        if freeze:
            await conn.execute("update leads set status = 'frozen', updated_at = now() where lead_id = %s", (lead_id,))
        if order == "delete":  # the sandbox certainly did not create this order
            await conn.execute("delete from orders where decision_id = %s and status = 'pending'", (decision_id,))
        elif order == "unknown":  # it may exist: keep the row so no second order can be placed
            await conn.execute("update orders set status = 'unknown' where decision_id = %s", (decision_id,))
        if status == "denied":
            await gatelog.append(conn, decision_id, lead_id, "denied", incident.upper(), reason[:500])
    return True


async def _reserve_order(conn, decision_id: int, req: dict) -> bool:
    """Claim the lead's single order row before calling the sandbox (orders.lead_id is unique)."""
    await conn.execute(
        "insert into orders (lead_id, quote_id, yes_event_id, decision_id, status) values (%s, %s, %s, %s, 'pending')"
        " on conflict (lead_id) do nothing",
        (req["lead_id"], req["quote_id"], req["yes_event_id"], decision_id))
    owner = await (await conn.execute("select decision_id from orders where lead_id = %s", (req["lead_id"],))).fetchone()
    return owner is not None and owner[0] == decision_id


async def _stale_reason(conn, lead_id: str, action_type: str, source: str, req: dict,
                        goal: str | None = None, decision_id: int | None = None) -> str | None:
    """Current safety state, read under the lead row lock. Why the approval no longer holds, or None.
    The one closed lead it lets through: the gate's single budget win-back to a refused lead."""
    lead = await (await conn.execute(
        "select status, owner from leads where lead_id = %s for update", (lead_id,))).fetchone()
    if lead is None:
        return "lead not found"
    # the win-back exception holds only while the refusal it answers is the lead's last word: any inbound since the
    # decision (a fresh no after a 503 retry or a restart) makes it stale
    post = lead[0] == "won" and goal in POST_SALE_GOALS  # design satis-sonrasi: the gate's post-sale touches
    if lead[0] in CLOSED_STATES and not (post or lead[0] == "refused" and action_type == "follow_up"
                                         and goal == "budget_winback" and decision_id is not None
                                         and not await (await conn.execute(
                                             "select 1 from messages m, decisions d where d.id = %s"
                                             " and m.lead_id = %s and m.direction = 'in' and m.created_at > d.created_at"
                                             " limit 1", (decision_id, lead_id))).fetchone()):
        return f"lead is {lead[0]}"
    if source == "agent" and lead[1] == "human":
        return "lead is owned by a human"
    channel = "voice" if action_type == "call" else req.get("channel")
    if channel is not None:
        c = await (await conn.execute(
            "select state from consents where lead_id = %s and channel = %s", (lead_id, channel))).fetchone()
        if not c or c[0] != "ok":
            return f"consent on {channel} is {c[0] if c else 'missing'}"
    # a stop heard on any channel after this decision was made (design skor-kaldiraclari 2); an order is not a touch
    if action_type != "confirm_order" and decision_id is not None and await (await conn.execute(
            "select 1 from consents c join decisions d on d.id = %s where c.lead_id = %s and c.state = 'opted_out'"
            " and c.updated_at > d.created_at limit 1", (decision_id, lead_id))).fetchone():
        return "a stop arrived after this approval"
    return None


async def _apply_done(conn, decision_id: int, lead_id: str, action_type: str, day: int, req: dict, result,
                      goal: str | None = None):
    msg = "insert into messages (lead_id, channel, direction, text, sim_day, decision_id) values (%s, %s, %s, %s, %s, %s)"
    if action_type in MESSAGE_TYPES:
        await conn.execute(msg, (lead_id, req["channel"], "out", req["text"], day, decision_id))
    if action_type == "call":
        await conn.execute(msg, (lead_id, "voice", "out", req["utterance"], day, decision_id))
        if result.reply_text:
            await conn.execute(msg, (lead_id, "voice", "in", result.reply_text, day, decision_id))
        # the loop continues the call from here (call_id); kv is the only free-form store in the schema
        await conn.execute(
            "insert into kv (key, value) values (%s, %s) on conflict (key) do update set value = excluded.value, updated_at = now()",
            (f"call:{decision_id}", Jsonb(result.model_dump())))
    if q := req.get("quote"):
        q = Quote(**q)
        await conn.execute(
            "insert into quotes (quote_id, lead_id, ticket_type, price, currency, expires_day, raw, decision_id)"
            " values (%s, %s, %s, %s, %s, %s, %s, %s) on conflict (quote_id) do nothing",
            (q.quote_id, q.lead_id, q.ticket_type, q.price, q.currency, q.expires_day, Jsonb(q.raw), decision_id))
    if action_type == "confirm_order":
        await conn.execute(
            "update orders set status = 'confirmed', order_id = %s, raw = %s where decision_id = %s",
            (result.get("order_id"), Jsonb(result), decision_id))
        await conn.execute("update leads set status = 'won', updated_at = now() where lead_id = %s", (lead_id,))
    elif not (action_type == "call" and req.get("call_id")):  # a contact; a call's later turns are the same contact
        await conn.execute(
            "update leads set touches = touches + 1, last_touch_day = %s, updated_at = now(),"
            " close_asked = close_asked or %s,"
            " status = case when %s and status in ('new', 'engaged') then 'offered'"
            " when %s and status = 'refused' then 'offered' else status end"  # a sent win-back reopens the lead
            " where lead_id = %s",
            (day, action_type == "offer", action_type == "offer", goal == "budget_winback", lead_id))


async def _status(conn, decision_id: int) -> str:
    row = await (await conn.execute("select status from decisions where id = %s", (decision_id,))).fetchone()
    if row is None or row[0] is None:
        raise ValueError(f"decision {decision_id} was never recorded as pending, refusing to send it")
    return "retry" if row[0] == "pending" else row[0]


class _Killed(Exception):
    """Raised inside the dispatch transaction to roll back the claim when the KILL file is present."""


async def dispatch(conn, port: SandboxPort, decision_id: int, sim_day: int | None = None) -> str:
    """Send one pending, due decision. sim_day: the current day (default: the decision's day); it sets
    last_touch_day and is the day a confirm_order's quote must still be valid on."""
    status = await _status(conn, decision_id)
    if status != "retry":
        return status
    try:
        async with conn.transaction():
            return await _dispatch_locked(conn, port, decision_id, sim_day)
    except _Killed:
        return "retry"  # rolled back: stays pending and due; sent after a human removes the kill file


async def _dispatch_locked(conn, port: SandboxPort, decision_id: int, sim_day: int | None) -> str:
    # The claim's row lock (held to commit) is what serializes dispatchers of one row. The lease value is
    # overwritten on every path before commit, and a crash rolls it back; only the "due" filter matters.
    row = await (await conn.execute(
        "update decisions set next_attempt_at = clock_timestamp() + make_interval(secs => %s), updated_at = now()"
        " where id = %s and status = 'pending' and next_attempt_at <= now()"
        " returning lead_id, action_type, sim_day, request, body_hash, idem_key, source, attempts, goal",
        (CLAIM_LEASE_S, decision_id))).fetchone()
    if row is None:  # not due yet, or another dispatcher holds or finished it
        return "retry"
    lead_id, action_type, dec_day, req, bh, key, source, attempts, goal = row
    day = dec_day if sim_day is None else sim_day
    is_order = action_type == "confirm_order"
    # an earlier attempt may have timed out after the sandbox created the order: never leave that unmarked
    maybe_ordered = "unknown" if is_order and attempts else None
    if body_hash(req) != bh:
        await _close(conn, decision_id, "dead", "stored request does not match its body_hash", lead_id,
                     "body_hash_mismatch", {}, order=maybe_ordered)
        return "dead"
    if why := await _stale_reason(conn, lead_id, action_type, source, req, goal, decision_id):
        await _close(conn, decision_id, "denied", f"stale_approval: {why}", lead_id, "stale_approval", {},
                     order=maybe_ordered)
        return "denied"
    if Path(get_settings().KILL_FILE).exists():  # checked under the lead lock, so queued dispatchers stop too
        raise _Killed()
    if is_order and (req.get("quote_expires_day") is None or day > req["quote_expires_day"]):
        await _close(conn, decision_id, "denied", f"stale_quote: expired day {req.get('quote_expires_day')}, today {day}",
                     lead_id, "stale_quote", {}, order=maybe_ordered)
        return "denied"
    if is_order and not await _reserve_order(conn, decision_id, req):
        await _close(conn, decision_id, "denied", "lead already has an order", lead_id, "duplicate_order_blocked", {})
        return "denied"
    try:
        result = await _send(port, action_type, req, key)
    except (SandboxForbidden, SandboxUnprocessable) as e:
        await _close(conn, decision_id, "denied", str(e), lead_id, f"sandbox_{e.status}",
                     {"status": e.status, "body": e.body[:2000]}, freeze=True, order="delete" if is_order else None)
        return "denied"
    except SandboxFatal as e:  # other 4xx: retrying cannot fix it, and it says nothing about the lead
        await _close(conn, decision_id, "dead", str(e), lead_id, f"sandbox_{e.status}", {"body": e.body[:2000]},
                     order="delete" if is_order else None)
        return "dead"
    except Exception as e:  # SandboxRetryable, or anything unexpected from the port: count it and back off
        err = e if isinstance(e, SandboxRetryable) else SandboxRetryable(0, f"port error: {e!r}")
        # increment in SQL so concurrent failures cannot overwrite each other's count
        n = (await (await conn.execute(
            "update decisions set attempts = attempts + 1, deny_reason = %s, updated_at = now(),"
            " next_attempt_at = clock_timestamp() + make_interval(secs => (%s::int[])[least(attempts + 1, %s)])"
            " where id = %s and status = 'pending' returning attempts",
            (str(err)[:500], BACKOFF_S, len(BACKOFF_S), decision_id))).fetchone())[0]
        if n <= len(BACKOFF_S):
            return "retry"
        await _close(conn, decision_id, "dead", str(err), lead_id, "order_unknown" if is_order else "dead_letter",
                     {"attempts": n, "last": str(err)}, order="unknown" if is_order else None)
        return "dead"
    await conn.execute(
        "update decisions set status = 'done', deny_reason = null, updated_at = now() where id = %s", (decision_id,))
    await _apply_done(conn, decision_id, lead_id, action_type, day, req, result, goal)
    return "done"


async def resume_pending(conn, port: SandboxPort, sim_day: int | None = None) -> int:
    rows = await (await conn.execute(
        "select id from decisions where status = 'pending' and coalesce(next_attempt_at, now()) <= now() order by id"
    )).fetchall()
    for (decision_id,) in rows:
        await dispatch(conn, port, decision_id, sim_day)
    return len(rows)


async def call_result(conn, decision_id: int) -> CallTurn | None:
    """The sandbox's answer to a dispatched call turn (call_id, reply, ended), for the loop to continue the call."""
    row = await (await conn.execute("select value from kv where key = %s", (f"call:{decision_id}",))).fetchone()
    return CallTurn(**row[0]) if row else None
