import pytest

from agent.llm.templates import fallback_message
from agent.llm.write import FAST_REPLY_RULES, _fb
from agent.safety.gate import check_text

GOALS = ("fast_reply:budget", "fast_reply:budget_none")


@pytest.mark.parametrize("goal", GOALS)
@pytest.mark.parametrize("lang", ["tr", "en", "mixed"])
@pytest.mark.parametrize("ch", ["whatsapp", "email"])
def test_budget_templates(goal, lang, ch):
    t = _fb(goal, "send_message", ch, lang)
    assert t == fallback_message(goal, ch, lang)
    assert not any(c in t for c in "?？؟") and not any(c.isdigit() for c in t)
    parts = 2 if lang == "mixed" else 1
    assert t.count("{{price}}") == (parts if goal.endswith("budget") else 0)
    assert t.count("{tier}") == (parts if goal.endswith("budget") else 0)
    assert check_text(t.replace("{tier}", "Community Pass")) is None
    if lang == "mixed":
        assert len(t.split("\n\n")) == 2


def test_rules_name_both_goals_and_old_kind_unchanged():
    assert all(g in FAST_REPLY_RULES for g in GOALS)
    assert "{{price}}" in fallback_message("offer", "email", "en")
