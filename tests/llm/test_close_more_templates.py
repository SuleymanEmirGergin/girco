import asyncio

import pytest

from agent.llm.templates import fallback_message
from agent.llm.write import FAST_REPLY_RULES, NUDGE_RULES, SYSTEM, WriterOut, _fb, write_message
from agent.safety.gate import check_text

GOALS = ("trust_nudge", "budget_winback")
TEMPLATE_GOALS = GOALS + ("budget_answer",)  # budget_answer: template only, no writer rules


@pytest.mark.parametrize("goal", TEMPLATE_GOALS)
@pytest.mark.parametrize("lang", ["tr", "en", "mixed"])
@pytest.mark.parametrize("ch", ["whatsapp", "email"])
def test_nudge_templates(goal, lang, ch):
    t = fallback_message(goal, ch, lang)
    if goal in GOALS:
        assert t == _fb(goal, "send_message", ch, lang)
    assert not any(c in t for c in "?？؟") and not any(c.isdigit() for c in t)
    parts = t.split("\n\n") if lang == "mixed" else [t]
    assert len(parts) == (2 if lang == "mixed" else 1)
    for p in parts:
        assert p.count("{{price}}") == 1
        assert p.count("{tier}") == (1 if goal in ("budget_winback", "budget_answer") else 0)
    assert check_text(t.replace("{tier}", "Community Pass")) is None
    if goal == "budget_answer":  # no promise about future messages, only that no reply is needed
        assert "tekrar yazmayaca" not in t and "not write" not in t
    en = parts[-1] if lang in ("en", "mixed") else ""
    assert "buy" not in en.lower() and "purchase" not in en.lower()


class _Spy:
    def __init__(self):
        self.system = None

    async def parse(self, role, tier, system, user, model, **kw):
        self.system = system
        return WriterOut(text="x", abstain=True)


def _prompt(goal, action="send_message"):
    spy = _Spy()
    asyncio.run(write_message(spy, goal, action, {}, "email", "en"))
    return spy.system


@pytest.mark.parametrize("goal", GOALS)
def test_rules_only_for_nudge_goals(goal):
    assert _prompt(goal) == SYSTEM + NUDGE_RULES


@pytest.mark.parametrize("goal", ["follow_up", "offer", "fast_reply", "fast_reply:price"])
def test_other_prompts_unchanged(goal):
    exp = SYSTEM + FAST_REPLY_RULES if goal.startswith("fast_reply") else SYSTEM
    assert _prompt(goal) == exp
    assert "trust_nudge" not in _prompt(goal)


def test_existing_kinds_unchanged():
    assert _fb("follow_up", "follow_up", "email", "en") == fallback_message("follow_up", "email", "en")
    assert "{{price}}" in fallback_message("offer", "email", "en")
    assert _fb("trust_nudge", "offer", "email", "en") != fallback_message("offer", "email", "en")
