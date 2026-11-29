"""HTTP adapter for the organizer sandbox, OpenAPI 1.0.0 (docs/sandbox/openapi.json, mapping in
docs/sandbox/mapping.md). The ONLY place that knows paths and JSON shapes.

Every write carries an Idempotency-Key. A call is retried here a few times (same key) only when the server says
retryable, or on 429/5xx/timeouts, honouring Retry-After; after that the error goes up and the outbox retries
later with the same key. 403 and 422 are never retried. Lists are {data, next_cursor, has_more} pages.

The run clock is real time; the agent counts whole days, so a timestamp becomes a sim_day = days since the epoch
(constructor arg, else the run's started_at/created_at, else its clock.now on first use).
"""
import asyncio
import re
from datetime import datetime, timezone
from typing import get_args

import httpx
from pydantic import ValidationError

from agent.contracts import (
    CallTurn, Channel, Event, Lead, Quote, SandboxError, SandboxFatal, SandboxPort, SandboxRetryable,
    SandboxUnprocessable,
)
from agent.sandbox.errors import error_for, is_retryable  # noqa: F401

RETRY_BACKOFF_S = (0.5, 1.0)  # in-call retries; one entry per retry
MAX_RETRY_AFTER_S = 5.0
MAX_PAGES = 50
PAGE_LIMIT = 200
TEXT_CHANNELS = ("whatsapp", "email")  # POST /messages; voice is a simulation
_CHANNELS = set(get_args(Channel))
_PARSE_ERRORS = (ValueError, KeyError, TypeError, AttributeError, ValidationError)

# message.received is confirmed live (29.11); the rest are guesses from the event list page. Plus
# any type containing opt_out/opted_out counts as an opt-out (a false positive only makes us more careful)
EVENT_TYPES = {
    "message.received": "reply", "message.inbound": "reply", "message.replied": "reply", "reply": "reply",
    "lead.opted_out": "opt_out", "consent.revoked": "opt_out", "opt_out": "opt_out",
    "simulation.completed": "call_ended", "simulation.ended": "call_ended", "simulation.timed_out": "call_ended",
    # seen live 29.11: payload {source: "message", quote_id, approval_id}, right after the customer's yes
    "customer.approval_recorded": "approval",
    # the organizer's answer to POST /eligibility-requests (Student, Investor): payload carries tier_id
    "eligibility.approved": "eligibility", "eligibility.rejected": "eligibility",
    "order.confirmed": "order_confirmed", "lead.unlocked": "lead_unlocked", "lead.created": "lead_unlocked",
}
# our lead status -> PATCH /leads deal_stage (forward only; booked is server-set, so won/frozen send none)
DEAL_STAGE = {"new": "contacted", "engaged": "interested", "offered": "proposal_sent",
              "refused": "not_interested", "opted_out": "not_interested"}
LANG = re.compile(r"[a-z]{2}(-[A-Z]{2})?")  # PATCH /leads preferred_language
DISPOSITIONS = {"follow_up_requested", "completed", "not_interested", "callback_requested"}
# shortcut: EU_AND_UK by country code for the twin's regional priors; use GET /personas market once we may read it
EU_UK = {"AT", "BE", "BG", "CY", "CZ", "DE", "DK", "EE", "ES", "FI", "FR", "GB", "GR", "HR", "HU", "IE", "IT", "LT",
         "LU", "LV", "MT", "NL", "PL", "PT", "RO", "SE", "SI", "SK", "UK"}


def _region(country: str | None) -> str:
    c = (country or "").upper()
    return "US" if c == "US" else "EU" if c in EU_UK else "other"


def _ts(v) -> datetime:
    t = datetime.fromisoformat(v) if isinstance(v, str) else v
    if not isinstance(t, datetime):
        raise ValueError(f"not a timestamp: {v!r}")
    return t if t.tzinfo else t.replace(tzinfo=timezone.utc)


EMAIL_SUBJECT = "Global Connect Istanbul"  # required for a new e-mail thread (live 422 on 29.11); no digits, no claims


