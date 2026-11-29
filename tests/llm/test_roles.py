import contextlib
import re

import pytest

from agent.contracts import AttrSignal, Signal
from agent.twin.beliefs import ATTRS
from agent.llm.brief import _EMPTY, BriefOut, _fallback, handoff_brief
from agent.llm.call import CallStep, call_step
from agent.llm.extract import extract_signal
from agent.llm.lint import LintOut, lint_text
from agent.llm.panel import _IdeaOut, _Angle, _ObjOut, idea_features, objections
from agent.llm.templates import fallback_message, keyword_signal
from agent.llm.write import WriterOut, write_message
from tests.llm.test_provider import FakeClient, make_llm


async def fill_budget(conn):
    await conn.execute("insert into llm_calls (role, model, cost_usd) values ('x','m',130)")


def test_keyword_signal_detects_stop_as_opt_out():
    assert keyword_signal("STOP").intent == "opt_out"
    assert keyword_signal("lütfen bir daha yazmayın").intent == "opt_out"
    assert keyword_signal("İSTEMİYORUM").intent == "no"
    assert keyword_signal("Evet olur").intent == "yes"
    assert keyword_signal("x").intent_confidence == 0.6


def test_keyword_signal_attrs():
    s = keyword_signal("Yatırımcılarla tanışmak istiyorum ama zamanım az")
    assert ("motivation", "investor") in {(a.attr, a.value) for a in s.attrs}
    assert ("obstacle", "time_value") in {(a.attr, a.value) for a in s.attrs}


async def test_budget_exhausted_falls_back(adb_conn):
    await fill_budget(adb_conn)
    c = FakeClient(Signal(intent="yes", intent_confidence=1, attrs=[]))
    llm = make_llm(adb_conn, c)
    assert (await extract_signal(llm, "STOP", "email", "tr")).intent == "opt_out"
    assert await write_message(llm, "offer", "offer", {}, "email", "tr") == fallback_message("offer", "email", "tr")
    assert await lint_text(llm, "hi", {}) == (True, [])
    assert (await call_step(llm, [], {}, "tr")).propose == "end"
    assert await handoff_brief(llm, {"motivation": "investor"}) == "Motivasyon: yatırımcılarla tanışmak"
    assert (await idea_features(llm, "x")).price_usd is None
    assert await objections(llm, "x", ["a"]) == []
    assert c.calls == []


async def test_extract_drops_values_outside_attrs(adb_conn):
    raw = Signal(intent="maybe", intent_confidence=1.7, attrs=[
        AttrSignal(attr="motivation", value="investor", strength="strong"),
        AttrSignal(attr="motivation", value="revenge", strength="strong"),
        AttrSignal(attr="mood", value="happy", strength="weak"),
    ])
    sig = await extract_signal(make_llm(adb_conn, FakeClient(raw)), "hi", "email", "tr")
    assert [(a.attr, a.value) for a in sig.attrs] == [("motivation", "investor")]
    assert sig.intent_confidence == 1.0


async def test_extract_refusal_uses_keywords(adb_conn):
    sig = await extract_signal(make_llm(adb_conn, FakeClient(None)), "stop", "email", "en")
    assert sig.intent == "opt_out"


async def test_write_abstain_uses_template(adb_conn):
    llm = make_llm(adb_conn, FakeClient(WriterOut(text="", abstain=True)))
    assert await write_message(llm, "motivation", "ask", {}, "email", "tr") == fallback_message("motivation", "email", "tr")


async def test_write_returns_model_text_and_rejects_digits(adb_conn):
    ok = make_llm(adb_conn, FakeClient(WriterOut(text="Merhaba, fiyat {{price}}.", abstain=False)))
    assert await write_message(ok, "offer", "offer", {}, "email", "tr") == "Merhaba, fiyat {{price}}."
    bad = make_llm(adb_conn, FakeClient(WriterOut(text="Sadece 50 dolar!", abstain=False)))
    assert await write_message(bad, "offer", "offer", {}, "email", "tr") == fallback_message("offer", "email", "tr")


