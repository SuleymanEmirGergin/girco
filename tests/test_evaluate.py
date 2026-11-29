from types import SimpleNamespace

import pytest

from agent import db, evaluate

T = 900 * 2000 + 10  # some wall-clock second inside bucket 2000

RESP = {"run_id": "run_1", "evaluated_at": "2026-11-29T10:00:00Z",
        "metrics": {"scenarios_evaluated": 2, "scenarios_passed": 1, "task_success_pct": 50.0, "extra": 1},
        "results": [{"scenario_id": "sc_01", "lead_id": "lead_002", "assertion": "a", "pass": True, "score": 1.0,
                     "checks": [{"name": "a", "pass": True, "expected": 1, "actual": 1}], "violations": []},
                    {"scenario_id": "sc_02", "lead_id": None, "assertion": "b", "pass": False, "score": 0.0,
                     "checks": [{"name": "b", "pass": False}, {"name": "c", "pass": True}], "violations": [{}, {}]}]}


class Port:
    def __init__(self, eval_errors=(), title_errors=()):
        self.keys, self.title_calls = [], 0
        self.eval_errors, self.title_errors = list(eval_errors), list(title_errors)

    async def evaluate(self, idem_key):
        self.keys.append(idem_key)
        if self.eval_errors and (e := self.eval_errors.pop(0)):
            raise e
        return RESP

    async def list_scenarios(self):
        self.title_calls += 1
        if self.title_errors and (e := self.title_errors.pop(0)):
            raise e
        return [{"id": "sc_01", "title": "One"}, {"id": "sc_02", "title": "Two"}]


def ctx(port):
    return SimpleNamespace(port=port)


async def state(conn):
    return await db.kv_get(conn, "eval")


async def incidents(conn):
    return await (await conn.execute("select kind, detail from incidents order by id")).fetchall()


async def test_first_run_stores_latest_history_and_titles(adb_conn):
    port = Port()
    await evaluate.run(ctx(port), adb_conn, now=T)
    s = await state(adb_conn)
    assert port.keys == ["eval-2000"] and port.title_calls == 1
    assert s["bucket"] == 2000 and s["titles"] == {"sc_01": "One", "sc_02": "Two"}
    assert s["latest"]["run_id"] == "run_1" and s["latest"]["fetched_at"] == "1970-01-21T20:00:10+00:00"
    assert s["history"] == [{"at": "2026-11-29T10:00:00Z", "passed": 1, "total": 2}]


async def test_one_call_per_bucket_and_titles_fetched_once(adb_conn):
    port = Port()
    await evaluate.run(ctx(port), adb_conn, now=T)
    await evaluate.run(ctx(port), adb_conn, now=T + 60)
    assert len(port.keys) == 1
    await evaluate.run(ctx(port), adb_conn, now=T + 900)
    assert port.keys == ["eval-2000", "eval-2001"] and port.title_calls == 1
    assert len((await state(adb_conn))["history"]) == 2


async def test_key_is_the_bucket(adb_conn):
    port = Port()
    await evaluate.run(ctx(port), adb_conn, now=900 * 7 + 5)
    assert port.keys == ["eval-7"]


async def test_evaluate_failure_is_an_incident_keeps_latest_and_waits_a_bucket(adb_conn):
    port = Port(eval_errors=[None, RuntimeError("down")])
    await evaluate.run(ctx(port), adb_conn, now=T)
    before = (await state(adb_conn))["latest"]
    await evaluate.run(ctx(port), adb_conn, now=T + 900)  # must not raise
    s = await state(adb_conn)
    assert s["latest"] == before and s["bucket"] == 2001 and len(s["history"]) == 1
    [(kind, detail)] = await incidents(adb_conn)
    assert kind == "evaluate_failed" and detail["step"] == "evaluate" and "down" in detail["error"]
    await evaluate.run(ctx(port), adb_conn, now=T + 960)  # same bucket: not retried
    assert len(port.keys) == 2


async def test_titles_failure_keeps_the_snapshot_and_retries_next_bucket(adb_conn):
    port = Port(title_errors=[RuntimeError("no titles")])
    await evaluate.run(ctx(port), adb_conn, now=T)
    s = await state(adb_conn)
    assert s["latest"]["run_id"] == "run_1" and not s.get("titles")
    [(kind, detail)] = await incidents(adb_conn)
    assert kind == "evaluate_failed" and detail["step"] == "titles"
    await evaluate.run(ctx(port), adb_conn, now=T + 900)
    assert (await state(adb_conn))["titles"] == {"sc_01": "One", "sc_02": "Two"} and port.title_calls == 2


async def test_history_is_capped(adb_conn):
    port = Port()
    for i in range(evaluate.HISTORY_MAX + 3):
        await evaluate.run(ctx(port), adb_conn, now=T + 900 * i)
    s = await state(adb_conn)
    assert len(s["history"]) == evaluate.HISTORY_MAX and s["bucket"] == 2000 + evaluate.HISTORY_MAX + 2
    assert len(port.keys) == evaluate.HISTORY_MAX + 3


async def test_port_without_evaluate_writes_nothing(adb_conn):
    await evaluate.run(ctx(SimpleNamespace()), adb_conn, now=T)
    assert await state(adb_conn) is None and await incidents(adb_conn) == []


def test_compact_keeps_failed_check_names_and_known_metrics():
    c = evaluate.compact(RESP, "F")
    assert c["fetched_at"] == "F" and c["evaluated_at"] == RESP["evaluated_at"]
    assert c["metrics"]["scenarios_passed"] == 1 and c["metrics"]["quote_accuracy_pct"] is None
    assert "extra" not in c["metrics"] and len(c["metrics"]) == 7
    assert [r["failed"] for r in c["results"]] == [[], ["b"]]
    assert [r["violations"] for r in c["results"]] == [0, 2]
    assert "checks" not in c["results"][0]


@pytest.mark.parametrize("resp", [{}, None, [], {"results": None, "metrics": "x"},
                                  {"results": [{"checks": None, "violations": 3}, {"violations": "?"}, "junk"]}])
def test_compact_survives_odd_shapes(resp):
    c = evaluate.compact(resp, "F")
    assert isinstance(c["results"], list) and set(c["metrics"]) == set(evaluate.METRICS)
    for r in c["results"]:
        assert r["failed"] == [] and isinstance(r["violations"], (int, float))
