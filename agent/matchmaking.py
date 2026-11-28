"""Request, never promise: when a customer asks for an investor meeting, file a matchmaking REQUEST with the organizer.

Only the customer's own inbound words trigger it. The organizer decides; nothing here talks to the customer. The writer
gets one sentence (fact_for) and the next ordinary message says the request was filed, never that a meeting is set.
State lives in kv: "match_scan_id" (last scanned messages.id) and "match:{lead_id}" (one record per lead, final).
"""
import re

import numpy as np

from agent import db
from agent.contracts import SandboxFatal, SandboxRetryable, SandboxUnprocessable
from agent.memory import lead_memory
from agent.safety.gate import idem_key
from agent.twin.beliefs import ATTRS, from_json, prior_for

REQUESTED = ("A matchmaking REQUEST was filed with the organizer for this lead. The organizer decides; "
             "it is not a confirmed meeting. Say so plainly.")
APPROVED = "The organizer approved the matchmaking request."
NEXT_ACTION = "await organizer decision on matchmaking request"
BLOCKED = ("refused", "opted_out", "frozen")

_WHO = re.compile(r"yat[ıi]r[ıi]mc[ıi]|\bvcs?\b|investor", re.IGNORECASE)
_WHAT = re.compile(r"g[öo]r[üu][şs]me\w*|meeting|bire ?bir|one[- ]on[- ]one|\b1:1\b|matchmaking|e[şs]le[şs]",
                   re.IGNORECASE)
# an explicit ask: a question about the meeting ("garanti mi?", "var mı?") or a mention is not a request
_ASK = re.compile(r"istiyorum|isterim|talep|ayarla|m[üu]mk[üu]n m[üu]|olur mu|alabilir miyim|\bcan i\b|\bcould i\b|"
                  r"\bcould you\b|\bi'?d like\b|\bi would like\b|\bi want\b|please arrange|\brequest|\bset up\b|"
                  r"\barrange", re.IGNORECASE)
# a refusal that names the thing is not a request (fails closed: a mixed "no X, but yes Y" files nothing)
_NO = re.compile(r"\bno\b.*meeting|not looking|istemiyorum|istemem|gerek yok|ihtiyac[ıi]m yok|ilgilenmiyorum|"
                 r"hay[ıi]r|\bdon[’']?t want|\bdo not want|not interested|\bno need", re.IGNORECASE)
_CONTACT = re.compile(r"\S*@\S*|\+?\d[\d\s().-]{5,}\d")


def wants_meeting(text: str | None) -> bool:
    t = text or ""
    return bool(_WHO.search(t) and _WHAT.search(t) and _ASK.search(t) and not _NO.search(t))


def pick_slot(slots: list[dict], motivation: str) -> dict | None:
    open_ = [s for s in slots if int(s.get("available") or 0) > 0]
    want = "investor" if motivation == "investor" else "office hours"
    return next((s for s in open_ if want in (s.get("type") or "").lower()), open_[0] if open_ else None)


def _clean(v) -> str:
    return re.sub(r"\s{2,}", " ", _CONTACT.sub("", str(v or ""))).strip()


def note_for(mem: dict, motivation: str, obstacle: str) -> str:
    """For the organizer: who the lead is and what they want. Profile fields only (no history, so no contact info)."""
    where = ", ".join(x for x in (_clean(mem.get("city")), _clean(mem.get("country"))) if x)
    parts = ["Lead asked for an investor meeting.", f"Segment: {_clean(mem.get('segment')) or 'unknown'}.",
             f"Location: {where or 'unknown'}.", f"Goal: {motivation}."]
    if obstacle and obstacle != "none":
        parts.append(f"Main concern: {obstacle}.")
    return " ".join(parts)[:300]


async def _twin(conn, lead_id: str) -> tuple[str, str]:
    row = await (await conn.execute(
        "select (select beliefs from twin_snapshots t where t.lead_id = l.lead_id order by t.id desc limit 1),"
        " l.persona, l.region from leads l where l.lead_id = %s", (lead_id,))).fetchone()
    b = from_json(row[0]) if row[0] else prior_for(row[1], row[2])
    return tuple(ATTRS[a][int(np.argmax(b[a]))] for a in ("motivation", "obstacle"))


async def _allowed(ctx, conn) -> set[str] | None:
    """CANARY_LEADS > 0: only the first N leads by id, as loop._canary. None: every lead."""
    if ctx.settings.CANARY_LEADS <= 0:
        return None
    ids = [r[0] for r in await (await conn.execute("select lead_id from leads order by lead_id")).fetchall()]
    return set(ids[:ctx.settings.CANARY_LEADS])


