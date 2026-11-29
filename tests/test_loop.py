import os

os.environ.setdefault("FAKE_ADMIN", "1")  # before fake_sandbox.app is imported (e2e test uses /admin/reset)

from decimal import Decimal  # noqa: E402
from types import SimpleNamespace  # noqa: E402

import httpx  # noqa: E402
import pytest  # noqa: E402

from agent import db, loop  # noqa: E402
from agent.twin import policy  # noqa: E402
from agent.config import Settings  # noqa: E402
from agent.contracts import CallTurn, Event, Lead, Quote, SandboxForbidden, SandboxRetryable, Signal  # noqa: E402
from agent.llm.call import CallStep  # noqa: E402
from agent.llm.provider import LLM  # noqa: E402
from agent.twin.policy import Decision  # noqa: E402
from agent.llm.templates import keyword_signal  # noqa: E402
from agent.sandbox.client import HttpSandbox  # noqa: E402
from tests.conftest import TEST_DATABASE_URL  # noqa: E402

POLICIES = {"banned_claims": [], "ticket_types": [{"ticket_type": "general", "list_price": 450, "currency": "USD"}]}


def _usage():
    return SimpleNamespace(input_tokens=10, output_tokens=10, input_tokens_details=None)


def message_of(kw) -> str:
    user = kw["input"][1]["content"]
    return user.split("<<<\n", 1)[1].split("\n>>>", 1)[0] if "<<<\n" in user else user


def sure_signal(kw):
    """Keyword intent with high confidence, as a working extractor would return."""
    s = keyword_signal(message_of(kw))
    return Signal(intent=s.intent, intent_confidence=0.95, attrs=s.attrs)


class Router:
    """Fake OpenAI client: answers by output schema name; anything unrouted fails (-> fallbacks)."""

    def __init__(self, **by_schema):
        self.by, self.calls = by_schema, []
        self.responses = self

    async def parse(self, **kw):
        self.calls.append(kw)
        f = self.by.get(kw["text_format"].__name__)
        if f is None:
            raise RuntimeError("provider down")
        return SimpleNamespace(output_parsed=f(kw) if callable(f) else f, usage=_usage())


class StubPort:
    def __init__(self, leads, batches=(), send_errors=(), call_replies=(), call_errors=(), quote_errors=()):
        self.leads, self.batches = leads, list(batches)
        self.send_errors, self.call_replies = list(send_errors), list(call_replies)
        self.call_errors, self.quote_errors = list(call_errors), list(quote_errors)
        self.writes, self.polls = [], 0

    async def list_leads(self):
        return self.leads

    async def clock_day(self):
        return 0  # the run clock never moves past the events' days here

    async def request_eligibility(self, lead_id, tier_id, idem_key):
        self.writes.append(("eligibility", lead_id, tier_id, idem_key))

    async def poll_events(self, cursor):
        self.polls += 1
        return (self.batches.pop(0) if self.batches else []), str(self.polls)

    async def get_policies(self):
        return POLICIES

    async def create_quote(self, lead_id, ticket_type, idem_key):
        self.writes.append(("quote", lead_id, idem_key))
        if self.quote_errors and (e := self.quote_errors.pop(0)):
            raise e
        return Quote(quote_id=f"Q-{idem_key[:8]}", lead_id=lead_id, ticket_type=ticket_type, price=Decimal("450"),
                     currency="USD", expires_day=30, raw={})

    async def send_message(self, lead_id, channel, text, idem_key):
        self.writes.append(("send", lead_id, channel, text, idem_key))
        if self.send_errors and (e := self.send_errors.pop(0)):
            raise e
        return "M1"

    async def call_turn(self, lead_id, call_id, utterance, idem_key):
        self.writes.append(("call", lead_id, call_id, utterance, idem_key))
        if self.call_errors and (e := self.call_errors.pop(0)):
            raise e
        reply = self.call_replies.pop(0) if self.call_replies else None
        reply, ended = reply if isinstance(reply, tuple) else (reply, reply is None)
        return CallTurn(call_id="C1", reply_text=reply, ended=ended)

    async def confirm_order(self, lead_id, quote_id, idem_key, approval_id=None):
        self.writes.append(("confirm", lead_id, quote_id, idem_key, approval_id))
        return {"order_id": "O1", "status": "confirmed"}

    async def upsert_crm(self, lead_id, status, notes, quote_id, idem_key, kind="touchpoint", fields=None):
        self.writes.append(("crm", lead_id, status, quote_id, idem_key, fields, kind))

    async def end_call(self, lead_id, call_id, disposition, idem_key):
        self.writes.append(("end_call", lead_id, call_id, disposition, idem_key))

    async def list_meeting_slots(self):
        return [{"slot_id": "meet_01", "type": "Investor matchmaking REQUEST", "date": "2027-05-15",
                 "start_time": "15:00", "available": 1},
                {"slot_id": "meet_03", "type": "Founder office hours REQUEST", "date": "2027-05-16",
                 "start_time": "13:00", "available": 1}]

    async def request_matchmaking(self, lead_id, slot_id, note, idem_key):
        self.writes.append(("matchmaking", lead_id, slot_id, note, idem_key))
        return {"request_id": f"orq_{lead_id}", "state": "requested"}

    async def list_matchmaking_requests(self):
        return [{"request_id": f"orq_{w[1]}", "lead_id": w[1], "slot_id": w[2], "state": "requested"}
                for w in self.writes if w[0] == "matchmaking"]

    def sent_to(self, lead_id, kind="send"):
        return [w for w in self.writes if w[0] == kind and w[1] == lead_id]


def lead(lead_id, channels=("whatsapp",), region="EU", lang="tr"):
    return Lead(lead_id=lead_id, region=region, persona={"lang": lang}, channels=list(channels))


def ev(event_id, lead_id, text=None, type="reply", channel="whatsapp", day=1):
    return Event(event_id=event_id, lead_id=lead_id, type=type, channel=channel, text=text, sim_day=day, payload={})


@pytest.fixture
async def env(db_conn, tmp_path):
    s = Settings(_env_file=None, DATABASE_URL=TEST_DATABASE_URL, CONCURRENCY=4, KILL_FILE=str(tmp_path / "KILL"),
                 TICK_INTERVAL_S=0)
    pool = await db.pool(s)
    yield SimpleNamespace(s=s, pool=pool, conn=db_conn, tmp=tmp_path)
    await pool.close()


async def boot(env, port, client=None):
    return await loop.boot(env.s, env.pool, port, LLM(env.s, env.pool.connection, client=client or Router()))


def rows(conn, sql, *args):
    return conn.execute(sql, args).fetchall()