async def test_write_language_follows_last_message(adb_conn):
    c = FakeClient(WriterOut(text="", abstain=True))
    out = await write_message(make_llm(adb_conn, c), "human", "human_message",
                              {"last_message": "Thanks, please tell me more"}, "email", "tr")
    assert out == fallback_message("human", "email", "en")


def test_fallback_offer_template_has_price_placeholder_only():
    for lang in ("tr", "en"):
        for goal in ("offer", "investor"):
            m = fallback_message(goal, "email", lang)
            assert "{{price}}" in m
            assert not re.search(r"\d|[$€₺%]", m.replace("{{price}}", ""))


def test_all_fallbacks_exist_and_are_number_free():
    for goal in [*ATTRS, "human", "confirm", "offer", "weird", *ATTRS["motivation"]]:
        for lang in ("tr", "en"):
            m = fallback_message(goal, "whatsapp", lang)
            assert m and not re.search(r"\d|[$€₺%]", m.replace("{{price}}", ""))


async def test_lint_roles(adb_conn):
    bad = make_llm(adb_conn, FakeClient(LintOut(ok=True, violations=["guarantee"])))
    assert await lint_text(bad, "t", {}) == (False, ["guarantee"])
    good = make_llm(adb_conn, FakeClient(LintOut(ok=True, violations=[])))
    assert await lint_text(good, "t", {}) == (True, [])
    refused = make_llm(adb_conn, FakeClient(None))
    assert (await lint_text(refused, "t", {}))[0] is False


async def test_call_brief_panel(adb_conn):
    step = await call_step(make_llm(adb_conn, FakeClient(CallStep(utterance="Merhaba", propose="quote"))), [], {}, "tr")
    assert step.propose == "quote"
    assert await handoff_brief(make_llm(adb_conn, FakeClient(BriefOut(text="b"))), {}) == "b"
    f = await idea_features(make_llm(adb_conn, FakeClient(_IdeaOut(
        angle=[_Angle(category="investor", weight=0.9), _Angle(category="bogus", weight=1)],
        price_usd=None, requires_travel=True, duration_days=2))), "idea")
    assert f.angle == {"investor": 0.9} and f.requires_travel
    objs = await objections(make_llm(adb_conn, FakeClient(_ObjOut(objections=list("abcdefg")))), "i", ["s"])
    assert len(objs) == 5


@pytest.mark.parametrize("text", [
    "STOP", "dur", "don't call me", "do not call", "Don't contact me", "remove me", "do not message me",
    "do not email", "aramayın", "beni arama", "listenizden çıkarın", "listeden çıkar", "mesaj atmayın",
    "iletişime geçmeyin", "bir daha yazmayın", "unsubscribe",
])
def test_opt_out_phrases(text):
    assert keyword_signal(text).intent == "opt_out"


async def test_call_utterance_with_digit_falls_back(adb_conn):
    bad = make_llm(adb_conn, FakeClient(CallStep(utterance="Sadece 50 dolar", propose="quote")))
    step = await call_step(bad, [], {}, "tr")
    assert step.propose == "end" and not re.search(r"\d", step.utterance)
    ok = make_llm(adb_conn, FakeClient(CallStep(utterance="Fiyat {{price}}", propose="quote")))
    assert (await call_step(ok, [], {}, "tr")).propose == "quote"


async def test_follow_up_fallback_is_never_the_price_offer(adb_conn):
    llm = make_llm(adb_conn, FakeClient(WriterOut(text="", abstain=True)))
    for action, goal in [("follow_up", "investor"), ("follow_up", "offer"), ("human_message", "human")]:
        assert "{{price}}" not in await write_message(llm, goal, action, {}, "email", "tr")
    assert "{{price}}" in await write_message(llm, "investor", "offer", {}, "email", "tr")
    assert await write_message(llm, "stand", "ask", {}, "email", "tr") == fallback_message("stand", "email", "tr")


def test_offer_template_asks_to_buy_and_passes_the_gate():
    from agent.safety.gate import check_text
    close = {"tr": "satın al", "en": "buy"}  # the one-time buy question must be an explicit purchase question
    for lang in ("tr", "en"):
        for goal in ("offer", "investor"):
            m = fallback_message(goal, "email", lang)
            assert close[lang] in m.lower() and m.rstrip().endswith("?")
            assert check_text(m) is None


