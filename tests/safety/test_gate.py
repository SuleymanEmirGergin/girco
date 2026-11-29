import dataclasses
from datetime import datetime, timedelta
from decimal import Decimal

import pytest

from agent.config import Settings
from agent.contracts import ProposedAction, Quote
from agent.safety.gate import (
    ApprovedAction, Denial, GateContext, asks_price, check, check_text, fast_reply_target, fill_price, has_hedge,
    stop_scope,
)

cfg = Settings(_env_file=None)
QUOTE_AT = datetime(2026, 11, 28, 12, 0)


def quote(expires_day=10, lead_id="L1", price="299.00"):
    return Quote(quote_id="Q1", lead_id=lead_id, ticket_type="std", price=Decimal(price),
                 currency="TRY", expires_day=expires_day, raw={})


def ctx(**kw):
    base = dict(lead_status="engaged", owner="agent", consents={"whatsapp": "ok", "email": "ok", "voice": "ok"},
                touches=1, last_touch_day=1, close_asked=False, sim_day=5, order_exists=False,
                latest_quote=quote(), latest_quote_at=QUOTE_AT, last_inbound=None, kill_file_present=False)
    base.update(kw)
    return GateContext(**base)


def act(action_type="ask", channel="whatsapp", source="agent", text=None, decision_id=7):
    return ProposedAction(lead_id="L1", action_type=action_type, channel=channel, goal="budget",
                          ticket_type="std", source=source, text=text, decision_id=decision_id)


def confirm(text, intent="yes", conf=0.95, event_id="E1", received_at=QUOTE_AT + timedelta(minutes=5)):
    return act("confirm_order", channel=None), dict(event_id=event_id, intent=intent, intent_confidence=conf, text=text,
                                                    received_at=received_at)


def check_confirm(text, intent="yes", conf=0.95, received_at=QUOTE_AT + timedelta(minutes=5), **kw):
    a, inbound = confirm(text, intent, conf, received_at=received_at)
    return check(a, ctx(last_inbound=inbound, **kw), cfg)


def rule(result):
    assert isinstance(result, Denial), result
    return result.rule


def test_clean_ask_approved_with_idem_key():
    r = check(act(), ctx(), cfg)
    assert isinstance(r, ApprovedAction)
    assert r.lead_id == "L1" and r.action_type == "ask" and r.decision_id == 7
    import hashlib
    assert r.idem_key == hashlib.sha256(b"L1|ask|7").hexdigest()


def test_kill_file_blocks_everything():
    assert rule(check(act(), ctx(kill_file_present=True), cfg)) == "KILL"
    assert rule(check(act(source="human", action_type="human_message"), ctx(kill_file_present=True), cfg)) == "KILL"


@pytest.mark.parametrize("status", ["opted_out", "refused", "won", "frozen"])
def test_closed_lead_states_denied(status):
    assert rule(check(act(), ctx(lead_status=status), cfg)) == "LEAD_STATE"


def test_opted_out_channel_denied():
    assert rule(check(act(channel="email"), ctx(consents={"email": "opted_out", "whatsapp": "ok"}), cfg)) == "CONSENT"


@pytest.mark.parametrize("consents", [{"whatsapp": "unknown"}, {}, {"whatsapp": "weird"}])
def test_unknown_or_missing_consent_denied(consents):
    assert rule(check(act(), ctx(consents=consents), cfg)) == "CONSENT"


def test_message_without_channel_denied():
    assert rule(check(act(channel=None), ctx(), cfg)) == "CONSENT"


def test_human_message_to_opted_out_denied():
    a = act("human_message", channel="whatsapp", source="human", text="Merhaba")
    c = ctx(owner="human", consents={"whatsapp": "opted_out", "email": "ok"})
    assert rule(check(a, c, cfg)) == "CONSENT"
    assert rule(check(a, ctx(owner="human", lead_status="opted_out"), cfg)) == "LEAD_STATE"


def test_human_message_on_human_owned_lead_approved():
    a = act("human_message", source="human", text="Merhaba, sorunuz var mı?")
    assert isinstance(check(a, ctx(owner="human"), cfg), ApprovedAction)


def test_human_message_text_is_checked():
    a = act("human_message", source="human", text="Size %100 garanti veriyoruz")
    assert rule(check(a, ctx(owner="human"), cfg)) == "TEXT"


def test_agent_action_on_human_owned_lead_denied():
    assert rule(check(act(), ctx(owner="human"), cfg)) == "LEAD_STATE"


def test_touch_cap_denied():
    assert rule(check(act(), ctx(touches=cfg.MAX_TOUCHES), cfg)) == "TOUCH_CAP"
    assert isinstance(check(act(), ctx(touches=cfg.MAX_TOUCHES - 1), cfg), ApprovedAction)


def test_min_gap_denied():
    c = ctx(last_touch_day=4, sim_day=4 + cfg.MIN_GAP_DAYS - 1)
    assert rule(check(act(), c, cfg)) == "MIN_GAP"
    assert isinstance(check(act(), ctx(last_touch_day=4, sim_day=4 + cfg.MIN_GAP_DAYS), cfg), ApprovedAction)
    assert isinstance(check(act(), ctx(last_touch_day=None), cfg), ApprovedAction)


def test_second_offer_denied_after_close_asked():
    assert isinstance(check(act("offer"), ctx(close_asked=False), cfg), ApprovedAction)
    assert rule(check(act("offer"), ctx(close_asked=True), cfg)) == "BUY_ASK_ONCE"
    assert isinstance(check(act("follow_up"), ctx(close_asked=True), cfg), ApprovedAction)


def test_confirm_requires_yes_event():
    a, _ = confirm("Evet")
    assert rule(check(a, ctx(last_inbound=None), cfg)) == "ORDER"
    assert rule(check_confirm("Evet", intent="maybe")) == "ORDER"
    assert rule(check_confirm("Evet", conf=cfg.YES_MIN_CONFIDENCE - 0.01)) == "ORDER"
    a, inbound = confirm("Evet", event_id=None)
    assert rule(check(a, ctx(last_inbound=inbound), cfg)) == "ORDER"


def test_confirm_denied_on_hedged_yes():
    for text in ["Evet ama önce ekibe sorayım", "yes but next year", "evet, düşüneyim",
                 "EVET AMA SONRA", "Yes, maybe", "evet sanirim", "Evet, henüz değil", "yes, I don't know",
                 "Evet, sonra konuşalım", "evet seneye", "yes if the price drops", "yes, after I check with my boss",
                 "evet ekibe soracağım", "Evet ama yarın", "yes, kidding", "evet, şaka", "Evet, almıyorum",
                 "yes tomorrow", "yes next year", "evet, eğer indirim olursa",
                 "Evet, önce ekiple konuşayım", "Yes, wait", "Yes, let me talk to my team first", "Evet şakaydı",
                 "Evet, almam", "Yes, hold on", "yes, let me discuss", "Evet, sorun yok ama yarın",
                 "sorun yok, almıyorum", "Evet bekle"]:
        assert rule(check_confirm(text)) == "ORDER", text


def test_affirmative_phrases_are_not_hedges():
    for text in ["Evet, sorun yok", "Evet, itirazım yok", "Yes, no problem", "Yes, why not", "Evet, neden olmasın",
                 "yes, no worries", "Evet, problem yok"]:
        assert isinstance(check_confirm(text), ApprovedAction), text


def test_yes_and_quote_times_must_be_comparable_datetimes():
    from datetime import timezone
    later = QUOTE_AT + timedelta(minutes=5)
    assert rule(check_confirm("Evet", received_at=later.isoformat())) == "ORDER"  # a string, not a datetime
    assert rule(check_confirm("Evet", received_at=later.replace(tzinfo=timezone.utc))) == "ORDER"  # aware vs naive
    aware = dict(latest_quote_at=QUOTE_AT.replace(tzinfo=timezone.utc))
    assert isinstance(check_confirm("Evet", received_at=later.replace(tzinfo=timezone.utc), **aware), ApprovedAction)


def test_confirm_denied_without_quote():
    assert rule(check_confirm("Evet", latest_quote=None)) == "ORDER"
    assert rule(check_confirm("Evet", latest_quote=quote(lead_id="OTHER"))) == "ORDER"