async def run(ctx, conn, blocked: frozenset | set = frozenset()) -> int:
    """Scan new inbound messages, file at most one request per lead, refresh pending states. Returns requests filed.
    Leads in `blocked` (answer not applied this tick) are skipped, and their messages are rescanned next tick."""
    scan = int(await db.kv_get(conn, "match_scan_id", 0))
    msgs = await (await conn.execute(
        "select m.id, m.lead_id, m.text, l.owner, l.status from messages m left join leads l using (lead_id)"
        " where m.id > %s and m.direction = 'in' order by m.id", (scan,))).fetchall()
    allowed = await _allowed(ctx, conn)
    cand: dict[str, tuple[int, str]] = {}  # lead_id -> (first asking message id, lead status)
    top, filed = (msgs[-1][0] if msgs else scan), 0
    for mid, lid, text, owner, status in msgs:
        if lid in blocked:
            top = min(top, mid - 1)
        elif (lid not in cand and owner == "agent" and status not in BLOCKED and (allowed is None or lid in allowed)
                and wants_meeting(text) and await db.kv_get(conn, f"match:{lid}") is None):
            cand[lid] = (mid, status)
    if cand:
        try:
            slots = await ctx.port.list_meeting_slots()
        except SandboxRetryable:
            return 0  # cursor not moved: the same messages are scanned next tick
        for lid, (mid, status) in cand.items():
            motivation, obstacle = await _twin(conn, lid)
            slot = pick_slot(slots, motivation)
            if slot is None:
                await db.kv_set(conn, f"match:{lid}", {"state": "no_slot", "day": ctx.sim_day})
                continue
            key = idem_key(lid, "matchmaking", 0)
            note = note_for(await lead_memory(conn, lid), motivation, obstacle)
            try:
                r = await ctx.port.request_matchmaking(lid, slot["slot_id"], note, key)
            except SandboxRetryable:
                top = min(top, mid - 1)  # no record: rescanned and asked again next tick, with the same key
                continue
            except (SandboxFatal, SandboxUnprocessable) as e:
                if e.status in (401, 403):
                    raise  # our key, not this request: no record, the caller's _step logs it, retried next tick
                # 4xx: asking again gets the same answer; the lead is not frozen, nothing is said
                await db.kv_set(conn, f"match:{lid}", {"state": "failed", "slot_id": slot["slot_id"], "day": ctx.sim_day})
                await db.incident(conn, lid, "matchmaking_failed", {"slot_id": slot["slot_id"], "error": repr(e)[:500]})
                continue
            rec = {"slot_id": slot["slot_id"], "slot_type": slot.get("type"), "request_id": r.get("request_id"),
                   "state": r.get("state") or "requested", "day": ctx.sim_day}
            await db.kv_set(conn, f"match:{lid}", rec)
            filed += 1
            try:
                await ctx.port.upsert_crm(lid, status, f"matchmaking request filed ({rec['state']}), slot "
                                          f"{rec['slot_id']} ({rec['slot_type']})", None, f"{key}|crm",
                                          fields={"next_action": NEXT_ACTION})
            except Exception as e:  # the request stands; only the CRM note is missing
                await db.incident(conn, lid, "matchmaking_crm_failed", {"error": repr(e)[:500]})
    await db.kv_set(conn, "match_scan_id", top)
    await _refresh(ctx, conn)
    return filed


async def _refresh(ctx, conn) -> None:
    pending = await (await conn.execute(
        "select key, value from kv where key like 'match:%' and value->>'state' = 'requested'")).fetchall()
    if not pending:
        return
    try:
        reqs = await ctx.port.list_matchmaking_requests()
    except SandboxRetryable:
        return
    by_lead: dict = {}
    for r in reqs:  # newest first: keep the newest per lead
        by_lead.setdefault(r.get("lead_id"), r)
    for key, rec in pending:
        state = (by_lead.get(key.removeprefix("match:")) or {}).get("state")
        if state and state != rec["state"]:
            await db.kv_set(conn, key, {**rec, "state": state})


async def fact_for(conn, lead_id: str) -> str | None:
    """The one sentence for lead_ctx["matchmaking"]; None unless a request is pending or approved."""
    rec = await db.kv_get(conn, f"match:{lead_id}") or {}
    return {"requested": REQUESTED, "approved": APPROVED}.get(rec.get("state"))
