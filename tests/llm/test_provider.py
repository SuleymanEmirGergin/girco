import contextlib
import re
from types import SimpleNamespace

import pytest

from agent.config import Settings
from agent.contracts import Signal
from agent.llm.provider import LLM, Abstain, BudgetExceeded


def usage(i=1000, o=500, cached=0):
    return SimpleNamespace(input_tokens=i, output_tokens=o, input_tokens_details=SimpleNamespace(cached_tokens=cached))


class FakeClient:
    def __init__(self, parsed=None, use=None, exc=None):
        self.calls = []
        self.parsed, self.use, self.exc = parsed, use or usage(), exc
        self.responses = self

    async def parse(self, **kw):
        self.calls.append(kw)
        if self.exc:
            raise self.exc
        return SimpleNamespace(output_parsed=self.parsed, usage=self.use)


def make_llm(adb_conn, client, **settings):
    @contextlib.asynccontextmanager
    async def factory():
        yield adb_conn

    return LLM(Settings(_env_file=None, **settings), factory, client=client)


SIG = Signal(intent="yes", intent_confidence=0.9, attrs=[])


async def test_cost_recorded_per_call(adb_conn):
    c = FakeClient(SIG, usage(2_000_000, 1_000_000, 500))
    llm = make_llm(adb_conn, c)
    out = await llm.parse("extract", "small", "SYS", "hi", Signal)
    assert out == SIG
    assert c.calls[0]["input"][0] == {"role": "system", "content": "SYS"}  # fixed system text first
    assert c.calls[0]["model"] == llm.s.LLM_MODEL_SMALL and c.calls[0]["text_format"] is Signal
    cur = await adb_conn.execute("select role, model, tokens_in, tokens_out, tokens_cached, cost_usd, duration_ms from llm_calls")
    role, model, ti, to, tc, cost, ms = await cur.fetchone()
    assert (role, model, ti, to, tc) == ("extract", llm.s.LLM_MODEL_SMALL, 2_000_000, 1_000_000, 500)
    assert float(cost) == pytest.approx(2 * 0.25 + 1 * 2.0) and ms is not None


async def test_mid_tier_uses_mid_model_and_prices(adb_conn):
    c = FakeClient(SIG, usage(1_000_000, 1_000_000))
    llm = make_llm(adb_conn, c)
    await llm.parse("write", "mid", "S", "u", Signal)
    assert c.calls[0]["model"] == llm.s.LLM_MODEL_MID
    cur = await adb_conn.execute("select cost_usd from llm_calls")
    assert float((await cur.fetchone())[0]) == pytest.approx(1.25 + 10.0)


async def test_budget_cap_blocks_before_call(adb_conn):
    await adb_conn.execute("insert into llm_calls (role, model, cost_usd) values ('x','m',130)")
    c = FakeClient(SIG)
    with pytest.raises(BudgetExceeded):
        await make_llm(adb_conn, c).parse("extract", "small", "S", "u", Signal)
    assert c.calls == []


async def test_refusal_raises_abstain_and_is_logged(adb_conn):
    llm = make_llm(adb_conn, FakeClient(None))  # output_parsed None is what a refusal looks like
    with pytest.raises(Abstain):
        await llm.parse("write", "mid", "S", "u", Signal)
    cur = await adb_conn.execute("select error from llm_calls")
    assert (await cur.fetchone())[0] == "refusal"


async def test_provider_error_becomes_abstain(adb_conn):
    llm = make_llm(adb_conn, FakeClient(exc=RuntimeError("boom")))
    with pytest.raises(Abstain):
        await llm.parse("write", "mid", "S", "u", Signal)
    cur = await adb_conn.execute("select count(*) from llm_calls where error is not null")
    assert (await cur.fetchone())[0] == 1


async def test_no_api_key_degrades_without_network(adb_conn, monkeypatch):
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    with pytest.raises(Abstain):
        await make_llm(adb_conn, None, OPENAI_API_KEY="").parse("write", "mid", "S", "u", Signal)


async def test_concurrent_calls_never_exceed_cap(adb_conn):
    import asyncio

    # each call really costs 1.0 USD (1000 out tokens at 1000 USD/1M), the cap leaves room for 2 of them
    await adb_conn.execute("insert into llm_calls (role, model, cost_usd) values ('x','m',127.5)")

    class Slow(FakeClient):
        async def parse(self, **kw):
            await asyncio.sleep(0.05)  # let the others pile up before this one is logged
            return await super().parse(**kw)

    c = Slow(SIG, usage(0, 1000))
    llm = make_llm(adb_conn, c, LLM_COST_CAP_USD=130.0, LLM_PRICE_SMALL_OUT=1000.0)
    res = await asyncio.gather(*[llm.parse("extract", "small", "S", "u", Signal, max_out=1000) for _ in range(10)],
                               return_exceptions=True)
    cur = await adb_conn.execute("select sum(cost_usd) from llm_calls")
    assert float((await cur.fetchone())[0]) <= 130.0
    assert any(isinstance(r, BudgetExceeded) for r in res) and sum(r == SIG for r in res) == 2
    assert llm._reserved == pytest.approx(0)


async def test_parse_failure_logs_conservative_cost(adb_conn):
    llm = make_llm(adb_conn, FakeClient(exc=ValueError("bad json")))
    with pytest.raises(Abstain):
        await llm.parse("write", "mid", "S", "u", Signal, max_out=1000)
    cur = await adb_conn.execute("select cost_usd from llm_calls")
    assert float((await cur.fetchone())[0]) > 0


async def test_db_outage_degrades_and_fails_closed():
    @contextlib.asynccontextmanager
    async def broken():
        raise RuntimeError("db down")
        yield

    c = FakeClient(SIG)
    llm = LLM(Settings(_env_file=None), broken, client=c)
    with pytest.raises(BudgetExceeded):
        await llm.parse("extract", "small", "S", "u", Signal)
    assert c.calls == []  # fail closed: OpenAI never called
    from agent.llm.extract import extract_signal
    from agent.llm.write import write_message
    assert (await extract_signal(llm, "STOP", "email", "en")).intent == "opt_out"
    assert "{{price}}" in await write_message(llm, "offer", "offer", {}, "email", "tr")


async def test_log_failure_does_not_break_parse(adb_conn):
    calls = {"n": 0}

    @contextlib.asynccontextmanager
    async def flaky():
        calls["n"] += 1
        if calls["n"] % 2 == 0:  # reads succeed, inserts fail
            raise RuntimeError("insert failed")
        yield adb_conn

    llm = LLM(Settings(_env_file=None), flaky, client=FakeClient(SIG, usage(0, 1_000_000)))
    assert await llm.parse("extract", "small", "S", "u", Signal) == SIG
    assert llm._unlogged == pytest.approx(2.0)