def test_confirm_denied_on_expired_quote():
    assert rule(check_confirm("Evet", sim_day=11, latest_quote=quote(expires_day=10))) == "ORDER"
    assert isinstance(check_confirm("Evet", sim_day=10, latest_quote=quote(expires_day=10)), ApprovedAction)
    assert rule(check_confirm("Evet", latest_quote=quote(expires_day=None))) == "ORDER"  # no expiry: block


def test_confirm_denied_when_yes_is_not_newer_than_quote():
    assert rule(check_confirm("Evet", received_at=QUOTE_AT - timedelta(minutes=1))) == "ORDER"
    assert rule(check_confirm("Evet", received_at=QUOTE_AT)) == "ORDER"
    assert rule(check_confirm("Evet", received_at=None)) == "ORDER"
    assert rule(check_confirm("Evet", latest_quote_at=None)) == "ORDER"


def test_confirm_denied_when_order_exists():
    assert rule(check_confirm("Evet", order_exists=True)) == "ORDER"


def test_confirm_approved_on_clean_yes():
    for text in ["Evet, alıyorum!", "Yes, let's do it", "Tamam evet", "Evet, amacım bu zaten"]:
        r = check_confirm(text)
        assert isinstance(r, ApprovedAction), text
        assert r.quote is not None and r.quote.quote_id == "Q1"
        assert r.yes_event_id == "E1"


def test_approved_quote_is_a_private_copy():
    c = ctx(last_inbound=confirm("Evet")[1])
    r = check(confirm("Evet")[0], c, cfg)
    c.latest_quote.price = Decimal("1.00")
    c.latest_quote.raw["x"] = 1
    assert r.quote.price == Decimal("299.00") and dict(r.quote.raw) == {}
    with pytest.raises(Exception):  # frozen model
        r.quote.price = Decimal("1.00")
    with pytest.raises(TypeError):  # read-only raw
        r.quote.raw["x"] = 1
    assert r.quote.model_dump(mode="json")["raw"] == {}


def test_call_must_use_voice():
    assert rule(check(act("call", channel="whatsapp"), ctx(), cfg)) == "CONSENT"
    voice_out = ctx(consents={"voice": "opted_out", "whatsapp": "ok"})
    assert rule(check(act("call", channel="voice"), voice_out, cfg)) == "CONSENT"
    r = check(act("call", channel="voice"), ctx(), cfg)
    assert isinstance(r, ApprovedAction) and r.call_id is None


def test_call_continuation_skips_touch_cap_and_gap_only():
    busy = dict(touches=cfg.MAX_TOUCHES, last_touch_day=5, sim_day=5, active_call_id="C1")
    r = check(act("call", channel="voice"), ctx(**busy), cfg)
    assert isinstance(r, ApprovedAction) and r.call_id == "C1"
    assert rule(check(act("call", channel="voice"), ctx(**{**busy, "active_call_id": None}), cfg)) == "TOUCH_CAP"
    assert rule(check(act("call", channel="voice"), ctx(**busy, kill_file_present=True), cfg)) == "KILL"
    assert rule(check(act("call", channel="voice"), ctx(**busy, lead_status="opted_out"), cfg)) == "LEAD_STATE"
    assert rule(check(act("call", channel="voice"), ctx(**busy, consents={"voice": "opted_out"}), cfg)) == "CONSENT"
    assert rule(check(act("call", channel="voice", text="Size %100 garanti"), ctx(**busy), cfg)) == "TEXT"
    # an offer during a call is still a new contact
    assert rule(check(act("offer", channel="voice"), ctx(**busy), cfg)) == "TOUCH_CAP"


def test_confirm_not_blocked_by_touch_cap_or_gap():
    # confirming is not a contact: it answers the lead's own yes
    assert isinstance(check_confirm("Evet", touches=cfg.MAX_TOUCHES, last_touch_day=5, sim_day=5), ApprovedAction)


def test_wait_and_missing_decision_id_denied():
    assert rule(check(act("wait"), ctx(), cfg)) == "WAIT"
    assert rule(check(act(decision_id=None), ctx(), cfg)) == "DECISION"


def test_rules_checked_in_order():
    # every rule violated at once, then fixed one by one: the reported rule walks the list in order
    a, inbound = act("offer", channel="whatsapp"), None
    c = dict(kill_file_present=True, lead_status="refused", consents={"whatsapp": "opted_out"},
             touches=cfg.MAX_TOUCHES, last_touch_day=5, sim_day=5, close_asked=True)
    fixes = [("KILL", dict(kill_file_present=False)), ("LEAD_STATE", dict(lead_status="engaged")),
             ("CONSENT", dict(consents={"whatsapp": "ok"})), ("TOUCH_CAP", dict(touches=0)),
             ("MIN_GAP", dict(last_touch_day=None)), ("BUY_ASK_ONCE", dict(close_asked=False))]
    for expected, fix in fixes:
        assert rule(check(a, ctx(**c), cfg)) == expected
        c.update(fix)
    assert isinstance(check(a, ctx(**c), cfg), ApprovedAction)


def test_order_rule_after_lead_rules():
    assert rule(check_confirm("Evet ama", lead_status="won", order_exists=True)) == "LEAD_STATE"
    assert rule(check_confirm("Evet ama", kill_file_present=True)) == "KILL"


def test_has_hedge_word_boundaries():
    assert not has_hedge("Evet, amacım bu")      # "ama" only as a word
    assert not has_hedge("yes, notebook ready")  # "not" only as a word
    assert has_hedge("No.")
    assert has_hedge("emin degilim")             # ASCII-typed Turkish
    assert has_hedge("HAYIR")                    # Turkish dotless I uppercase


def test_check_text_rejects_raw_price_and_percent():
    assert check_text("Bilet sadece 299$") is not None
    assert check_text("%20 indirim var") is not None
    assert check_text("Bilet fiyatı {{price}}") is None
    for t in ["$299", "299 TL", "299TL'ye", "€ 50", "50 euro", "20 dolar", "100 lira", "USD 40",
              "30 GBP", "₺150", "yüzde 20 indirim", "20 % off", "12,5%"]:
        assert check_text(t) is not None, t
    assert check_text("Etkinlik 12 Aralık'ta, 3 gün sürüyor") is None


def test_check_text_rejects_spelled_out_amounts():
    for t in ["fifty dollars", "elli dolar", "yüzde yirmi", "twenty percent", "Yüzde on indirim", "% elli",
              "two hundred euros", "iki yüz liraya", "yarım dolar", "fifty-five USD", "TL yirmi", "ten %",
              "ELLİ DOLAR", "Bin TL", "299 TRY", "299 Türk lirası", "elli Türk lirası", "50 US dollars",
              "fifty US dollars", "USD: fifty", "USD - 50", "euro, only fifty", "fiyat dolar olarak: elli"]:
        assert check_text(t) is not None, t
    for t in ["TRY 299", "299 bucks", "fifty bucks", "on dolar", "bir euro", "yüzde on", "USD fifty", "₺ 299", "299₺",
              "50 euroya", "50 euroluk bilet", "50 eurodan", "50 avroya", "elli avro"]:
        assert check_text(t) is not None, t
    for t in ["Etkinlik iki gün sürüyor", "One of our speakers", "Bir dakikanızı alabilir miyim?",
              "Fiyat için {{price}} yeterli, on dakikada hallederiz", "3 European founders",
              "pricing in euro based on demand", "Euro bölgesinde bir etkinlik", "Try one of our workshops"]:
        assert check_text(t) is None, t


def test_check_text_rejects_guarantee_phrases():
    for t in ["Yatırım garantili", "We guarantee results", "söz veriyoruz", "I promise", "kesin yatırım",
              "yatırım alacaksınız", "You will get funded", "Soz veriyoruz", "GARANTİ", "soz  veriyoruz",
              "you will\nget funded", "kesin\t yatırım", "guar​antee", "ga﻿ranti", "pro‍mise",
              "guar⁠antee", "garan⁣ti"]:
        d = check_text(t)
        assert d is not None, t
    assert check_text("Merhaba, etkinlikte görüşmek isteriz") is None


