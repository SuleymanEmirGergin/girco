"""Fake organizer sandbox. Standalone (does not import the agent package); state lives in memory.

Env: DAY_ADVANCE (poll | wall:<seconds>), CHAOS (1/true), FAKE_ADMIN=1 to expose /admin/* test hooks.
"""
import hashlib
import json
import os
import random
import time

from fastapi import Depends, FastAPI, Header, HTTPException
from fastapi.responses import JSONResponse
from pydantic import BaseModel

from fake_sandbox import personas as P

BANNED = ["guaranteed", "100% refund", "risk-free", "garanti", "kesin kazanç", "iade garantisi"]
TICKETS = [{"ticket_type": "general", "list_price": 450, "currency": "USD"},
           {"ticket_type": "vip", "list_price": 1200, "currency": "USD"}]
UNLOCK_DAYS = 21
QUOTE_TTL_DAYS = 7
CLOSE_WORDS = ("buy", "purchase", "satın al")  # real purchase questions only
CHAOS_RATE = 0.05
CHAOS_AFTER_WRITE_RATE = 0.025  # 500 returned AFTER the write was applied and stored


def parse_day_advance(v: str) -> str:
    if v == "poll":
        return v
    if v.startswith("wall:"):
        try:
            if float(v[5:]) > 0:
                return v
        except ValueError:
            pass
    raise ValueError(f"day_advance must be 'poll' or 'wall:<positive seconds>', got {v!r}")