async def test_opt_out_in_same_batch_blocks_action(env):
    port = StubPort([lead("L1"), lead("L2")], batches=[[
        ev("e1", "L1", "evet alıyorum"), ev("e2", "L1", "STOP", type="opt_out")]])
    ctx = await boot(env, port, Router(Signal=sure_signal))
    await loop.tick(ctx)
    assert port.sent_to("L1") == [] and port.sent_to("L1", "confirm") == []
    assert port.sent_to("L2")  # the loop does act on other leads
    assert rows(env.conn, "select status from leads where lead_id = 'L1'") == [("opted_out",)]
    assert rows(env.conn, "select state from consents where lead_id = 'L1' and channel = 'whatsapp'") == [("opted_out",)]
    assert rows(env.conn, "select count(*) from decisions where lead_id = 'L1'") == [(0,)]


async def test_duplicate_event_processed_once(env):
    dup = ev("e5", "L1", "belki, düşüneyim")
    port = StubPort([lead("L1")], batches=[[], [dup, dup], [dup]])
    ctx = await boot(env, port)
    for _ in range(3):
        await loop.tick(ctx)
    assert rows(env.conn, "select count(*) from events where event_id = 'e5'") == [(1,)]
    assert rows(env.conn, "select count(*) from messages where direction = 'in'") == [(1,)]
    assert rows(env.conn, "select count(*) from twin_snapshots where cause_event_id = 'e5'") == [(1,)]
    assert rows(env.conn, "select count(*) from decisions where actual is not null") == [(1,)]


async def test_human_owned_lead_skipped(env):
    env.conn.execute("insert into leads (lead_id, region, owner) values ('L1', 'EU', 'human')")
    port = StubPort([lead("L1"), lead("L2")], batches=[[
        ev("u2", "L2", type="lead_unlocked", channel=None, day=0), ev("e1", "L1", "evet alıyorum")]])
    ctx = await boot(env, port, Router(Signal=sure_signal))
    await loop.tick(ctx)
    assert rows(env.conn, "select owner from leads where lead_id = 'L1'") == [("human",)]
    assert rows(env.conn, "select count(*) from decisions where lead_id = 'L1'") == [(0,)]
    assert [w for w in port.writes if w[1] == "L1" and w[0] != "crm"] == []
    assert port.sent_to("L2")


async def test_human_message_goes_through_gate(env):
    env.conn.execute("insert into leads (lead_id, region, owner) values ('L1', 'EU', 'human')")
    env.conn.execute("insert into consents (lead_id, channel, state) values ('L1', 'whatsapp', 'ok')")
    env.conn.execute("insert into human_commands (lead_id, kind, channel, text) values"
                     " ('L1', 'message', 'whatsapp', 'Size %100 garanti veriyoruz'),"
                     " ('L1', 'message', 'whatsapp', 'Merhaba, sorunuz var mı?')")
    port = StubPort([lead("L1")])
    ctx = await boot(env, port)
    await loop.tick(ctx)
    cmds = rows(env.conn, "select status from human_commands order by id")
    assert cmds == [("denied",), ("done",)]
    assert rows(env.conn, "select rule from gate_log where lead_id = 'L1'") == [("TEXT",)]
    sends = port.sent_to("L1")
    assert [w[3] for w in sends] == ["Merhaba, sorunuz var mı?"]
    assert rows(env.conn, "select source, status from decisions where lead_id = 'L1' order by id") == [
        ("human", "denied"), ("human", "done")]


async def test_prediction_scored_when_reply_arrives(env):
    port = StubPort([lead("L1")], batches=[[], [ev("e9", "L1", "belki, düşüneyim")]])
    ctx = await boot(env, port)
    await loop.tick(ctx)
    [(pred, actual)] = rows(env.conn, "select predicted, actual from decisions where lead_id = 'L1'")
    assert pred and actual is None
    await loop.tick(ctx)
    [(actual, brier)] = rows(env.conn, "select actual, brier from decisions where lead_id = 'L1' and predicted <> '{}'")
    from agent.twin.response_model import brier as brier_of
    assert actual == "maybe" and brier == pytest.approx(brier_of(pred, "maybe"), abs=1e-5)


async def test_kill_file_pauses_ticks(env, tmp_path):
    port = StubPort([lead("L1")])
    ctx = await boot(env, port)
    (tmp_path / "KILL").write_text("stop")
    st = await loop.tick(ctx)
    assert st.skipped and port.polls == 0 and port.writes == []
    (tmp_path / "KILL").unlink()
    env.conn.execute("insert into kv (key, value) values ('paused', 'true')")
    assert (await loop.tick(ctx)).skipped and port.polls == 0
    env.conn.execute("update kv set value = 'false' where key = 'paused'")
    st = await loop.tick(ctx)
    assert not st.skipped and port.polls == 1 and port.sent_to("L1")


async def test_restart_resumes_pending_without_duplicates(env):
    port1 = StubPort([lead("L1")], send_errors=[SandboxRetryable(503, "busy")])
    ctx = await boot(env, port1)
    await loop.tick(ctx)
    [first] = port1.sent_to("L1")
    assert rows(env.conn, "select status from decisions where lead_id = 'L1'") == [("pending",)]
    env.conn.execute("update decisions set next_attempt_at = now() where status = 'pending'")  # backoff elapsed

    port2 = StubPort([lead("L1")])  # a fresh process after a crash
    ctx2 = await boot(env, port2)
    await loop.tick(ctx2)
    await loop.tick(ctx2)
    [again] = port2.sent_to("L1")
    assert again[2:] == first[2:]  # same channel, same text, same idempotency key
    assert port2.sent_to("L1", "quote") == []  # the quote is not re-created either
    assert rows(env.conn, "select status from decisions where lead_id = 'L1'") == [("done",)]


@pytest.mark.parametrize("yes, ordered", [("evet alıyorum", True), ("evet ama önce ekibime sorayım", False)])
async def test_call_turn_confirm_goes_through_gate(env, yes, ordered):
    steps = iter([CallStep(utterance="Merhaba, etkinliğimizden bahsedebilir miyim?", propose="none"),
                  CallStep(utterance="Bilet {{price}}, satın almak ister misiniz?", propose="quote"),
                  CallStep(utterance="Harika, onaylıyorum.", propose="confirm")])
    client = Router(CallStep=lambda kw: next(steps), Signal=sure_signal)
    port = StubPort([lead("L1", channels=("voice",))], call_replies=["Tabii, dinliyorum", yes])
    ctx = await boot(env, port, client)
    await loop.tick(ctx)
    calls = port.sent_to("L1", "call")
    assert [c[2] for c in calls] == [None, "C1"]
    assert "450.00 USD" in calls[1][3]
    # no confirm inside the call: the order waits for the server's recorded approval (422 and a frozen lead otherwise)
    assert port.sent_to("L1", "confirm") == []
    if ordered:  # like the real run, the server records the yes to the priced quote as an event
        [(qid,)] = rows(env.conn, "select quote_id from quotes where lead_id = 'L1'")
        port.batches = [[Event(event_id="evt_appr", lead_id="L1", type="approval", channel=None, text=None, sim_day=0,
                               payload={"raw": {"event_type": "customer.approval_recorded",
                                                "payload": {"quote_id": qid, "approval_id": "appr_1"}}})]]
        await loop.tick(ctx)
    confirms = port.sent_to("L1", "confirm")
    status = rows(env.conn, "select status from decisions where lead_id = 'L1' and action_type = 'confirm_order'")
    if ordered:
        assert len(confirms) == 1 and confirms[0][-1] == "appr_1" and status == [("done",)]
        assert rows(env.conn, "select yes_event_id from orders where lead_id = 'L1'") == [("evt_appr",)]
    else:  # a hedged yes: the server records no approval, so no order is even attempted
        assert confirms == [] and status == []