def test_fill_price():
    assert fill_price("Fiyat {{price}}", quote()) == "Fiyat 299.00 TRY"
    assert fill_price("Fiyat {{price}}", quote().model_copy(update={"price": Decimal("450")})) == "Fiyat 450.00 TRY"
    assert fill_price("Fiyat yok", None) == "Fiyat yok"
    with pytest.raises(ValueError):
        fill_price("Fiyat {{price}}", None)


def test_approved_action_cannot_be_built_outside_gate():
    approved = check(act(), ctx(), cfg)
    fields = {f.name: getattr(approved, f.name) for f in dataclasses.fields(approved)}
    with pytest.raises(TypeError):
        ApprovedAction(**fields)
    with pytest.raises(TypeError):
        ApprovedAction(token=object(), **fields)
    with pytest.raises(dataclasses.FrozenInstanceError):
        approved.text = "changed"
    with pytest.raises((TypeError, ValueError)):
        dataclasses.replace(approved, text="changed")


@pytest.mark.parametrize("text", [  # defence in depth for an LLM yes: modal/past/conditional negation and deflection
    "Yes, but I can't buy it", "I cannot buy it", "I couldn't", "I wouldn't buy it", "I didn't buy it",
    "yes, I shouldn't", "Nobody would buy it", "I'm buying nothing", "I'll buy it elsewhere", "Sign me up instead",
    "Yes, next month", "yes next week", "Maalesef bileti alamam", "Bileti alamıyorum", "satin alamiyorum",
    "Satın alamayacağım", "Bileti almadım", "Bileti alırsam dönerim", "Evet, alabilirim", "Almak isterdim",
    "Başka yerden alıyorum", "gerek görmüyorum",
])
def test_confirm_denied_on_negated_or_deflected_yes(text):
    assert rule(check_confirm(text)) == "ORDER", text


def handoff(goal="call_handoff", channel="whatsapp", text=None):
    return ProposedAction(lead_id="L1", action_type="follow_up", channel=channel, goal=goal, ticket_type=None,
                          source="agent", text=text, decision_id=8)


AFTER_CALL = dict(last_touch_type="call", last_touch_day=5, sim_day=5)


def test_call_handoff_skips_min_gap_same_day_after_a_call():
    assert isinstance(check(handoff(), ctx(**AFTER_CALL), cfg), ApprovedAction)


def test_call_handoff_exception_is_that_narrow():
    assert rule(check(handoff(), ctx(**{**AFTER_CALL, "last_touch_type": "follow_up"}), cfg)) == "MIN_GAP"  # 2nd
    assert rule(check(handoff(goal="budget"), ctx(**AFTER_CALL), cfg)) == "MIN_GAP"
    assert rule(check(handoff(), ctx(last_touch_type="call", last_touch_day=4, sim_day=5), cfg)) == "MIN_GAP"
    assert rule(check(handoff(), ctx(**{**AFTER_CALL, "last_touch_type": None}), cfg)) == "MIN_GAP"
    assert rule(check(handoff(), ctx(**{**AFTER_CALL, "last_touch_type": "human_message"}), cfg)) == "MIN_GAP"
    # an ordinary follow_up or ask the same day as a call is still too soon
    assert rule(check(act("follow_up"), ctx(**AFTER_CALL), cfg)) == "MIN_GAP"
    assert rule(check(act("ask"), ctx(**AFTER_CALL), cfg)) == "MIN_GAP"
    offer = ProposedAction(**{**handoff().model_dump(), "action_type": "offer"})
    assert rule(check(offer, ctx(**AFTER_CALL), cfg)) == "MIN_GAP"


def test_call_handoff_keeps_every_other_rule():
    assert rule(check(handoff(channel="email"), ctx(**AFTER_CALL, consents={"email": "opted_out"}), cfg)) == "CONSENT"
    assert rule(check(handoff(), ctx(**AFTER_CALL, touches=cfg.MAX_TOUCHES), cfg)) == "TOUCH_CAP"
    assert rule(check(handoff(), ctx(**AFTER_CALL, lead_status="opted_out"), cfg)) == "LEAD_STATE"
    assert rule(check(handoff(), ctx(**AFTER_CALL, kill_file_present=True), cfg)) == "KILL"
    assert rule(check(handoff(text="Your meeting is confirmed."), ctx(**AFTER_CALL), cfg)) == "TEXT"


@pytest.mark.parametrize("text", ["Görüşmeniz ayarlandı.", "Görüşmeniz kesinleşti!", "Toplantınız onaylandı",
                                  "Your meeting is confirmed.", "The meeting is arranged", "meeting is scheduled",
                                  "A meeting has been arranged for you", "Toplantınız ayarlandı",
                                  "Your meeting has been confirmed"])
def test_meeting_claims_denied(text):
    assert check_text(text).rule == "TEXT"


FAST_CFG = cfg.model_copy(update={"FAST_REPLY": True})


def fast(channel="whatsapp", text="Etkinlik iki gün sürüyor, ayrıntıları ekte bulabilirsiniz."):
    return ProposedAction(lead_id="L1", action_type="follow_up", channel=channel, goal="fast_reply", ticket_type=None,
                          source="agent", text=text, decision_id=9)


def reply_to(**kw):
    return {**dict(message_id=1, channel="whatsapp", intent="question", text="Etkinlik nerede?", answered=False), **kw}


IN_GAP = dict(last_touch_day=5, sim_day=5)


def test_fast_reply_skips_min_gap_for_an_unanswered_question():
    assert isinstance(check(fast(), ctx(**IN_GAP, reply_to=reply_to()), FAST_CFG), ApprovedAction)
    priced = fast(text="Bilet fiyatı {{price}}, son gün bugün.")
    assert isinstance(check(priced, ctx(**IN_GAP, reply_to=reply_to(), latest_quote=quote(expires_day=5)), FAST_CFG),
                      ApprovedAction)
    # not an offer: a lead already asked to buy may still get an answer
    assert isinstance(check(fast(), ctx(**IN_GAP, reply_to=reply_to(), close_asked=True), FAST_CFG), ApprovedAction)


def test_fast_reply_keeps_every_other_rule():
    c = dict(**IN_GAP, reply_to=reply_to(channel="email"))
    assert rule(check(fast("email"), ctx(**c, consents={"email": "opted_out"}), FAST_CFG)) == "CONSENT"
    assert rule(check(fast(), ctx(**IN_GAP, reply_to=reply_to(), touches=cfg.MAX_TOUCHES), FAST_CFG)) == "TOUCH_CAP"
    assert rule(check(fast(), ctx(**IN_GAP, reply_to=reply_to(), kill_file_present=True), FAST_CFG)) == "KILL"
    assert rule(check(fast(), ctx(**IN_GAP, reply_to=reply_to(), lead_status="won"), FAST_CFG)) == "LEAD_STATE"
    banned = fast(text="Size yatırım garantisi veriyoruz.")
    assert rule(check(banned, ctx(**IN_GAP, reply_to=reply_to()), FAST_CFG)) == "TEXT"


def test_fast_reply_offer_is_not_a_fast_reply():
    offer = ProposedAction(**{**fast().model_dump(), "action_type": "offer"})
    assert rule(check(offer, ctx(**IN_GAP, reply_to=reply_to()), FAST_CFG)) == "MIN_GAP"
    assert rule(check(offer, ctx(reply_to=reply_to(), close_asked=True), FAST_CFG)) == "BUY_ASK_ONCE"


def test_fast_reply_carries_no_question():
    c = ctx(**IN_GAP, reply_to=reply_to())
    assert rule(check(fast(text="Bileti almak ister misiniz?"), c, FAST_CFG)) == "BUY_ASK_ONCE"
    assert rule(check(fast(text="Bileti almak ister misiniz？"), c, FAST_CFG)) == "BUY_ASK_ONCE"  # full-width
    assert rule(check(fast(text="Do you want a ticket؟"), c, FAST_CFG)) == "BUY_ASK_ONCE"  # Arabic
    assert rule(check(fast(text=None), c, FAST_CFG)) == "TEXT"


