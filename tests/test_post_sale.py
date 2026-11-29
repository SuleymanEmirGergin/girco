"""design satis-sonrasi: POST_SALE confirmation, one-turn welcome call and its follow-up for a won lead."""
import pytest

from agent import loop
from agent.contracts import Lead
from agent.llm.templates import fallback_message
from tests.test_loop import Router, StubPort, boot, env, ev, lead, rows, sure_signal  # noqa: F401 (env fixture)


def won(channels=("whatsapp", "voice")):
    return Lead(lead_id="L1", region="EU", channels=list(channels),
                persona={"lang": "tr", "deal_stage": "booked", "has_order": True})


async def run(env, port, ticks, on=True):
    ctx = await boot(env, port, Router(Signal=sure_signal))
    ctx.settings = ctx.settings.model_copy(update={"POST_SALE": on})
    return [await loop.tick(ctx) for _ in range(ticks)]


def kinds(port, lead_id="L1"):
    return [w[0] if w[0] != "crm" else f"crm:{w[6]}" for w in port.writes if w[1] == lead_id]


async def test_one_confirmation_then_one_call_and_one_follow_up(env):
    port = StubPort([won()], call_replies=[("Teşekkürler", True)])
    ctx = await boot(env, port, Router(Signal=sure_signal))
    ctx.settings = ctx.settings.model_copy(update={"POST_SALE": True})
    await loop.tick(ctx)
    assert rows(env.conn, "select status from leads") == [("won",)]
    assert kinds(port) == ["send", "crm:touchpoint"]  # first tick: the confirmation only
    assert port.writes[0][3] == fallback_message("post_sale_confirm", "whatsapp", "tr")
    await loop.tick(ctx)
    for _ in range(3):  # nothing more, ever
        await loop.tick(ctx)
    assert kinds(port) == ["send", "crm:touchpoint", "call", "crm:call_summary", "end_call", "send", "crm:touchpoint"]
    end = port.sent_to("L1", "end_call")[0]
    assert end[3] == "completed"  # the organizer checks voice_session_completed
    assert port.sent_to("L1", "call")[0][3] == fallback_message("post_sale_call", "voice", "tr")
    assert port.sent_to("L1")[1][3] == fallback_message("post_sale_follow_up", "whatsapp", "tr")
    assert rows(env.conn, "select goal, status from decisions order by id") == [
        ("post_sale_confirm", "done"), ("post_sale_call", "done"), ("post_sale_follow_up", "done")]


async def test_a_mixed_thread_gets_both_languages(env):
    port = StubPort([won()], batches=[[ev("e1", "L1", "Merhaba, bilet için teşekkür ederim, çok güzel", day=0),
                                       ev("e2", "L1", "Thanks, I will see you at the event, it is great", day=0)]])
    await run(env, port, 1)
    assert [w[3] for w in port.sent_to("L1")] == [fallback_message("post_sale_confirm", "whatsapp", "bilingual")]


async def test_a_turkish_thread_gets_turkish_only(env):
    port = StubPort([won()], batches=[[ev("e1", "L1", "Merhaba, bilet için teşekkür ederim, çok güzel", day=0)]])
    await run(env, port, 1)
    assert [w[3] for w in port.sent_to("L1")] == [fallback_message("post_sale_confirm", "whatsapp", "tr")]


async def test_flag_off_gets_nothing(env):
    port = StubPort([won()], call_replies=[("Teşekkürler", True)])
    await run(env, port, 3, on=False)
    assert kinds(port) == []


async def test_a_lead_not_won_gets_no_post_sale_touch(env):
    port = StubPort([lead("L2"), lead("L3")])
    ctx = await boot(env, port, Router(Signal=sure_signal))
    ctx.settings = ctx.settings.model_copy(update={"POST_SALE": True})
    async with env.pool.connection() as conn:
        await loop._refresh_leads(ctx, conn)
    env.conn.execute("update leads set status = 'refused' where lead_id = 'L3'")
    for _ in range(2):
        await loop.tick(ctx)
    assert rows(env.conn, "select count(*) from decisions where goal like 'post_sale%%'") == [(0,)]
    assert port.sent_to("L2")  # the open lead is still worked as usual


@pytest.mark.parametrize("text, type", [("STOP", "opt_out"), ("Hayır, istemiyorum", "reply")])
async def test_a_stop_or_a_no_after_the_sale_gets_nothing(env, text, type):
    port = StubPort([won()], batches=[[ev("e1", "L1", text, type=type, day=0)]], call_replies=[("Teşekkürler", True)])
    await run(env, port, 3)
    assert kinds(port) == []


async def test_a_no_on_the_call_ends_it_not_interested_without_a_follow_up(env):
    port = StubPort([won()], call_replies=[("Hayır, aramayın", True)])
    await run(env, port, 3)
    assert kinds(port) == ["send", "crm:touchpoint", "call", "crm:call_summary", "end_call"]
    assert port.sent_to("L1", "end_call")[0][3] == "not_interested"


@pytest.mark.parametrize("channels, expected", [(("whatsapp",), ["send", "crm:touchpoint"]), (("voice",), [])])
async def test_no_voice_means_no_call_and_no_written_channel_means_nothing(env, channels, expected):
    port = StubPort([won(channels)], call_replies=[("Teşekkürler", True)])
    await run(env, port, 3)
    assert kinds(port) == expected


async def test_a_call_without_a_spoken_reply_gets_no_follow_up(env):
    port = StubPort([won()])  # no call_replies: the call gets no answer
    await run(env, port, 3)
    assert kinds(port) == ["send", "crm:touchpoint", "call", "crm:call_summary", "end_call"]


async def test_a_won_lead_without_an_order_gets_nothing(env):
    port = StubPort([Lead(lead_id="L1", region="EU", channels=["whatsapp", "voice"],
                          persona={"lang": "tr", "deal_stage": "booked"})], call_replies=[("Teşekkürler", True)])
    await run(env, port, 3)
    assert kinds(port) == []


@pytest.mark.parametrize("mode, lang", [(True, "bilingual"), (False, "tr")])
async def test_a_bilingual_persona_with_a_turkish_thread_under_bilingual_mode(env, mode, lang):
    # sc_08: a Turkish-primary lead who also speaks English, whose replies were all Turkish
    lead = Lead(lead_id="L1", region="US", channels=["whatsapp", "voice"],
                persona={"lang": "tr", "also_speaks": ["tr-TR", "en-US"], "deal_stage": "booked", "has_order": True})
    port = StubPort([lead], batches=[[ev("e1", "L1", "Merhaba, bilet için teşekkür ederim, çok güzel", day=0)]])
    ctx = await boot(env, port, Router(Signal=sure_signal))
    ctx.settings = ctx.settings.model_copy(update={"POST_SALE": True, "BILINGUAL_MODE": mode})
    await loop.tick(ctx)
    assert [w[3] for w in port.sent_to("L1")] == [fallback_message("post_sale_confirm", "whatsapp", lang)]
