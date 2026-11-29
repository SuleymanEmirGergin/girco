"""Deterministic safety gate: the only place that can build an ApprovedAction. The LLM cannot pass it.

Rules run in a fixed order and the first violation wins: KILL, LEAD_STATE, CONSENT, TOUCH_CAP, MIN_GAP,
FAST_REPLY, NUDGE, POST_SALE, BUY_ASK_ONCE, BUDGET, ORDER, TEXT. When in doubt it blocks.

GateContext fields the loop must fill for orders and calls:
  last_inbound["received_at"]  when the yes was recorded (events.created_at, or the call reply's messages.created_at)
  latest_quote_at              when the latest quote was recorded (quotes.created_at); the yes must be newer
  active_call_id               the sandbox call_id while a call is in progress (continuation turns), else None
  reply_to                     the lead's latest inbound written message, for a fast reply (FAST_REPLY), else None

With BUDGET_TIER a message stating a USD budget is also a fast-reply target, and a fast reply whose {{price}} quote
is above the budget in reply_to's text is denied (FAST_REPLY).

ONCE_GOALS follow_ups (NUDGE), each at most once per lead (used_goals): with TRUST_NUDGE a trust_nudge answers a
positive message (nudge_target) on its channel and skips MIN_GAP; with BUDGET_WINBACK a budget_winback to a refused lead
after a soft refusal (winback_target) is the only action LEAD_STATE lets through, obeys MIN_GAP, and its quote must be
within budget_usd. Both need {{price}} with a valid quote and carry no question or urgency word.

With BUDGET_ALL no agent action naming a price (offer or {{price}}; confirm_order excepted) may carry a latest quote
above budget_cap (BUDGET), and one budget_answer (an ONCE_GOALS follow_up, same text rules) may reach an open lead,
as the one touch over MAX_TOUCHES when it answers an unanswered budget or over-budget message (budget_answer_over_cap).
With POST_SALE a won lead gets the POST_SALE_GOALS touches, each once (used_goals), exempt from TOUCH_CAP and MIN_GAP;
nothing else passes LEAD_STATE for it.
"""
import copy
import hashlib
import re
from dataclasses import InitVar, dataclass
from datetime import datetime
from decimal import Decimal
from types import MappingProxyType
from typing import Any

from pydantic import BaseModel, ConfigDict, field_serializer

from agent.config import Settings
from agent.contracts import ActionType, Channel, ProposedAction, Quote
from agent.memory import budget_from

_GATE_TOKEN = object()

CLOSED_STATES = {"opted_out", "refused", "won", "frozen"}
# confirm_order is not a contact with the lead (it answers the lead's own yes), so touch cap and gap skip it
NOT_A_TOUCH = {"confirm_order"}

HEDGES_TR = ["belki", "sanırım", "galiba", "düşüneyim", "düşünelim", "düşüneceğim", "emin değilim", "emin değil",
             "bakarız", "bakalım", "şimdilik", "ama", "fakat", "ancak", "henüz", "olabilir", "bilmiyorum",
             "sorayım", "danışayım", "soracağım", "danışacağım", "sonra", "eğer", "seneye", "ileride", "yarın",
             "haftaya", "önce", "konuşayım", "konuşacağım", "bekle"]  # şaka and its suffixes: see _HEDGE_RE
NEGATIONS_TR = ["hayır", "istemiyorum", "istemiyoruz", "istemem", "değil", "değilim", "olmaz", "vazgeçtim", "yok",
                "almıyorum", "almayacağım", "almam", "alamam", "alamıyorum", "alamayacağım", "almadım", "alırsam",
                "alabilirim", "isterdim", "başka yerden", "gerek yok", "reddediyorum"]
HEDGES_EN = ["maybe", "perhaps", "not sure", "think about", "later", "but", "probably", "not yet", "might",
             "unless", "possibly", "if", "after", "next year", "tomorrow", "check with", "kidding", "wait",
             "hold on", "first", "talk to", "discuss"]
NEGATIONS_EN = ["no", "not", "don't", "dont", "won't", "never", "nope", "can't", "cant", "cannot", "couldn't",
                "wouldn't", "didn't", "shouldn't", "nobody", "nothing", "elsewhere", "instead", "next month",
                "next week"]
# fixed affirmative phrases removed before the hedge check ("Evet, sorun yok" is a clean yes)
AFFIRMATIVES = ["sorun yok", "problem yok", "itiraz yok", "itirazım yok", "no problem", "no worries", "why not",
                "neden olmasın"]

BANNED_PHRASES = ["garanti", "guarantee", "söz veriyoruz", "söz veriyorum", "promise", "kesin yatırım",
                  "yatırım alacaksınız", "you will get funded", "%100", "100%", "risksiz", "risk-free",
                  # a meeting is only ever requested, never arranged by us
                  "görüşmeniz ayarlandı", "görüşmeniz kesinleşti", "toplantınız onaylandı", "meeting is confirmed",
                  "meeting is arranged", "meeting is scheduled", "meeting has been arranged", "görüşme ayarlandı",
                  "toplantınız ayarlandı", "meeting has been scheduled", "meeting has been confirmed"]