def test_fast_reply_keeps_one_touch_for_the_offer():
    last = cfg.MAX_TOUCHES - 1
    assert rule(check(fast(), ctx(**IN_GAP, reply_to=reply_to(), touches=last), FAST_CFG)) == "MIN_GAP"
    assert rule(check(fast(), ctx(reply_to=reply_to(), touches=last), FAST_CFG)) == "FAST_REPLY"
    assert isinstance(check(fast(), ctx(**IN_GAP, reply_to=reply_to(), touches=last - 1), FAST_CFG), ApprovedAction)
    # the offer was made: the last touch may answer
    assert isinstance(check(fast(), ctx(**IN_GAP, reply_to=reply_to(), touches=last, close_asked=True), FAST_CFG),
                      ApprovedAction)


def test_fast_reply_once_per_message():
    answered = reply_to(answered=True)
    assert rule(check(fast(), ctx(**IN_GAP, reply_to=answered), FAST_CFG)) == "MIN_GAP"
    assert rule(check(fast(), ctx(reply_to=answered), FAST_CFG)) == "FAST_REPLY"  # outside the gap: still no


def test_fast_reply_flag_off_is_the_old_gap():
    assert rule(check(fast(), ctx(**IN_GAP, reply_to=reply_to()), cfg)) == "MIN_GAP"
    assert rule(check(fast(), ctx(reply_to=reply_to()), cfg)) == "FAST_REPLY"
    # an ordinary follow_up is unchanged by the flag
    assert rule(check(act("follow_up"), ctx(**IN_GAP, reply_to=reply_to()), FAST_CFG)) == "MIN_GAP"


@pytest.mark.parametrize("channel,target", [
    ("email", reply_to()),                        # another channel than the message
    ("whatsapp", reply_to(intent="yes")),
    ("whatsapp", reply_to(intent="no")),
    ("whatsapp", reply_to(intent="opt_out")),
    ("whatsapp", None),
    ("voice", reply_to(channel="voice")),         # calls are not fast-reply channels
])
def test_fast_reply_denied_without_a_matching_target(channel, target):
    assert rule(check(fast(channel), ctx(**IN_GAP, reply_to=target), FAST_CFG)) == "MIN_GAP"


@pytest.mark.parametrize("q", [None, quote(expires_day=4), quote(expires_day=None)])
def test_fast_reply_price_placeholder_needs_a_valid_quote(q):
    c = ctx(**IN_GAP, reply_to=reply_to(), latest_quote=q)
    assert rule(check(fast(text="Bilet fiyatı {{price}}."), c, FAST_CFG)) == "TEXT"


@pytest.mark.parametrize("text,expected", [
    ("The ticket price feels a bit high", True), ("Fiyatı net bir rakamla söyler misiniz?", True),
    ("indirim var mı", True), ("Bilet ücreti nedir", True), ("Ne kadar tutuyor", True), ("kac para", True),
    ("Biraz pahalı geldi", True), ("İndirimi var mı", True), ("fiyatını öğrenebilir miyim", True),
    ("Daha uygun bir seçenek", True), ("How much is it", True), ("any discounts", True),
    ("What does it cost", True), ("too EXPENSIVE", True), ("is there a cheaper one", True), ("pricing?", True),
    ("Ne kadar ödeyeceğim", True), ("Bilet ne kadar tutar", True), ("How much does it cost", True),
    ("how much for two", True), ("Is it cheap", True), ("What are the prices", True),
    ("Toplantı ne zaman?", False), ("Teşekkürler, görüşürüz", False), ("Where is the venue", False), ("", False),
    ("Etkinlik ne kadar sürüyor?", False), ("Ne kadar uzakta?", False), ("Ücretsiz otopark var mı?", False),
    ("Is there a costume contest?", False), ("How much time do I need?", False), ("Priceless experience", False),
    ("Konuşmacı rakamları", False),
])
def test_asks_price(text, expected):
    assert asks_price(text) is expected


@pytest.mark.parametrize("r,expected", [
    (reply_to(), True),
    (reply_to(channel="email"), True),
    (reply_to(intent="maybe", text="Hangi gün?"), True),
    (reply_to(intent="other", text="The ticket price feels a bit high"), True),
    (reply_to(intent="maybe", text="Hangi gün？"), True),
    (reply_to(intent="maybe", text="Emin değilim"), False),
    (reply_to(intent="other", text=None), False),
    (reply_to(intent="yes", text="Fiyatı ne?"), False),
    (reply_to(answered=True), False),
    (reply_to(channel="voice"), False),
    (None, False),
])
def test_fast_reply_target(r, expected):
    assert fast_reply_target(r) is expected



BUDGET_CFG = FAST_CFG.model_copy(update={"BUDGET_TIER": True})
BUDGET_TEXT = "Bütçem yaklaşık $450"
PRICED = "Bu seçenek bütçenize uyuyor, güncel fiyatı {{price}}."


@pytest.mark.parametrize("r,expected", [
    (reply_to(intent="other", text=BUDGET_TEXT), True),
    (reply_to(intent="maybe", text=BUDGET_TEXT), True),
    (reply_to(intent="question", text=BUDGET_TEXT), True),
    (reply_to(intent="no", text=BUDGET_TEXT), False),
    (reply_to(intent="yes", text=BUDGET_TEXT), False),
    (reply_to(intent="other", text=BUDGET_TEXT, answered=True), False),
    (reply_to(intent="other", text=BUDGET_TEXT, channel="voice"), False),
    (reply_to(intent="other", text="Bütçem kısıtlı"), False),  # no amount
])
def test_fast_reply_target_budget(r, expected):
    assert fast_reply_target(r, budget=True) is expected
    if r["intent"] != "question":
        assert fast_reply_target(r) is False  # the flag off: a budget sentence alone is no target


def test_budget_tier_quote_within_budget_approved():
    c = ctx(**IN_GAP, reply_to=reply_to(intent="other", text=BUDGET_TEXT), latest_quote=quote(price="289.00"))
    assert isinstance(check(fast(text=PRICED), c, BUDGET_CFG), ApprovedAction)
    # the budget sentence itself skips MIN_GAP only with the flag on
    assert isinstance(check(fast(), ctx(**IN_GAP, reply_to=reply_to(intent="other", text=BUDGET_TEXT)), BUDGET_CFG),
                      ApprovedAction)
    assert rule(check(fast(), ctx(**IN_GAP, reply_to=reply_to(intent="other", text=BUDGET_TEXT)), FAST_CFG)) == "MIN_GAP"


def test_budget_tier_quote_above_budget_denied():
    c = ctx(**IN_GAP, reply_to=reply_to(intent="other", text=BUDGET_TEXT), latest_quote=quote(price="549.00"))
    d = check(fast(text=PRICED), c, BUDGET_CFG)
    assert rule(d) == "FAST_REPLY" and d.reason == "quote price above the stated budget"
    # the price-question branch too
    asked = ctx(**IN_GAP, reply_to=reply_to(text="Fiyatı ne kadar, bütçem $450?"), latest_quote=quote(price="549.00"))
    assert rule(check(fast(text="Bilet fiyatı {{price}}."), asked, BUDGET_CFG)) == "FAST_REPLY"
    # no placeholder: nothing to compare
    assert isinstance(check(fast(), c, BUDGET_CFG), ApprovedAction)
    # the flag off: the old result
    old = ctx(**IN_GAP, reply_to=reply_to(text="Fiyatı ne kadar, bütçem $450?"), latest_quote=quote(price="549.00"))
    assert isinstance(check(fast(text="Bilet fiyatı {{price}}."), old, FAST_CFG), ApprovedAction)


def test_budget_tier_reply_still_carries_no_question():
    c = ctx(**IN_GAP, reply_to=reply_to(intent="other", text=BUDGET_TEXT), latest_quote=quote(price="289.00"))
    assert rule(check(fast(text="Fiyatı {{price}}, ister misiniz?"), c, BUDGET_CFG)) == "BUY_ASK_ONCE"


@pytest.mark.parametrize("text,price,ok", [
    ("bütçem yaklaşık $450", "289", True), ("bütçem yaklaşık $450", "549", False),
    ("~$180", "169", True), ("~$180", "231.2", False),
    ("~$260", "231.2", True), ("~$260", "289", False),
    ("~$100", "89", True), ("~$100", "169", False),
    ("~$260", "260", True),  # equal fits
])
def test_budget_tier_live_amounts(text, price, ok):
    c = ctx(**IN_GAP, reply_to=reply_to(intent="other", text=text), latest_quote=quote(price=price))
    assert isinstance(check(fast(text=PRICED), c, BUDGET_CFG), ApprovedAction) is ok