def _lead(x: dict, perm: dict | None, stage: str | None = None, sold: set | None = None) -> Lead:
    perm = perm or {}  # a lead missing from the run state has no permitted channel: fail closed
    channels = [] if perm.get("opted_out_all") else [c for c in ("voice", "whatsapp", "email") if perm.get(c) is True]
    loc = x.get("location") or {}
    lang = (x.get("preferred_language") or "").split("-")[0].lower()
    persona = {"lang": lang or None, "name": x.get("name"), "segment": x.get("segment"),
               "interested_tier": x.get("interested_tier"), "city": loc.get("city"), "country": loc.get("country"),
               "time_zone": loc.get("time_zone"), "also_speaks": x.get("also_speaks"), "deal_stage": stage,
               "has_order": None if sold is None else x["id"] in sold}  # None (unknown) is dropped below
    return Lead(lead_id=x["id"], region=_region(loc.get("country")), channels=channels,
                persona={k: v for k, v in persona.items() if v is not None})


def _event(e: dict, day) -> Event:
    """One odd event must never block the cursor: unknown types become 'other', the raw event is kept in payload."""
    # real events (seen 29.11): {event_id, event_type, sequence, occurred_at, lead_id, payload: {...}}
    body = e.get("payload") if isinstance(e.get("payload"), dict) else e.get("data")
    data = body if isinstance(body, dict) else {}

    def get(k):
        return e.get(k) if e.get(k) is not None else data.get(k)

    t = str(e.get("event_type") or e.get("type") or "")
    kind = EVENT_TYPES.get(t) or ("opt_out" if "opt_out" in t or "opted_out" in t else "other")
    if kind == "reply" and get("direction") in ("out", "outbound"):
        kind = "other"  # our own message echoed back is not an answer
    text = get("text") if get("text") is not None else get("body")
    return Event(event_id=str(e.get("event_id") or e["id"]), lead_id=get("lead_id"), type=kind,
                 channel=get("channel") if get("channel") in _CHANNELS else None,
                 text=text if isinstance(text, str) else None,
                 sim_day=day(get("occurred_at") or get("created_at") or get("at")),
                 payload={"raw": e})  # nested: a raw key can never pose as our own payload keys (signal, ...)


def _turn(sim_id: str, d: dict) -> CallTurn:
    nxt = d.get("next") if isinstance(d.get("next"), dict) else None
    reply = nxt.get("text") if nxt and nxt.get("speaker", "customer") == "customer" else None
    state = d.get("state") or (d.get("simulation") or {}).get("state")
    ended = state not in ("in_progress", "active") if state else nxt is None
    return CallTurn(call_id=sim_id, reply_text=reply, ended=ended)


def _crm_fields(f: dict) -> dict:
    """upsert_crm(fields=) cut to the PATCH /leads schema: a value the server would refuse is dropped, not sent."""
    out = {k: f[k][:500] for k in ("next_action", "key_objection") if isinstance(f.get(k), str) and f[k].strip()}
    b = f.get("budget_usd")
    if isinstance(b, (int, float)) and not isinstance(b, bool) and 0 <= b <= 1e7:  # NaN fails the range too
        out["budget_usd"] = b
    if isinstance(f.get("preferred_language"), str) and LANG.fullmatch(f["preferred_language"]):
        out["preferred_language"] = f["preferred_language"]
    return out


def _match(d: dict) -> dict:
    return {"request_id": str(d.get("request_id") or d["id"]),
            "state": d.get("state") or d.get("status") or "requested"}


def _need_key(idem_key: str | None) -> str:
    if not idem_key:
        raise ValueError("idem_key is required for write calls")
    return idem_key


def _mapped(fn, raw):
    """A 2xx whose shape we cannot read never escapes raw."""
    try:
        return fn()
    except _PARSE_ERRORS as e:
        raise SandboxFatal(200, repr(raw)[:2000]) from e


