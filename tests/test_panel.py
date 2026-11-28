import contextlib
import json

import numpy as np
import pytest

from agent.config import Settings
from agent.llm.panel import _Angle, _IdeaOut, _ObjOut
from agent.llm.provider import LLM
from agent.panel import answer_panel
from agent.twin.beliefs import ATTRS, to_json, uniform
from tests.test_loop import Router


def belief(motivation: str, readiness: str):
    b = uniform()
    for attr, value in (("motivation", motivation), ("readiness", readiness)):
        p = np.full(len(ATTRS[attr]), 0.05)
        p[ATTRS[attr].index(value)] = 1.0
        b[attr] = p / p.sum()
    return b


async def test_panel_report_shape_and_percentages_sum_to_100(adb_conn):
    for i in range(45):
        lid, region = f"L{i:02d}", "EU" if i < 30 else "US"
        b = belief("investor" if i < 30 else "learning", "hot" if i % 2 else "cold")
        await adb_conn.execute("insert into leads (lead_id, region, persona) values (%s, %s, '{\"lang\": \"tr\"}')",
                               (lid, region))
        await adb_conn.execute("insert into twin_snapshots (lead_id, sim_day, beliefs) values (%s, 1, %s)",
                               (lid, json.dumps(to_json(b))))
        if i % 5 == 0:
            await adb_conn.execute("insert into messages (lead_id, channel, direction, text, sim_day)"
                                   " values (%s, 'email', 'in', 'Fiyat biraz pahalı geldi', 1)", (lid,))
    qid = (await (await adb_conn.execute(
        "insert into panel_queries (idea) values ('Ankara yatırımcı buluşması') returning id")).fetchone())[0]
    client = Router(_IdeaOut=_IdeaOut(angle=[_Angle(category="investor", weight=1.0)], price_usd=None,
                                      requires_travel=False, duration_days=1),
                    _ObjOut=_ObjOut(objections=["Fiyat yüksek"]))

    @contextlib.asynccontextmanager
    async def factory():
        yield adb_conn

    report = await answer_panel(adb_conn, LLM(Settings(_env_file=None), factory, client=client), qid)
    assert report["buy"] + report["maybe"] + report["no"] == pytest.approx(100.0, abs=1e-6)
    assert all(0 <= report[k] <= 100 for k in ("buy", "maybe", "no"))
    assert report["segment"]["region"] == "EU" and report["segment"]["motivation"] == "investor"
    assert report["segment"]["n"] == 30
    assert report["objections"] == ["Fiyat yüksek"]
    assert len(report["top_leads"]) == 3 and all("lead_id" in t and "why" in t for t in report["top_leads"])
    snippets = client.calls[-1]["input"][1]["content"]
    assert "pahalı" in snippets  # objections come from real inbound twin messages
    status, stored = (await (await adb_conn.execute(
        "select status, report from panel_queries where id = %s", (qid,))).fetchone())
    assert status == "done" and stored == report
