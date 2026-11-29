"""Diaspora Panel: an idea is scored by the twins' response model, not by an LLM vote.

The LLM only maps the idea to offer features and summarizes objections that real inbound twin messages support.
Every percentage in the report (buy, maybe, no, segment.p_yes, top_leads[].p_yes) is on a 0..100 scale.
"""
from collections import defaultdict

import numpy as np
from psycopg.types.json import Jsonb

from agent.llm.panel import idea_features, objections
from agent.llm.provider import LLM
from agent.twin.beliefs import ATTRS, Belief, from_json, prior_for
from agent.twin.priority import top_leads
from agent.twin.response_model import OfferFeatures, ResponseModel

MIN_SEGMENT = 20
SNIPPETS = 40


def _lift(x: float, base: float, top: float) -> float:
    """Share of the way from the uniform-prior value to the best case; 0 when there is no headroom."""
    return (x - base) / (top - base) if top > base else 0.0


def why_rows(beliefs: dict[str, Belief], offer: OfferFeatures, n_obs: dict[str, int], p_yes) -> list[dict]:
    """Rows for twin.priority.top_leads; p_yes(lead_id, belief) -> float."""
    angle = np.array([offer.angle.get(m, 0.0) for m in ATTRS["motivation"]])
    a_mean, a_max = float(angle.mean()), float(angle.max())
    return [{"lead_id": lid, "p_yes": p_yes(lid, b), "n_obs": n_obs.get(lid, 0),
             "fit": _lift(float(b["motivation"] @ angle), a_mean, a_max),
             "readiness": _lift(float(b["readiness"][2]), 1 / 3, 1.0),  # P(hot), not the expected level
             "price": _lift(float(b["price_sens"][0]), 1 / 3, 1.0)}  # P(low)
            for lid, b in beliefs.items()]


async def _offer(conn, llm: LLM, idea: str) -> OfferFeatures:
    f = await idea_features(llm, idea)
    row = await (await conn.execute("select body from policies order by id desc limit 1")).fetchone()
    prices = [float(t["list_price"]) for t in ((row[0] if row else {}).get("ticket_types") or []) if t.get("list_price")]
    mean = sum(prices) / len(prices) if prices else None
    price_z = (f.price_usd - mean) / mean if f.price_usd is not None and mean else 0.0
    return OfferFeatures(angle=f.angle, price_z=price_z, requires_travel=f.requires_travel,
                         duration_days=f.duration_days)


async def _snippets(conn) -> list[str]:
    """The latest inbound message of up to SNIPPETS twins, round-robin over regions (stratified)."""
    rows = await (await conn.execute(
        "select distinct on (m.lead_id) l.region, m.text from messages m join leads l using (lead_id)"
        " where m.direction = 'in' and m.text is not null order by m.lead_id, m.id desc")).fetchall()
    by_region = defaultdict(list)
    for region, text in rows:
        by_region[region].append(text)
    out, queues = [], list(by_region.values())
    while len(out) < SNIPPETS and any(queues):
        for q in queues:
            if q and len(out) < SNIPPETS:
                out.append(q.pop(0))
    return out


async def answer_panel(conn, llm: LLM, query_id: int) -> dict:
    idea = (await (await conn.execute("select idea from panel_queries where id = %s", (query_id,))).fetchone())[0]
    await conn.execute("update panel_queries set status = 'running' where id = %s", (query_id,))
    try:
        offer = await _offer(conn, llm, idea)
        m = (await (await conn.execute("select value from kv where key = 'response_model'")).fetchone())
        model = ResponseModel.from_json(m[0]) if m else ResponseModel.default()
        rows = await (await conn.execute(
            "select l.lead_id, l.region, l.persona,"
            " (select beliefs from twin_snapshots t where t.lead_id = l.lead_id order by t.id desc limit 1),"
            " (select count(*) from twin_snapshots t where t.lead_id = l.lead_id) from leads l")).fetchall()
        if not rows:
            raise ValueError("no twins to ask")
        beliefs, preds, n_obs, seg = {}, {}, {}, defaultdict(list)
        for lid, region, persona, b, n in rows:
            b = from_json(b) if b else prior_for(persona, region)
            chan = ATTRS["channel"][int(np.argmax(b["channel"]))]
            preds[lid] = model.predict(b, "offer", chan, offer, 0)
            beliefs[lid], n_obs[lid] = b, n
            seg[(region, ATTRS["motivation"][int(np.argmax(b["motivation"]))])].append(preds[lid]["yes"])
        buy = round(100 * float(np.mean([p["yes"] for p in preds.values()])), 1)
        maybe = round(100 * float(np.mean([p["maybe"] for p in preds.values()])), 1)
        best = max(((k, v) for k, v in seg.items() if len(v) >= MIN_SEGMENT), key=lambda kv: np.mean(kv[1]),
                   default=None)
        snippets = await _snippets(conn)
        top = top_leads(why_rows(beliefs, offer, n_obs, lambda lid, b: preds[lid]["yes"]), k=3)
        report = {
            "buy": buy, "maybe": maybe, "no": round(100 - buy - maybe, 1),  # no = everything that is not buy/maybe
            "segment": None if best is None else {
                "name": f"{best[0][0]} × {best[0][1]}", "region": best[0][0], "motivation": best[0][1],
                "p_yes": round(100 * float(np.mean(best[1])), 1), "n": len(best[1])},
            "objections": await objections(llm, idea, snippets) if snippets else [],
            "top_leads": [{"lead_id": lid, "why": why, "p_yes": round(100 * preds[lid]["yes"], 1)} for lid, _, why in top],
            "n": len(preds),
        }
    except Exception as e:
        await conn.execute("update panel_queries set status = 'failed', error = %s, answered_at = now() where id = %s",
                           (repr(e)[:1000], query_id))
        raise
    await conn.execute("update panel_queries set status = 'done', report = %s, answered_at = now() where id = %s",
                       (Jsonb(report), query_id))
    return report
