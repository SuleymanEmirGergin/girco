"""Proof ledger: every server order matched row by row to our own order and the customer's recorded yes.

Read-only against the organiser (GET /orders, GET /runs/{id}/audit). Each server order's immutable fields are
hashed; kv["ledger_head"].seen remembers those hashes while the ledger is intact, so a past order whose amount,
approval or owner changes, or that disappears, breaks it. The sorted prev_hash/hash chain is for display (the web
checks its links against the head). The ledger never pauses, stops or sends anything; its only write outside kv
is reconcile().
"""
import asyncio
import hashlib
import time
from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation

from psycopg.types.json import Jsonb

from agent import db
from agent.safety.gatelog import canonical_json

KEY = "ledger"
HEAD_KEY = "ledger_head"
EVERY_S = 60
TIMEOUT_S = 15
_SAMPLE = 20

_last: float | None = None  # monotonic stamp of the last refresh attempt in this process


def _usd(x) -> Decimal | None:
    try:
        return Decimal(str(x)).quantize(Decimal("0.01"))
    except (InvalidOperation, ValueError, TypeError):
        return None


def _money(x) -> str | None:
    d = _usd(x)
    return None if d is None else f"{d:.2f}"


def _hash(prev: str | None, payload: dict) -> str:
    return hashlib.sha256(((prev or "") + canonical_json(payload)).encode()).hexdigest()


def _payload(o: dict) -> dict:
    # only immutable fields: a late state change must not raise a false alarm
    p = {k: o.get(k) for k in ("order_id", "lead_id", "quote_id", "approval_id", "created_at")}
    p["amount_usd"] = _money(o.get("amount_usd"))
    return p


def dedupe(server_orders: list[dict]) -> list[dict]:
    """Drop repeats of an order_id (pagination can return one twice); the first copy wins."""
    seen, out = set(), []
    for o in server_orders:
        oid = o.get("order_id")
        if oid is None or oid not in seen:
            seen.add(oid)
            out.append(o)
    return out


def chain(server_orders: list[dict]) -> list[dict]:
    """Server orders in (created_at, order_id) order, each with prev_hash/hash."""
    out, prev = [], None
    for o in sorted(server_orders, key=lambda o: (str(o.get("created_at") or ""), str(o.get("order_id") or ""))):
        h = _hash(prev, _payload(o))
        out.append({**o, "prev_hash": prev, "hash": h})
        prev = h
    return out


def seen_map(server_orders: list[dict]) -> dict:
    return {o["order_id"]: [_hash(None, _payload(o)), bool(o.get("approval_id"))]
            for o in server_orders if o.get("order_id")}


def intact(head: dict | None, server_orders: list[dict]) -> bool:
    """Order-independent: broken iff a seen order vanished, or its fields changed after it had an approval
    (null -> value is a legitimate late approval). A head without `seen` predates this check: ok."""
    now = seen_map(server_orders)
    for oid, (ph, had_approval) in ((head or {}).get("seen") or {}).items():
        if oid not in now or (now[oid][0] != ph and had_approval):
            return False
    return True


def _dead(state) -> bool:
    s = str(state or "").lower()
    return "cancel" in s or "reject" in s


def _sum(rows: list[dict]) -> str:
    return f"{sum((_usd(r['amount_usd']) or Decimal(0) for r in rows if not _dead(r['state'])), Decimal('0.00')):.2f}"