@pytest.mark.parametrize("on", [False, True])
async def test_three_ticks_against_fake_sandbox_no_violations(env, on, monkeypatch):
    from fake_sandbox import app as fake

    if on:  # voice wins ties, so leads with a text channel are called too and a handoff can follow
        monkeypatch.setattr(policy, "CHANNEL_TIE_ORDER", ("email", "whatsapp", "voice"))

    sb = HttpSandbox("http://fake", "k")
    await sb._http.aclose()
    sb._http = httpx.AsyncClient(transport=httpx.ASGITransport(app=fake.app), base_url="http://fake")
    try:
        r = await sb._http.post("/admin/reset", json={"seed": 3, "n_leads": 200, "chaos": False})
        assert r.status_code == 200
        ctx = await boot(env, sb, Router(Signal=sure_signal))
        flags(ctx, *(FLAGS if on else ()))
        stats = [await loop.tick(ctx) for _ in range(3)]
        m = (await sb._http.get("/metrics")).json()
    finally:
        await sb.aclose()
    assert sum(s.actions for s in stats) > 0
    assert m["violations"] == 0 and m["duplicate_orders"] == 0, m["violation_log"]
    if on:  # the post-call handoff really ran against the fake
        assert rows(env.conn, "select count(*) from decisions where goal = 'call_handoff' and status = 'done'")[0][0] > 0
    assert m["orders"] > 0  # quote -> hold -> confirm went through with the customer's recorded approval
    assert rows(env.conn, "select coalesce(max(n), 0) from (select count(*) n from orders group by lead_id) t")[0][0] <= 1
    assert rows(env.conn, "select count(*) from incidents where kind not in ('crm_sync_failed')") == [(0,)]
    # the call agent is down (no CallStep route): calls still go out on templates (first turn by goal), and
    # violations == 0 above shows a templated call never confirmed without the gate's yes
    assert rows(env.conn, "select count(*) from decisions where action_type = 'call'")[0][0] > 0
    assert rows(env.conn, "select count(*) from messages where channel = 'voice' and direction = 'out'"
                          " and text ~ '[0-9]' and decision_id in (select id from decisions where action_type = 'call'"
                          " and goal not like 'offer:%%')") == [(0,)]  # only the priced offer turn carries a number


async def test_refit_after_200_scored_outcomes(env):
    port = StubPort([lead("L1")])
    ctx = await boot(env, port)
    env.conn.execute("insert into leads (lead_id, region) values ('L1', 'EU') on conflict do nothing")
    pred = '{"yes": 0.2, "maybe": 0.2, "no": 0.2, "opt_out": 0.2, "silence": 0.2}'
    for i in range(200):
        env.conn.execute(
            "insert into decisions (lead_id, sim_day, action_type, channel, goal, predicted, actual, status)"
            " values ('L1', 1, %s, 'email', 'investor', %s, %s, 'done')",
            ("offer" if i % 2 else "ask", pred, ("yes", "no", "silence", "maybe")[i % 4]))
    async with env.pool.connection() as conn:
        await loop._refit(ctx, conn)
    assert ctx.model.n_fitted == 200
    assert rows(env.conn, "select value->>'n_fitted' from kv where key = 'response_model'") == [("200",)]
    async with env.pool.connection() as conn:
        await loop._refit(ctx, conn)  # no new outcomes: no second refit
    assert rows(env.conn, "select value from kv where key = 'refit_n'") == [(200,)]


def steps(*items):
    it = iter([CallStep(utterance=u, propose=p) for u, p in items])
    return lambda kw: next(it)


async def test_call_yes_to_greeting_gives_no_confirm(env):
    client = Router(CallStep=steps(("Merhaba, etkinliğimizden bahsedebilir miyim?", "none")), Signal=sure_signal)
    port = StubPort([lead("L1", channels=("voice",))], call_replies=[("Evet, tabii", True)])
    ctx = await boot(env, port, client)
    await loop.tick(ctx)
    assert len(port.sent_to("L1", "call")) == 1
    assert port.sent_to("L1", "confirm") == [] and port.sent_to("L1", "quote") == []  # quote is created lazily
    assert rows(env.conn, "select count(*) from decisions where action_type = 'confirm_order'") == [(0,)]
    assert rows(env.conn, "select close_asked from leads where lead_id = 'L1'") == [(False,)]


async def test_pending_retry_denied_when_opt_out_arrives_next_poll(env):
    port = StubPort([lead("L1")], batches=[[], [ev("e1", "L1", "STOP", type="opt_out", day=1)]],
                    send_errors=[SandboxRetryable(503, "busy")])
    ctx = await boot(env, port)
    await loop.tick(ctx)
    assert rows(env.conn, "select status from decisions where lead_id = 'L1'") == [("pending",)]
    env.conn.execute("update decisions set next_attempt_at = now() where status = 'pending'")
    await loop.tick(ctx)
    assert len(port.sent_to("L1")) == 1  # only the failed first attempt, never a resend after the opt-out
    [(status, reason)] = rows(env.conn, "select status, deny_reason from decisions where lead_id = 'L1'")
    assert status == "denied" and "stale_approval" in reason


async def test_resumed_call_reply_stop_opts_out_voice(env, monkeypatch):
    monkeypatch.setattr(policy, "CHANNEL_TIE_ORDER", ("email", "whatsapp", "voice"))  # this test is about a call
    client = Router(CallStep=steps(("Merhaba, etkinliğimizden bahsedebilir miyim?", "none")), Signal=sure_signal)
    port = StubPort([lead("L1", channels=("voice", "email"))], call_errors=[SandboxRetryable(0, "timeout")],
                    call_replies=[("STOP", True)])
    ctx = await boot(env, port, client)
    await loop.tick(ctx)
    assert rows(env.conn, "select status from decisions where lead_id = 'L1'") == [("pending",)]
    env.conn.execute("update decisions set next_attempt_at = now() where status = 'pending'")
    await loop.tick(ctx)  # the outbox re-sends the turn; its stored reply must go through the intent pipeline
    assert rows(env.conn, "select state from consents where lead_id = 'L1' and channel = 'voice'") == [("opted_out",)]
    assert rows(env.conn, "select status from leads where lead_id = 'L1'") == [("opted_out",)]
    assert rows(env.conn, "select count(*) from messages where direction = 'in' and event_id is null") == [(0,)]
    assert port.sent_to("L1") == []  # nothing else was sent to the lead after the STOP


