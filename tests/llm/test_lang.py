import pytest

from agent.llm.write import is_mixed, pick_lang


@pytest.mark.parametrize("text, want", [
    # replies captured from the real dev run on 29.11 (personas prefer tr-TR but answer in either language)
    ("Hello. Will the networking really be relevant to my field?", "en"),
    ("That price works. Yes, I would like to buy it, let us proceed.", "en"),
    ("Lütfen bu kanaldan benimle bir daha iletişime geçmeyin.", "tr"),
    ("Bütçem var ama travel cost biraz yüksek", "tr"),
    ("evet alıyorum", "tr"),
    ("I want it", "en"),
])
def test_pick_lang_follows_the_last_message(text, want):
    assert pick_lang({"last_message": text}, "tr") == want


def test_pick_lang_without_a_signal_keeps_the_default():
    assert pick_lang({"last_message": "ok 👍"}, "tr") == "tr"
    assert pick_lang({}, "en") == "en"


def test_is_mixed_spots_code_switching():
    assert is_mixed("Bütçem var ama travel cost is a bit high for me")
    assert not is_mixed("Lütfen bu kanaldan benimle bir daha iletişime geçmeyin.")
    assert not is_mixed("Hello. Will the networking really be relevant to my field?")


def test_with_facts_appends_only_when_there_are_facts():
    from agent.llm.write import SYSTEM, with_facts
    assert with_facts(SYSTEM, "") == SYSTEM
    out = with_facts(SYSTEM, "FAQ: venue is in Istanbul")
    assert out.startswith(SYSTEM) and out.endswith("FAQ: venue is in Istanbul") and "{{price}}" in out
