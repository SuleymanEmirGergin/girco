import json

import numpy as np
import pytest

from agent.memory import budget_from, crm_fields, lead_memory, writer_view
from agent.twin.beliefs import uniform


@pytest.mark.parametrize("text,want", [
    ("My budget is $300", 300.0),
    ("around 300 USD please", 300.0),
    ("bütçem 300 dolar", 300.0),
    ("up to $1,200 total", 1200.0),
    ("1.200 dolar olur", 1200.0),
    ("$12.50 per seat", 12.5),
    ("see you on 12 March, 5 people", None),
    ("no figure here", None),
    ("", None),
    ("first $100 then $300", 300.0),
    ("300 dolarlık bütçem var", 300.0),
    ("300 dolara olur", 300.0),
    ("1.200,50 dolar", 1200.5),
    ("1,200.50 USD", 1200.5),
    ("USD 300", 300.0),
])
def test_budget_from(text, want):
    assert budget_from(text) == want


async def test_lead_memory_empty_history_and_no_persona_fields(adb_conn):
    await adb_conn.execute("insert into leads (lead_id, region) values ('L1', 'EU')")
    mem = await lead_memory(adb_conn, "L1")
    assert mem["history"] == [] and mem["budget_usd"] is None
    assert mem["segment"] is None and mem["city"] is None and mem["also_speaks"] == []
    assert writer_view(mem)["history"] == []


async def test_lead_memory_collects_all_channels_last_six_and_latest_budget(adb_conn):
    await adb_conn.execute(
        "insert into leads (lead_id, region, persona) values ('L1', 'EU', %s)",
        (json.dumps({"segment": "vc", "city": "Berlin", "country": "DE", "interested_tier": "pass_founder",
                     "also_speaks": ["tr-TR"], "lang": "en"}),))
    rows = [("email", "in", "budget is $500"), ("voice", "in", "ok"), ("email", "out", "hi"),
            ("whatsapp", "in", "now maybe 300 dolar"), ("voice", "out", "a"), ("email", "out", "b"),
            ("whatsapp", "in", "c"), ("email", "out", "d")]
    for ch, d, t in rows:
        await adb_conn.execute("insert into messages (lead_id, channel, direction, text, sim_day)"
                               " values ('L1', %s, %s, %s, 1)", (ch, d, t))
    mem = await lead_memory(adb_conn, "L1")
    assert (mem["segment"], mem["city"], mem["country"], mem["interested_tier"]) == ("vc", "Berlin", "DE", "pass_founder")
    assert mem["also_speaks"] == ["tr-TR"]
    assert [h["text"] for h in mem["history"]] == ["hi", "now maybe 300 dolar", "a", "b", "c", "d"]
    assert {h["channel"] for h in mem["history"]} == {"voice", "email", "whatsapp"}
    assert mem["history"][0].keys() == {"channel", "dir", "text"}
    assert mem["budget_usd"] == 300.0  # the latest stated amount wins


async def test_budget_ignores_outbound_amounts(adb_conn):
    await adb_conn.execute("insert into leads (lead_id, region) values ('L1', 'EU')")
    await adb_conn.execute("insert into messages (lead_id, channel, direction, text, sim_day)"
                           " values ('L1', 'email', 'out', 'ticket is $900', 1)")
    assert (await lead_memory(adb_conn, "L1"))["budget_usd"] is None


def test_writer_view_has_no_digits_and_caps_text():
    mem = {"segment": "vc", "city": "Berlin2", "country": "DE", "interested_tier": "t", "also_speaks": ["tr-TR"],
           "budget_usd": 300.0,
           "history": [{"channel": "email", "dir": "in", "text": "I can pay $300 or 1,200 total " + "x" * 400}]}
    v = writer_view(mem)
    assert not any(c.isdigit() for c in json.dumps(v))
    assert len(v["history"][0]["text"]) <= 200
    assert v["known"] == ["budget already stated, do not ask again"]
    assert "budget_usd" not in v


def test_writer_view_without_budget_has_no_known():
    v = writer_view({"segment": None, "history": [], "budget_usd": None})
    assert v.get("known", []) == []


def _belief(**top):
    b = uniform()
    for attr, p in top.items():
        b[attr] = np.asarray(p, float)
    return b


def test_crm_fields_low_obstacle_probability_omits_key_objection():
    b = _belief(obstacle=[0.3, 0.3, 0.2, 0.1, 0.1])
    assert "key_objection" not in crm_fields({"budget_usd": None}, b, "ask", None)


def test_crm_fields_confident_obstacle_and_none_value():
    b = _belief(obstacle=[0.1, 0.7, 0.1, 0.05, 0.05])
    assert crm_fields({}, b, "ask", None)["key_objection"] == "budget"
    b = _belief(obstacle=[0.05, 0.05, 0.05, 0.05, 0.8])
    assert "key_objection" not in crm_fields({}, b, "ask", None)


def test_crm_fields_budget_next_action_and_language():
    b = uniform()
    f = crm_fields({"budget_usd": 300.0, "lang": "en"}, b, "offer pass_founder by email", "tr")
    assert f == {"next_action": "offer pass_founder by email", "budget_usd": 300.0, "preferred_language": "tr-TR"}
    f = crm_fields({"budget_usd": None, "lang": "tr"}, b, "wait", "en")
    assert f["preferred_language"] == "en-US" and "budget_usd" not in f
    # same language, unknown inbound, or unknown persona language: no preferred_language
    assert "preferred_language" not in crm_fields({"lang": "tr"}, b, "wait", "tr")
    assert "preferred_language" not in crm_fields({"lang": "tr"}, b, "wait", None)
    assert "preferred_language" not in crm_fields({}, b, "wait", "tr")


def test_crm_fields_obstacle_exactly_half_is_written():
    b = _belief(obstacle=[0.5, 0.2, 0.1, 0.1, 0.1])
    assert crm_fields({}, b, "ask", None)["key_objection"] == "time_value"


def test_crm_fields_next_action_first_line_capped_and_empty():
    b = uniform()
    assert crm_fields({}, b, "line one\nline two", None)["next_action"] == "line one"
    assert len(crm_fields({}, b, "x" * 500, None)["next_action"]) == 200
    assert crm_fields({}, b, "", None)["next_action"] == ""


def test_writer_view_also_speaks_string_is_wrapped():
    assert writer_view({"also_speaks": "tr-TR", "history": []})["also_speaks"] == ["tr-TR"]
