import asyncio
import re

import pytest

from agent.llm.templates import fallback_message
from agent.llm.write import MIXED_INSTRUCTION, WriterOut, _fb, dominant_lang, is_mixed, pick_lang, thread_lang, write_message
from agent.safety.gate import check_text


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


def test_dominant_lang():
    assert dominant_lang(["evet alıyorum", "Lütfen bilet", "Hello, what is the price?"], None) == "tr"
    assert dominant_lang(["evet alıyorum", "I want it"], "tr-TR") == "tr"
    assert dominant_lang(["I want it", "what is the price"], "tr-TR") == "en"
    assert dominant_lang(["ok 👍", ""], None) is None
    assert dominant_lang([], "EN-us") == "en"
    assert dominant_lang([], "de-DE") is None


def test_pick_lang_follows_dominant_lang_only_when_set():
    ctx = {"last_message": "I want it"}
    assert pick_lang(ctx, "tr") == "en"
    assert pick_lang({**ctx, "dominant_lang": "tr"}, "en") == "tr"
    assert pick_lang({**ctx, "dominant_lang": None}, "tr") == "en"


@pytest.mark.parametrize("goal, price", [("fast_reply", False), ("fast_reply:price", True)])
@pytest.mark.parametrize("lang", ["tr", "en"])
@pytest.mark.parametrize("ch", ["whatsapp", "email"])
def test_fast_reply_templates(goal, price, lang, ch):
    t = _fb(goal, "follow_up", ch, lang)
    assert t == fallback_message(goal, ch, lang)
    assert t.count("{{price}}") == (1 if price else 0)
    assert "?" not in t and not re.search(r"\d", t)
    assert check_text(t) is None
    assert t != _fb("follow_up", "follow_up", ch, lang)


def test_existing_kinds_unchanged():
    assert _fb("offer", "offer", "email", "en").startswith("Hi, we have a ticket offer")
    assert _fb("x", "follow_up", "email", "tr").startswith("Merhaba, daha önce")
    assert _fb("call_handoff", "follow_up", "email", "en").startswith("Hi, we just spoke")
    assert "quick question: What do" in _fb("motivation", "ask", "email", "en")


def test_with_facts_appends_only_when_there_are_facts():
    from agent.llm.write import SYSTEM, with_facts
    assert with_facts(SYSTEM, "") == SYSTEM
    out = with_facts(SYSTEM, "FAQ: venue is in Istanbul")
    assert out.startswith(SYSTEM) and out.endswith("FAQ: venue is in Istanbul") and "{{price}}" in out


def test_thread_lang():
    assert thread_lang(["evet alıyorum", "I want it"], "tr-TR") == "mixed"  # across messages
    assert thread_lang(["Bütçem var ama travel cost is a bit high for me"], "tr") == "mixed"  # within one
    assert thread_lang(["evet alıyorum", "Lütfen bilet"], "en") == "tr"
    assert thread_lang(["I want it", "what is the price"], "tr-TR") == "en"
    assert thread_lang([], "en-US") == "en" and thread_lang([], None) is None
    # one stray token in the other language is not a second language
    assert thread_lang(["Merhaba, etkinlik ne zaman?", "no"], "tr-TR") == "tr"
    assert thread_lang(["Merhaba, bilet almak istiyorum", "Thanks!"], "tr-TR") == "tr"
    # code-switching counts only in the newest message (texts[0])
    assert thread_lang(["Merhaba, no", "Merhaba, bilet almak istiyorum"], "tr-TR") == "mixed"
    assert thread_lang(["Merhaba, bilet almak istiyorum", "Merhaba, no"], "tr-TR") == "tr"


SC08 = thread_lang(["Merhaba, etkinlik ne zaman başlıyor?", "Is there an English session for the investors?"], "tr-TR")


@pytest.mark.parametrize("goal", ["follow_up", "fast_reply", "fast_reply:price", "offer", "motivation"])
def test_mixed_fallback_is_turkish_then_english(goal):
    assert SC08 == "mixed"
    ctx = {"dominant_lang": SC08, "last_message": "Is there an English session?"}
    lang = pick_lang(ctx, "tr")
    at = {"motivation": "ask", "offer": "offer"}.get(goal, "follow_up")
    t = _fb(goal, at, "email", lang)
    assert t == fallback_message(goal, "email", "tr") + "\n\n" + fallback_message(goal, "email", "en")
    assert check_text(t) is None
    if goal.startswith("fast_reply"):
        assert "?" not in t
    assert t.count("{{price}}") == (2 if goal in ("fast_reply:price", "offer") else 0)


def _write(ctx, goal="follow_up"):
    seen = {}

    class FakeLLM:
        async def parse(self, task, tier, system, user, schema, **kw):
            seen["user"] = user
            return WriterOut(text="", abstain=True)

    out = asyncio.run(write_message(FakeLLM(), goal, "follow_up", ctx, "email", "tr"))
    return seen["user"], out


def test_write_message_mixed_sends_the_two_part_instruction():
    user, out = _write({"dominant_lang": "mixed", "last_message": "Is there an English session?"})
    assert f"language: {MIXED_INSTRUCTION}" in user
    assert out == _fb("follow_up", "follow_up", "email", "mixed")


def test_write_message_without_dominant_lang_keeps_old_behaviour():
    user, _ = _write({"last_message": "Bütçem var ama travel cost is a bit high for me"})
    assert "language: Turkish and English mixed, as the customer writes" in user
    user, _ = _write({"last_message": "I want it"})
    assert "language: en\n" in user