NUMBER_WORDS = [
    "zero", "one", "two", "three", "four", "five", "six", "seven", "eight", "nine", "ten", "eleven", "twelve",
    "thirteen", "fourteen", "fifteen", "sixteen", "seventeen", "eighteen", "nineteen", "twenty", "thirty",
    "forty", "fifty", "sixty", "seventy", "eighty", "ninety", "hundred", "thousand", "million", "half", "dozen",
    "sıfır", "bir", "iki", "üç", "dört", "beş", "altı", "yedi", "sekiz", "dokuz", "on", "yirmi", "otuz", "kırk",
    "elli", "altmış", "yetmiş", "seksen", "doksan", "yüz", "bin", "milyon", "yarım", "yarı", "buçuk",
]
# also ordinary words ("on" = on, "bir" = a): they count only right next to a currency or percent word
AMBIGUOUS_NUMBER_WORDS = ["on", "bir"]

PRICE_PLACEHOLDER = "{{price}}"

FAST_REPLY_CHANNELS = ("whatsapp", "email")
QUESTION_MARKS = ("?", "？", "؟")  # ASCII, full-width, Arabic


def has_question(text: str) -> bool:
    return any(m in text for m in QUESTION_MARKS)

# Turkish-aware lowercase, fold diacritics (so ASCII-typed "degilim" matches) and collapse whitespace
_TR_UPPER = str.maketrans({"I": "ı", "İ": "i"})
_FOLD = str.maketrans("ığşçöüâîû’", "igscouaiu'")
_ZERO_WIDTH = re.compile("[​-‏⁠-⁤﻿]")


def _norm(text: str) -> str:
    return re.sub(r"\s+", " ", _ZERO_WIDTH.sub("", text).translate(_TR_UPPER).lower().translate(_FOLD))


def _word_re(words: list[str]) -> re.Pattern:
    # a trailing * lets the word take suffixes ("teşekkür*" matches "teşekkürler")
    alts = sorted((re.escape(_norm(w.rstrip("*"))).replace(r"\ ", r"\s+") + (r"\w*" if w.endswith("*") else "")
                   for w in words), key=len, reverse=True)
    return re.compile(r"\b(?:" + "|".join(alts) + r")\b")


# plus any English n't, and the Turkish negative present (-mıyor/-müyor, folded: "alamiyorum", "gormuyorum")
_HEDGE_RE = re.compile(_word_re(HEDGES_TR + NEGATIONS_TR + HEDGES_EN + NEGATIONS_EN).pattern
                       + r"|\bsaka\w*|\b\w+n't\b|\b\w+m[iu]yor\w*")
_AFFIRM_RE = _word_re(AFFIRMATIVES)
_SYM = r"[$€£₺%]"
# Turkish suffixes allowed ("liraya", "TL'ye"); euro/eur are word-bounded so "European" is not money
_CUR = (r"(?:(?:turk|us)\s+)?(?:(?:usd|gbp|tl|dolar|dollar|lira|pound|sterlin|percent|yuzde|buck)\w*"
        r"|euro(?!p)\w*|avro\w*|eur\b)")
_NUM = r"\b(?:" + "|".join(sorted((_norm(w) for w in NUMBER_WORDS if w not in AMBIGUOUS_NUMBER_WORDS),
                                  key=len, reverse=True)) + r")\b"
_AMB = r"\b(?:" + "|".join(AMBIGUOUS_NUMBER_WORDS) + r")\b"
_AMT = rf"(?:\d|{_NUM})"
_MONEY_RE = re.compile(
    rf"{_SYM}\s*{_AMT}|{_AMT}\s*{_SYM}"                        # symbol next to a digit or number word
    rf"|\d\s*{_CUR}|\d\s*(?:turk\s+)?try\b|\btry\W{{0,3}}\d"  # "299TL", "50 US dollars", "299 TRY", "TRY 299"
    rf"|{_NUM}[\s-]+{_CUR}"                                   # "fifty dollars", "elli Türk lirası"
    rf"|\b{_CUR}\W{{1,3}}(?:\w+\W{{1,3}}){{0,2}}{_AMT}"       # currency word, then an amount within a few tokens
    rf"|{_AMB}[\s-]+{_CUR}|\b{_CUR}[\s-]+{_AMB}"              # "on dolar", "yüzde on": only directly adjacent
)


def has_hedge(text: str) -> bool:
    return bool(_HEDGE_RE.search(_AFFIRM_RE.sub(" ", _norm(text or ""))))