async def test_writer_prompt_requires_a_purchase_question_for_offers(adb_conn):
    c = FakeClient(WriterOut(text="Merhaba, {{price}}. Bilet satın almak ister misiniz?", abstain=False))
    await write_message(make_llm(adb_conn, c), "investor", "offer", {}, "email", "tr")
    sent = " ".join(m["content"] for m in c.calls[0]["input"])
    assert "purchase question" in sent


async def test_call_fallback_first_turn_is_templated_by_goal(adb_conn):
    down = lambda: make_llm(adb_conn, FakeClient(exc=RuntimeError("provider down")))  # noqa: E731
    offer = await call_step(down(), [], {"goal": "offer:investor"}, "en")
    assert "{{price}}" in offer.utterance and "buy" in offer.utterance and offer.propose == "quote"
    ask = await call_step(down(), [], {"goal": "ask:motivation"}, "tr")
    assert ask.utterance == fallback_message("motivation", "voice", "tr") and ask.propose == "none"
    for goal in ("follow_up:investor", "ask:weird", "", None):  # nothing sensible to say: no call (the loop writes)
        step = await call_step(down(), [], {"goal": goal}, "tr")
        assert step.utterance == fallback_message("human", "voice", "tr") and step.propose == "end"


async def test_call_fallback_never_proposes_confirm_and_later_turns_close(adb_conn):
    down = make_llm(adb_conn, FakeClient(exc=RuntimeError("provider down")))
    later = await call_step(down, [{"role": "agent", "text": "x"}, {"role": "lead", "text": "yes, I'm buying"}],
                            {"goal": "offer:investor"}, "en")
    assert later.propose == "end" and "{{price}}" not in later.utterance
    assert not re.search(r"\d", later.utterance)


@pytest.mark.parametrize("text", ["yes, I'm buying", "evet alıyorum", "Evet, alalım", "I'll buy it", "Sign me up",
                                  "Bileti alıyorum", "Yes please, I'll buy a ticket", "evet, bileti satın alıyorum.", "I'm buying!", "satın alıyorum"])
def test_keyword_strong_yes_needs_an_explicit_purchase_phrase(text):
    s = keyword_signal(text)
    assert (s.intent, s.intent_confidence) == ("yes", 0.9)


@pytest.mark.parametrize("text", [
    "evet",                                  # affirmative but no purchase phrase
    "ok sure",
    "I'm buying, but later",                 # hedge
    "yes, I'll buy it after the meeting",    # hedge (after)
    "bileti almıyorum",                      # negation (the phrase prefix still matches "bileti al")
    "I'll buy it? not",                      # negation and question
    "I'll buy it?",                          # question mark
    "satın alıyorum ne kadar?",              # question
    "yes but maybe I'll buy",                # mixed with maybe
    "evet ama alıyorum",                     # evet ama...
    "evet alıyorum, belki",                  # hedge after the phrase
    "STOP yes I'm buying",                   # opt-out wins
    "no, I'll buy it elsewhere",             # negation / no intent
    "I'll buy it, değil mi",                 # Turkish negation particle
])
def test_keyword_yes_stays_weak_unless_unambiguous(text):
    s = keyword_signal(text)
    assert s.intent_confidence == 0.6, (text, s)
    if text.startswith("STOP"):
        assert s.intent == "opt_out"