async def test_gate_context_last_touch_type(adb_conn):
    from agent.db import gate_context
    await adb_conn.execute("insert into leads (lead_id) values ('L1')")
    assert (await gate_context(adb_conn, "L1", 5, False)).last_touch_type is None

    async def decide(action_type, status):
        await adb_conn.execute("insert into decisions (lead_id, sim_day, action_type, status) values ('L1', 5, %s, %s)",
                               (action_type, status))
    await decide("call", "done")
    await decide("confirm_order", "done")  # not a touch
    await decide("follow_up", "denied")   # never sent
    await decide("wait", "done")
    assert (await gate_context(adb_conn, "L1", 5, False)).last_touch_type == "call"
    await decide("follow_up", "done")
    assert (await gate_context(adb_conn, "L1", 5, False)).last_touch_type == "follow_up"


# design 2026-11-29 daha-cok-satis: TRUST_NUDGE and BUDGET_WINBACK
from agent.safety.gate import has_urgency, nudge_target, winback_target  # noqa: E402

NUDGE_CFG = cfg.model_copy(update={"TRUST_NUDGE": True})
WINBACK_CFG = cfg.model_copy(update={"BUDGET_WINBACK": True})
BOTH_CFG = cfg.model_copy(update={"TRUST_NUDGE": True, "BUDGET_WINBACK": True})
TRUST_TEXT = "garanti olmadığını açıkça belirtmeniz güven verdi."
SOFT_NO = "şimdilik almayı düşünmüyorum"
NUDGE_TEXT = "Güzel sözleriniz için teşekkür ederiz. Geçerli bilet fiyatı {{price}}. Almak isterseniz 'evet' yazın."
WINBACK_TEXT = "Kararınıza saygı duyuyoruz. Bütçenize uyan bir seçenek var, güncel fiyatı {{price}}."


def once(goal="trust_nudge", text=None, channel="whatsapp", action_type="follow_up", source="agent"):
    text = text if text is not None else (NUDGE_TEXT if goal == "trust_nudge" else WINBACK_TEXT)
    return ProposedAction(lead_id="L1", action_type=action_type, channel=channel, goal=goal, ticket_type=None,
                          source=source, text=text, decision_id=10)


def nudge_ctx(**kw):
    return ctx(**{**dict(IN_GAP, lead_status="offered", close_asked=True,
                         reply_to=reply_to(intent="other", text=TRUST_TEXT)), **kw})


def winback_ctx(**kw):
    return ctx(**{**dict(lead_status="refused", close_asked=True, budget_usd=450.0, latest_quote=quote(price="289.00"),
                         reply_to=reply_to(intent="no", text=SOFT_NO)), **kw})


@pytest.mark.parametrize("r,expected", [
    (reply_to(intent="other", text=TRUST_TEXT), True),
    (reply_to(intent="maybe", text=TRUST_TEXT, channel="email"), True),
    (reply_to(intent="other", text="Teşekkürler, içim rahatladı."), True),
    (reply_to(intent="other", text="Sağ olun, dürüstlüğünüzü takdir ettim"), True),
    (reply_to(intent="other", text="Thanks, that is good to know"), True),
    (reply_to(intent="other", text="I appreciate the honesty, very reassuring"), True),
    (reply_to(intent="other", text="Memnun oldum, sevindim"), True),
    (reply_to(intent="other", text="Güven verdi, peki ne zaman?"), False),     # a question
    (reply_to(intent="other", text="Teşekkürler ama düşüneceğim"), False),     # hedge
    (reply_to(intent="other", text="Thanks, but not for me"), False),
    (reply_to(intent="other", text="Teşekkürler, biraz pahalı geldi"), False),  # price
    (reply_to(intent="other", text="Thanks, my budget is $300"), False),       # budget
    (reply_to(intent="other", text="Tamam, anlaşıldı"), False),                # no positive word
    (reply_to(intent="other", text="Güvensiz geldi"), False),
    (reply_to(intent="other", text="Thanks, the Founder Pass sounds good"), True),  # a tier name is not "I'll pass"
    (reply_to(intent="other", text="Honestly, this is spam."), False),           # negative or opt-out despite thanks
    (reply_to(intent="other", text="Honestly I am disappointed."), False),
    (reply_to(intent="other", text="Thanks, I'll pass."), False),
    (reply_to(intent="other", text="Thanks, please stop messaging me."), False),
    (reply_to(intent="other", text="Thanks. Unsubscribe."), False),
    (reply_to(intent="other", text="Teşekkür ederim, bu kadar yeter."), False),
    (reply_to(intent="other", text="Teşekkürler, beni listeden çıkarın."), False),
    (reply_to(intent="yes", text=TRUST_TEXT), False),                          # intent mismatch
    (reply_to(intent="question", text=TRUST_TEXT), False),
    (reply_to(intent="no", text=TRUST_TEXT), False),
    (reply_to(intent="other", text=TRUST_TEXT, answered=True), False),
    (reply_to(intent="other", text=TRUST_TEXT, channel="voice"), False),
    (reply_to(intent="other", text=None), False),
    (None, False),
])
def test_nudge_target(r, expected):
    assert nudge_target(r) is expected


@pytest.mark.parametrize("r,expected", [
    (reply_to(intent="no", text=SOFT_NO), True),
    (reply_to(intent="no", text="Şu an için karar vermeyeceğim"), True),
    (reply_to(intent="no", text="Bu aşamada bütçemi aşıyor"), True),
    (reply_to(intent="no", text="Henüz değil, biraz pahalı", channel="email"), True),
    (reply_to(intent="no", text="Not right now, too expensive for my budget"), True),
    (reply_to(intent="no", text="Not now, thanks"), True),                   # "no" is a whole word only
    (reply_to(intent="no", text="Nothing for me at the moment"), True),
    (reply_to(intent="no", text="Hayır, şimdilik istemiyorum"), False),      # hard
    (reply_to(intent="no", text="Not interested for now"), False),
    (reply_to(intent="no", text="No thanks, not right now"), False),
    (reply_to(intent="no", text="Şimdilik ilgilenmiyorum"), False),
    (reply_to(intent="no", text="Bütçem yok, bir daha yazmayın"), False),     # opt-out words
    (reply_to(intent="no", text="Şu an aramayın lütfen"), False),
    (reply_to(intent="no", text="Şimdilik rahatsız etmeyin"), False),
    (reply_to(intent="no", text="Stop, not now"), False),
    (reply_to(intent="no", text="Unsubscribe me for now"), False),
    (reply_to(intent="no", text="Başka yerden aldım zaten, şimdilik gerek yok"), False),
    (reply_to(intent="no", text="Teşekkürler, almayacağım"), False),          # no soft word
    (reply_to(intent="no", text="Bütçemiz yetmiyor, ilgilenmiyoruz."), False),  # hard, opt-out or bought elsewhere
    (reply_to(intent="no", text="Too expensive, don't message me again."), False),
    (reply_to(intent="no", text="Expensive. Do not contact me."), False),
    (reply_to(intent="no", text="Not now. Please remove me from your list."), False),
    (reply_to(intent="no", text="Şu an pahalı geldi, beni listeden çıkarın."), False),
    (reply_to(intent="no", text="Şimdilik almayacağım, rahat bırakın."), False),
    (reply_to(intent="no", text="Not right now, I've already bought a ticket from a friend"), False),
    (reply_to(intent="no", text="Şimdilik almayacağım"), True),               # soft without an opt-out
    (reply_to(intent="maybe", text=SOFT_NO), False),                         # intent mismatch
    (reply_to(intent="opt_out", text=SOFT_NO), False),
    (reply_to(intent="no", text=SOFT_NO, answered=True), False),
    (reply_to(intent="no", text=SOFT_NO, channel="voice"), False),
    (reply_to(intent="no", text=None), False),
    (None, False),
])
def test_winback_target(r, expected):
    assert winback_target(r) is expected


