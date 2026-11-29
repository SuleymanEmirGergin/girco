"""BILINGUAL_MODE (design 2026-11-29 skor-kaldiraclari 1): the lead context, a sent offer and the call language."""
import pytest

from agent import loop
from agent.contracts import Lead, Signal
from agent.llm.call import VOICE_BILINGUAL_INSTRUCTION
from agent.llm.lint import LintOut
from agent.llm.write import WriterOut
from tests.test_loop import Router, StubPort, boot, env, rows, steps, sure_signal  # noqa: F401 (env: fixture)


def flags(ctx, **on):
    ctx.settings = ctx.settings.model_copy(update=on)


def persona_lead(lang="tr", also=None, channels=("email",)):
    p = {"lang": lang} | ({"also_speaks": also} if also is not None else {})
    return Lead(lead_id="L1", region="EU", channels=list(channels), persona=p)


async def _ctx_of(env, port, texts, **on):
    ctx = await boot(env, port)
    flags(ctx, **on)
    async with env.pool.connection() as conn:
        await loop._refresh_leads(ctx, conn)
        for t in texts:
            await conn.execute("insert into messages (lead_id, channel, direction, text, sim_day)"
                               " values ('L1', 'email', 'in', %s, 0)", (t,))
        return ctx, await loop._lead_ctx(ctx, conn, "L1")


async def test_flag_off_lead_ctx_is_unchanged_and_runs_no_query(env, monkeypatch):
    port = StubPort([persona_lead(also=["en"])])
    _, on = await _ctx_of(env, port, ["Is there an English session for the investors?"], BILINGUAL_MODE=True)
    assert on["dominant_lang"] == "bilingual"

    def boom(*a):
        raise AssertionError("no bilingual lookup with the flag off")

    monkeypatch.setattr(loop, "bilingual_lang", boom)
    _, off = await _ctx_of(env, port, [])
    assert "dominant_lang" not in off and off == {k: v for k, v in on.items() if k != "dominant_lang"}


async def test_lead_ctx_bilingual_then_an_explicit_request(env):
    port = StubPort([persona_lead(also=["en"])])
    _, c = await _ctx_of(env, port, ["Merhaba, etkinlik ne zaman?"], BILINGUAL_MODE=True)
    assert c["dominant_lang"] == "bilingual"
    _, c = await _ctx_of(env, port, ["lütfen sadece Türkçe yazın"], BILINGUAL_MODE=True)
    assert c["dominant_lang"] == "tr"


async def test_lead_ctx_fast_reply_mixed_becomes_bilingual(env):
    port = StubPort([persona_lead(lang="en")])
    thread = ["Merhaba, etkinlik ne zaman başlıyor?", "Is there an English session for the investors?"]
    _, c = await _ctx_of(env, port, thread, FAST_REPLY=True)
    assert c["dominant_lang"] == "mixed"  # the old value with the flag off
    _, c = await _ctx_of(env, port, [], FAST_REPLY=True, BILINGUAL_MODE=True)
    assert c["dominant_lang"] == "bilingual"


TWO_ASKS = ("Merhaba, size özel bilet teklifimiz: {{price}}. Bilet almak ister misiniz?\n\n"
            "Hi, our ticket offer for you: {{price}}. Would you like to buy a ticket?")


async def test_offer_sent_with_one_ask_in_both_languages(env):
    port = StubPort([persona_lead(also=["en"])])
    client = Router(Signal=sure_signal, WriterOut=WriterOut(text=TWO_ASKS, abstain=False),
                    LintOut=LintOut(ok=True, violations=[]))
    ctx = await boot(env, port, client)
    flags(ctx, BILINGUAL_MODE=True)
    await loop.tick(ctx)
    [send] = port.sent_to("L1")
    text = send[3]
    assert rows(env.conn, "select action_type, status from decisions where lead_id = 'L1'") == [("offer", "done")]
    tr, en = text.split("\n\n")
    assert text.count("?") == 1 and "?" in tr  # the writer's two-question text was rejected for the template
    assert tr.startswith("Merhaba") and en.startswith("Hi")
    assert tr.count("450.00 USD") == 1 and en.count("450.00 USD") == 1


@pytest.mark.parametrize("goal, action_type, text", [
    ("fast_reply", "follow_up",
     "Merhaba, etkinlik Haliç Kongre Merkezi'nde.\n\nHi, the venue is Haliç Congress Center in İstanbul."),
    ("fast_reply", "follow_up",
     "Merhaba Gökhan, sorunuz için teşekkürler, etkinlik şehir merkezinde.\n\n"
     "Thanks for your question, Gökhan, the venue is in the city centre."),
    ("fast_reply", "follow_up",
     "Merhaba, etkinlik şehir merkezinde.\n\nHi, the venue is in the city centre.\n\nBest regards,\nTeam"),
    ("fast_reply:price", "follow_up", "Merhaba, güncel bilet fiyatı {{price}}.\n\nHi, the current ticket price is {{price}}."),
    ("trust_nudge", "send_message",
     "Güzel sözleriniz için teşekkürler. Bilet fiyatı {{price}}. Almak isterseniz 'evet' yazmanız yeterli.\n\n"
     "Thank you for the kind words. The ticket price is {{price}}. If you would like to go ahead, replying 'yes' "
     "is enough."),
    ("follow_up", "follow_up", "Merhaba, daha önce yazdıklarımı görme fırsatınız oldu mu?\n\n"
                               "Hi, did you get a chance to look at my earlier message?"),
])
async def test_compliant_bilingual_writer_text_is_used(env, goal, action_type, text):
    client = Router(WriterOut=WriterOut(text=text, abstain=False), LintOut=LintOut(ok=True, violations=[]))
    ctx = await boot(env, StubPort([persona_lead(also=["en"])]), client)
    flags(ctx, BILINGUAL_MODE=True)
    lead_ctx = {"lead_id": None, "last_message": "Merhaba", "dominant_lang": "bilingual"}
    assert await loop._text(ctx, lead_ctx, goal, action_type, "email", "tr") == text


def _languages(client):
    return [c["input"][1]["content"].split("\n", 1)[0] for c in client.calls
            if c["text_format"].__name__ == "CallStep"]


@pytest.mark.parametrize("on", [False, True])
async def test_call_language_follows_the_lead_each_turn(env, on):
    client = Router(Signal=sure_signal, CallStep=steps(("Merhaba, etkinliğimizden bahsedebilir miyim?", "none"),
                                                       ("Etkinlikte yatırımcılarla tanışabilirsiniz.", "none"),
                                                       ("Teşekkürler, iyi günler.", "end")))
    port = StubPort([persona_lead(channels=("voice",))],
                    call_replies=[("Sure, tell me more about the event", False), ("English only please", False),
                                  ("Ok", False)])
    ctx = await boot(env, port, client)
    flags(ctx, BILINGUAL_MODE=on)
    await loop.tick(ctx)
    assert len(port.sent_to("L1", "call")) == 3
    if not on:
        assert _languages(client) == ["language: tr"] * 3
    else:  # Turkish first, both after the English answer, English only after the request
        assert _languages(client) == ["language: tr", f"language: {VOICE_BILINGUAL_INSTRUCTION}", "language: en"]
