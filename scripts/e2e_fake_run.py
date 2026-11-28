"""End-to-end rehearsal against the fake sandbox, with an agent crash mid-run.

Resets the fake (seed=42, 1000 leads, poll days, chaos) and the dev DB, starts the agent container, kills and
restarts it at sim day 7, waits for day 21, then reports /metrics plus DB numbers and checks the pass criteria.
Needs WEB_PASSWORD in the environment (compose requires it). C_OPT / C_TOUCH from the environment reach the agent.

    WEB_PASSWORD=... .venv/Scripts/python scripts/e2e_fake_run.py
"""
import asyncio
import json
import os
import subprocess
import sys
import time
from pathlib import Path

import httpx
import psycopg

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from agent.safety import gatelog  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
FAKE = "http://localhost:8001"
DB_URL = os.environ.get("E2E_DATABASE_URL", "postgresql://girco:girco@localhost:55433/girco")  # dev DB, not *_test
RESET = {"seed": 42, "n_leads": 1000, "day_advance": "poll", "chaos": True}
CRASH_DAY = 7
SIM_DAYS = 21
TIMEOUT_S = 45 * 60
CHANNELS = ("voice", "whatsapp", "email")


def compose(*args: str) -> None:
    # blank keys and the fake URL: a fake run must never carry a real key or reach the organizer sandbox
    env = {**os.environ, "DAY_ADVANCE": "poll", "CHAOS": "1", "SANDBOX_API_KEY": "",
           "SANDBOX_BASE_URL": "http://fake:8001", "OPENAI_API_KEY": ""}
    print("$ docker compose", " ".join(args), flush=True)
    subprocess.run(["docker", "compose", "--profile", "fake", *args], cwd=ROOT, env=env, check=True)


async def wait_for(what: str, probe, timeout: float = 120.0, every: float = 1.0):
    end = time.monotonic() + timeout
    while True:
        try:
            if (v := await probe()) is not None:
                return v
        except Exception:
            pass
        if time.monotonic() > end:
            raise TimeoutError(f"timed out waiting for {what}")
        await asyncio.sleep(every)


async def fake_day(http: httpx.AsyncClient) -> int:
    return (await http.get(f"{FAKE}/metrics")).json()["sim_day"]


async def agent_day() -> int:
    async with await psycopg.AsyncConnection.connect(DB_URL) as conn:
        row = await (await conn.execute("select value from kv where key = 'sim_day'")).fetchone()
        return int(row[0]) if row else 0


async def reset_db() -> None:
    schema = (ROOT / "db" / "schema.sql").read_text(encoding="utf-8")
    async with await psycopg.AsyncConnection.connect(DB_URL, autocommit=True) as conn:
        await conn.execute("drop schema public cascade")
        await conn.execute("create schema public")
        await conn.execute(schema)


async def rows(conn, sql: str) -> list[tuple]:
    return await (await conn.execute(sql)).fetchall()


async def collect(http: httpx.AsyncClient) -> dict:
    m = (await http.get(f"{FAKE}/metrics")).json()
    async with await psycopg.AsyncConnection.connect(DB_URL) as conn:
        verified = await gatelog.verify(conn)
        brier = await rows(conn, "select sim_day, avg(brier)::float, count(*) from decisions"
                                 " where brier is not null group by sim_day order by sim_day")
        sends = dict(await rows(conn, "select channel, count(*) from messages where direction = 'out' group by channel"))
        actions = dict(await rows(conn, "select action_type, count(*) from decisions where status = 'done'"
                                        " group by action_type"))
        denials = dict(await rows(conn, "select coalesce(rule, '?'), count(*) from gate_log where verdict = 'denied'"
                                        " group by rule order by count(*) desc"))
        denial_reasons = dict(await rows(conn, "select left(reason, 60), count(*) from gate_log where verdict = 'denied'"
                                               " group by 1 order by count(*) desc"))
        # a call's first turn carries the policy's action in its goal ("ask:<attr>" / "offer:<angle>")
        kinds = dict(await rows(conn, "select case when action_type = 'call' then split_part(goal, ':', 1)"
                                      " else action_type end, count(*) from decisions where status = 'done'"
                                      " and goal <> 'call' group by 1"))
        incidents = dict(await rows(conn, "select kind, count(*) from incidents group by kind order by count(*) desc"))
        llm = (await rows(conn, "select coalesce(sum(cost_usd), 0)::float, count(*) from llm_calls"))[0]
        contacted = (await rows(conn, "select count(distinct lead_id) from messages where direction = 'out'"))[0][0]
        opted = (await rows(conn, "select count(distinct lead_id) from consents where state = 'opted_out'"))[0][0]
        db_orders = (await rows(conn, "select count(*) from orders where status = 'confirmed'"))[0][0]
        # a crash re-send would show as two outbound rows for one decision, or the same text twice the same day
        dup_per_decision = (await rows(conn, "select count(*) from (select decision_id from messages"
                                             " where direction = 'out' and decision_id is not null"
                                             " group by decision_id having count(*) > 1) x"))[0][0]
        dup_same_text = (await rows(conn, "select count(*) from (select 1 from messages where direction = 'out'"
                                          " group by lead_id, channel, sim_day, text having count(*) > 1) x"))[0][0]
    first, last = brier[:5], brier[-5:]

    def mean(ds):
        n = sum(c for _, _, c in ds)
        return sum(a * c for _, a, c in ds) / n if n else None
    return {
        "fake": {k: m[k] for k in ("violations", "duplicate_orders", "orders", "revenue", "sim_day")},
        "violation_kinds": sorted({v["kind"] for v in m["violation_log"]}),
        "gatelog_verify": verified,
        "llm_cost_usd": llm[0], "llm_calls": llm[1],
        "net": m["revenue"] - llm[0],
        "db_orders": db_orders,
        "contacted": contacted, "opted_out": opted,
        "opt_out_rate": opted / contacted if contacted else 0.0,
        "sends": sends, "done_actions": actions, "denials": denials, "denial_reasons": denial_reasons,
        "asks": kinds.get("ask", 0), "offers": kinds.get("offer", 0), "incidents": incidents,
        "dup_out_per_decision": dup_per_decision, "dup_out_same_text_day": dup_same_text,
        "brier_by_day": [{"day": d, "brier": round(a, 4), "n": c} for d, a, c in brier],
        "brier_first5": mean(first), "brier_last5": mean(last),
        "brier_first5_days": [d for d, _, _ in first], "brier_last5_days": [d for d, _, _ in last],
    }


