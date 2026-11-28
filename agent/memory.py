"""Cross-channel lead memory for the writer and structured CRM fields. Pure helpers plus two small queries."""
import re

import numpy as np

from agent.twin.beliefs import ATTRS

_NUM = r"\d{1,3}(?:[.,]\d{3})+(?:[.,]\d{1,2})?|\d+(?:[.,]\d{1,2})?"
_AMOUNT = re.compile(
    rf"(?:\$|\busd)\s*({_NUM})|({_NUM})\s*(?:\$|usd\b|dollars?\b|dolar\w*)", re.IGNORECASE)
_LANG = {"tr": "tr-TR", "en": "en-US"}


def _to_float(s: str) -> float:
    # shortcut: a separator followed by exactly 3 digits is thousands ("1.250" is 1250, not 1.25); fine for USD tickets
    return float(re.sub(r"[.,](?=\d{3}(?!\d))", "", s).replace(",", "."))


def budget_from(text: str) -> float | None:
    """The last USD amount in the text ("$300", "USD 300", "300 dolar(lık)", "$1,200.50"), else None."""
    found = []
    for m in _AMOUNT.finditer(text or ""):
        try:
            found.append(_to_float(m.group(1) or m.group(2)))
        except ValueError:
            continue
    return found[-1] if found else None


async def lead_memory(conn, lead_id: str) -> dict:
    row = await (await conn.execute("select persona from leads where lead_id = %s", (lead_id,))).fetchone()
    p = (row[0] if row else None) or {}
    msgs = await (await conn.execute(
        "select channel, direction, text from messages where lead_id = %s order by id desc limit 50",
        (lead_id,))).fetchall()
    # shortcut: budget only from the last 50 inbound messages, widen if leads talk longer
    budget = next((b for _, d, t in msgs if d == "in" and (b := budget_from(t or "")) is not None), None)
    history = [{"channel": c, "dir": d, "text": t or ""} for c, d, t in reversed(msgs[:6])]
    return {"segment": p.get("segment"), "city": p.get("city"), "country": p.get("country"),
            "interested_tier": p.get("interested_tier"), "also_speaks": list(p.get("also_speaks") or []),
            "lang": p.get("lang"), "history": history, "budget_usd": budget}


def _strip(s) -> str:
    # same rule as SandboxClient._facts: the writer's output is rejected if any digit shows up
    return re.sub(r"[ \t]{2,}", " ", re.sub(r"\S*\d\S*", "", str(s))).strip()


def writer_view(mem: dict) -> dict:
    out = {k: _strip(mem[k]) if mem.get(k) else None for k in ("segment", "city", "country", "interested_tier")}
    langs = mem.get("also_speaks") or []
    out["also_speaks"] = [_strip(x) for x in ([langs] if isinstance(langs, str) else langs)]
    out["history"] = [{"channel": h["channel"], "dir": h["dir"], "text": _strip(h["text"])[:200]}
                      for h in mem.get("history") or []]
    if mem.get("budget_usd") is not None:
        out["known"] = ["budget already stated, do not ask again"]
    return out


def crm_fields(mem: dict, belief: dict, next_action: str, inbound_lang: str | None) -> dict:
    fields: dict = {"next_action": (next_action or "").strip().split("\n")[0][:200]}
    p = np.asarray(belief["obstacle"], float)
    top = int(np.argmax(p))
    if p[top] >= 0.5 and ATTRS["obstacle"][top] != "none":  # a belief, only written when it is strong
        fields["key_objection"] = ATTRS["obstacle"][top]
    if mem.get("budget_usd") is not None:
        fields["budget_usd"] = mem["budget_usd"]
    if inbound_lang in _LANG and mem.get("lang") and inbound_lang != mem["lang"]:
        fields["preferred_language"] = _LANG[inbound_lang]
    return fields
