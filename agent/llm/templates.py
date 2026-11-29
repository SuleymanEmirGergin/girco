"""Deterministic fallbacks: keyword signal extraction and approved message templates."""
import re

from agent.contracts import AttrSignal, Signal
from agent.safety.gate import OPT_OUT_KW, _norm, has_hedge
from agent.twin.beliefs import ATTRS

_INTENT_KW = [  # first match wins, so safety-relevant intents come first
    ("opt_out", OPT_OUT_KW),
    ("no", r"\bno\b|not interested|hay[ıi]r|istemiyorum|ilgilenmiyorum|olmaz|vazge[çc]"),
    ("maybe", r"maybe|not sure|let me think|belki|d[üu][şs][üu]n|emin de[ğg]il"),
    ("yes", r"\byes\b|\bsure\b|\bok(ay)?\b|evet|tamam|olur|kabul|isterim"),
    ("question", r"\?|how much|what is|ne kadar|ka[çc]\b|nas[ıi]l|nedir|ne zaman"),
]
_ATTR_KW = [
    ("motivation", "investor", r"yat[ıi]r[ıi]mc|investor"),
    ("motivation", "network", r"network|tan[ıi][şs]|ba[ğg]lant[ıi]|meet"),
    ("motivation", "tr_entry", r"t[üu]rkiye pazar|turkish market|enter turkey|turkey market"),
    ("motivation", "learning", r"[öo][ğg]ren|learn|e[ğg]itim"),
    ("obstacle", "time_value", r"zaman|vakit|me[şs]gul|\btime\b|\bbusy\b"),
    ("obstacle", "budget", r"b[üu]t[çc]e|budget"),
    ("obstacle", "travel", r"seyahat|yolculuk|u[çc]u[şs]|travel|flight"),
    ("price_sens", "high", r"pahal[ıi]|expensive|too much"),
]


# consent to buy without an LLM: the WHOLE message (gate._norm: lowercase, Turkish folded; then . , ! dropped) must
# be one of these clear yeses. Any other word, a negation, a question or a deflection stays 0.6. Keep it tight.
_STRONG_YES_RE = re.compile(
    r"(?:evet(?: lutfen)? )?(?:bileti |bir bilet )?(?:satin )?(?:aliyorum|alalim|alayim)(?: lutfen| tesekkurler)?"
    r"|(?:yes(?: please)? )?(?:i'?m buying|i am buying|i'?ll buy(?: it| one)?|sign me up)"
    r"(?: a ticket| one)?(?: please| thanks| thank you)?")
STRONG_YES_CONFIDENCE = 0.9  # above the gate's YES_MIN_CONFIDENCE; everything else stays at 0.6


def _strong_yes(text: str) -> bool:
    n = re.sub(r"\s+", " ", re.sub(r"[.,!]+", " ", _norm(text))).strip()
    return bool(_STRONG_YES_RE.fullmatch(n)) and not has_hedge(text)


def keyword_signal(text: str) -> Signal:
    t = text.replace("İ", "i").replace("I", "ı").lower()  # Turkish-safe lowercase
    t_en = text.lower()
    hit = lambda rx: re.search(rx, t) or re.search(rx, t_en)  # noqa: E731
    intent = next((i for i, rx in _INTENT_KW if hit(rx)), "other")
    attrs = [AttrSignal(attr=a, value=v, strength="weak") for a, v, rx in _ATTR_KW if hit(rx)]
    if intent in ("yes", "other") and _strong_yes(text):
        return Signal(intent="yes", intent_confidence=STRONG_YES_CONFIDENCE, attrs=attrs)
    return Signal(intent=intent, intent_confidence=0.6, attrs=attrs)