PROBED_REFUSALS = [  # review C1: each gave 0.9 and an approved confirm_order before the allow-list
    "I can't buy it.", "I cannot buy it.", "I couldn't buy it", "I wouldn't buy it", "I didn't buy it",
    "Sorry, I can't buy it right now.", "Yes, I'll take a look.", "Yes, I'll take a rain check.",
    "I'll buy it next month", "I'll buy it elsewhere, cheaper.", "I'll buy it from a competitor",
    "Leave me alone, I'll buy it myself.", "Nobody would buy it at that price.", "Why would I buy it.",
    "I'm buying nothing from you.", "Sign me up for the newsletter instead.", "I'm buying time",
    "Maalesef bileti alamam.", "Maalesef satın alamam.", "Bileti alamıyorum.", "satin alamiyorum",
    "Satın alamayacağım.", "Bileti almadım.", "Bileti alırsam size dönerim.", "Evet, alabilirim.",
    "Bileti almak isterdim.", "Bileti başka yerden alıyorum.", "Arkadaşım bileti alıyor.",
    "Bileti almayı reddediyorum.", "satın almaya gerek görmüyorum", "Bileti alanlar memnun mu",
]


@pytest.mark.parametrize("text", PROBED_REFUSALS)
def test_probed_refusals_never_give_a_strong_yes_and_the_gate_denies(text):
    from datetime import timedelta

    from tests.safety.test_gate import QUOTE_AT, confirm, ctx, rule
    from agent.config import Settings
    from agent.safety.gate import check
    s = keyword_signal(text)
    assert s.intent_confidence == 0.6, (text, s)
    a, inbound = confirm(text, intent=s.intent, conf=s.intent_confidence, received_at=QUOTE_AT + timedelta(minutes=5))
    assert rule(check(a, ctx(last_inbound=inbound), Settings(_env_file=None))) == "ORDER"


@pytest.mark.parametrize("text", ["Never call me again.", "Don't ever call me again", "Take me off your list.",
                                  "Leave me alone.", "Quit calling me", "Beni bir daha arama.",
                                  "Lütfen beni aramayı bırakın.", "Beni rahat bırakın.", "Numaramı silin."])
def test_more_opt_out_phrasings(text):
    assert keyword_signal(text).intent == "opt_out"


def test_call_handoff_template_is_safe_and_makes_no_promises():
    import re
    from agent.safety.gate import check_text
    for lang in ("tr", "en"):
        for ch in ("whatsapp", "email"):
            m = fallback_message("call_handoff", ch, lang)
            assert m != fallback_message("follow_up", ch, lang) and check_text(m) is None
            assert not re.search(r"\d|[$€₺%]|garanti|guarantee|\{\{price\}\}", m, re.I)
            assert not re.search(r"satın|buy|purchase|ticket|bilet", m, re.I)
            assert "?" not in m
            assert not re.search(r"ayarland|kesinle|confirmed|arranged|scheduled", m, re.I)


def test_call_handoff_follow_up_falls_back_to_the_handoff_template():
    from agent.llm.write import _fb
    for lang in ("tr", "en"):
        assert _fb("call_handoff", "follow_up", "whatsapp", lang) == fallback_message("call_handoff", "whatsapp", lang)
        assert _fb("investor", "follow_up", "whatsapp", lang) == fallback_message("follow_up", "whatsapp", lang)


def test_fallback_full_context():
    ctx = {"lead_id": "L1", "motivation": "tr_entry", "obstacle": "budget",
           "consent": {"voice": "ok", "whatsapp": "opted_out"}, "top_objection": "  Fiyat biraz\npahalı geldi ",
           "do_not_say": ["guaranteed", "100% refund"]}
    assert _fallback(ctx) == ("Motivasyon: Türkiye pazarına girmek\nEngel: bütçe\nİzinler: sesli ✓, WhatsApp ✗, e-posta ?\n"
                              "Son mesajı: “Fiyat biraz pahalı geldi”\nSöylenmeyecekler: guaranteed; 100% refund")


def test_fallback_unknown_value_passes_through_and_empty_cases():
    assert _fallback({"motivation": "vip"}) == "Motivasyon: vip"
    assert _fallback({"lead_id": "L1", "top_objection": "", "do_not_say": []}) == _EMPTY
    assert _fallback({}) == _EMPTY
    assert _fallback({"consent": {}}) == "İzinler: sesli ?, WhatsApp ?, e-posta ?"


def test_fallback_truncates_long_objection():
    out = _fallback({"top_objection": "x" * 300})
    assert out.endswith("…”")
    assert len(out.split("“")[1].rstrip("”").rstrip("…")) == 200