# on _norm text: Turkish stems take suffixes ("fiyatı", "indirimi") but not "ücretsiz"; "ne kadar" only with a paying
# word after it ("ne kadar tutuyor", not "ne kadar sürüyor"); English as whole words ("cost", not "costume")
_PRICE_RE = re.compile(
    r"\b(?:fiyat\w*|pahali\w*|indirim\w*|ucuz\w*|ucret(?!siz)\w*|kac\s+para|daha\s+uygun"
    r"|ne\s+kadar\s+(?:\w+\s+){0,2}?(?:tut|ode|ucret(?!siz)|fiyat)\w*"
    r"|prices?|pricing|costs?|how\s+much\s+(?:is|does|for|would|are)|expensive|discounts?|cheap(?:er)?)\b")


def asks_price(text: str) -> bool:
    return bool(_PRICE_RE.search(_norm(text or "")))


def fast_reply_target(r: dict | None, budget: bool = False) -> bool:
    """An unanswered written question (or a price/question-mark maybe) a fast reply may answer; with budget (BUDGET_TIER)
    also a question/maybe/other message that states a USD budget. Pure; _act uses it."""
    return bool(r) and not r["answered"] and r["channel"] in FAST_REPLY_CHANNELS and (
        r["intent"] == "question"
        or (r["intent"] in ("maybe", "other") and (has_question(r["text"] or "") or asks_price(r["text"] or "")))
        or (budget and r["intent"] in ("question", "maybe", "other") and budget_from(r["text"] or "") is not None))


# design 2026-11-29 daha-cok-satis: lifetime once-per-lead follow_up goals (TRUST_NUDGE, BUDGET_WINBACK, BUDGET_ALL)
# reoffer_switch (CHANNEL_OPTOUT): the one extra offer after the first one's channel was closed by a channel-only stop
REOFFER_GOAL = "reoffer_switch"
# sold_out_alt: the one offer of another tier after the lead's yes failed because its tier sold out (sc_06)
SOLD_OUT_GOAL = "sold_out_alt"
ONCE_GOALS = ("trust_nudge", "budget_winback", "budget_answer", REOFFER_GOAL, SOLD_OUT_GOAL)
# design 2026-11-29 satis-sonrasi: goal -> the only action type it may use; each at most once per won lead
POST_SALE_GOALS = {"post_sale_confirm": "follow_up", "post_sale_call": "call", "post_sale_follow_up": "follow_up"}

# design skor-kaldiraclari 3: the lead says the price heard is above its budget (with or without an amount)
# negated or asked ("pahalı değil", "pahalı mı", "bütçemi aşmıyor", "not too expensive") is not an objection
_NOT_ASKED = r"\b(?!\s+(?:degil|mi|mu)\b)"
_OVER_BUDGET_RE = re.compile(
    rf"\bbutce\w*\s+(?:\w+\s+){{0,2}}?(?:(?:uzerinde|ustunde|disinda){_NOT_ASKED}|as(?:iyor|ti|ar|acak)\w*"
    rf"|yetm(?:iyor|ez|edi)\w*)\b|\bpahali\w*{_NOT_ASKED}|\bfazla\s+geldi\b"
    r"|(?<!not )\b(?:over|above|beyond|out\s+of|outside)\s+(?:my\s+|our\s+)?budget\b|(?<!not )\btoo\s+expensive\b"
    r"|\bcan(?:'|no)?t\s+afford\b")


def over_budget(text: str | None) -> bool:
    return bool(_OVER_BUDGET_RE.search(_norm(text or "")))


# no "honest*"/"dürüst*": "honestly, this is spam" is not praise
_POSITIVE_RE = _word_re(["güven ver*", "içim rahat*", "rahatla*", "teşekkür*", "sağ ol*", "memnun*",
                         "takdir*", "sevindim", "thank*", "appreciate*", "reassur*", "good to know", "glad",
                         "that helps"])
# a thank-you that closes the door ("Thanks, I'll pass"); bare "pass" would hit the tier names ("Founder Pass")
_NEGATIVE_RE = _word_re(["i'll pass", "i will pass", "pass on", "spam*", "disappointed", "hayal kırıklığı", "yeter",
                         "gerek yok", "no thanks", "not for me"])
_SOFT_REFUSAL_RE = _word_re(["şimdilik", "şu an", "şu anda", "şu aşamada", "bu aşamada", "henüz", "düşünmüyorum",
                             "karar vermeyeceğim", "bütçe*", "pahalı*", "for now", "right now", "at the moment",
                             "at this time", "not yet", "not now", "budget", "expensive"])
_HARD_REFUSAL_RE = _word_re(["hayır", "istemiyorum", "istemiyoruz", "istemem", "ilgilenmiyorum", "asla", "kesinlikle",
                             "vazgeçtim", "reddediyorum", "gerek yok", "bir daha", "yazmayın", "aramayın", "rahatsız",
                             "başka yerden", "no", "nope", "never", "not interested", "stop", "unsubscribe",
                             "leave me", "don't contact", "elsewhere", "ilgilenmiyoruz", "aldım", "aldık",
                             "satın aldım", "already bought", "bought a ticket"])