# approved templates: the only number allowed is the {{price}} placeholder
_T = {
    "ask": ("Merhaba, size daha uygun bir öneri sunabilmem için kısaca soruyorum: {q}",
            "Hi, so I can suggest something that fits you, a quick question: {q}"),
    "offer": ("Merhaba, size özel bir bilet teklifimiz var: {{price}}. Bilet satın almak ister misiniz?",
              "Hi, we have a ticket offer for you: {{price}}. Would you like to buy a ticket?"),
    "confirm": ("Teklifi onaylamak ister misiniz? Onayınızı bekliyorum.",
                "Would you like to confirm the offer? I am waiting for your go-ahead."),
    "human": ("Merhaba, ekibimizden biri kısa süre içinde sizinle iletişime geçecek.",
              "Hi, someone from our team will get in touch with you shortly."),
    "follow_up": ("Merhaba, daha önce yazdıklarımı görme fırsatınız oldu mu? Sorularınızı memnuniyetle yanıtlarım.",
                  "Hi, did you get a chance to look at my earlier message? Happy to answer any questions."),
    "call_handoff": ("Merhaba, az önce telefonda konuştuk. Aklınıza takılan konular olursa buradan yazabilirsiniz, memnuniyetle yanıtlarım.",
                     "Hi, we just spoke by phone. If anything is on your mind, feel free to write here and I will gladly answer."),
    "fast_reply": ("Merhaba, sorunuz için teşekkürler. Yanlış bilgi vermek istemediğim için şu an kesin bir yanıt "
                   "yazmıyorum; ayrıntılar organizatörde. Başka bir konu olursa buradan yazabilirsiniz.",
                   "Hi, thanks for your question. I do not want to give you wrong information, so I am not writing "
                   "a definite answer right now; the organizer has the details. Feel free to write here about "
                   "anything else."),
    "fast_reply:price": ("Merhaba, sizin için güncel bilet fiyatı: {{price}}. Aklınıza takılan konuları buradan "
                         "yazabilirsiniz.",
                         "Hi, the current ticket price for you is {{price}}. Feel free to write here about anything "
                         "else."),
    "fast_reply:budget": ("Merhaba, belirttiğiniz bütçeye uyan bir seçeneğimiz var: {tier}, güncel fiyatı {{price}}. "
                          "Aklınıza takılan konuları buradan yazabilirsiniz.",
                          "Hi, there is an option within the budget you mentioned: {tier}, currently {{price}}. "
                          "Feel free to write here about anything else."),
    "fast_reply:budget_none": ("Merhaba, bütçenizi paylaştığınız için teşekkürler. Açık söylemek gerekirse şu an bu "
                               "bütçeye uyan bir bilet seçeneğimiz yok. Durum değişirse buradan yazabilirsiniz.",
                               "Hi, thanks for sharing your budget. To be honest, we have no ticket option within it "
                               "right now. Feel free to write here if that changes."),
    "trust_nudge": ("Güzel sözleriniz için teşekkür ederiz. Sizin için geçerli bilet fiyatı {{price}}. Almak "
                    "isterseniz 'evet' yazmanız yeterli.",
                    "Thank you for the kind words. The ticket price that holds for you is {{price}}. If you would "
                    "like to go ahead, replying 'yes' is enough."),
    "budget_winback": ("Merhaba, kararınıza saygı duyuyoruz; yalnızca bir eksiğimizi düzeltmek için yazıyoruz. "
                       "Belirttiğiniz bütçeye uyan bir seçeneğimiz var ve bunu size daha önce göstermedik: {tier}, "
                       "güncel fiyatı {{price}}. Almak isterseniz 'evet' yazmanız yeterli. İstemezseniz yanıt "
                       "vermenize gerek yok, bu konuda tekrar yazmayacağız.",
                       "Hi, we respect your decision and are writing only to correct an omission on our side. "
                       "There is an option within the budget you mentioned that we had not shown you: {tier}, "
                       "currently {{price}}. If you would like to go ahead, replying 'yes' is enough. If not, there "
                       "is no need to answer and we will not write about this again."),
    "budget_answer": ("Merhaba, bütçenizle ilgili yazdığınızı dikkate aldık. Size daha önce göstermediğimiz, daha "
                      "uygun bir seçeneğimiz var: {tier}, güncel fiyatı {{price}}. İsterseniz 'evet' yazmanız "
                      "yeterli. Karar sizin; yanıt vermenize gerek yok.",
                      "Hi, we have taken on board what you wrote about your budget. There is a more affordable "
                      "option we had not shown you: {tier}, currently {{price}}. If you would like to go ahead, "
                      "replying 'yes' is enough. The decision is yours; there is no need to reply."),
    # design satis-sonrasi: fixed service texts for a won lead, no price, no buy question, no travel word
    # sc_06: the lead's yes could not become an order because its tier sold out; one question, in Turkish only
    "sold_out_alt": ("Merhaba, onayınız için teşekkür ederiz. Seçtiğiniz bilet türünün kontenjanı doldu, bu yüzden "
                     "siparişinizi tamamlayamadık. Size açık olan seçenek {{price}}. Bu seçenekle devam etmek ister "
                     "misiniz?",
                     "Hi, thank you for your yes. The ticket type you chose is now full, so we could not complete your "
                     "order. The option still open for you is {{price}}. To go ahead with it, replying 'yes' is "
                     "enough."),
    "post_sale_confirm": ("Merhaba, bilet siparişiniz onaylandı, teşekkür ederiz. Bundan sonra size satış amaçlı "
                          "yazmayacağız. Ekibimiz etkinlik öncesinde sizi bilgilendirecek.",
                          "Hi, your ticket order is confirmed, thank you. We will not write to you about sales from "
                          "this point. Our team will keep you informed before the event."),
    "post_sale_call": ("Merhaba, bilet siparişiniz onaylandı, aramıza hoş geldiniz. Bu bir satış araması değil. "
                       "Ekibimiz etkinlik öncesinde sizi bilgilendirecek. Sizinle Türkçe mi İngilizce mi iletişim "
                       "kuralım?",
                       "Hi, your ticket order is confirmed, welcome. This is not a sales call. Our team will keep you "
                       "informed before the event. Would you like us to keep in touch in Turkish or in English?"),
    "post_sale_follow_up": ("Merhaba, az önce telefonda konuştuk, teşekkür ederiz. Bilet siparişiniz onaylı. "
                            "Ekibimiz etkinlik öncesinde sizi bilgilendirecek.",
                            "Hi, we just spoke by phone, thank you. Your ticket order is confirmed. Our team will "
                            "keep you informed before the event."),
}
_Q = {
    "motivation": ("Etkinlikten en çok ne bekliyorsunuz?", "What do you hope to get out of the event?"),
    "obstacle": ("Katılımınızı en çok ne zorlaştırıyor?", "What is the main thing that makes attending hard?"),
    "price_sens": ("Bilet bütçeniz konusunda nasıl bir beklentiniz var?", "What are your expectations on ticket budget?"),
    "channel": ("Size hangi kanaldan yazmamız daha uygun?", "Which channel suits you best for contact?"),
    "readiness": ("Karar vermek için ne kadar zamana ihtiyacınız var?", "How much time do you need to decide?"),
    "team": ("Ekibinizle mi katılmayı düşünüyorsunuz?", "Are you planning to attend with your team?"),
    "stand": ("Etkinlikte stand açmayı düşünür müsünüz?", "Would you consider having a stand at the event?"),
}


