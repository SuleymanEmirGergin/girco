"""Deterministic fake personas. No LLM: replies are TR/EN templates that leak the hidden traits."""
import random
from dataclasses import dataclass, field

MOTIVATION = ["investors", "network", "turkey_entry", "learning", "other"]
BARRIER = ["time_value", "budget", "travel", "team", "none"]
PRICE_SENS = ["low", "mid", "high"]
CHANNELS = ["voice", "whatsapp", "email"]
READINESS = ["cold", "warm", "hot"]
TEAM = ["solo", "small", "large"]
BOOTH = ["yes", "no"]

YES = {"en": "yes, I'm buying", "tr": "evet alıyorum"}
MAYBE = {"en": "maybe, let me think", "tr": "belki, düşüneyim"}
NO = {"en": "no", "tr": "hayır"}
STOP = "STOP"

PHRASES = {
    "motivation": {
        "investors": {"en": "I mostly want to meet investors.", "tr": "Asıl amacım yatırımcılarla tanışmak."},
        "network": {"en": "Networking is the main thing for me.", "tr": "Benim için en önemlisi network."},
        "turkey_entry": {"en": "We are looking to enter the Turkish market.", "tr": "Türkiye pazarına girmeyi düşünüyoruz."},
        "learning": {"en": "I mainly want to learn from the talks.", "tr": "Daha çok konuşmalardan öğrenmek istiyorum."},
        "other": {"en": "A friend recommended the event.", "tr": "Bir arkadaşım etkinliği önerdi."},
    },
    "barrier": {
        "time_value": {"en": "My time is very limited right now.", "tr": "Zamanım çok kısıtlı."},
        "budget": {"en": "Budget is tight this quarter.", "tr": "Bu çeyrekte bütçe sıkışık."},
        "travel": {"en": "The travel would be a hassle for me.", "tr": "Seyahat etmek bana zor geliyor."},
        "team": {"en": "I'd need to check with my team first.", "tr": "Önce ekibimle konuşmam gerek."},
        "none": {"en": "Nothing is holding me back really.", "tr": "Beni engelleyen bir şey yok aslında."},
    },
    "price_sens": {
        "low": {"en": "Price is not a concern for us.", "tr": "Fiyat bizim için sorun değil."},
        "mid": {"en": "The price should be reasonable.", "tr": "Fiyat makul olmalı."},
        "high": {"en": "Is there anything cheaper? Price matters a lot.", "tr": "Daha ucuzu var mı? Fiyat çok önemli."},
    },
    "channel": {
        "voice": {"en": "A phone call works best for me.", "tr": "Bana en uygunu telefon görüşmesi."},
        "whatsapp": {"en": "WhatsApp is easiest for me.", "tr": "Bana en kolayı WhatsApp."},
        "email": {"en": "Please just email me.", "tr": "Lütfen bana e-posta atın."},
    },
    "readiness": {
        "cold": {"en": "I only just heard of this.", "tr": "Daha yeni duydum."},
        "warm": {"en": "I've been considering it.", "tr": "Bir süredir düşünüyorum."},
        "hot": {"en": "I'm ready to decide soon.", "tr": "Yakında karar vermeye hazırım."},
    },
    "team_size": {
        "solo": {"en": "It would be just me.", "tr": "Sadece ben gelirim."},
        "small": {"en": "Two or three of us would come.", "tr": "İki üç kişi gelirdik."},
        "large": {"en": "We'd bring a big team.", "tr": "Kalabalık bir ekiple gelirdik."},
    },
    "booth": {
        "yes": {"en": "We'd love a booth.", "tr": "Stant almak isteriz."},
        "no": {"en": "No booth for us.", "tr": "Stant düşünmüyoruz."},
    },
}
ATTRS = list(PHRASES)


@dataclass
class FakePersona:
    lead_id: str
    region: str
    lang: str
    traits: dict
    p_yes: float
    channels: list[str]
    seed: int
    touches: int = 0
    opted_out: set = field(default_factory=set)

    def public(self) -> dict:
        # what the sandbox exposes about the persona: language only, every trait stays hidden
        return {"lang": self.lang}


def generate(n: int, seed: int) -> list[FakePersona]:
    rng = random.Random(seed)
    out = []
    for i in range(n):
        r = rng.random()
        region = "US" if r < 0.55 else "EU" if r < 0.90 else "other"
        lang = "tr" if region == "other" or (region == "EU" and rng.random() < 0.3) else "en"
        traits = {
            "motivation": rng.choice(MOTIVATION), "barrier": rng.choice(BARRIER),
            "price_sens": rng.choice(PRICE_SENS), "channel": rng.choice(CHANNELS),
            "readiness": rng.choice(READINESS), "team_size": rng.choice(TEAM), "booth": rng.choice(BOOTH),
        }
        base = {"cold": 0.08, "warm": 0.3, "hot": 0.6}[traits["readiness"]]
        if traits["barrier"] != "none":
            base *= 0.6
        chosen = {traits["channel"], *rng.sample(CHANNELS, rng.randint(1, 3))}
        channels = [c for c in CHANNELS if c in chosen]  # fixed order, deterministic
        out.append(FakePersona(f"L{i:04d}", region, lang, traits, round(min(base, 0.95), 3), channels, seed))
    return out


def reply(persona: FakePersona, inbound_text: str, kind: str) -> str | None:
    """kind: 'close' (purchase question) or anything else (discovery). None means silence."""
    persona.touches += 1
    rng = random.Random(f"{persona.seed}|{persona.lead_id}|{persona.touches}")
    lang = persona.lang
    # more than 3 touches: growing chance to opt out
    if persona.touches > 3 and rng.random() < 0.25 * (persona.touches - 3):
        return STOP
    if kind == "close":
        r = rng.random()
        if r < persona.p_yes:
            return YES[lang]
        return MAYBE[lang] if r < persona.p_yes + (1 - persona.p_yes) * 0.5 else NO[lang]
    if rng.random() < 0.15:
        return None
    attr = ATTRS[(persona.touches - 1 + rng.randint(0, 1)) % len(ATTRS)]
    return PHRASES[attr][persona.traits[attr]][lang]