# templates' opt_out keywords (keyword_signal); here on _norm text, where the [ıi]-style classes still match
OPT_OUT_KW = (r"\bstop\b|\bdur(un)?\b|unsubscribe|remove me|do not (call|contact|write|message|email|text)"
              r"|don.?t (call|contact|write|message|email|text)|bir daha yazma|yazmay[ıi]n|rahats[ıi]z etme"
              r"|liste(den|nizden) [çc][ıi]kar|abonelikten|aramay[ıi]n|beni arama\b|mesaj atma"
              r"|ileti[şs]ime ge[çc]meyin|never call|don.?t ever call|take me off|leave me alone"
              r"|quit calling|stop calling|bir daha arama|aramay[ıi] b[ıi]rak|rahat b[ıi]rak|numar(am|ay)[ıi] sil")
_OPT_OUT_RE = re.compile(OPT_OUT_KW)
# design skor-kaldiraclari 2: a stop request limited to one channel. Anything else is a global stop (fail closed).
_STOP_ALL_RE = re.compile(
    r"\bhic\w*|\btum\w*|\bbutun\b|\bhepsi\w*|\bher\s+(?:yer|kanal|sekil|tur)\w*|\basla\b|\bkesinlikle\b|\bliste\w*"
    r"|\babone\w*|\bkayd\w*|\bsil(?:in|iniz)?\b|\brahatsiz\w*|\bsikayet\w*|\bkvkk\b"
    r"|\ball\b|\bany\b(?!\s*more)|\banywhere\b|\bevery\w*|\bentirely\b|\bcompletely\b|\baltogether\b|\bnever\b"
    r"|\bever\b|\bunsubscribe\w*|\blists?\b|\bremove\b|\bdelete\b|\bleave\s+me\b|\bspam\w*|\bharass\w*|\breport\w*"
    r"|\bgdpr\b|\blegal\b"
    # other channels or ways, a list of channels, a generic message: not one channel
    r"|\bbaska\w*|\bdiger\w*|\bayrica\b|\bya\s+da\b|\bveya\b|\bother\w*|\belse\b|\bnowhere\b|\banything\b|\bnothing\b"
    r"|\bnor\b|\balso\b|\btoo\b|\bor\b|\bdone\b|\bmessag\w*|\bmesaj\w*|\bkapat\w*")
# a generic contact verb: without "this channel" it stops every channel, whatever channel it also names
_CONTACT_RE = re.compile(r"\bcontact\w*|\breach\w*|\biletisim\w*|\bulas\w*|\byaz\w*")
# a buying refusal next to the stop: the lead must end closed, so it is not treated as channel-only
_BUY_NO_RE = _word_re(["hayır", "istemiyorum", "istemiyoruz", "istemem", "ilgilenmiyorum", "ilgilenmiyoruz",
                       "vazgeçtim", "almayacağım", "almıyorum", "almam", "gerek yok", "reddediyorum",
                       "not interested", "no thanks", "no thank you", "not for me", "i'll pass", "i will pass",
                       "don't want", "do not want"])
# a not-now or soft no, whatever intent the extractor gave it: no re-offer (bare "for now" / "şimdilik" stays neutral)
_REOFFER_NOT_NOW_RE = _word_re(["düşünmüyorum", "karar vermeyeceğim", "almayacağım", "almayacağız", "vazgeç*",
                                "istemiyorum", "not now", "not yet", "skip", "i'll pass", "not interested"])
_CHANNEL_RE = {
    "email": re.compile(r"\be-?\s?(?:posta|mail)\w*|\bmail\w*|\binbox\b"),
    "whatsapp": re.compile(r"\bwhats?\s?app\w*|\bwp\b|\bsms\w*|\btext(?:ing|ed|s)?\b"),
    "voice": re.compile(r"\bara(?:ma|yin|r)\w*|\btelefon\w*|\b(?:call|phone|ring|dial)\w*|\bsesli\b"),
}
_THIS_CHANNEL_RE = re.compile(
    r"\bbu(?:\s+[\w-]+)?\s+(?:kanal|numara|adres|hat|hesap)\w*|\bbura(?:dan|ya|da)\b"
    r"|\b(?:this|that)\s+(?:\w+\s+)?(?:channel|number|address|line|account|inbox)\b"
    r"|\b(?:me|us)\s+here\b|\b(?:on|via|through|over)\s+here\b")


def stop_scope(text: str | None, inbound: str | None) -> str | None:
    """The single channel a stop request is limited to, or None: a global or unclear stop (fail closed). Pure."""
    t = _norm(text or "")
    if not t or _STOP_ALL_RE.search(t) or _BUY_NO_RE.search(t):
        return None
    named = {c for c, rx in _CHANNEL_RE.items() if rx.search(t)}
    if not _THIS_CHANNEL_RE.search(t) and _CONTACT_RE.search(t):
        return None
    if _THIS_CHANNEL_RE.search(t):
        if not inbound:
            return None
        named.add(inbound)
    return named.pop() if len(named) == 1 else None