def _kind(goal: str) -> str:
    if goal in ATTRS:
        return "ask"
    if goal in ("human", "confirm", "call_handoff", "fast_reply", "fast_reply:price", "fast_reply:budget",
                "fast_reply:budget_none", "trust_nudge", "budget_winback", "budget_answer", "post_sale_confirm", "sold_out_alt",
                "post_sale_call", "post_sale_follow_up"):
        return goal
    if goal == "offer" or goal in ATTRS["motivation"]:  # offer angle
        return "offer"
    return "follow_up"


# the bilingual offer asks to buy once, in the Turkish part (design skor-kaldiraclari 1.4)
_OFFER_EN_NO_ASK = "Hi, we have a ticket offer for you: {{price}}. To go ahead, replying 'yes' is enough."


def fallback_message(goal: str, channel: str, lang: str) -> str:
    if lang in ("mixed", "bilingual"):  # bilingual thread: the complete Turkish text, then the complete English one
        en = (_OFFER_EN_NO_ASK if lang == "bilingual" and _kind(goal) == "offer"
              else fallback_message(goal, channel, "en"))
        return f"{fallback_message(goal, channel, 'tr')}\n\n{en}"
    i = 0 if lang == "tr" else 1
    k = _kind(goal)
    tpl = _T[k][i]
    return tpl.replace("{q}", _Q[goal][i]) if k == "ask" else tpl