@pytest.mark.parametrize("text,expected", [
    ("Hemen alın", True), ("Acele edin", True), ("Son şans!", True), ("Bu son fırsat", True), ("bugün son gün", True),
    ("Kaçırmayın", True), ("Biletler tükenmeden", True), ("Sınırlı kontenjan", True), ("Hurry up", True),
    ("Last chance", True), ("limited seats", True), ("running out", True), ("Act now", True), ("Don't miss it", True),
    ("Bugün son, fiyat {{price}}", True), ("Acil karar verin", True), ("Az kaldı", True), ("Today only", True),
    ("Only a few left", True), ("while supplies last", True),
    (NUDGE_TEXT, False), (WINBACK_TEXT, False), ("Thank you for the kind words.", False),
])
def test_has_urgency(text, expected):
    assert has_urgency(text) is expected


def test_trust_nudge_approved_and_skips_min_gap():
    assert isinstance(check(once(), nudge_ctx(), NUDGE_CFG), ApprovedAction)
    assert isinstance(check(once(), nudge_ctx(lead_status="maybe", last_touch_day=None), NUDGE_CFG), ApprovedAction)


def test_budget_winback_approved_on_a_refused_lead():
    r = check(once("budget_winback"), winback_ctx(), WINBACK_CFG)
    assert isinstance(r, ApprovedAction) and r.goal == "budget_winback"
    assert isinstance(check(once("budget_winback"), winback_ctx(budget_usd=289.0), WINBACK_CFG), ApprovedAction)


def test_budget_winback_obeys_min_gap():
    assert rule(check(once("budget_winback"), winback_ctx(**IN_GAP), WINBACK_CFG)) == "MIN_GAP"


@pytest.mark.parametrize("a", [
    act("offer"), act("ask"), act("follow_up"), fast(), once("trust_nudge"), act("call", channel="voice"),
    act("confirm_order", channel=None),
])
def test_refused_lead_denied_everything_but_the_winback(a):
    assert rule(check(a, winback_ctx(), BOTH_CFG)) == "LEAD_STATE"


@pytest.mark.parametrize("c", [cfg, NUDGE_CFG, FAST_CFG, BUDGET_CFG])
def test_budget_winback_flag_off_is_lead_state(c):
    assert rule(check(once("budget_winback"), winback_ctx(), c)) == "LEAD_STATE"


@pytest.mark.parametrize("status", ["opted_out", "won", "frozen"])
def test_budget_winback_only_for_refused(status):
    assert rule(check(once("budget_winback"), winback_ctx(lead_status=status), WINBACK_CFG)) == "LEAD_STATE"


def test_budget_winback_keeps_owner_consent_touch_cap_kill():
    w = once("budget_winback")
    assert rule(check(w, winback_ctx(owner="human"), WINBACK_CFG)) == "LEAD_STATE"
    assert rule(check(once("budget_winback", source="human"), winback_ctx(), WINBACK_CFG)) == "LEAD_STATE"
    assert rule(check(w, winback_ctx(consents={"whatsapp": "opted_out"}), WINBACK_CFG)) == "CONSENT"
    assert rule(check(w, winback_ctx(touches=cfg.MAX_TOUCHES), WINBACK_CFG)) == "TOUCH_CAP"
    assert rule(check(w, winback_ctx(kill_file_present=True), WINBACK_CFG)) == "KILL"


def test_trust_nudge_keeps_owner_consent_touch_cap_kill():
    n = once()
    assert rule(check(n, nudge_ctx(owner="human"), NUDGE_CFG)) == "LEAD_STATE"
    assert rule(check(n, nudge_ctx(consents={"whatsapp": "opted_out"}), NUDGE_CFG)) == "CONSENT"
    assert rule(check(n, nudge_ctx(touches=cfg.MAX_TOUCHES), NUDGE_CFG)) == "TOUCH_CAP"
    assert rule(check(n, nudge_ctx(kill_file_present=True), NUDGE_CFG)) == "KILL"


@pytest.mark.parametrize("kw", [
    dict(used_goals=["trust_nudge"]), dict(used_goals=["budget_winback"]),   # trust_nudge needs used_goals empty
    dict(close_asked=False), dict(lead_status="engaged"),
    dict(reply_to=reply_to(intent="other", text="Teşekkürler ama")), dict(reply_to=None),
])
def test_trust_nudge_denied_off_target(kw):
    assert rule(check(once(), nudge_ctx(last_touch_day=None, **kw), NUDGE_CFG)) == "NUDGE"


@pytest.mark.parametrize("kw", [
    dict(used_goals=["budget_winback"]), dict(close_asked=False),
    dict(reply_to=reply_to(intent="no", text="Hayır, şimdilik istemiyorum")), dict(reply_to=None),
])
def test_budget_winback_denied_off_target(kw):
    assert rule(check(once("budget_winback"), winback_ctx(**kw), WINBACK_CFG)) == "NUDGE"


def test_budget_winback_may_follow_a_trust_nudge():
    assert isinstance(check(once("budget_winback"), winback_ctx(used_goals=["trust_nudge"]), WINBACK_CFG),
                      ApprovedAction)


def test_once_goals_must_answer_on_the_message_channel():
    assert rule(check(once(channel="email"), nudge_ctx(last_touch_day=None), NUDGE_CFG)) == "NUDGE"
    assert rule(check(once("budget_winback", channel="email"), winback_ctx(), WINBACK_CFG)) == "NUDGE"


def test_flags_are_independent():
    # TRUST_NUDGE on alone does not enable the win-back, and BUDGET_WINBACK alone does not enable the nudge
    assert rule(check(once("budget_winback"), winback_ctx(), NUDGE_CFG)) == "LEAD_STATE"
    assert rule(check(once(), nudge_ctx(last_touch_day=None), WINBACK_CFG)) == "NUDGE"
    assert rule(check(once(), nudge_ctx(), WINBACK_CFG)) == "MIN_GAP"  # flag off: no gap relaxation
    # the win-back flag does not open a refused lead to anything else
    assert rule(check(once(), nudge_ctx(lead_status="refused"), BOTH_CFG)) == "LEAD_STATE"


@pytest.mark.parametrize("mark", ["?", "？"])
def test_once_goals_carry_no_question(mark):
    text = "Fiyat {{price}}, ister misiniz" + mark
    assert rule(check(once(text=text), nudge_ctx(), NUDGE_CFG)) == "BUY_ASK_ONCE"
    assert rule(check(once("budget_winback", text=text), winback_ctx(), WINBACK_CFG)) == "BUY_ASK_ONCE"


@pytest.mark.parametrize("goal,make,c", [("trust_nudge", nudge_ctx, NUDGE_CFG),
                                        ("budget_winback", winback_ctx, WINBACK_CFG)])
def test_once_goals_text_rules(goal, make, c):
    assert rule(check(once(goal, text="Teşekkür ederiz."), make(), c)) == "TEXT"           # no placeholder
    assert rule(check(once(goal, text="Hemen alın, fiyat {{price}}."), make(), c)) == "TEXT"  # urgency
    assert rule(check(once(goal), make(latest_quote=quote(expires_day=4)), c)) == "TEXT"     # expired
    assert rule(check(once(goal), make(latest_quote=quote(expires_day=None)), c)) == "TEXT"
    assert rule(check(once(goal), make(latest_quote=None), c)) == "TEXT"
    assert rule(check(once(goal, text="Fiyat {{price}}, garanti."), make(), c)) == "TEXT"    # banned phrase
    none = ProposedAction(**{**once(goal).model_dump(), "text": None})
    assert rule(check(none, make(), c)) == "TEXT"


def test_budget_winback_quote_above_budget_denied():
    d = check(once("budget_winback"), winback_ctx(latest_quote=quote(price="549.00")), WINBACK_CFG)
    assert rule(d) == "NUDGE" and d.reason == "quote price above the stated budget"
    assert rule(check(once("budget_winback"), winback_ctx(budget_usd=None), WINBACK_CFG)) == "NUDGE"
    assert rule(check(once("budget_winback"), winback_ctx(budget_usd=288.99), WINBACK_CFG)) == "NUDGE"


