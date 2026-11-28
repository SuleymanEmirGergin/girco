"""OpenAI provider with a hard cost cap. Every call is logged to llm_calls."""
import asyncio
import time
from typing import Callable, Literal, TypeVar

from agent.config import Settings

T = TypeVar("T")


class BudgetExceeded(Exception):
    pass


class Abstain(Exception):
    """The model refused, returned nothing parseable, or the provider failed."""


class LLM:
    """conn_factory() must return an async context manager yielding an autocommit psycopg AsyncConnection."""

    def __init__(self, settings: Settings, conn_factory: Callable, client=None):
        self.s = settings
        self.conn_factory = conn_factory
        self._client = client  # tests inject a fake; otherwise built lazily
        self._lock = asyncio.Lock()
        self._reserved = 0.0  # worst-case cost of in-flight calls
        self._unlogged = 0.0  # real cost whose llm_calls insert failed

    def _client_or_new(self):
        if self._client is None:
            from openai import AsyncOpenAI

            self._client = AsyncOpenAI(api_key=self.s.OPENAI_API_KEY or None, base_url=self.s.OPENAI_BASE_URL or None,
                                       timeout=30, max_retries=1)
        return self._client

    async def total_cost(self) -> float:
        async with self.conn_factory() as conn:
            cur = await conn.execute("select coalesce(sum(cost_usd), 0) from llm_calls")
            return float((await cur.fetchone())[0]) + self._unlogged

    async def _log(self, role, model, t_in, t_out, cached, ms, cost, lead_id, error=None):
        try:
            async with self.conn_factory() as conn:
                await conn.execute(
                    "insert into llm_calls (role, model, tokens_in, tokens_out, tokens_cached, duration_ms,"
                    " cost_usd, lead_id, error) values (%s,%s,%s,%s,%s,%s,%s,%s,%s)",
                    (role, model, t_in, t_out, cached, ms, cost, lead_id, error),
                )
        except Exception:  # logging must never break degradation; keep the spend in memory
            self._unlogged += cost

    async def parse(self, role: str, tier: Literal["small", "mid"], system: str, user: str,
                    schema: type[T], lead_id: str | None = None, max_out: int = 800) -> T:
        small = tier == "small"
        model = self.s.LLM_MODEL_SMALL if small else self.s.LLM_MODEL_MID
        p_in = self.s.LLM_PRICE_SMALL_IN if small else self.s.LLM_PRICE_MID_IN
        p_out = self.s.LLM_PRICE_SMALL_OUT if small else self.s.LLM_PRICE_MID_OUT
        est = (len(system + user) / 3 * p_in + max_out * p_out) / 1_000_000  # worst case for this call
        async with self._lock:  # check and reserve atomically so concurrent calls cannot overshoot the cap
            try:
                spent = await self.total_cost()
            except Exception as e:  # cannot read spend: fail closed
                raise BudgetExceeded("cannot read llm spend") from e
            if spent + self._reserved + est >= self.s.LLM_COST_CAP_USD:
                raise BudgetExceeded(f"llm cost cap {self.s.LLM_COST_CAP_USD} reached")
            self._reserved += est
        try:
            return await self._call(role, model, p_in, p_out, est, system, user, schema, lead_id, max_out)
        finally:
            self._reserved -= est

    async def _call(self, role, model, p_in, p_out, est, system, user, schema, lead_id, max_out):
        t0 = time.perf_counter()
        try:
            resp = await self._client_or_new().responses.parse(
                model=model,
                input=[{"role": "system", "content": system}, {"role": "user", "content": user}],
                text_format=schema,
                max_output_tokens=max_out,
                # reasoning models spend output tokens thinking; a low effort keeps max_out for the answer
                **({"reasoning": {"effort": self.s.LLM_REASONING}} if self.s.LLM_REASONING else {}),
            )
        except Exception as e:  # network, auth, missing key, parse failure: degrade instead of stopping
            ms = int((time.perf_counter() - t0) * 1000)
            u = getattr(getattr(e, "completion", None), "usage", None)
            if u is not None:
                t_in, t_out = u.prompt_tokens, u.completion_tokens
                cost = (t_in * p_in + t_out * p_out) / 1_000_000
            elif _billed_unknown(e):
                t_in = t_out = 0
                cost = est  # a response was billed but its usage is lost: charge the worst case
            else:
                t_in = t_out = 0
                cost = 0.0  # the request never completed
            await self._log(role, model, t_in, t_out, 0, ms, cost, lead_id, repr(e)[:500])
            raise Abstain(f"provider error: {type(e).__name__}") from e
        ms = int((time.perf_counter() - t0) * 1000)
        u = resp.usage
        t_in, t_out = (u.input_tokens, u.output_tokens) if u else (0, 0)
        cached = u.input_tokens_details.cached_tokens if u and u.input_tokens_details else 0
        # cached input is billed at full price here: a deliberate over-estimate, safe for a cap
        cost = (t_in * p_in + t_out * p_out) / 1_000_000 if u else est
        parsed = resp.output_parsed  # None on refusal or unparseable output
        await self._log(role, model, t_in, t_out, cached, ms, cost, lead_id, None if parsed is not None else "refusal")
        if parsed is None:
            raise Abstain("model refused or returned no parsed output")
        return parsed


def _billed_unknown(e: Exception) -> bool:
    """Parse or validation failures (pydantic ValidationError is a ValueError) happen after OpenAI answered."""
    return isinstance(e, ValueError)