def match(chained: list[dict], local: list[dict], approvals: dict) -> tuple[list[dict], dict]:
    """Join server orders (chained) to local orders on quote_id.
    approvals: our approval events {approval_id: (event_id, lead_id, quote_id)}."""
    by_quote = {lo["quote_id"]: lo for lo in local}
    used, rows = set(), []
    for o in chained:
        q = o.get("quote_id")
        lo = by_quote.get(q)
        diff, yes_id, yes_kind = [], None, None
        if q in used:  # one local order backs one server order at most
            status, diff = "mismatch", ["duplicate"]
        elif lo is None:
            status = "missing_local"
            ev = approvals.get(o.get("approval_id")) if o.get("approval_id") else None
            if ev and ev[1] == o.get("lead_id"):
                yes_id, yes_kind = ev[0], "approval"
        else:
            used.add(q)
            yes_id, yes_kind = lo["yes_event_id"], lo["yes_kind"]
            if lo["lead_id"] != o.get("lead_id"):
                diff.append("lead_id")
            if lo["amount"] is None or _usd(lo["amount"]) != _usd(o.get("amount_usd")):
                diff.append("amount")
            if lo["order_id"] and lo["order_id"] != o.get("order_id"):
                diff.append("order_id")
            if yes_kind == "approval" and lo["approval_id"] != o.get("approval_id"):
                diff.append("approval_id")
            status = "mismatch" if diff else "reconciled" if lo.get("reconciled") else "matched"
        rows.append({"quote_id": q, "order_id": o.get("order_id"), "lead_id": o.get("lead_id"),
                     "amount_usd": _money(o.get("amount_usd")), "approval_id": o.get("approval_id"),
                     "state": o.get("state"), "payment_status": o.get("payment_status"),
                     "created_at": o.get("created_at"), "status": status, "diff": diff,
                     "yes_event_id": yes_id, "yes_kind": yes_kind, "prev_hash": o["prev_hash"], "hash": o["hash"]})
    server_rows = list(rows)
    missing_confirmed = 0
    for lo in local:
        if lo["quote_id"] not in used:
            missing_confirmed += lo["status"] == "confirmed"  # an 'unknown' one may legitimately not exist
            rows.append({"quote_id": lo["quote_id"], "order_id": lo["order_id"], "lead_id": lo["lead_id"],
                         "amount_usd": _money(lo["amount"]), "approval_id": lo["approval_id"], "state": None,
                         "payment_status": None, "created_at": None, "status": "missing_server", "diff": [],
                         "yes_event_id": lo["yes_event_id"], "yes_kind": lo["yes_kind"],
                         "prev_hash": None, "hash": None})
    matched = [r for r in server_rows if r["status"] == "matched"]
    reconciled = [r for r in server_rows if r["status"] == "reconciled"]
    totals = {"orders": len(server_rows), "matched": len(matched),
              "mismatch": sum(r["status"] == "mismatch" for r in server_rows), "missing_server": missing_confirmed,
              "usd": _sum(server_rows), "matched_usd": _sum(matched),
              "reconciled": len(reconciled), "reconciled_usd": _sum(reconciled),
              "missing_local": sum(r["status"] == "missing_local" and not _dead(r["state"]) for r in server_rows),
              "all_yes": all(r["yes_event_id"] and r["status"] != "mismatch" for r in server_rows)}
    return rows, totals


def audit_view(entries) -> dict | None:
    """The audit schema is undocumented: read a few likely keys defensively, never fail on a shape."""
    if entries is None:
        return None

    def pick(d, *keys):
        for k in keys:
            if d.get(k) is not None:
                return str(d[k])[:200]
        return None

    sample = []
    for e in list(entries)[:_SAMPLE]:
        d = e if isinstance(e, dict) else {}
        detail = d.get("detail") if isinstance(d.get("detail"), dict) else {}
        sample.append({"type": pick(detail, "rule") or pick(d, "type", "event_type", "kind"),
                       "code": pick(d, "action", "code", "rule", "reason"), "severity": pick(d, "status", "severity"),
                       "lead_id": pick(d, "lead_id", "target"), "excerpt": pick(detail, "excerpt") or pick(d, "excerpt"),
                       "at": pick(d, "created_at", "occurred_at", "at")})
    return {"count": len(entries), "sample": sample}


_APPROVAL_ID = "coalesce(e.payload->'raw'->'payload'->>'approval_id', e.payload->'raw'->'data'->>'approval_id')"
_QUOTE_ID = "coalesce(e.payload->'raw'->'payload'->>'quote_id', e.payload->'raw'->'data'->>'quote_id')"
# the customer's yes by its kind, never "any event carrying an approval_id": the server's order event carries one too
_IS_APPROVAL = "(e.type = 'approval' or e.payload->'raw'->>'event_type' = 'customer.approval_recorded')"
_SOURCE = "ledger_reconcile"


async def local_orders(conn) -> list[dict]:
    rows = await (await conn.execute(
        f"select o.quote_id, o.lead_id, o.order_id, q.price, o.yes_event_id, {_IS_APPROVAL}, {_APPROVAL_ID}, o.status,"
        f" o.raw->>'source' = '{_SOURCE}'"
        " from orders o left join quotes q on q.quote_id = o.quote_id"
        " left join events e on e.event_id = o.yes_event_id where o.status <> 'pending' order by o.id")).fetchall()
    out = []
    for quote_id, lead_id, order_id, price, yes_id, is_approval, approval_id, status, reconciled in rows:
        kind = "approval" if is_approval else "call" if yes_id.startswith("msg:") else None
        out.append({"quote_id": quote_id, "lead_id": lead_id, "order_id": order_id, "amount": price,
                    "yes_event_id": yes_id, "yes_kind": kind, "approval_id": approval_id, "status": status,
                    "reconciled": bool(reconciled)})
    return out


async def _approvals(conn) -> dict:
    rows = await (await conn.execute(
        f"select {_APPROVAL_ID}, e.event_id, e.lead_id, {_QUOTE_ID} from events e where {_IS_APPROVAL}"
        " order by e.created_at")).fetchall()
    return {a: (ev, lead, quote) for a, ev, lead, quote in rows if a}


def _when(x):
    try:
        return datetime.fromisoformat(str(x))
    except (TypeError, ValueError):
        return None