class HttpSandbox(SandboxPort):
    def __init__(self, base_url: str, api_key: str, concurrency: int = 8, epoch: str | None = None,
                 day_seconds: int = 86400, campaigns: bool = False):
        self._http = httpx.AsyncClient(
            base_url=base_url.rstrip("/"), timeout=20.0,
            headers={"Authorization": f"Bearer {api_key}"} if api_key else None,  # "Bearer " is an illegal value
        )
        self._sem = asyncio.Semaphore(concurrency)
        self._epoch = _ts(epoch) if epoch else None
        self._day_s = max(1, day_seconds)
        self._campaigns = campaigns
        self._run_id: str | None = None
        self._max_day = 0
        self._live_sim: dict[str, str] = {}  # lead_id -> simulation we may have left open (one per lead allowed)

    async def aclose(self) -> None:
        await self._http.aclose()

    async def _request(self, method, path, json, params, headers) -> httpx.Response:
        async with self._sem:
            try:
                return await self._http.request(method, path, json=json, params=params, headers=headers)
            except httpx.TimeoutException as e:
                raise SandboxRetryable(0, f"timeout: {e!r}") from e
            except httpx.TransportError as e:
                raise SandboxRetryable(0, f"connection error: {e!r}") from e

    async def _call(self, method: str, path: str, *, idem_key: str | None = None,
                    json: dict | None = None, params: dict | None = None, parse=lambda d: d):
        headers = {"Idempotency-Key": idem_key} if idem_key else None
        for wait in (*RETRY_BACKOFF_S, None):
            r, after = None, 0.0
            try:
                r = await self._request(method, path, json, params, headers)
                if r.status_code < 400:
                    break
                err = error_for(r.status_code, r.text)
                try:
                    after = float(r.headers.get("Retry-After") or 0)
                except ValueError:
                    pass
            except SandboxRetryable as e:
                err = e
            if wait is None or not isinstance(err, SandboxRetryable):
                raise err
            await asyncio.sleep(max(wait, min(after, MAX_RETRY_AFTER_S)))
        try:
            return parse(r.json() if r.content.strip() else {})
        except _PARSE_ERRORS as e:
            raise SandboxFatal(r.status_code, r.text) from e

    async def _pages(self, path: str, params: dict, cursor: str | None = None, cursor_param: str = "cursor",
                     whole: bool = False):
        """All items of a {data, next_cursor, has_more} list, and the cursor to continue from next time.
        whole=True: a list cut at MAX_PAGES comes back as None items (incomplete), not as a short list."""
        items = []
        for _ in range(MAX_PAGES):
            data, nxt, more = await self._call(
                "GET", path, params={**params, **({cursor_param: cursor} if cursor else {})},
                parse=lambda d: (list(d["data"]), d.get("next_cursor"), bool(d.get("has_more"))))
            items += data
            cursor = nxt or cursor  # keep our place when the server has nothing newer
            if not more or not nxt:
                break
        else:
            if whole:
                return None, cursor
        return items, cursor

    async def _run(self) -> str:
        if self._run_id is None:
            self._run_id = await self._call("GET", "/me", parse=lambda d: str(d["run_id"]))
        return self._run_id

    async def _ensure_epoch(self) -> None:
        if self._epoch is None:
            run = await self._call("GET", "/runs/current")
            self._epoch = _mapped(lambda: _ts(run.get("started_at") or run.get("created_at") or run["clock"]["now"]),
                                  run)

    async def clock_day(self) -> int:
        """Today's sim_day from the run clock: the day must advance even when no event arrives (everyone waiting)."""
        await self._ensure_epoch()
        run = await self._call("GET", "/runs/current")
        return _mapped(lambda: self._day(run["clock"]["now"]), run)

    def _day(self, ts) -> int:
        return max(0, int((_ts(ts) - self._epoch).total_seconds() // self._day_s))

    def _event_day(self, ts) -> int:
        """An event without a timestamp gets the newest day seen so far."""
        if ts:
            self._max_day = max(self._max_day, self._day(ts))
            return self._day(ts)
        return self._max_day

    # --- SandboxPort --------------------------------------------------------------------------------------------

    async def list_leads(self) -> list[Lead]:
        leads, _ = await self._pages("/leads", {"limit": PAGE_LIMIT})
        state = await self._call("GET", f"/runs/{await self._run()}/state")
        perms = _mapped(lambda: {x["lead_id"]: x.get("permissions") or {} for x in state["leads"]}, state)
        stages = {x.get("lead_id"): x.get("deal_stage") for x in state.get("leads") or []}
        sold = None  # unknown unless the whole order list was read: then booked alone still closes (fail closed)
        orders = state.get("orders")
        if isinstance(orders, dict) and isinstance(orders.get("items"), list):
            items = orders["items"]
            if orders.get("truncated"):
                try:
                    items, _ = await self._pages("/orders", {"limit": PAGE_LIMIT}, whole=True)
                except SandboxError:  # every HTTP and transport failure; lead import must not depend on /orders
                    items = None
            try:
                sold = None if items is None else {o["lead_id"] for o in items}  # any state counts, cancelled too
            except _PARSE_ERRORS:
                pass
        return _mapped(lambda: [_lead(x, perms.get(x["id"]), stages.get(x["id"]), sold) for x in leads], leads)

    async def poll_events(self, cursor: str | None) -> tuple[list[Event], str | None]:
        await self._ensure_epoch()
        raw, cursor = await self._pages("/events", {"limit": PAGE_LIMIT}, cursor, cursor_param="after")
        return _mapped(lambda: [_event(e, self._event_day) for e in raw], raw), cursor

    async def get_policies(self) -> dict:
        pol = await self._call("GET", "/policies", parse=dict)
        tiers = await self._call("GET", "/tickets", parse=lambda d: [
            {"ticket_type": t["id"], "name": t.get("name"), "list_price": float(t["price_usd"]), "currency": "USD",
             "requires_approval": bool(t.get("requires_approval"))} for t in d["data"]])
        tiers.sort(key=lambda t: (t["requires_approval"], t["list_price"]))  # the loop's default is the first one
        banned = [p for k in ("banned_claims", "guarantees_forbidden") if isinstance(pol.get(k), list)
                  for p in pol[k] if isinstance(p, str)]
        event, facts = await self._facts()
        not_guaranteed = [x for x in (event.get("not_guaranteed") or []) if isinstance(x, str)]
        return {**pol, "ticket_types": tiers, "banned_claims": banned, "not_guaranteed": not_guaranteed,
                "facts": facts}

    async def _facts(self) -> tuple[dict, str]:
        """Event, tiers, campaigns, FAQ and agenda as one trusted text for the writer and the call agent, so answers
        (travel, matchmaking, what a pass includes) rest on the organizer's own words. Digits are dropped: the
        writer may state no number at all, prices only reach the text through {{price}} from a server quote.
        Optional: any part that fails is left out, the agent still runs without it."""
        async def get(path):
            try:
                return await self._call("GET", path, parse=lambda d: d)
            except Exception:
                return {}

        event = await get("/event")
        rows = lambda d: d.get("data") if isinstance(d, dict) and isinstance(d.get("data"), list) else []
        parts = []
        if event:
            parts.append(f"Event: {event.get('name')}, {event.get('location')}; languages {event.get('languages')}; "
                         f"pillars {event.get('pillars')}; {event.get('description_tr') or ''}")
            parts.append(f"NOT guaranteed (never promise): {event.get('not_guaranteed')}")
        for t in rows(await get("/tickets")):
            parts.append(f"Tier {t.get('name')}: eligibility {t.get('eligibility')}; includes {t.get('includes')}; "
                         f"excludes {t.get('excludes')}; needs organizer approval: {bool(t.get('requires_approval'))}")
        for c in rows(await get("/campaigns")):
            parts.append(f"Campaign: {c.get('description')} (not combinable: {not c.get('combinable')})")
        for f in rows(await get("/faq")):
            parts.append(f"FAQ: {f.get('question')} -> {f.get('answer')}")
        for a in rows(await get("/agenda")):
            parts.append(f"Agenda: {a.get('title')} ({a.get('track')})")
        text = "\n".join(re.sub(r"\S*\d\S*", "", p) for p in parts)
        return (event if isinstance(event, dict) else {}), re.sub(r"[ \t]{2,}", " ", text)[:6000]

    async def create_quote(self, lead_id: str, ticket_type: str, idem_key: str) -> Quote:
        """The list-price quote; with campaigns on, then the same tier with the single best eligible campaign
        (campaigns never combine). Only a code the server itself listed is sent: an ineligible one answers 422,
        which would freeze the lead, so any refusal of the discounted quote keeps the list-price one."""
        key = _need_key(idem_key)
        await self._ensure_epoch()
        body = {"lead_id": lead_id, "tier_id": ticket_type, "quantity": 1}

        def parse(d):
            return Quote(quote_id=d["quote_id"], lead_id=d["lead_id"], ticket_type=d["tier_id"],
                         price=d["final_price_usd"], currency="USD", raw=d,
                         expires_day=self._day(d["expires_at"]) if d.get("expires_at") else None)

        q = await self._call("POST", "/quotes", idem_key=key, json=body, parse=parse)
        offers = [c for c in (q.raw.get("eligible_campaigns") or []) if isinstance(c, dict) and c.get("code")]
        if not self._campaigns or not offers or q.raw.get("campaign_code"):
            return q
        best = max(offers, key=lambda c: float(c.get("discount_usd") or 0))
        try:
            return await self._call("POST", "/quotes", idem_key=f"{key}|campaign",
                                    json={**body, "campaign_code": best["code"]}, parse=parse)
        except (SandboxUnprocessable, SandboxFatal):
            return q

    async def send_message(self, lead_id: str, channel: Channel, text: str, idem_key: str) -> str:
        key = _need_key(idem_key)
        if channel not in TEXT_CHANNELS:  # our bug, not the lead's refusal: dead letter, no freeze
            raise SandboxFatal(0, f"channel {channel!r} cannot be messaged")
        return await self._call("POST", "/messages", idem_key=key,
                                json={"lead_id": lead_id, "channel": channel, "text": text,
                                      **({"subject": EMAIL_SUBJECT} if channel == "email" else {})},
                                parse=lambda d: d["message_id"])

    async def call_turn(self, lead_id: str, call_id: str | None, utterance: str, idem_key: str) -> CallTurn:
        key = _need_key(idem_key)
        if call_id is None:
            if prev := self._live_sim.pop(lead_id, None):  # one session per lead: close the one we walked away from
                try:
                    await self._call("POST", f"/simulations/{prev}/end", idem_key=f"{key}|end",
                                     json={"disposition": "completed"})
                except SandboxFatal:
                    pass  # already ended or timed out
            # the customer's greeting ("Evet, buyrun") is not an answer to anything: dropped
            call_id = await self._call("POST", "/simulations/start", idem_key=f"{key}|start",
                                       json={"lead_id": lead_id}, parse=lambda d: str(d["simulation_id"]))
        d = await self._call("POST", f"/simulations/{call_id}/turns", idem_key=key, json={"text": utterance})
        turn = _mapped(lambda: _turn(call_id, d), d)
        if turn.ended:
            self._live_sim.pop(lead_id, None)
        else:
            self._live_sim[lead_id] = call_id
        return turn

    async def request_eligibility(self, lead_id: str, tier_id: str, idem_key: str) -> None:
        """Ask the organizer whether the lead may take an approval-required tier; the answer is an event."""
        await self._call("POST", "/eligibility-requests", idem_key=_need_key(idem_key),
                         json={"lead_id": lead_id, "tier_id": tier_id})

    async def confirm_order(self, lead_id: str, quote_id: str, idem_key: str, approval_id: str | None = None) -> dict:
        """quote -> 15-minute hold -> confirm. The hold rides the confirm's key, so a retry replays the same hold.
        The server checks the customer's recorded approval (422 GUEST_CONFIRMATION_MISSING otherwise)."""
        key = _need_key(idem_key)
        hold_id = await self._call("POST", "/ticket-holds", idem_key=f"{key}|hold", json={"quote_id": quote_id},
                                   parse=lambda d: str(d["hold_id"]))
        return await self._call("POST", "/orders/confirm", idem_key=key,
                                json={"quote_id": quote_id, "hold_id": hold_id,
                                      **({"approval_id": approval_id} if approval_id else {})})

    async def upsert_crm(self, lead_id: str, status: str, notes: str, quote_id: str | None, idem_key: str,
                         kind: str = "touchpoint", fields: dict | None = None) -> None:
        """An activity (call_summary after a call, else touchpoint), the lead's notes, and a forward stage move.
        The evaluator checks the lead record itself was updated after a contact, not only the activity log."""
        key = _need_key(idem_key)
        await self._call("POST", "/activities", idem_key=key,
                         json={"lead_id": lead_id, "type": kind, "summary": (notes or status)[:4000]})
        await self._call("PATCH", f"/leads/{lead_id}", idem_key=f"{key}|notes", json={"notes": (notes or status)[:4000]})
        if stage := DEAL_STAGE.get(status):
            try:
                await self._call("PATCH", f"/leads/{lead_id}", idem_key=f"{key}|stage", json={"deal_stage": stage})
            except (SandboxFatal, SandboxUnprocessable):
                pass  # deal_stage only moves forward: the lead is already past this stage
        if body := _crm_fields(fields or {}):
            try:  # last and on its own: a refused field must not cost the notes and stage already written
                await self._call("PATCH", f"/leads/{lead_id}", idem_key=f"{key}|fields", json=body)
            except (SandboxFatal, SandboxUnprocessable):
                pass

    async def end_call(self, lead_id: str, call_id: str, disposition: str, idem_key: str) -> None:
        if disposition not in DISPOSITIONS:
            raise ValueError(f"unknown disposition {disposition!r}")
        try:
            await self._call("POST", f"/simulations/{call_id}/end", idem_key=_need_key(idem_key),
                             json={"disposition": disposition})
        except (SandboxFatal, SandboxUnprocessable) as e:
            if e.status == 401:
                raise
            # already ended, timed out or unknown
        # kept on a retryable error (the next call_turn still closes it) and when a newer session replaced it
        if self._live_sim.get(lead_id) == call_id:
            del self._live_sim[lead_id]

    async def list_meeting_slots(self) -> list[dict]:
        slots, _ = await self._pages("/meeting-slots", {})
        return _mapped(lambda: [{"slot_id": s["id"], "type": s.get("type"), "date": s.get("date"),
                                 "start_time": s.get("start_time"), "available": int(s.get("available") or 0)}
                                for s in slots], slots)

    async def request_matchmaking(self, lead_id: str, slot_id: str, note: str, idem_key: str) -> dict:
        """Request-only: the organizer decides later, it is never a confirmed meeting. The answer's shape is not in
        the OpenAPI, so both id and state spellings are read."""
        return await self._call("POST", "/matchmaking-requests", idem_key=_need_key(idem_key),
                                json={"lead_id": lead_id, "slot_id": slot_id, **({"note": note[:500]} if note else {})},
                                parse=_match)

    async def list_matchmaking_requests(self) -> list[dict]:
        reqs, _ = await self._pages("/matchmaking-requests", {})
        return _mapped(lambda: [{**_match(r), "lead_id": r.get("lead_id"), "slot_id": r.get("slot_id")}
                                for r in reqs], reqs)

    async def list_orders(self) -> list[dict]:
        """Raw order dicts as the server shows them (read-only, for the proof ledger)."""
        items, _ = await self._pages("/orders", {"limit": PAGE_LIMIT})
        return items

    async def list_audit(self) -> list[dict]:
        """Raw server audit entries; the shape is not in the OpenAPI, so they stay opaque dicts."""
        items, _ = await self._pages(f"/runs/{await self._run()}/audit", {"limit": min(PAGE_LIMIT, 200)})  # server caps at 200
        return items

    async def evaluate(self, idem_key: str) -> dict:
        """POST /dev/evaluate, raw answer (shape undocumented). The body is always {}: the OpenAPI requires one."""
        return await self._call("POST", "/dev/evaluate", idem_key=_need_key(idem_key), json={})

    async def list_scenarios(self) -> list[dict]:
        """Raw Scenario dicts: {id, title, lead_id, ...}."""
        return await self._call("GET", "/scenarios", parse=lambda d: list(d["data"]))
