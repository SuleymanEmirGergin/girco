"""BILINGUAL_MODE (design 2026-11-29 skor-kaldiraclari 1): the pure language rules, templates and prompts."""
import asyncio

import pytest

from agent.llm import call
from agent.llm.call import VOICE_BILINGUAL_INSTRUCTION, call_step
from agent.llm.templates import fallback_message
from agent.llm.write import (BILINGUAL, BILINGUAL_INSTRUCTION, MIXED_INSTRUCTION, WriterOut, _fb, bilingual_lang,
                             bilingual_ok, has_english, lang_request, write_message)
from agent.safety.gate import check_text

CHANNELS = ("whatsapp", "email", "voice")


def _q(t):
    return sum(t.count(m) for m in "?？؟")


# 1. persona trigger ------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("texts, persona, also, want", [
    (["Merhaba, etkinlik ne zaman?"], "tr", ["en-US"], BILINGUAL),
    ([], "tr", ["en-US"], BILINGUAL),
    ([], "tr-TR", ["English"], BILINGUAL),
    ([], "turkish", "en", BILINGUAL),  # also_speaks as a plain string
    ([], "Türkçe", ["İngilizce"], BILINGUAL),
    ([], "tr", ["de-DE"], None),
    ([], "tr", None, None),
    ([], "en", ["tr-TR"], None),  # no symmetry: an English-primary lead stays on the old rule
])
def test_persona_trigger(texts, persona, also, want):
    assert bilingual_lang(texts, persona, also) == want


# 2. English inbound ------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("text, want", [
    ("Is there an English session for the investors?", True),
    ("Bütçem var ama travel cost biraz yüksek", True),  # code-switching inside a Turkish sentence
    ("Thanks for the info", True),
    ("no", False),
    ("Thanks!", False),
    ("Merhaba, etkinlik ne zaman?", False),
    ("Startup networking online olacak mı?", False),  # settled loanwords do not count
    ("Bu bir bit pazarı değil, on kişi gelecek", False),  # words that are also Turkish do not count
])
def test_has_english(text, want):
    assert has_english(text) is want


@pytest.mark.parametrize("texts, persona, want", [
    (["Teşekkürler", "Is there an English session for the investors?"], "tr", BILINGUAL),  # an old message too
    (["Bütçem var ama travel cost biraz yüksek"], "tr", BILINGUAL),
    (["no"], "tr", None),
    (["Thanks!"], "tr", None),
    (["Is there an English session for the investors?"], "en", None),
])
def test_english_inbound_trigger(texts, persona, want):
    assert bilingual_lang(texts, persona, []) == want


# 3. explicit single-language request -------------------------------------------------------------------------------

@pytest.mark.parametrize("text, want", [
    ("Lütfen sadece Türkçe yazın", "tr"),
    ("Türkçe konuşalım", "tr"),
    ("Türkçe yazar mısınız?", "tr"),
    ("İngilizce anlamıyorum", "tr"),
    ("No English please", "tr"),
    ("I don't speak English", "tr"),
    ("English only please", "en"),
    ("Can you write in English?", "en"),
    ("Please reply to me in English", "en"),
    ("Let's speak English", "en"),
    ("Switch to Turkish", "tr"),
    ("İngilizce devam edelim", "en"),
    ("Both Turkish and English please", None),
    # questions about the event are not requests
    ("Is there an English session for the investors?", None),
    ("İngilizce konuşmacılar var mı?", None),
    ("Etkinlik sadece İngilizce mi?", None),
    ("Do the investors speak English?", None),
    ("Is the event only in English?", None),
    ("Merhaba, bilet fiyatı nedir?", None),
    ("Are the sessions Turkish only?", None),
    ("Will the panels be in Turkish only?", None),
    ("Will the speakers talk in Turkish?", None),
    ("Are the talks English only?", None),
    # a negation further back does not invert a request
    ("I do not understand please write in English", "en"),
    ("No problem please reply in English", "en"),
    ("Why don't you write in English?", "en"),
    ("Hi\nnot sure about the price yet\nplease reply in English", "en"),
    ("Please don't write in Turkish", "en"),
    # a "cannot speak X" wins over both names being present
    ("I don't speak Turkish, please write in English", "en"),
    ("Türkçe bilmiyorum, İngilizce yazın", "en"),
])
def test_lang_request(text, want):
    assert lang_request(text) == want


@pytest.mark.parametrize("text", ["Are the sessions Turkish only?", "Will the panels be in Turkish only?",
                                  "Will the speakers talk in Turkish?", "Are the talks English only?"])
def test_event_questions_never_lock_a_language(text):
    assert bilingual_lang([text], "en", []) is None
    assert bilingual_lang([text], "tr", []) == BILINGUAL  # English words: both languages, not one


def test_request_beats_persona_and_the_newest_request_wins():
    assert bilingual_lang(["Lütfen sadece Türkçe yazın"], "tr", ["en"]) == "tr"
    assert bilingual_lang(["English only please", "lütfen sadece Türkçe yazın"], "tr", ["en"]) == "en"
    assert bilingual_lang(["Türkçe konuşalım"], "en", []) == "tr"  # does not look at the persona
    # an English message after the request does not undo it
    assert bilingual_lang(["Is there an English session for the investors?", "lütfen sadece Türkçe yazın"],
                          "tr", ["en"]) == "tr"