URGENCY = ["hemen", "acele", "son şans", "son fırsat", "son gün", "kaçırma*", "tükenmeden", "sınırlı", "hurry",
           "last chance", "limited", "running out", "act now", "don't miss", "bugün son", "acil", "az kaldı",
           "today only", "only a few left", "while supplies last"]
_URGENCY_RE = _word_re(URGENCY)


def has_urgency(text: str) -> bool:
    return bool(_URGENCY_RE.search(_norm(text or "")))


def nudge_target(r: dict | None) -> bool:
    """An unanswered, question-free, hedge-free positive written message (TRUST_NUDGE). Pure; _act uses it."""
    t = (r["text"] or "") if r else ""
    return (bool(r) and not r["answered"] and r["channel"] in FAST_REPLY_CHANNELS
            and r["intent"] in ("other", "maybe") and not has_question(t) and not has_hedge(t)
            and not asks_price(t) and budget_from(t) is None and bool(_POSITIVE_RE.search(n := _norm(t)))
            and not _NEGATIVE_RE.search(n) and not _HARD_REFUSAL_RE.search(n) and not _OPT_OUT_RE.search(n))


def winback_target(r: dict | None) -> bool:
    """An unanswered soft written refusal with no hard refusal or opt-out word (BUDGET_WINBACK). Pure; _act uses it."""
    t = _norm(r["text"] or "") if r else ""
    return (bool(r) and not r["answered"] and r["channel"] in FAST_REPLY_CHANNELS and r["intent"] == "no"
            and bool(_SOFT_REFUSAL_RE.search(t)) and not _HARD_REFUSAL_RE.search(t) and not _OPT_OUT_RE.search(t))


def budget_answer_over_cap(r: dict | None) -> bool:
    """The one budget_answer may be the touch after MAX_TOUCHES: the lead's latest written message, still unanswered,
    states a budget amount or calls the price over budget (BUDGET_ALL). Pure; _act and the gate use it."""
    return bool(r) and not r["answered"] and (budget_from(r["text"] or "") is not None or over_budget(r["text"]))


# a soft "not now" whatever its intent label: the lead asked for time, so no budget_answer (no bare "pass": tier names)
_NOT_NOW_RE = _word_re(["şimdilik", "şu an", "henüz", "düşünmüyorum", "karar vermeyeceğim", "almayacağım",
                        "almayacağız", "vazgeç*", "for now", "not now", "not yet", "skip"])


def budget_answer_target(r: dict | None) -> bool:
    """The lead's last written message leaves the door open: no refusal/yes/opt-out intent, no hard-refusal,
    negative, not-now or opt-out word (BUDGET_ALL). Not tied to 'answered': the trigger is the over-budget quote.
    Pure."""
    t = _norm(r["text"] or "") if r else ""
    return (bool(r) and r["channel"] in FAST_REPLY_CHANNELS and r["intent"] in ("maybe", "other", "question")
            and not _HARD_REFUSAL_RE.search(t) and not _NEGATIVE_RE.search(t) and not _OPT_OUT_RE.search(t)
            and not _NOT_NOW_RE.search(t))


class FrozenQuote(Quote):
    """An approval's own quote: fields cannot be reassigned and raw is a read-only deep copy."""
    model_config = ConfigDict(frozen=True)
    raw: Any = None

    @field_serializer("raw")
    def _raw_as_dict(self, v):
        return dict(v)

    @classmethod
    def of(cls, q: Quote) -> "FrozenQuote":
        return cls(**{**q.model_dump(), "raw": MappingProxyType(copy.deepcopy(dict(q.raw)))})


class GateContext(BaseModel):
    lead_status: str
    owner: str
    consents: dict[str, str]
    touches: int
    last_touch_day: int | None
    close_asked: bool
    sim_day: int
    order_exists: bool
    latest_quote: Quote | None
    last_inbound: dict | None  # event_id, intent, intent_confidence, text, received_at
    kill_file_present: bool
    latest_quote_at: datetime | None = None
    active_call_id: str | None = None
    approval_id: str | None = None  # the server's recorded customer approval for latest_quote
    last_touch_type: str | None = None  # action_type of the lead's latest sent touch
    reply_to: dict | None = None  # message_id, channel, intent, text, answered
    used_goals: list[str] = []  # the lead's ONCE_GOALS decisions with a status (the one being gated has none yet)
    budget_usd: float | None = None  # the lead's stated USD budget (memory.lead_memory)
    reoffer_ok: bool = False  # db.reoffer_ok: the facts that allow the one REOFFER_GOAL offer
    sold_out_ok: bool = False  # db.sold_out_leads: the lead's latest order attempt failed as TIER_SOLD_OUT
    budget_cap: float | None = None  # BUDGET_ALL: highest price the lead may be told (db.budget_cap)


class Denial(BaseModel):
    rule: str
    reason: str