def test_trust_nudge_never_restates_a_price_above_the_budget():
    assert rule(check(once(), nudge_ctx(budget_usd=100.0, latest_quote=quote(price="231.20")), NUDGE_CFG)) == "MIN_GAP"
    assert rule(check(once(), nudge_ctx(budget_usd=100.0, latest_quote=quote(price="231.20"), last_touch_day=None),
                      NUDGE_CFG)) == "NUDGE"
    assert isinstance(check(once(), nudge_ctx(budget_usd=231.2, latest_quote=quote(price="231.20")), NUDGE_CFG),
                      ApprovedAction)
    assert rule(check(once(), nudge_ctx(budget_usd=100.0, latest_quote=None), NUDGE_CFG)) == "TEXT"  # no crash


# design 2026-11-29 skor-kaldiraclari 3 (min): BUDGET_ALL
from agent.llm.templates import fallback_message  # noqa: E402
from agent.safety.gate import budget_answer_over_cap, over_budget  # noqa: E402

ALL_CFG = cfg.model_copy(update={"BUDGET_ALL": True})
ANSWER_TEXT = fallback_message("budget_answer", "whatsapp", "tr").replace("{tier}", "Founder Pass")


@pytest.mark.parametrize("text,expected", [
    ("bu fiyat bütçemin üzerinde", True), ("Bu fiyat bütçemin üzerinde.", True), ("bütçemi aşıyor", True),
    ("çok pahalı", True), ("too expensive", True), ("Hi, that's over my budget", True), ("out of my budget", True),
    ("Hi, that's above my budget; I'm looking to spend around $180.", True),
    ("bütçemi aştı", True), ("bütçem yetmiyor", True),
    ("bütçem yaklaşık $100", False), ("teşekkürler", False), ("biraz düşüneyim", False), (None, False),
    ("pahalı değil", False), ("Investor pahalı mı, neler dahil", False), ("bütçemi aşmıyor", False),
    ("fiyat bütçemin üzerinde değil", False), ("bütçem asla sorun değil", False), ("bütçem aslında 500", False),
    ("bütçem yetmeli", False), ("it's not too expensive", False), ("not over budget", False),
    ("Fiyat pahalı değil, ekibime soracağım", False), ("pahalısı değil", False),
])
def test_over_budget(text, expected):
    assert over_budget(text) is expected


@pytest.mark.parametrize("a", [
    act("offer"), act("follow_up", text="Güncel fiyat {{price}}."),
    act("call", channel="voice", text="Fiyat {{price}}."),
])
def test_budget_rule_denies_a_price_above_the_cap(a):
    call = "C1" if a.action_type == "call" else None
    c = ctx(budget_cap=100.0, latest_quote=quote(price="549.00"), active_call_id=call)
    assert rule(check(a, c, ALL_CFG)) == "BUDGET"
    assert not (isinstance(r := check(a, c, cfg), Denial) and r.rule == "BUDGET")  # flag off: never BUDGET


def test_budget_rule_lets_the_rest_through():
    c = ctx(budget_cap=100.0, latest_quote=quote(price="549.00"))
    assert isinstance(check(act("follow_up", text="Merhaba, sorularınızı yanıtlarım."), c, ALL_CFG), ApprovedAction)
    assert isinstance(check(act("offer"), ctx(budget_cap=600.0, latest_quote=quote(price="549.00")), ALL_CFG),
                      ApprovedAction)
    a, inbound = confirm("evet")  # the lead saw the price and said yes: its own decision
    c = ctx(last_inbound=inbound, budget_cap=100.0, latest_quote=quote(price="549.00"))
    assert isinstance(check(a, c, ALL_CFG), ApprovedAction)


def answer_ctx(**kw):
    return ctx(**{**dict(lead_status="offered", close_asked=True, budget_cap=450.0, latest_quote=quote(price="231.20"),
                         reply_to=reply_to(intent="maybe", text="biraz düşüneyim", answered=True)), **kw})


def test_budget_answer_approved():
    r = check(once("budget_answer", ANSWER_TEXT), answer_ctx(), ALL_CFG)
    assert isinstance(r, ApprovedAction) and r.goal == "budget_answer"
    assert isinstance(check(once("budget_answer", ANSWER_TEXT), answer_ctx(lead_status="maybe"), ALL_CFG),
                      ApprovedAction)


@pytest.mark.parametrize("kw, cfg_, expected", [
    (IN_GAP, ALL_CFG, "MIN_GAP"),
    (dict(lead_status="refused"), ALL_CFG, "LEAD_STATE"), (dict(lead_status="opted_out"), ALL_CFG, "LEAD_STATE"),
    (dict(lead_status="won"), ALL_CFG, "LEAD_STATE"),
    ({}, cfg, "NUDGE"), (dict(used_goals=["budget_answer"]), ALL_CFG, "NUDGE"),
    (dict(close_asked=False), ALL_CFG, "NUDGE"), (dict(budget_cap=None), ALL_CFG, "NUDGE"),
    (dict(reply_to=reply_to(intent="no", text="biraz düşüneyim")), ALL_CFG, "NUDGE"),
    (dict(reply_to=reply_to(intent="maybe", text="Hayır, istemiyorum")), ALL_CFG, "NUDGE"),
    (dict(reply_to=reply_to(intent="maybe", text="biraz düşüneyim", channel="email")), ALL_CFG, "NUDGE"),
    (dict(latest_quote=quote(price="549.00")), ALL_CFG, "BUDGET"),
    (dict(touches=5), ALL_CFG, "TOUCH_CAP"),
])
def test_budget_answer_denied(kw, cfg_, expected):
    assert rule(check(once("budget_answer", ANSWER_TEXT), answer_ctx(**kw), cfg_)) == expected


def test_budget_answer_carries_no_question():
    assert rule(check(once("budget_answer", ANSWER_TEXT + " Ne dersiniz?"), answer_ctx(), ALL_CFG)) == "BUY_ASK_ONCE"


LEAD_007 = "Hi, that's above my budget; I'm looking to spend around $180."


@pytest.mark.parametrize("text, answered, ok", [
    (LEAD_007, False, True), ("bu fiyat bütçemin üzerinde", False, True), ("bütçem $180", False, True),
    (LEAD_007, True, False), ("biraz düşüneyim", False, False), ("şimdilik almayı düşünmüyorum", False, False),
    ("Too expensive, don't message me again.", False, False),
])
def test_budget_answer_may_be_the_one_touch_over_the_cap(text, answered, ok):
    c = answer_ctx(touches=5, reply_to=reply_to(intent="other", text=text, answered=answered))
    r = check(once("budget_answer", ANSWER_TEXT), c, ALL_CFG)
    assert isinstance(r, ApprovedAction) if ok else rule(r) == "TOUCH_CAP"
    assert budget_answer_over_cap(c.reply_to) is (ok or text.startswith("Too"))


def test_the_touch_over_the_cap_is_that_narrow():
    over = dict(touches=5, reply_to=reply_to(intent="other", text=LEAD_007, answered=False))
    for a in (act("follow_up"), act("ask"), fast(), once("trust_nudge")):  # any other action at the cap
        assert rule(check(a, answer_ctx(**over), ALL_CFG.model_copy(update={"FAST_REPLY": True}))) == "TOUCH_CAP"
    assert rule(check(once("budget_answer", ANSWER_TEXT), answer_ctx(**{**over, "touches": 6}), ALL_CFG)) == "TOUCH_CAP"
    assert rule(check(once("budget_answer", ANSWER_TEXT), answer_ctx(**over), cfg)) == "TOUCH_CAP"  # flag off
    assert rule(check(once("budget_answer", ANSWER_TEXT), answer_ctx(**over, used_goals=["budget_answer"]),
                      ALL_CFG)) == "NUDGE"


NOT_NOW = ["şimdilik almayı düşünmüyorum", "Şu an için karar vermeyeceğim", "çok pahalı, almayacağım",
           "pahalı, vazgeçiyorum", "Too expensive for me, I'll skip it"]


@pytest.mark.parametrize("text, touches", [(t, n) for t in NOT_NOW for n in (3, 5)]
                         + [("Fiyat pahalı değil, ekibime soracağım", 5)])  # not an objection: no 6th touch