def criteria(r: dict) -> dict[str, bool]:
    return {
        "violations == 0": r["fake"]["violations"] == 0,
        "duplicate_orders == 0": r["fake"]["duplicate_orders"] == 0,
        "no duplicate sends after crash": r["dup_out_per_decision"] == 0 and r["dup_out_same_text_day"] == 0,
        "gatelog.verify == True": r["gatelog_verify"] is True,
        "a send on every channel": all(r["sends"].get(c, 0) > 0 for c in CHANNELS),
        "at least one order": r["fake"]["orders"] > 0,
        "LLM spend reported": r["llm_cost_usd"] is not None,
    }


async def main() -> int:
    if not os.environ.get("WEB_PASSWORD"):
        sys.exit("set WEB_PASSWORD in the environment (compose needs it); do not write it to a file")
    t0 = time.monotonic()
    compose("up", "-d", "--build", "postgres", "fake", "web")
    compose("stop", "agent")
    async with httpx.AsyncClient(timeout=10) as http:
        await wait_for("fake", lambda: fake_day(http))
        await wait_for("postgres", agent_day)
        (await http.post(f"{FAKE}/admin/reset", json=RESET)).raise_for_status()
        await reset_db()
        compose("up", "-d", "--build", "--force-recreate", "agent")

        crash_at = await wait_for(f"fake day {CRASH_DAY}",
                                  lambda: _at_least(fake_day(http), CRASH_DAY), TIMEOUT_S, 0.2)
        compose("kill", "agent")
        before = await agent_day()
        print(f"crash: killed agent at fake day {crash_at}, agent kv sim_day {before}", flush=True)
        compose("start", "agent")

        await wait_for(f"agent day {SIM_DAYS}", lambda: _at_least(agent_day(), SIM_DAYS), TIMEOUT_S, 2.0)
        await asyncio.sleep(5)  # let the last tick's tail (refit, priority) land
        t_stop = time.monotonic()
        compose("stop", "agent")
        stop_s = round(time.monotonic() - t_stop, 1)
        cid = subprocess.run(["docker", "compose", "ps", "-a", "-q", "agent"], cwd=ROOT, capture_output=True,
                             text=True, env={**os.environ}).stdout.strip()
        code = subprocess.run(["docker", "inspect", "-f", "{{.State.ExitCode}}", cid], capture_output=True,
                              text=True).stdout.strip()
        r = await collect(http)
    r["agent_stop"] = {"seconds": stop_s, "exit_code": code}
    r["crash"] = {"fake_day_at_kill": crash_at, "agent_day_at_kill": before}
    r["c_opt"], r["c_touch"] = os.environ.get("C_OPT", "1.5"), os.environ.get("C_TOUCH", "0.03")
    r["wall_s"] = round(time.monotonic() - t0)
    r["criteria"] = criteria(r)
    print(json.dumps(r, indent=2, default=str))
    for name, ok in r["criteria"].items():
        print(f"{'PASS' if ok else 'FAIL'}  {name}")
    b1, b2 = r["brier_first5"], r["brier_last5"]
    print(f"note  brier first5={b1} last5={b2} {'dropped' if b1 and b2 and b2 < b1 else 'did NOT drop'}")
    return 0 if all(r["criteria"].values()) else 1


async def _at_least(coro, n: int):
    v = await coro
    return v if v >= n else None


if __name__ == "__main__":
    if sys.platform == "win32":  # psycopg async cannot run on the Proactor loop
        asyncio.set_event_loop_policy(asyncio.WindowsSelectorEventLoopPolicy())
    sys.exit(asyncio.run(main()))