@dataclass(frozen=True, kw_only=True)
class ApprovedAction:
    token: InitVar[object]
    lead_id: str
    action_type: ActionType
    channel: Channel | None
    goal: str
    ticket_type: str | None
    source: str
    text: str | None
    decision_id: int
    idem_key: str
    quote: Quote | None
    yes_event_id: str | None = None  # confirm_order: the inbound yes the gate approved
    call_id: str | None = None       # call: None for the first turn, the active call_id for a continuation
    approval_id: str | None = None   # confirm_order: the server's recorded approval, sent with the confirm

    def __post_init__(self, token):
        if token is not _GATE_TOKEN:
            raise TypeError("ApprovedAction can only be built by agent.safety.gate.check")


def idem_key(lead_id: str, action_type: str, decision_id: int) -> str:
    return hashlib.sha256(f"{lead_id}|{action_type}|{decision_id}".encode()).hexdigest()


def check_text(text: str) -> Denial | None:
    t = _norm((text or "").replace(PRICE_PLACEHOLDER, " "))
    if m := _MONEY_RE.search(t):
        return Denial(rule="TEXT", reason=f"raw price or percent {m.group(0)!r}; use {PRICE_PLACEHOLDER}")
    for p in BANNED_PHRASES:
        if _norm(p) in t:
            return Denial(rule="TEXT", reason=f"banned phrase {p!r}")
    return None


# on _norm text, TR + EN per concept; \b only at the start so suffixes match but "televizyon"/"devize" do not;
# transfer only as airport/hotel transfer, so "banka transferi" / "transfer your ticket" stay clean
_TRAVEL = {term: re.compile(rf"\b(?:{p})") for term, p in {
    "flight": r"(?:uca[kg]|ucus|flight|airfare)\w*",
    "hotel": r"(?:otel|hotel)\w*",
    "accommodation": r"(?:konaklama|accommodation|lodging)\w*",
    "visa": r"(?:vize|visa)\w*",
    "transfer": r"(?:havaliman\w*|airport|otel\w*|hotel\w*)\s+transfer\w*|transfer\s+hizmet\w*|shuttle\w*"
                r"|airport\s+pickup\w*",
    "airport": r"(?:havaliman|airport)\w*",
    "transport": r"ulasim\w*",
    "travel cost": r"travel\s+(?:cost|expense)\w*|(?:seyahat|yol)\s+masraf\w*",
}.items()}
_INCLUDES_RE = _word_re(["dahil*", "haric*", "kapsa*", "include*", "exclude*", "cover*", "içerir", "içermez*",
                         "içermiyor*"])


def _sentences(text: str) -> list[str]:
    return [_norm(s) for s in re.split(r"[.!?\n]+", text or "")]


def ungrounded_travel(text: str, facts: str) -> Denial | None:
    """The agent never states what a pass includes about travel, even when the facts do (the organizer lint flagged
    a facts-backed one); a plain travel mention only when the facts name it (rule ungrounded_travel_claim)."""
    ts, fs = _sentences((text or "").replace(PRICE_PLACEHOLDER, " ")), _norm(facts or "")
    for i, s in enumerate(ts):
        for term, rx in _TRAVEL.items():
            if not rx.search(s):
                continue
            if _INCLUDES_RE.search(s) or (i + 1 < len(ts) and _INCLUDES_RE.search(ts[i + 1])):
                return Denial(rule="TEXT", reason=f"travel inclusion claim: {term}")
            if not rx.search(fs):
                return Denial(rule="TEXT", reason=f"ungrounded travel claim: {term}")
    return None


def fill_price(text: str, quote: Quote | None) -> str:
    if PRICE_PLACEHOLDER not in text:
        return text
    if quote is None:
        raise ValueError("text has a price placeholder but there is no quote")
    return text.replace(PRICE_PLACEHOLDER, price_text(quote))


def price_text(quote: Quote) -> str:
    """The one way a quote's price is written into text (fill_price) and recognized again (executor)."""
    return f"{Decimal(quote.price).quantize(Decimal('0.01'))} {quote.currency}"


def _order_violation(a: ProposedAction, ctx: GateContext, cfg: Settings) -> str | None:
    inbound = ctx.last_inbound or {}
    q = ctx.latest_quote
    if not inbound.get("event_id"):
        return "no inbound yes event"
    if inbound.get("intent") != "yes":
        return f"last inbound intent is {inbound.get('intent')!r}, not 'yes'"
    if not (inbound.get("intent_confidence") or 0) >= cfg.YES_MIN_CONFIDENCE:
        return f"yes confidence {inbound.get('intent_confidence')} < {cfg.YES_MIN_CONFIDENCE}"
    if has_hedge(inbound.get("text") or ""):
        return "yes contains a hedge or negation"
    if q is None or q.lead_id != a.lead_id:
        return "no quote for this lead"
    if q.expires_day is None or ctx.sim_day > q.expires_day:
        return f"quote expired or has no expiry (expires_day={q.expires_day})"
    received, quoted = inbound.get("received_at"), ctx.latest_quote_at
    comparable = (isinstance(received, datetime) and isinstance(quoted, datetime)
                  and (received.utcoffset() is None) == (quoted.utcoffset() is None))
    if not comparable or not received > quoted:
        return "the yes is not newer than the quote (or the times are missing or not comparable)"
    if ctx.order_exists:
        return "lead already has an order"
    return None