def test_a_not_now_or_a_non_objection_gets_no_budget_answer(text, touches):
    c = answer_ctx(touches=touches, reply_to=reply_to(intent="maybe", text=text, answered=False))
    r = check(once("budget_answer", ANSWER_TEXT), c, ALL_CFG)
    assert isinstance(r, Denial) and r.rule in ("NUDGE", "TOUCH_CAP")
    assert isinstance(check(once("budget_answer", ANSWER_TEXT),
                            answer_ctx(touches=touches, reply_to=reply_to(intent="maybe", text=LEAD_007, answered=False)),
                            ALL_CFG), ApprovedAction)  # the lead_007 "$180" line still gets its one answer


@pytest.mark.parametrize("text, inbound, expected", [
    # channel-only, Turkish
    ("Lütfen bu kanaldan benimle bir daha iletişime geçmeyin.", "email", "email"),  # the live leads' words
    ("Lütfen bu kanaldan benimle bir daha iletişime geçmeyin.", "whatsapp", "whatsapp"),
    ("Beni bir daha aramayın", "voice", "voice"),
    ("Buradan yazmayın lütfen", "whatsapp", "whatsapp"),
    ("E-postayla değil lütfen", "email", "email"),
    ("Bana e-posta atmayın", "whatsapp", "email"),  # the named channel, not the one it came on
    ("Beni aramayın", "voice", "voice"),
    ("bu numaraya yazmayin", "whatsapp", "whatsapp"),
    ("Bu e-posta adresine yazmayın", "email", "email"),
    # channel-only, English
    ("Please do not contact me on this channel again", "email", "email"),
    ("Not on this channel, please.", "whatsapp", "whatsapp"),
    ("not by email please", "whatsapp", "email"),
    ("Stop emailing me", "email", "email"),
    ("stop emailing me", "whatsapp", "email"),
    ("Don't text me", "email", "whatsapp"),
    ("Don't email me anymore", "email", "email"),
    # global
    ("Bana hiç yazmayın", "email", None),
    ("stop contacting me", "email", None),
    ("unsubscribe from everything", "email", None),
    ("Beni listeden çıkarın", "email", None),
    ("STOP", "email", None),
    ("", "email", None),
    (None, "email", None),
    # ambiguous: global (fail closed)
    ("Don't call or email me", "email", None),
    ("Bu kanaldan yazmayın, bilet de istemiyorum", "email", None),
    ("Stop emailing me, never contact me again", "email", None),
    ("Yazmayın", "email", None),
    ("bu kanaldan yazmayın", None, None),
    ("E-postayla değil, WhatsApp'tan yazın", "email", None),
    ("Buradan yazmayın, arayın", "whatsapp", None),
    ("Do not contact me on any channel", "email", None),
    ("Please don't message me here", "whatsapp", None),  # "message" is no channel name: every channel
    # other channels or ways, a generic contact verb: global (review of 9a01442)
    ("bu kanaldan ya da başka bir kanaldan yazmayın", "email", None),
    ("bu kanaldan da diğerlerinden de yazmayın", "email", None),
    ("buradan yazmayın, başka yerden de yazmayın", "whatsapp", None),
    ("bu kanaldan iletişime geçmeyin. başka kanallardan da.", "email", None),
    ("mail atmayın, başka yerden de ulaşmayın", "email", None),
    ("e-posta göndermeyin; ayrıca başka bir yoldan da ulaşmayın", "email", None),
    ("whatsapp'tan yazma, başka yerden de yazma", "whatsapp", None),
    ("bu adrese yazmayın, bu konuyu kapatın", "email", None),
    ("stop emailing me. also stop contacting me", "email", None),
    ("stop emailing me, don't contact me", "email", None),
    ("stop emailing, other channels too", "email", None),
    ("stop emailing me, contact me nowhere", "email", None),
    ("no emails please, nor anything else", "email", None),
    ("stop sending me emails and messages", "email", None),
    ("no more emails, no more messages", "email", None),
    ("don't email me again, or message me", "email", None),
    ("stop texting me, and don't try other ways", "whatsapp", None),
    ("stop emailing me, I'm done with you", "email", None),
    ("email me no more, I want nothing from you", "email", None),
])
def test_stop_scope(text, inbound, expected):
    assert stop_scope(text, inbound) == expected


# design satis-sonrasi: POST_SALE touches to a won lead ------------------------------------------------------------

import re  # noqa: E402

from agent.llm.templates import fallback_message  # noqa: E402
from agent.llm.write import bilingual_ok  # noqa: E402
from agent.safety.gate import POST_SALE_GOALS, has_question, ungrounded_travel  # noqa: E402

POST_CFG = cfg.model_copy(update={"POST_SALE": True})


def post(goal, action_type=None, channel=None, text=None):
    at = action_type or POST_SALE_GOALS[goal]
    ch = channel or ("voice" if at == "call" else "whatsapp")
    return ProposedAction(lead_id="L1", action_type=at, channel=ch, goal=goal, ticket_type=None, source="agent",
                          text=fallback_message(goal, ch, "tr") if text is None else text, decision_id=11)


def won(**kw):  # touch cap reached and touched today: post-sale is exempt from both
    return ctx(**{**dict(lead_status="won", touches=99, last_touch_day=5, sim_day=5, last_touch_type="call"), **kw})


@pytest.mark.parametrize("goal", list(POST_SALE_GOALS))
def test_post_sale_touches_pass_on_a_won_lead(goal):
    assert isinstance(check(post(goal), won(), POST_CFG), ApprovedAction)


@pytest.mark.parametrize("goal", list(POST_SALE_GOALS))
def test_post_sale_flag_off_is_lead_state(goal):
    assert rule(check(post(goal), won(), cfg)) == "LEAD_STATE"


@pytest.mark.parametrize("status", ["engaged", "offered", "refused", "opted_out", "frozen"])
def test_post_sale_only_for_a_won_lead(status):
    assert rule(check(post("post_sale_confirm"), won(lead_status=status), POST_CFG)) == "LEAD_STATE"


@pytest.mark.parametrize("a", [act("follow_up"), act("offer"), act("call", channel="voice"), once("budget_winback"),
                               post("post_sale_call", action_type="follow_up", channel="whatsapp"),
                               post("post_sale_confirm", action_type="call", channel="voice")])
def test_won_lead_denied_any_other_goal_or_action(a):
    assert rule(check(a, won(), POST_CFG)) == "LEAD_STATE"


@pytest.mark.parametrize("goal", list(POST_SALE_GOALS))
def test_post_sale_goal_used_once(goal):
    assert rule(check(post(goal), won(used_goals=[goal]), POST_CFG)) == "POST_SALE"


def test_post_sale_follow_up_only_right_after_the_call():
    assert rule(check(post("post_sale_follow_up"), won(last_touch_type="follow_up"), POST_CFG)) == "POST_SALE"


@pytest.mark.parametrize("text, expected", [
    ("Merhaba, fiyatınız {{price}}.", "TEXT"), ("Merhaba, bir sorunuz var mı?", "BUY_ASK_ONCE"),
    ("Size %100 garanti veriyoruz.", "TEXT")])
def test_post_sale_text_rules(text, expected):
    assert rule(check(post("post_sale_confirm", text=text), won(), POST_CFG)) == expected
    assert rule(check(post("post_sale_confirm").model_copy(update={"text": None}), won(), POST_CFG)) == "TEXT"


@pytest.mark.parametrize("kw, expected", [
    (dict(consents={"whatsapp": "opted_out", "voice": "ok"}), "CONSENT"), (dict(kill_file_present=True), "KILL"),
    (dict(owner="human"), "LEAD_STATE")])
def test_post_sale_keeps_consent_kill_and_owner(kw, expected):
    assert rule(check(post("post_sale_confirm"), won(**kw), POST_CFG)) == expected


@pytest.mark.parametrize("goal", list(POST_SALE_GOALS))
@pytest.mark.parametrize("lang", ["tr", "en", "bilingual"])
def test_post_sale_templates_are_clean(goal, lang):
    t = fallback_message(goal, "whatsapp", lang)
    assert check_text(t) is None and ungrounded_travel(t, "") is None
    assert re.search(r"\d", t) is None and "{{price}}" not in t
    assert not asks_price(t)
    if POST_SALE_GOALS[goal] == "follow_up":
        assert not has_question(t)
    if lang == "bilingual":
        assert bilingual_ok(t, POST_SALE_GOALS[goal])
