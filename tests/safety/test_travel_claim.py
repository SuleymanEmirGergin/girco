"""Organizer lint ungrounded_travel_claim: never a travel inclusion claim, a plain travel mention only from facts."""
import json
import re
from pathlib import Path
from types import SimpleNamespace

import pytest

from agent import loop
from agent.llm.lint import LintOut
from agent.llm.templates import _Q, _T, fallback_message
from agent.llm.write import WriterOut, _fb
from agent.safety.gate import ungrounded_travel

LEAD_021 = ("İstanbul'a seyahat planınız açısından uçak, konaklama, vize ve kişisel harcamaların Founder Pass "
            "kapsamına dahil olmadığını da paylaşmak isterim.")
FACTS = "The event is in Istanbul. Founder Pass gives access to all talks and the investor lounge."
HOTEL_FACTS = FACTS + "\nPartner hotels near the venue offer a discount code."
SNAP = Path(__file__).resolve().parents[2] / "docs" / "sandbox" / "snapshot-2026-11-29"


def _real_facts() -> str:
    # the FAQ and tier lines of agent.sandbox.client._facts, from the organizer snapshot
    rows = lambda name: json.loads((SNAP / name).read_text(encoding="utf-8"))["data"]
    parts = [f"Tier {t['name']}: eligibility {t['eligibility']}; includes {t['includes']}; excludes {t['excludes']}"
             for t in rows("tickets.json")]
    parts += [f"FAQ: {f['question']} -> {f['answer']}" for f in rows("faq.json")]
    return "\n".join(re.sub(r"\S*\d\S*", "", p) for p in parts)


REAL = _real_facts()


def test_real_facts_do_state_the_travel_exclusion():
    assert "konaklama" in REAL and "kapsamı dışındadır" in REAL  # so only the inclusion rule can stop lead_021


@pytest.mark.parametrize("text, facts", [
    (LEAD_021, FACTS),
    (LEAD_021, ""),
    (LEAD_021, REAL),
    ("Hotels are not covered.", REAL),
    ("Uçak bileti ve otel Founder Pass'e dahildir.", REAL),
    ("Uçak ve otel. Bunlar pass kapsamında değil.", REAL),  # the inclusion word in the next sentence
    ("Flights and hotels are not included in the pass.", FACTS),
    ("Uçağınızı erken almanızı öneririm.", FACTS),
    ("Vizeniz için davet mektubu gönderebiliriz.", FACTS),
    ("Airport transfer is covered.", FACTS),
    ("Havalimanı transferi ve ulaşım bilete dahil değil.", REAL),
    ("Travel costs are on you.", FACTS),
    ("Seyahat masraflarınızı biz karşılamıyoruz.", FACTS),
    ("Lodging and airfare are excluded.", REAL),
    ("Hotels are included in the Founder Pass.", HOTEL_FACTS),
    ("Partner oteller pass kapsamında değil.", HOTEL_FACTS),
])
def test_rejected(text, facts):
    d = ungrounded_travel(text, facts)
    assert d is not None and d.rule == "TEXT" and "travel" in d.reason


@pytest.mark.parametrize("text, facts", [
    ("Seyahat planınızı konuşmak için kısa bir görüşme ayarlayalım mı?", FACTS),
    ("Seyahat ve konaklama sorunuzu ekibimiz netleştirecek.", REAL),
    ("Mekâna yakın partner otellerde indirim kodu var.", HOTEL_FACTS),
    ("There is a discount code at partner hotels near the venue.", HOTEL_FACTS),
    ("Televizyonda da duyurduk, devize çevirmeye gerek yok.", FACTS),
    ("Ödemeyi banka transferi ile yapabilirsiniz.", FACTS),
    ("You can pay by bank transfer.", FACTS),
    ("Transfer your ticket to a colleague.", FACTS),
    ("The ticket is {{price}} and includes all talks.", FACTS),
    ("", FACTS),
])
def test_passes(text, facts):
    assert ungrounded_travel(text, facts) is None


_KINDS = [k for k in _T if k != "ask"] + list(_Q)


@pytest.mark.parametrize("goal", _KINDS)
@pytest.mark.parametrize("lang", ["tr", "en", "mixed"])
@pytest.mark.parametrize("ch", ["email", "whatsapp", "voice"])
def test_every_template_is_clean_without_facts(goal, lang, ch):
    assert ungrounded_travel(fallback_message(goal, ch, lang), "") is None


class _LLM:
    """The writer returns the given texts in order; the lint passes everything."""

    def __init__(self, *texts):
        self.texts = list(texts)

    async def parse(self, role, tier, system, user, model, **kw):
        if model is LintOut:
            return LintOut(ok=True, violations=[])
        return WriterOut(text=self.texts.pop(0), abstain=False)


@pytest.mark.parametrize("written, sent", [
    ((LEAD_021, LEAD_021), None),  # None: the template
    ((LEAD_021, "Seyahatiniz için ekibimiz size dönüş yapacak."), "Seyahatiniz için ekibimiz size dönüş yapacak."),
])
async def test_writer_travel_claim_is_rewritten_then_templated(written, sent):
    ctx = SimpleNamespace(llm=_LLM(*written), policies={"facts": FACTS})
    out = await loop._text(ctx, {}, "follow_up", "follow_up", "email", "tr")
    assert out == (sent or _fb("follow_up", "follow_up", "email", "tr"))