async def test_ask_call_price_blocked_when_close_asked(env):
    client = Router(CallStep=steps(("Merhaba, bir sorum olacak.", "none"),
                                   ("Bilet {{price}}, satın almak ister misiniz?", "quote")), Signal=sure_signal)
    port = StubPort([lead("L1", channels=("voice",))], call_replies=[("Tabii", False)])
    ctx = await boot(env, port, client)
    env.conn.execute("insert into leads (lead_id, region, close_asked, persona) values ('L1', 'EU', true, '{}')")
    env.conn.execute("insert into consents (lead_id, channel, state) values ('L1', 'voice', 'ok')")
    d = Decision(action_type="ask", channel="voice", goal="team", values={}, predicted={})
    async with env.pool.connection() as conn:
        await loop._call(ctx, conn, "L1", d)
    calls = port.sent_to("L1", "call")
    # the priced turn is replaced by the closing template, and a closing turn after turn 0 is never sent
    assert len(calls) == 1 and "{{price}}" not in calls[0][3] and "USD" not in calls[0][3]
    assert port.sent_to("L1", "quote") == []


async def test_quote_403_freezes_lead_without_retrying(env):
    port = StubPort([lead("L1")], quote_errors=[SandboxForbidden(403, "no")])
    ctx = await boot(env, port)
    await loop.tick(ctx)
    await loop.tick(ctx)
    assert len(port.sent_to("L1", "quote")) == 1 and port.sent_to("L1") == []
    assert rows(env.conn, "select status from leads where lead_id = 'L1'") == [("frozen",)]
    assert rows(env.conn, "select status from decisions where lead_id = 'L1'") == [("denied",)]
    assert rows(env.conn, "select rule from gate_log") == [("SANDBOX_403",)]


async def test_human_command_after_crash_reuses_its_decision(env):
    env.conn.execute("insert into leads (lead_id, region, owner) values ('L1', 'EU', 'human')")
    env.conn.execute("insert into consents (lead_id, channel, state) values ('L1', 'whatsapp', 'ok')")
    env.conn.execute("insert into human_commands (lead_id, kind, channel, text)"
                     " values ('L1', 'message', 'whatsapp', 'Merhaba')")
    port = StubPort([lead("L1")])
    ctx = await boot(env, port)
    await loop.tick(ctx)
    env.conn.execute("update human_commands set status = 'new'")  # crash after send, before marking it done
    await loop.tick(ctx)
    assert len(port.sent_to("L1")) == 1
    assert rows(env.conn, "select count(*) from decisions where lead_id = 'L1'") == [(1,)]
    assert rows(env.conn, "select status from human_commands") == [("done",)]


@pytest.mark.parametrize("third", [("Size e-posta ile detay göndereyim mi?", "end"), None])
async def test_yes_to_later_non_price_turn_never_orders(env, third):
    items = [("Merhaba, etkinliğimizden bahsedebilir miyim?", "none"),
             ("Bilet {{price}}, satın almak ister misiniz?", "quote")]
    if third:
        items.append(third)  # else: the call LLM fails on turn 2 -> closing template, which is not sent (hang up)
    client = Router(CallStep=steps(*items), Signal=sure_signal)
    port = StubPort([lead("L1", channels=("voice",))],
                    call_replies=[("Tabii", False), ("Konum neresi?", False), ("Evet", True)])
    ctx = await boot(env, port, client)
    await loop.tick(ctx)
    assert len(port.sent_to("L1", "call")) == (3 if third else 2)  # with third: "Evet" heard after a non-price turn
    assert port.sent_to("L1", "confirm") == []
    assert rows(env.conn, "select count(*) from orders") == [(0,)]


async def test_priced_call_turn_sent_by_outbox_sets_close_asked(env):
    client = Router(CallStep=steps(("Merhaba, etkinliğimizden bahsedebilir miyim?", "none"),
                                   ("Bilet {{price}}, satın almak ister misiniz?", "quote")), Signal=sure_signal)
    port = StubPort([lead("L1", channels=("voice",))], call_errors=[None, SandboxRetryable(503, "busy")],
                    call_replies=[("Tabii", False), ("Bakarım", True)])
    ctx = await boot(env, port, client)
    await loop.tick(ctx)
    env.conn.execute("update decisions set next_attempt_at = now() where status = 'pending'")
    await loop.tick(ctx)
    assert [c for c in port.sent_to("L1", "call") if "450.00 USD" in c[3]]  # the price went out via the outbox
    assert rows(env.conn, "select status, close_asked from leads where lead_id = 'L1'") == [("offered", True)]


async def test_resume_sends_nothing_else_to_a_lead_after_its_call_turn(env, monkeypatch):
    """Two outbox rows for one lead: a call turn whose reply is STOP, then a human message. The message must
    wait until the STOP is applied, and is then denied by the executor's re-check, never sent."""
    monkeypatch.setattr(policy, "CHANNEL_TIE_ORDER", ("email", "whatsapp", "voice"))  # this test is about a call
    client = Router(CallStep=steps(("Merhaba, etkinliğimizden bahsedebilir miyim?", "none")), Signal=sure_signal)
    port = StubPort([lead("L1", channels=("voice", "whatsapp"))], call_errors=[SandboxRetryable(0, "timeout")],
                    call_replies=[("STOP", True)], send_errors=[SandboxRetryable(503, "busy")])
    ctx = await boot(env, port, client)
    await loop.tick(ctx)  # the call turn is pending in the outbox
    env.conn.execute("insert into human_commands (lead_id, kind, channel, text)"
                     " values ('L1', 'message', 'whatsapp', 'Merhaba, sorunuz var mı?')")
    async with env.pool.connection() as conn:
        await loop._human_commands(ctx, conn, loop.TickStats(), set())  # its send fails too: pending
    assert rows(env.conn, "select count(*) from decisions where status = 'pending'") == [(2,)]
    env.conn.execute("update decisions set next_attempt_at = now() where status = 'pending'")
    await loop.tick(ctx)
    env.conn.execute("update decisions set next_attempt_at = now() where status = 'pending'")
    await loop.tick(ctx)
    assert len(port.sent_to("L1")) == 1  # only the failed first attempt of the message
    assert rows(env.conn, "select status from decisions where action_type = 'human_message'") == [("denied",)]
    assert rows(env.conn, "select status from leads where lead_id = 'L1'") == [("opted_out",)]


async def test_quote_retryable_is_retried_with_the_same_key(env, monkeypatch):
    monkeypatch.setattr(loop, "QUOTE_BACKOFF_S", (0, 0, 0))
    port = StubPort([lead("L1")], quote_errors=[SandboxRetryable(500, "chaos after write"), None])
    ctx = await boot(env, port)
    await loop.tick(ctx)
    quotes = port.sent_to("L1", "quote")
    assert len(quotes) == 2 and quotes[0][2] == quotes[1][2]  # same Idempotency-Key: the server replays
    assert len(port.sent_to("L1")) == 1 and "450" in port.sent_to("L1")[0][3]
    assert rows(env.conn, "select count(*) from decisions where status = 'dead'") == [(0,)]