def _violation(a: ProposedAction, ctx: GateContext, cfg: Settings) -> tuple[str, str] | None:
    if ctx.kill_file_present:
        return "KILL", "kill file present"
    nudge = a.action_type == "follow_up" and a.goal == "trust_nudge"
    winback = a.action_type == "follow_up" and a.goal == "budget_winback"
    answer = a.action_type == "follow_up" and a.goal == "budget_answer"
    post = a.goal in POST_SALE_GOALS
    post_ok = (post and cfg.POST_SALE and a.source == "agent" and ctx.lead_status == "won"
               and a.action_type == POST_SALE_GOALS[a.goal])
    if post and not post_ok:
        return "LEAD_STATE", "post-sale goal: flag off, lead not won, or wrong action type"
    # the exceptions: a single budget win-back to a refused lead, and the post-sale touches to a won lead
    if ctx.lead_status in CLOSED_STATES and not post_ok and not (
            winback and cfg.BUDGET_WINBACK and a.source == "agent" and ctx.lead_status == "refused"):
        return "LEAD_STATE", f"lead is {ctx.lead_status}"
    if a.source == "agent" and ctx.owner == "human":
        return "LEAD_STATE", "lead is owned by a human"
    if a.channel is None and a.action_type != "confirm_order":
        return "CONSENT", "no channel"
    if a.action_type == "call" and a.channel != "voice":
        return "CONSENT", f"a call must use the voice channel, not {a.channel}"
    if a.channel is not None and ctx.consents.get(a.channel) != "ok":
        return "CONSENT", f"consent on {a.channel} is {ctx.consents.get(a.channel, 'missing')}"
    continuation = a.action_type == "call" and ctx.active_call_id is not None
    # the lead said yes and its tier sold out: one offer of another tier answers that yes (no gap, a second ask)
    sold = (a.action_type == "offer" and a.goal == SOLD_OUT_GOAL and a.source == "agent" and ctx.sold_out_ok
            and SOLD_OUT_GOAL not in ctx.used_goals)
    if a.action_type not in NOT_A_TOUCH and not continuation and not post_ok:
        # the only TOUCH_CAP relaxation: one budget_answer, exactly one touch over, to an unanswered budget message
        over_ok = (answer and cfg.BUDGET_ALL and a.source == "agent" and ctx.touches < cfg.MAX_TOUCHES + 1
                   and budget_answer_over_cap(ctx.reply_to) and budget_answer_target(ctx.reply_to))
        if ctx.touches >= cfg.MAX_TOUCHES and not over_ok:
            return "TOUCH_CAP", f"{ctx.touches} touches >= {cfg.MAX_TOUCHES}"
        # the only relaxations, both of MIN_GAP: a single follow_up right after a same-day call (the next one hits
        # MIN_GAP again), and one fast reply per unanswered inbound question on its own channel (FAST_REPLY)
        handoff = (a.action_type == "follow_up" and a.goal == "call_handoff" and ctx.last_touch_type == "call"
                   and ctx.last_touch_day == ctx.sim_day)
        fast = a.action_type == "follow_up" and a.goal == "fast_reply"
        # before the buy question, one touch stays reserved for the offer
        fast_ok = (fast and cfg.FAST_REPLY and fast_reply_target(ctx.reply_to, cfg.BUDGET_TIER)
                   and a.channel == ctx.reply_to["channel"] and ctx.touches < cfg.MAX_TOUCHES - (0 if ctx.close_asked else 1))
        same = bool(ctx.reply_to) and a.channel == ctx.reply_to["channel"]
        q = ctx.latest_quote  # no quote: TEXT below denies it
        nudge_ok = (nudge and cfg.TRUST_NUDGE and same and ctx.close_asked and ctx.lead_status in ("offered", "maybe")
                    and not ctx.used_goals and nudge_target(ctx.reply_to)
                    and (ctx.budget_usd is None or q is None or Decimal(str(q.price)) <= Decimal(str(ctx.budget_usd))))
        winback_ok = (winback and cfg.BUDGET_WINBACK and same and ctx.close_asked and ctx.lead_status == "refused"
                      and "budget_winback" not in ctx.used_goals and winback_target(ctx.reply_to))
        answer_ok = (answer and cfg.BUDGET_ALL and a.source == "agent" and same and ctx.close_asked
                     and ctx.lead_status in ("offered", "maybe") and "budget_answer" not in ctx.used_goals
                     and budget_answer_target(ctx.reply_to))
        gap = ctx.last_touch_day is not None and ctx.sim_day - ctx.last_touch_day < cfg.MIN_GAP_DAYS
        # a trust nudge answers the lead's own message, so it may go the same day; a win-back obeys the gap
        if gap and not (handoff or fast_ok or nudge_ok or sold):
            return "MIN_GAP", f"last touch day {ctx.last_touch_day}, today {ctx.sim_day}"
        if fast and not fast_ok:
            return "FAST_REPLY", "no unanswered question on this channel"
        if fast and a.text is None:
            return "TEXT", "a fast reply needs its text"
        if fast and has_question(a.text):
            return "BUY_ASK_ONCE", "a fast reply carries no question"
        if fast and PRICE_PLACEHOLDER in a.text and not (
                q is not None and q.expires_day is not None and ctx.sim_day <= q.expires_day):
            return "TEXT", "price placeholder without a valid quote"
        # a lead who stated a budget never gets a price above it from a fast reply (price-question branch included)
        if (fast and cfg.BUDGET_TIER and PRICE_PLACEHOLDER in a.text and q is not None
                and (b := budget_from(ctx.reply_to["text"] or "")) is not None
                and Decimal(str(q.price)) > Decimal(str(b))):
            return "FAST_REPLY", "quote price above the stated budget"
        if (nudge and not nudge_ok) or (winback and not winback_ok) or (answer and not answer_ok):
            return "NUDGE", "not a target, flag off, or already used"
        if answer and ctx.budget_cap is None:
            return "NUDGE", "no budget"
        if nudge or winback or answer:
            if a.text is None:
                return "TEXT", "a nudge needs its text"
            if has_question(a.text):
                return "BUY_ASK_ONCE", "a nudge carries no question"
            if has_urgency(a.text):
                return "TEXT", "a nudge carries no urgency"
            if PRICE_PLACEHOLDER not in a.text or not (
                    q is not None and q.expires_day is not None and ctx.sim_day <= q.expires_day):
                return "TEXT", "a nudge needs the price placeholder and a valid quote"
            if winback and (ctx.budget_usd is None or Decimal(str(q.price)) > Decimal(str(ctx.budget_usd))):
                return "NUDGE", "quote price above the stated budget"
    if post_ok:
        if a.goal in ctx.used_goals:
            return "POST_SALE", "already sent to this lead"
        if a.goal == "post_sale_follow_up" and ctx.last_touch_type != "call":
            return "POST_SALE", "the follow-up goes only right after the call"
        if a.text is None or PRICE_PLACEHOLDER in a.text:
            return "TEXT", "a post-sale touch is a fixed text without a price"
        if a.action_type == "follow_up" and has_question(a.text):
            return "BUY_ASK_ONCE", "a written post-sale message carries no question"
    # the one exception: a single re-offer once the first offer's channel was closed by a channel-only stop
    reoffer = (a.action_type == "offer" and a.goal == REOFFER_GOAL and cfg.CHANNEL_OPTOUT and a.source == "agent"
               and ctx.reoffer_ok and REOFFER_GOAL not in ctx.used_goals)
    if a.action_type == "offer" and ctx.close_asked and not (reoffer or sold):
        return "BUY_ASK_ONCE", "buy question already asked"
    # design skor-kaldiraclari 3: the agent never names a price above the lead's budget or a price it called too high
    if (cfg.BUDGET_ALL and a.source == "agent" and a.action_type != "confirm_order" and ctx.budget_cap is not None
            and (a.action_type == "offer" or PRICE_PLACEHOLDER in (a.text or ""))
            and ctx.latest_quote is not None
            and Decimal(str(ctx.latest_quote.price)) > Decimal(str(ctx.budget_cap))):
        return "BUDGET", "quote price above the lead's budget"
    if a.action_type == "confirm_order" and (why := _order_violation(a, ctx, cfg)):
        return "ORDER", why
    if a.text is not None and (d := check_text(a.text)):
        return d.rule, d.reason
    return None


def check(a: ProposedAction, ctx: GateContext, cfg: Settings) -> ApprovedAction | Denial:
    if a.action_type == "wait":
        return Denial(rule="WAIT", reason="wait actions never reach the gate")
    if v := _violation(a, ctx, cfg):
        return Denial(rule=v[0], reason=v[1])
    if a.decision_id is None:
        return Denial(rule="DECISION", reason="no decision id, cannot build an idempotency key")
    is_confirm = a.action_type == "confirm_order"
    return ApprovedAction(
        token=_GATE_TOKEN, **a.model_dump(), idem_key=idem_key(a.lead_id, a.action_type, a.decision_id),
        # a frozen private copy: neither ctx.latest_quote nor the caller can change what was approved
        quote=FrozenQuote.of(ctx.latest_quote) if ctx.latest_quote else None,
        yes_event_id=(ctx.last_inbound or {}).get("event_id") if is_confirm else None,
        call_id=ctx.active_call_id if a.action_type == "call" else None,
        approval_id=ctx.approval_id if is_confirm else None,
    )