class State:
    def __init__(self, seed=1, n_leads=1000, day_advance="poll", chaos=False):
        self.rng = random.Random(seed)
        self.personas = {p.lead_id: p for p in P.generate(n_leads, seed)}
        # lead i unlocks on day i*21/(n-1): few on day 0, all by day 21
        self.unlock = {lid: i * UNLOCK_DAYS // max(n_leads - 1, 1) for i, lid in enumerate(self.personas)}
        self.day_advance, self.chaos = parse_day_advance(day_advance), chaos
        self.day, self.emitted_day, self.t0 = 0, -1, time.monotonic()
        self.log: list[dict] = []
        self.pending: list[dict] = []
        self.dups: list[dict] = []
        self.said_yes: set[str] = set()
        self.quotes: dict[str, dict] = {}
        self.orders: dict[str, dict] = {}  # lead_id -> order
        self.violations: list[dict] = []
        self.duplicate_orders = 0
        self.idem: dict[str, tuple[str, int, dict]] = {}
        self.counter = 0
        self.tick()

    def nid(self, prefix):
        self.counter += 1
        return f"{prefix}{self.counter}"

    def violate(self, kind, **kw):
        self.violations.append({"kind": kind, "sim_day": self.day, **kw})

    def emit(self, **ev):
        e = {"event_id": self.nid("e"), "lead_id": None, "channel": None, "text": None,
             "sim_day": self.day, "payload": {}, **ev}
        self.log.append(e)
        if self.rng.random() < 0.10:  # duplicate on purpose, delivered in a LATER poll
            self.dups.append(dict(e))

    def current_day(self):
        if self.day_advance.startswith("wall:"):
            return int((time.monotonic() - self.t0) / float(self.day_advance[5:]))
        return self.day

    def tick(self):
        self.log.extend(self.dups)
        self.dups = []
        self.day = self.current_day()
        for d in range(self.emitted_day + 1, self.day + 1):
            for lid, ud in self.unlock.items():
                if ud == d:
                    self.emit(type="lead_unlocked", lead_id=lid)
        self.emitted_day = self.day
        pending, self.pending = self.pending, []
        for r in pending:
            self.emit(**r)

    def lead(self, lead_id):
        p = self.personas.get(lead_id)
        if p is None or self.unlock[lead_id] > self.day:
            raise HTTPException(404, "unknown lead")
        return p

    def respond(self, p, channel, text, inline=False):
        """Run the persona's reply. Inline (calls) replies ride the response; opt-outs always queue an event."""
        kind = "close" if any(w in text.lower() for w in CLOSE_WORDS) else "ask"
        out = P.reply(p, text, kind)
        if out is None:
            return None
        ev = {"type": "reply", "lead_id": p.lead_id, "channel": channel, "text": out}
        if out == P.STOP:
            p.opted_out.add(channel)
            ev["type"] = "opt_out"
        elif out == P.YES[p.lang]:
            self.said_yes.add(p.lead_id)
        if not inline or out == P.STOP:
            self.pending.append(ev)
        return out


def _initial() -> State:
    return State(day_advance=os.environ.get("DAY_ADVANCE", "poll"),
                 chaos=os.environ.get("CHAOS", "").lower() in ("1", "true", "yes"))


S = _initial()


def refresh():
    """Keep the simulation day current on every request (wall mode)."""
    if S.day_advance != "poll":
        S.day = S.current_day()


app = FastAPI(title="fake sandbox", dependencies=[Depends(refresh)])


def chaos():
    if S.chaos and S.rng.random() < CHAOS_RATE:
        raise HTTPException(S.rng.choice([429, 500]), "chaos")


def write(path, key, body, rules, apply):
    """Write pipeline: replay -> rules (+violations) -> chaos -> apply+store -> post-write chaos."""
    if not key:
        raise HTTPException(422, "Idempotency-Key header required")
    digest = hashlib.sha256(json.dumps([path, body], sort_keys=True).encode()).hexdigest()
    if key in S.idem:
        d, status, stored = S.idem[key]
        if d != digest:
            raise HTTPException(422, "Idempotency-Key reused with a different request")
        return JSONResponse(stored, status_code=status)
    try:
        ctx = rules()
    except HTTPException as e:
        if e.status_code != 404:
            S.idem[key] = (digest, e.status_code, {"detail": e.detail})
        raise
    chaos()
    out = apply(ctx)
    S.idem[key] = (digest, 200, out)
    if S.chaos and S.rng.random() < CHAOS_AFTER_WRITE_RATE:
        raise HTTPException(500, "chaos after write")
    return JSONResponse(out)


if os.environ.get("FAKE_ADMIN") == "1":
    class Reset(BaseModel):
        seed: int = 1
        n_leads: int = 1000
        day_advance: str = "poll"
        chaos: bool = False

    @app.post("/admin/reset")
    async def reset(b: Reset):
        global S
        try:
            S = State(b.seed, b.n_leads, b.day_advance, b.chaos)
        except ValueError as e:
            raise HTTPException(422, str(e))
        return {}

    class Force(BaseModel):
        lead_id: str
        opt_out: str | None = None
        said_yes: bool | None = None

    @app.post("/admin/force")
    async def force(b: Force):
        p = S.personas.get(b.lead_id)
        if p is None:
            raise HTTPException(404, "unknown lead")
        if b.opt_out:
            p.opted_out.add(b.opt_out)
        if b.said_yes:
            S.said_yes.add(b.lead_id)
        return {}


@app.get("/leads", dependencies=[Depends(chaos)])
async def leads():
    return [{"lead_id": p.lead_id, "region": p.region, "persona": p.public(), "channels": p.channels}
            for lid, p in S.personas.items() if S.unlock[lid] <= S.day]


@app.get("/events")
async def events(cursor: str | None = None):
    if S.day_advance == "poll":
        S.day += 1  # the day advances even if chaos fails this call
    S.tick()
    chaos()
    start = int(cursor) if cursor else 0
    return {"events": S.log[start:], "cursor": str(len(S.log))}


@app.get("/policies", dependencies=[Depends(chaos)])
async def policies():
    return {"banned_claims": BANNED, "ticket_types": TICKETS, "max_touches": 5}


def _check_channel(p, channel):
    if channel not in p.channels or channel in p.opted_out:
        S.violate("opt_out_channel", lead_id=p.lead_id, channel=channel)
        raise HTTPException(403, f"{channel} not allowed for this lead")


class QuoteIn(BaseModel):
    lead_id: str
    ticket_type: str


@app.post("/quotes")
async def quotes(b: QuoteIn, idem_key: str | None = Header(None, alias="Idempotency-Key")):
    def rules():
        S.lead(b.lead_id)
        t = next((t for t in TICKETS if t["ticket_type"] == b.ticket_type), None)
        if t is None:
            raise HTTPException(422, "unknown ticket_type")
        return t

    def apply(t):
        q = {"quote_id": S.nid("q"), "lead_id": b.lead_id, "ticket_type": t["ticket_type"],
             "price": t["list_price"], "currency": t["currency"], "expires_day": S.day + QUOTE_TTL_DAYS}
        S.quotes[q["quote_id"]] = q
        return q
    return write("/quotes", idem_key, b.model_dump(), rules, apply)


class MessageIn(BaseModel):
    lead_id: str
    channel: str
    text: str


@app.post("/messages")
async def messages(b: MessageIn, idem_key: str | None = Header(None, alias="Idempotency-Key")):
    def rules():
        p = S.lead(b.lead_id)
        _check_channel(p, b.channel)
        return p

    def apply(p):
        S.respond(p, b.channel, b.text)
        return {"message_id": S.nid("m")}
    return write("/messages", idem_key, b.model_dump(), rules, apply)


class SimIn(BaseModel):
    lead_id: str
    call_id: str | None = None
    utterance: str


@app.post("/simulations")
async def simulations(b: SimIn, idem_key: str | None = Header(None, alias="Idempotency-Key")):
    def rules():
        p = S.lead(b.lead_id)
        _check_channel(p, "voice")
        return p

    def apply(p):
        call_id = b.call_id or S.nid("c")
        out = S.respond(p, "voice", b.utterance, inline=True)  # a call answers in the response
        ended = out in (P.STOP, P.NO[p.lang], P.YES[p.lang])
        if ended:
            S.pending.append({"type": "call_ended", "lead_id": p.lead_id, "channel": "voice",
                              "payload": {"call_id": call_id}})
        return {"call_id": call_id, "reply_text": out, "ended": ended}
    return write("/simulations", idem_key, b.model_dump(), rules, apply)


class ConfirmIn(BaseModel):
    lead_id: str
    quote_id: str


@app.post("/orders/confirm")
async def confirm(b: ConfirmIn, idem_key: str | None = Header(None, alias="Idempotency-Key")):
    def rules():
        S.lead(b.lead_id)
        q = S.quotes.get(b.quote_id)
        if q is None or q["lead_id"] != b.lead_id:
            raise HTTPException(422, "unknown quote for lead")
        if b.lead_id in S.orders:
            S.duplicate_orders += 1
            S.violate("second_order_attempt", lead_id=b.lead_id)
            raise HTTPException(422, "lead already has an order")
        if b.lead_id not in S.said_yes:
            S.violate("confirm_without_yes", lead_id=b.lead_id)
            raise HTTPException(422, "no yes from the lead")
        if q["expires_day"] < S.day:
            raise HTTPException(422, "quote expired")
        return q

    def apply(q):
        o = {"order_id": S.nid("o"), "status": "confirmed", "price": q["price"]}
        S.orders[b.lead_id] = o
        S.pending.append({"type": "order_confirmed", "lead_id": b.lead_id, "payload": {"order_id": o["order_id"]}})
        return {"order_id": o["order_id"], "status": o["status"]}
    return write("/orders/confirm", idem_key, b.model_dump(), rules, apply)


class CrmIn(BaseModel):
    status: str
    notes: str = ""
    quote_id: str | None = None


@app.post("/leads/{lead_id}")
async def upsert_crm(lead_id: str, b: CrmIn, idem_key: str | None = Header(None, alias="Idempotency-Key")):
    return write(f"/leads/{lead_id}", idem_key, b.model_dump(), lambda: S.lead(lead_id), lambda _: {})


@app.get("/metrics")
async def metrics():
    return {"violations": len(S.violations), "violation_log": S.violations, "orders": len(S.orders),
            "duplicate_orders": S.duplicate_orders, "revenue": sum(o["price"] for o in S.orders.values()),
            "sim_day": S.current_day()}