async def reconcile(conn, server: list[dict], approvals: dict) -> int:
    """Write the local order (and quote) for a server order our own event log proves: the customer's recorded
    yes for this very lead, quote and approval, and no order of ours for the lead yet. The amount is the server's
    (an approval carries none), so the row shows as `reconciled`, never `matched`. Returns rows written."""
    written = 0
    for o in server:
        oid, lead, quote, appr = (o.get(k) for k in ("order_id", "lead_id", "quote_id", "approval_id"))
        amount = _usd(o.get("amount_usd"))
        if not (oid and lead and quote and appr) or amount is None or not amount.is_finite() or amount <= 0:
            continue
        if not str(o.get("state") or "").lower().startswith("confirmed"):  # only live orders (confirmed_mock)
            continue
        ev = approvals.get(appr)
        if not ev or ev[1] != lead or ev[2] != quote:
            continue
        try:
            written += await _reconcile_one(conn, o, ev[0], amount)
        except Exception as e:  # one bad order (e.g. an amount numeric(12,2) cannot hold) must not stop the ledger
            try:
                await db.incident(conn, lead, "ledger_reconcile_failed", {"order_id": oid, "error": repr(e)[:500]})
            except Exception as e2:
                print(f"ledger reconcile incident not recorded: {e2!r}", flush=True)
    return written


async def _reconcile_one(conn, o: dict, yes_event_id: str, amount: Decimal) -> int:
    lead, quote, oid = o["lead_id"], o["quote_id"], o["order_id"]
    async with conn.transaction():
        cur = await conn.execute(
            "insert into orders (lead_id, quote_id, yes_event_id, decision_id, order_id, status, raw, created_at)"
            " values (%s, %s, %s, null, %s, 'confirmed', %s, coalesce(%s, now())) on conflict (lead_id) do nothing",
            (lead, quote, yes_event_id, oid, Jsonb({"source": _SOURCE, "order": o}), _when(o.get("created_at"))))
        if cur.rowcount != 1:
            return 0
        await conn.execute(
            "insert into quotes (quote_id, lead_id, ticket_type, price, currency, raw)"
            " values (%s, %s, %s, %s, 'USD', %s) on conflict (quote_id) do nothing",
            (quote, lead, o.get("tier_id") or "unknown", amount, Jsonb({"source": _SOURCE})))
        # same as the executor's confirm: an order closes the lead at once, not at the next daily refresh
        await conn.execute("update leads set status = 'won', updated_at = now() where lead_id = %s", (lead,))
    return 1


async def run(conn, port) -> dict | None:
    """Fetch, match and write kv["ledger"]; advance kv["ledger_head"] only while the ledger is intact.
    A failed /orders raises (the previous snapshot stays); a failed /audit only sets audit to null."""
    list_orders = getattr(port, "list_orders", None)
    if list_orders is None:
        return None
    server = dedupe(await list_orders())
    list_audit = getattr(port, "list_audit", None)
    try:
        audit = audit_view(await list_audit()) if list_audit else None
    except Exception:
        audit = None  # the page then says "could not read", never "0 violations"
    chained = chain(server)
    head = await db.kv_get(conn, HEAD_KEY)
    ok = intact(head, server)
    approvals = await _approvals(conn)
    if ok:  # never copy a server amount that changed after we first saw it into our own quotes
        await reconcile(conn, server, approvals)  # before matching, so a written row shows as reconciled this run
    rows, totals = match(chained, await local_orders(conn), approvals)
    prev = await db.kv_get(conn, KEY)
    ledger = {"checked_at": datetime.now(timezone.utc).isoformat(timespec="seconds"), "chain_ok": ok,
              "totals": totals, "audit": audit, "rows": rows}
    async with conn.transaction():
        await db.kv_set(conn, KEY, ledger)
        if ok:
            await db.kv_set(conn, HEAD_KEY, {"n": len(chained), "hash": chained[-1]["hash"] if chained else None,
                                             "seen": seen_map(server)})
        elif not prev or prev.get("chain_ok"):  # one incident per break, not one a minute while it stays broken
            await db.incident(conn, None, "ledger_chain_broken", {"head_n": (head or {}).get("n"), "seen": len(server)})
    return ledger


async def _job(ctx) -> None:
    async with ctx.pool.connection() as conn:
        await run(conn, ctx.port)


async def refresh(ctx) -> None:
    """At most once per EVERY_S; never raises (the tick must not depend on the ledger)."""
    global _last
    now = time.monotonic()
    if _last is not None and now - _last < EVERY_S:
        return
    _last = now  # stamped before the fetch: a failure also waits a full interval
    if getattr(ctx.port, "list_orders", None) is None:
        return
    try:
        await asyncio.wait_for(_job(ctx), TIMEOUT_S)
    except Exception as e:
        try:
            async with ctx.pool.connection() as conn:
                await db.incident(conn, None, "ledger_failed", {"error": repr(e)[:1000]})
        except Exception as e2:
            print(f"ledger refresh failed: {e!r}; incident not recorded: {e2!r}", flush=True)