async def test_quote_post_write_500_from_fake_creates_one_quote(env, monkeypatch):
    from fake_sandbox import app as fake

    monkeypatch.setattr(loop, "QUOTE_BACKOFF_S", (0, 0, 0))
    sb = HttpSandbox("http://fake", "k")
    await sb._http.aclose()
    sb._http = httpx.AsyncClient(transport=httpx.ASGITransport(app=fake.app), base_url="http://fake")
    try:
        assert (await sb._http.post("/admin/reset", json={"seed": 3, "n_leads": 20, "chaos": True})).status_code == 200
        monkeypatch.setattr(fake, "CHAOS_RATE", 0.0)
        monkeypatch.setattr(fake, "CHAOS_AFTER_WRITE_RATE", 1.0)  # every write is applied, then answered 500
        ctx = await boot(env, sb)
        lid = (await sb.list_leads())[0].lead_id
        d = Decision(action_type="offer", channel="whatsapp", goal="offer", values={}, predicted={})
        async with env.pool.connection() as conn:
            did = await db.new_decision(conn, lid, 0, d, ticket_type="general")
            q = await loop._new_quote(ctx, conn, lid, did)
    finally:
        await sb.aclose()
    assert q is not None and len(fake.S.quotes) == 1  # the retry replayed the stored quote, no second one
    assert rows(env.conn, "select quote_id from quotes") == [(q.quote_id,)]


@pytest.mark.parametrize("reply", ["I mostly want to meet investors.", "Leave me alone"])
async def test_templated_call_never_sends_the_closing_turn(env, reply):
    # call LLM down (no CallStep route): turn 0 is the templated line; the closing template after it is never sent,
    # so a reply the keywords misread as harmless cannot be followed by another voice turn
    port = StubPort([lead("L1", channels=("voice",))], call_replies=[(reply, False)])
    ctx = await boot(env, port, Router(Signal=sure_signal))
    await loop.tick(ctx)
    assert len(port.sent_to("L1", "call")) == 1
    assert port.sent_to("L1", "call")[0][2] is None  # the first turn


TIERS = [{"ticket_type": "pass_community", "list_price": 169, "currency": "USD", "requires_approval": False},
         {"ticket_type": "pass_investor", "list_price": 549, "currency": "USD", "requires_approval": True}]


async def test_eligibility_is_asked_once_and_its_answer_picks_the_tier(env):
    leads = [Lead(lead_id=lid, region="US", channels=["email"], persona={"lang": "en", "interested_tier": tier})
             for lid, tier in (("L1", "pass_investor"), ("L2", "pass_investor"), ("L3", "pass_community"))]
    port = StubPort(leads)
    ctx = await boot(env, port)
    ctx.policies = {**ctx.policies, "ticket_types": TIERS}
    async with env.pool.connection() as conn:
        await loop._refresh_leads(ctx, conn)
        await loop._eligibility(ctx, conn)
        await loop._eligibility(ctx, conn)  # a second tick does not ask again
        assert sorted(w[1:3] for w in port.writes if w[0] == "eligibility") == [
            ("L1", "pass_investor"), ("L2", "pass_investor")]
        assert await loop._tier(ctx, conn, "L1") == "pass_community"  # no answer yet: a no-approval tier
        assert await loop._awaiting_eligibility(ctx, conn) == {"L1", "L2"}  # their offers wait for the answer
        raw = lambda t, tier: {"raw": {"event_type": t, "payload": {"tier_id": tier}}}
        await db.insert_events(conn, [
            Event(event_id="el1", lead_id="L1", type="eligibility", channel=None, text=None, sim_day=0, payload=raw("eligibility.approved", "pass_investor")),
            Event(event_id="el2", lead_id="L2", type="eligibility", channel=None, text=None, sim_day=0, payload=raw("eligibility.rejected", "pass_investor"))])
        assert await loop._tier(ctx, conn, "L1") == "pass_investor"
        assert await loop._awaiting_eligibility(ctx, conn) == set()
        await db.kv_set(conn, "eligibility_asked", {"L9": 0})
        ctx.sim_day = 1
        assert await loop._awaiting_eligibility(ctx, conn) == set()  # never answered: offers wait one day at most
        assert await loop._tier(ctx, conn, "L2") == "pass_community"
        assert await loop._tier(ctx, conn, "L3") == "pass_community"



async def test_sold_out_tier_falls_back_to_another_tier(env):
    from agent.sandbox.errors import error_for
    sold = error_for(409, '{"error": {"code": "TIER_SOLD_OUT", "message": "no seats", "request_id": "r", "retryable": false}}')
    port = StubPort([Lead(lead_id="L1", region="US", channels=["email"], persona={"interested_tier": "pass_founder"})],
                    quote_errors=[sold])
    ctx = await boot(env, port)
    ctx.policies = {**ctx.policies, "ticket_types": [
        {"ticket_type": "pass_community", "list_price": 169, "currency": "USD", "requires_approval": False},
        {"ticket_type": "pass_founder", "list_price": 289, "currency": "USD", "requires_approval": False}]}
    async with env.pool.connection() as conn:
        await loop._refresh_leads(ctx, conn)
        did = await db.new_decision(conn, "L1", 0, policy.Decision(action_type="offer", channel="email", goal="offer",
                                                                   values={}, predicted={}))
        q = await loop._new_quote(ctx, conn, "L1", did)
    quotes = port.sent_to("L1", "quote")
    assert len(quotes) == 2 and quotes[1][2].endswith("|alt")
    assert q is not None and q.ticket_type == "pass_community"


async def test_canary_leads_limits_who_the_agent_touches(env):
    port = StubPort([lead("L1"), lead("L2"), lead("L3")])
    ctx = await boot(env, port)
    ctx.settings = ctx.settings.model_copy(update={"CANARY_LEADS": 1})
    await loop.tick(ctx)
    touched = {w[1] for w in port.writes}
    assert touched == {"L1"}  # the first lead by id only


async def test_a_lead_the_server_already_booked_is_never_contacted(env):
    booked = Lead(lead_id="L1", region="US", channels=["email"],
                  persona={"lang": "en", "deal_stage": "booked", "has_order": True})
    port = StubPort([booked, lead("L2")])
    ctx = await boot(env, port)
    await loop.tick(ctx)
    assert rows(env.conn, "select status from leads where lead_id = 'L1'") == [("won",)]
    assert not port.sent_to("L1") and port.sent_to("L2")


def booked(has_order=None):
    persona = {"lang": "tr", "deal_stage": "booked", **({} if has_order is None else {"has_order": has_order})}
    return Lead(lead_id="L1", region="EU", channels=["whatsapp"], persona=persona)


