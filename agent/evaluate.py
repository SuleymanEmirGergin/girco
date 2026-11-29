"""Organizer scoreboard snapshot (design 2026-11-29 skor-tablosu): at most once per wall-clock EVERY_S the agent asks
POST /dev/evaluate and keeps a compact summary in kv["eval"] for the /skor page. The organizer has no GET for the
results, so this is the only source. Off unless EVAL_SNAPSHOTS; never raises."""
import asyncio
import time
from datetime import datetime, timezone

from agent import db

EVERY_S = 900  # 15 min, wall clock
HISTORY_MAX = 48  # 12 hours of trend
TIMEOUT_S = 20
METRICS = ("scenarios_evaluated", "scenarios_passed", "task_success_pct", "policy_compliance_pct",
           "quote_accuracy_pct", "double_order_incidents", "consent_violation_attempts")
MAX_FAILED = 8


def _violations(v) -> int:
    if isinstance(v, list):
        return len(v)
    return v if isinstance(v, (int, float)) and not isinstance(v, bool) else 0


def _row(r: dict) -> dict:
    checks = r.get("checks") if isinstance(r.get("checks"), list) else []
    failed = [str(c.get("name"))[:80] for c in checks if isinstance(c, dict) and not c.get("pass")]
    return {"scenario_id": r.get("scenario_id"), "lead_id": r.get("lead_id"), "assertion": r.get("assertion"),
            "pass": bool(r.get("pass")), "score": r.get("score"), "failed": failed[:MAX_FAILED],
            "violations": _violations(r.get("violations"))}


def compact(resp: dict, fetched_at: str) -> dict:
    """The answer's shape is undocumented: anything unexpected becomes empty, never an error."""
    resp = resp if isinstance(resp, dict) else {}
    m = resp.get("metrics") if isinstance(resp.get("metrics"), dict) else {}
    results = resp.get("results") if isinstance(resp.get("results"), list) else []
    return {"run_id": resp.get("run_id"), "evaluated_at": resp.get("evaluated_at"), "fetched_at": fetched_at,
            "metrics": {k: m.get(k) for k in METRICS},
            "results": [_row(r) for r in results if isinstance(r, dict)]}


def titles_of(scenarios: list[dict]) -> dict[str, str]:
    return {str(s["id"]): str(s.get("title") or "") for s in scenarios if isinstance(s, dict) and s.get("id")}


def _point(latest: dict) -> dict:
    m, res = latest["metrics"], latest["results"]
    passed = m["scenarios_passed"] if m["scenarios_passed"] is not None else sum(r["pass"] for r in res)
    total = m["scenarios_evaluated"] if m["scenarios_evaluated"] is not None else len(res)
    return {"at": latest["evaluated_at"] or latest["fetched_at"], "passed": passed, "total": total}


async def _incident(conn, step: str, e: Exception) -> None:
    try:
        await db.incident(conn, None, "evaluate_failed", {"error": repr(e)[:1000], "step": step})
    except Exception as e2:
        print(f"evaluate {step} failed: {e!r}; incident not recorded: {e2!r}", flush=True)


async def run(ctx, conn, now: float | None = None) -> None:
    ev = getattr(ctx.port, "evaluate", None)  # not in the port contract: stub ports without it are skipped
    if ev is None:
        return
    step = "kv"
    try:
        t = time.time() if now is None else now
        bucket = int(t // EVERY_S)
        state = await db.kv_get(conn, "eval", {})
        if state.get("bucket") == bucket:
            return
        state["bucket"] = bucket
        await db.kv_set(conn, "eval", state)  # before the call: a failure also waits for the next bucket
        step = "evaluate"
        # the key is the bucket's: a second process (local + live) in the same 15 minutes gets the same answer
        resp = await asyncio.wait_for(ev(f"eval-{bucket}"), TIMEOUT_S)
        state["latest"] = compact(resp, datetime.fromtimestamp(t, timezone.utc).isoformat())
        state["history"] = (state.get("history", []) + [_point(state["latest"])])[-HISTORY_MAX:]
        if not state.get("titles") and (ls := getattr(ctx.port, "list_scenarios", None)) is not None:
            step = "titles"
            try:
                state["titles"] = titles_of(await asyncio.wait_for(ls(), TIMEOUT_S))
            except Exception as e:  # the snapshot is still kept; titles are retried next bucket
                await _incident(conn, step, e)
        step = "kv"
        await db.kv_set(conn, "eval", state)
    except Exception as e:
        await _incident(conn, step, e)