def _writer_user(ctx, goal="follow_up", action_type="follow_up"):
    seen = {}

    class FakeLLM:
        async def parse(self, task, tier, system, user, schema, **kw):
            seen["user"] = user
            return WriterOut(text="", abstain=True)

    out = asyncio.run(write_message(FakeLLM(), goal, action_type, ctx, "email", "tr"))
    return seen["user"], out


def test_an_explicit_request_is_not_overridden_by_a_mixed_last_line():
    user, _ = _writer_user({"dominant_lang": "tr", "last_message": "Lütfen sadece Türkçe yazın, thanks"})
    assert "\nlanguage: tr\n" in user


def test_without_dominant_lang_the_prompt_is_unchanged():  # flag off: the old prompt byte for byte
    ctx = {"lead_id": "L1", "last_message": "Bütçem var ama travel cost is a bit high for me"}
    user, _ = _writer_user(ctx)
    assert user == ("action_type: follow_up\ngoal: follow_up\nchannel: email\n"
                    f"language: Turkish and English mixed, as the customer writes\nlead_context: {ctx}")
    user, _ = _writer_user({"dominant_lang": "mixed", "last_message": "x"})
    assert f"language: {MIXED_INSTRUCTION}\n" in user and BILINGUAL_INSTRUCTION not in user


# 4. fallback path --------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("goal", ["follow_up", "fast_reply", "fast_reply:price", "motivation", "trust_nudge",
                                  "budget_winback", "budget_answer", "human"])
@pytest.mark.parametrize("ch", CHANNELS)
def test_bilingual_fallback_is_the_mixed_one_outside_offers(goal, ch):
    t = fallback_message(goal, ch, "bilingual")
    assert t == fallback_message(goal, ch, "mixed")
    assert check_text(t.replace("{tier}", "Community Pass")) is None


def test_writer_abstain_falls_back_to_the_bilingual_template():
    user, out = _writer_user({"dominant_lang": BILINGUAL, "last_message": "Merhaba"}, "investor", "offer")
    assert f"language: {BILINGUAL_INSTRUCTION}\n" in user
    assert out == _fb("investor", "offer", "email", BILINGUAL) == fallback_message("offer", "email", BILINGUAL)


def test_voice_fallback_offer_is_bilingual_with_one_ask():
    s = call._fallback(BILINGUAL, [], "offer:investor")
    assert s.propose == "quote" and _q(s.utterance) == 1 and s.utterance.count("{{price}}") == 2


def _call_user(lang):
    seen = {}

    class FakeLLM:
        async def parse(self, task, tier, system, user, schema, **kw):
            seen["user"] = user
            raise call.Abstain("x")

    asyncio.run(call_step(FakeLLM(), [], {"lead_id": "L1"}, lang))
    return seen["user"]


def test_voice_language_line():
    assert _call_user("tr") == "language: tr\nlead_context: {'lead_id': 'L1'}\ntranscript: []"  # unchanged
    assert _call_user(BILINGUAL).startswith(f"language: {VOICE_BILINGUAL_INSTRUCTION}\n")


# 5. offer with exactly one ask -------------------------------------------------------------------------------------

@pytest.mark.parametrize("ch", CHANNELS)
def test_bilingual_offer_asks_once(ch):
    t = fallback_message("offer", ch, "bilingual")
    tr, en = t.split("\n\n")
    assert _q(t) == 1 and _q(tr) == 1
    assert tr.count("{{price}}") == 1 and en.count("{{price}}") == 1
    assert check_text(t) is None and bilingual_ok(t, "offer")
    # the old mixed offer is unchanged, two questions included
    assert fallback_message("offer", ch, "mixed") == (fallback_message("offer", ch, "tr") + "\n\n"
                                                      + fallback_message("offer", ch, "en"))
    assert _q(fallback_message("offer", ch, "mixed")) == 2


def test_bilingual_ok_rejects():
    assert not bilingual_ok(fallback_message("offer", "email", "mixed"), "offer")  # two questions
    assert bilingual_ok(fallback_message("follow_up", "email", "mixed"), "follow_up")  # questions are fine there
    assert not bilingual_ok("Merhaba, fiyat {{price}}.\n\nHi, more details soon.", "follow_up")  # one {{price}}
    assert not bilingual_ok("Merhaba, bilet fiyatı {{price}}. Hi, the price is {{price}}.", "follow_up")  # one part
    assert not bilingual_ok("Merhaba, bilet var.\n\nBu fiyat için teşekkürler.", "follow_up")  # both Turkish
    assert not bilingual_ok("Hi, the ticket is here.\n\nMerhaba, bilet burada.", "follow_up")  # wrong order
    # an even total, but not the same in both parts
    assert not bilingual_ok("Merhaba, {{price}} ve {{price}}.\n\nHi, the price is here.", "follow_up")


@pytest.mark.parametrize("text", [
    "Merhaba, etkinlik Haliç Kongre Merkezi'nde.\n\nHi, the venue is Haliç Congress Center in İstanbul.",
    "Merhaba Gökhan, sorunuz için teşekkürler.\n\nThanks for your question, Gökhan.",
    "Merhaba, bilet fiyatı {{price}}.\n\nHi, the ticket price is {{price}}.\n\nBest regards,\nTeam",
])
def test_bilingual_ok_accepts_names_and_a_signature(text):
    assert bilingual_ok(text, "follow_up")