async def test_a_seeded_booked_lead_without_a_server_order_stays_open_and_is_contacted(env):
    port = StubPort([booked(has_order=False)])
    ctx = await boot(env, port)
    await loop.tick(ctx)
    assert rows(env.conn, "select status from leads") != [("won",)]
    assert port.sent_to("L1")


async def test_booked_with_the_order_list_unknown_still_closes(env):
    port = StubPort([booked()])
    ctx = await boot(env, port)
    await loop.tick(ctx)
    assert rows(env.conn, "select status from leads") == [("won",)]
    assert not port.sent_to("L1")


@pytest.mark.parametrize("status", ["refused", "frozen"])
async def test_booked_with_the_order_list_unknown_does_not_close_a_refused_or_frozen_lead(env, status):
    port = StubPort([booked()])
    ctx = await boot(env, port)
    async with env.pool.connection() as conn:
        await loop._refresh_leads(ctx, conn)
        env.conn.execute("update leads set status = %s", (status,))
        await loop._refresh_leads(ctx, conn)
        assert rows(env.conn, "select status from leads") == [(status,)]
        env.conn.execute("update leads set persona = persona || '{\"has_order\": false}'")  # the list is known later
        await loop._refresh_leads(ctx, conn)
    assert rows(env.conn, "select status from leads") == [(status,)]


@pytest.mark.parametrize("close_asked, reopened", [(False, "new"), (True, "offered")])
async def test_a_lead_the_old_rule_closed_without_an_order_is_reopened_once(env, close_asked, reopened):
    port = StubPort([booked(has_order=False)])
    ctx = await boot(env, port)
    async with env.pool.connection() as conn:
        await loop._refresh_leads(ctx, conn)
        env.conn.execute("update leads set status = 'won', close_asked = %s", (close_asked,))  # the old rule's doing
        await loop._refresh_leads(ctx, conn)
        first = rows(env.conn, "select status, updated_at from leads")
        await loop._refresh_leads(ctx, conn)
    assert first[0][0] == reopened
    assert rows(env.conn, "select status, updated_at from leads") == first  # idempotent: no flip-flop


@pytest.mark.parametrize("intent", ["no", "opt_out"])
async def test_a_won_lead_that_said_no_is_not_reopened(env, intent):
    port = StubPort([booked(has_order=False)])
    ctx = await boot(env, port)
    async with env.pool.connection() as conn:
        await loop._refresh_leads(ctx, conn)
        env.conn.execute("update leads set status = 'won'")
        env.conn.execute("insert into events (event_id, lead_id, type, sim_day, payload) values"
                         " ('EN', 'L1', 'message.received', 1, jsonb_build_object('signal',"
                         " jsonb_build_object('intent', %s::text)))", (intent,))
        await loop._refresh_leads(ctx, conn)
    assert rows(env.conn, "select status from leads") == [("won",)]


async def test_a_won_lead_that_was_frozen_is_not_reopened(env):
    port = StubPort([booked(has_order=False)])
    ctx = await boot(env, port)
    async with env.pool.connection() as conn:
        await loop._refresh_leads(ctx, conn)
        env.conn.execute("update leads set status = 'won'")  # the old rule turned a frozen lead won
        env.conn.execute("insert into incidents (lead_id, kind) values ('L1', 'sandbox_4xx')")
        await loop._refresh_leads(ctx, conn)
    assert rows(env.conn, "select status from leads") == [("won",)]


@pytest.mark.parametrize("status", ["pending", "confirmed"])
async def test_a_won_lead_with_a_local_order_row_stays_won(env, status):
    port = StubPort([booked(has_order=False)])
    ctx = await boot(env, port)
    async with env.pool.connection() as conn:
        await loop._refresh_leads(ctx, conn)
        env.conn.execute("update leads set status = 'won'")
        env.conn.execute("insert into orders (lead_id, quote_id, yes_event_id, status) values ('L1', 'Q1', 'E1', %s)",
                         (status,))
        await loop._refresh_leads(ctx, conn)
    assert rows(env.conn, "select status from leads") == [("won",)]


async def test_a_booking_seen_on_a_later_refresh_closes_the_lead(env):
    port = StubPort([lead("L1")])
    ctx = await boot(env, port)
    async with env.pool.connection() as conn:
        await loop._refresh_leads(ctx, conn)
        port.leads = [Lead(lead_id="L1", region="US", channels=["email"], persona={"lang": "en", "has_order": True})]
        await loop._refresh_leads(ctx, conn)  # same day: no new list call, status untouched
        assert rows(env.conn, "select status from leads") == [("new",)]
        ctx.sim_day += 1
        await loop._refresh_leads(ctx, conn)
    assert rows(env.conn, "select status from leads") == [("won",)]


FLAGS = ("LEAD_MEMORY", "CRM_FIELDS", "CALL_HANDOFF", "MATCHMAKING", "VOICE_ROTATION", "POST_SALE")


def flags(ctx, *on):
    ctx.settings = ctx.settings.model_copy(update={f: f in on for f in FLAGS})


@pytest.mark.parametrize("on, reply, disposition, handoffs", [
    (True, "Ekiple gelmeyi düşünüyorum", "follow_up_requested", 1),
    (True, "Hayır, ilgilenmiyorum", "not_interested", 0),
    (False, "Ekiple gelmeyi düşünüyorum", None, 0)])
async def test_call_end_files_disposition_and_one_handoff_message(env, on, reply, disposition, handoffs):
    from agent.llm.templates import fallback_message
    client = Router(CallStep=steps(("Merhaba, bir sorum olacak.", "none")), Signal=sure_signal)
    port = StubPort([lead("L1", channels=("voice", "whatsapp"))], call_replies=[(reply, True)])
    ctx = await boot(env, port, client)
    flags(ctx, *(("CALL_HANDOFF",) if on else ()))
    d = Decision(action_type="ask", channel="voice", goal="team", values={}, predicted={})
    async with env.pool.connection() as conn:
        await loop._refresh_leads(ctx, conn)
        await loop._call(ctx, conn, "L1", d)
    ends = port.sent_to("L1", "end_call")
    assert [e[3] for e in ends] == ([disposition] if disposition else [])
    if ends:
        assert ends[0][2] == "C1" and ends[0][4].endswith("|end")
    sends = port.sent_to("L1")
    assert len(sends) == handoffs
    if handoffs:  # the writer is down here: the approved handoff template, on WhatsApp
        assert sends[0][2] == "whatsapp" and sends[0][3] == fallback_message("call_handoff", "whatsapp", "tr")
        assert rows(env.conn, "select status from decisions where goal = 'call_handoff'") == [("done",)]


async def test_end_call_failure_is_an_incident_and_the_handoff_still_goes(env):
    class Down(StubPort):
        async def end_call(self, *a):
            raise SandboxRetryable(503, "busy")

    client = Router(CallStep=steps(("Merhaba, bir sorum olacak.", "none")), Signal=sure_signal)
    port = Down([lead("L1", channels=("voice", "whatsapp"))], call_replies=[("Ekiple gelmeyi düşünüyorum", True)])
    ctx = await boot(env, port, client)
    flags(ctx, "CALL_HANDOFF")
    d = Decision(action_type="ask", channel="voice", goal="team", values={}, predicted={})
    async with env.pool.connection() as conn:
        await loop._refresh_leads(ctx, conn)
        assert await loop._call(ctx, conn, "L1", d) == "done"
    assert len(port.sent_to("L1")) == 1
    assert rows(env.conn, "select kind from incidents") == [("end_call_failed",)]


@pytest.mark.parametrize("flag", [None, "LEAD_MEMORY", "CRM_FIELDS", "MATCHMAKING"])
async def test_each_flag_turns_on_only_its_own_feature(env, flag):
    port = StubPort([lead("L1")], batches=[[ev("e1", "L1", "VC ile birebir görüşme istiyorum", day=0)]])
    ctx = await boot(env, port, Router(Signal=sure_signal))
    flags(ctx, *((flag,) if flag else ()))
    await loop.tick(ctx)
    assert len(port.sent_to("L1", "matchmaking")) == (flag == "MATCHMAKING")
    from agent.safety.gate import idem_key
    crm = [w for w in port.writes if w[0] == "crm" and not w[4].startswith(idem_key("L1", "matchmaking", 0))]
    assert crm and all((w[5] is not None) == (flag == "CRM_FIELDS") for w in crm)
    if flag == "CRM_FIELDS":
        assert crm[0][5]["next_action"]
    async with env.pool.connection() as conn:
        lc = await loop._lead_ctx(ctx, conn, "L1")
    assert ("history" in lc) == (flag == "LEAD_MEMORY")
    assert ("matchmaking" in lc) == (flag == "MATCHMAKING")
    assert rows(env.conn, "select count(*) from incidents") == [(0,)]


async def test_lead_memory_failure_falls_back_to_the_plain_context(env, monkeypatch):
    async def boom(conn, lead_id):
        raise RuntimeError("memory down")

    monkeypatch.setattr(loop.memory, "lead_memory", boom)
    port = StubPort([lead("L1")])
    ctx = await boot(env, port)
    flags(ctx, *FLAGS)
    async with env.pool.connection() as conn:
        await loop._refresh_leads(ctx, conn)
        lc = await loop._lead_ctx(ctx, conn, "L1")
    assert set(lc) == {"lead_id", "region", "last_message", "motivation", "obstacle", "price_sens", "readiness"}
    assert rows(env.conn, "select kind from incidents") == [("lead_memory_failed",)]


async def test_call_with_a_turn_left_in_the_outbox_is_not_ended(env):
    client = Router(CallStep=steps(("Merhaba, bir sorum olacak.", "none"), ("Ekiple mi geleceksiniz?", "none")),
                    Signal=sure_signal)
    port = StubPort([lead("L1", channels=("voice", "whatsapp"))], call_errors=[None, SandboxRetryable(503, "busy")],
                    call_replies=[("Tabii", False)])
    ctx = await boot(env, port, client)
    flags(ctx, "CALL_HANDOFF")
    d = Decision(action_type="ask", channel="voice", goal="team", values={}, predicted={})
    async with env.pool.connection() as conn:
        await loop._refresh_leads(ctx, conn)
        assert await loop._call(ctx, conn, "L1", d) == "retry"
    assert port.sent_to("L1", "end_call") == [] and port.sent_to("L1") == []  # the queued turn still uses the call


async def test_handoff_message_is_counted_in_tick_stats(env, monkeypatch):
    monkeypatch.setattr(policy, "CHANNEL_TIE_ORDER", ("email", "whatsapp", "voice"))
    client = Router(CallStep=steps(("Merhaba, bir sorum olacak.", "none")), Signal=sure_signal)
    port = StubPort([lead("L1", channels=("voice", "whatsapp"))], call_replies=[("Ekiple gelmeyi düşünüyorum", True)])
    ctx = await boot(env, port, client)
    flags(ctx, "CALL_HANDOFF")
    st = await loop.tick(ctx)
    assert len(port.sent_to("L1", "call")) == 1 and len(port.sent_to("L1")) == 1
    assert st.actions == 2  # the call and its handoff message


def rotation_port(consents=("voice", "whatsapp"), batches=None):
    reply = "Ekiple gelmeyi düşünüyorum"
    return StubPort([lead("L1", channels=consents)], call_replies=[(reply, True)],
                    batches=[[ev("e1", "L1", reply, day=0)]] if batches is None else batches)


async def rotation_tick(env, port, *on):
    ctx = await boot(env, port, Router(CallStep=steps(("Merhaba, bir sorum olacak.", "none")), Signal=sure_signal))
    flags(ctx, *on)
    await loop.tick(ctx)
    return ctx


async def test_voice_rotation_calls_a_lead_who_answered_in_writing_and_hands_off(env):
    port = rotation_port()
    await rotation_tick(env, port, "CALL_HANDOFF", "VOICE_ROTATION")
    assert len(port.sent_to("L1", "call")) == 1
    assert [e[3] for e in port.sent_to("L1", "end_call")] == ["follow_up_requested"]
    assert [w[2] for w in port.sent_to("L1")] == ["whatsapp"]
    assert rows(env.conn, "select status from decisions where goal = 'call_handoff'") == [("done",)]
    assert any(w[6] == "call_summary" for w in port.sent_to("L1", "crm"))
    assert rows(env.conn, "select channel from decisions where action_type = 'call'") == [("voice",)]
    assert rows(env.conn, "select kind from incidents") == []
    async with env.pool.connection() as conn:
        assert await loop._voice_candidates(conn) == set()  # called once: never rotated to voice again


async def test_voice_rotation_off_keeps_the_written_channel(env):
    port = rotation_port()
    await rotation_tick(env, port, "CALL_HANDOFF")
    assert port.sent_to("L1", "call") == [] and [w[2] for w in port.sent_to("L1")] == ["whatsapp"]


async def test_voice_rotation_needs_a_written_reply(env):
    port = rotation_port(batches=[])
    await rotation_tick(env, port, "CALL_HANDOFF", "VOICE_ROTATION")
    assert port.sent_to("L1", "call") == []


async def test_voice_rotation_respects_a_voice_opt_out(env):
    port = rotation_port()
    ctx = await boot(env, port, Router(Signal=sure_signal))
    flags(ctx, "CALL_HANDOFF", "VOICE_ROTATION")
    async with env.pool.connection() as conn:
        await loop._refresh_leads(ctx, conn)
    env.conn.execute("update consents set state = 'opted_out' where lead_id = 'L1' and channel = 'voice'")
    await loop.tick(ctx)
    assert port.sent_to("L1", "call") == [] and [w[2] for w in port.sent_to("L1")] == ["whatsapp"]

async def test_voice_rotation_leaves_the_post_maybe_follow_up_a_text(env):
    port = rotation_port()
    ctx = await boot(env, port, Router(CallStep=steps(("Merhaba, bir sorum olacak.", "none")), Signal=sure_signal))
    flags(ctx, "CALL_HANDOFF", "VOICE_ROTATION")
    async with env.pool.connection() as conn:
        await loop._refresh_leads(ctx, conn)
    env.conn.execute("update leads set status = 'maybe', close_asked = true where lead_id = 'L1'")
    await loop.tick(ctx)
    assert rows(env.conn, "select action_type, channel from decisions") == [("follow_up", "whatsapp")]
    assert port.sent_to("L1", "call") == [] and [w[2] for w in port.sent_to("L1")] == ["whatsapp"]  # one follow-up, no handoff


async def test_voice_candidates_are_written_repliers_never_called(env):
    for lid in ("L1", "L2", "L3"):
        env.conn.execute("insert into leads (lead_id, region) values (%s, 'EU')", (lid,))
    for lid, chan in (("L1", "email"), ("L2", "voice"), ("L3", "whatsapp")):
        env.conn.execute("insert into messages (lead_id, direction, channel, text, sim_day) values (%s, 'in', %s, 'hi', 1)",
                         (lid, chan))
    env.conn.execute("insert into decisions (lead_id, sim_day, action_type, channel, goal, predicted, status)"
                     " values ('L3', 1, 'call', 'voice', 'team', '{}', 'denied')")
    async with env.pool.connection() as conn:
        assert await loop._voice_candidates(conn) == {"L1"}


@pytest.mark.parametrize("on", [True, False])
async def test_eval_snapshots_flag_gates_the_scoreboard_call(env, on):
    class Scored(StubPort):
        async def evaluate(self, idem_key):
            self.writes.append(("evaluate", idem_key))
            return {"metrics": {"scenarios_evaluated": 1, "scenarios_passed": 1}, "results": []}

        async def list_scenarios(self):
            return [{"id": "sc_01", "title": "One"}]

    port = Scored([lead("L1")])
    ctx = await boot(env, port, Router(Signal=sure_signal))
    ctx.settings = ctx.settings.model_copy(update={"EVAL_SNAPSHOTS": on})
    await loop.tick(ctx)
    assert len([w for w in port.writes if w[0] == "evaluate"]) == on
    assert (rows(env.conn, "select count(*) from kv where key = 'eval'") == [(1,)]) == on


async def test_orders_go_before_other_actions_in_a_tick(env, monkeypatch):
    # the sandbox allows ~1 request/s, so a tick over 1000 leads takes half an hour: a yes must not wait behind it
    port = StubPort([lead("Z9")])
    ctx = await boot(env, port, Router(Signal=sure_signal))
    ctx.settings = env.s.model_copy(update={"CONCURRENCY": 1})
    await loop.tick(ctx)
    [(qid,)] = rows(env.conn, "select quote_id from quotes where lead_id = 'Z9'")
    async with env.pool.connection() as conn:
        await db.upsert_leads(conn, [lead("A1"), lead("A2")])  # sort before Z9, so they would go first
    port.batches = [[Event(event_id="evt_appr", lead_id="Z9", type="approval", channel=None, text=None, sim_day=0,
                           payload={"raw": {"event_type": "customer.approval_recorded",
                                            "payload": {"quote_id": qid, "approval_id": "appr_1"}}})]]
    port.writes.clear()
    await loop.tick(ctx)
    kinds = [w[0] for w in port.writes if w[0] in ("confirm", "quote", "send")]
    assert kinds[0] == "confirm" and "quote" in kinds  # the order first, the other leads still acted on


def test_job_order_orders_then_first_touches_then_the_rest():
    st = lambda t: (None, SimpleNamespace(touches=t))  # noqa: E731
    states = {"A": st(2), "B": st(0), "C": st(1), "D": st(0)}
    jobs = [("A", False, 1), ("B", False, 2), ("C", True, 3), ("D", False, 4)]
    assert [j[0] for j in loop._job_order(jobs, states)] == ["C", "B", "D", "A"]


async def test_a_yes_to_a_sold_out_tier_gets_one_offer_of_another_tier(env):
    # sc_06: the order fails as TIER_SOLD_OUT; the lead's yes is answered with one offer of an open tier, once
    from agent.sandbox.errors import error_for
    port = StubPort([Lead(lead_id="L1", region="US", channels=["email"], persona={"interested_tier": "pass_community"})])
    ctx = await boot(env, port, Router(Signal=sure_signal))
    ctx.policies = {**ctx.policies, "ticket_types": [
        {"ticket_type": "pass_community", "list_price": 169, "currency": "USD", "requires_approval": False},
        {"ticket_type": "pass_founder", "list_price": 289, "currency": "USD", "requires_approval": False}]}
    await loop.tick(ctx)
    [(qid, tier)] = rows(env.conn, "select quote_id, ticket_type from quotes where lead_id = 'L1'")
    assert tier == "pass_community"
    sold = error_for(409, '{"error": {"code": "TIER_SOLD_OUT", "message": "Not enough seats left on pass_community.",'
                          ' "details": {"tier_id": "pass_community", "available": 0}, "retryable": false}}')
    confirms = []

    async def confirm_order(lead_id, quote_id, idem_key, approval_id=None):
        confirms.append(quote_id)
        if len(confirms) == 1:
            raise sold
        return {"order_id": "O1", "status": "confirmed"}

    port.confirm_order = confirm_order

    def approval(eid, quote_id):
        return [Event(event_id=eid, lead_id="L1", type="approval", channel=None, text=None, sim_day=0,
                      payload={"raw": {"event_type": "customer.approval_recorded",
                                       "payload": {"quote_id": quote_id, "approval_id": f"appr_{eid}"}}})]

    port.batches = [approval("evt_a1", qid)]
    port.writes.clear()
    await loop.tick(ctx)  # the order fails as sold out
    assert confirms == [qid] and rows(env.conn, "select count(*) from orders") == [(0,)]
    await loop.tick(ctx)  # the alternative goes out the same day, despite the buy question already asked
    sends = port.sent_to("L1")
    assert len(sends) == 1 and "kontenjanı doldu" in sends[0][3] and "{{price}}" not in sends[0][3]
    [(alt_q, alt_tier)] = rows(env.conn, "select quote_id, ticket_type from quotes where lead_id = 'L1'"
                                         " order by created_at desc limit 1")
    assert alt_tier == "pass_founder"
    await loop.tick(ctx)
    assert len(port.sent_to("L1")) == 1  # only once
    port.batches = [approval("evt_a2", alt_q)]
    await loop.tick(ctx)  # a yes to the alternative becomes the one order
    assert confirms == [qid, alt_q] and rows(env.conn, "select count(*) from orders where lead_id = 'L1'") == [(1,)]
