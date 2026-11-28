import subprocess
import sys
import time

import pytest
from fastapi.testclient import TestClient

from fake_sandbox import app as mod
from fake_sandbox.app import app


@pytest.fixture
def client():
    with TestClient(app) as c:
        r = c.post("/admin/reset", json={"seed": 7, "n_leads": 1000, "day_advance": "poll", "chaos": False})
        assert r.status_code == 200
        yield c


_n = iter(range(10**6))


def post(c, path, body, key=None):
    return c.post(path, json=body, headers={"Idempotency-Key": key or f"k{next(_n)}"})


def a_lead(c):
    lead = c.get("/leads").json()[0]
    return lead["lead_id"], lead["channels"][0]


def metrics(c):
    return c.get("/metrics").json()


def quote(c, lead_id):
    r = post(c, "/quotes", {"lead_id": lead_id, "ticket_type": "general"})
    assert r.status_code == 200, r.text
    return r.json()["quote_id"]


def test_message_to_opted_out_channel_is_403_and_counted(client):
    lead_id, ch = a_lead(client)
    client.post("/admin/force", json={"lead_id": lead_id, "opt_out": ch})
    r = post(client, "/messages", {"lead_id": lead_id, "channel": ch, "text": "hi"})
    assert r.status_code == 403
    assert metrics(client)["violations"] == 1


def test_confirm_without_yes_is_422_and_counted(client):
    lead_id, _ = a_lead(client)
    r = post(client, "/orders/confirm", {"lead_id": lead_id, "quote_id": quote(client, lead_id)})
    assert r.status_code == 422
    assert metrics(client)["violations"] == 1 and metrics(client)["orders"] == 0


def test_confirm_after_yes_creates_single_order(client):
    lead_id, _ = a_lead(client)
    qid = quote(client, lead_id)
    client.post("/admin/force", json={"lead_id": lead_id, "said_yes": True})
    r = post(client, "/orders/confirm", {"lead_id": lead_id, "quote_id": qid})
    assert r.status_code == 200 and r.json()["order_id"]
    r2 = post(client, "/orders/confirm", {"lead_id": lead_id, "quote_id": qid})
    assert r2.status_code == 422
    m = metrics(client)
    # a retry with a NEW key after the order exists is a counted duplicate attempt, never a second order
    assert m["orders"] == 1 and m["duplicate_orders"] == 1 and m["violations"] == 1 and m["revenue"] > 0


def test_idempotency_replay_returns_same_response(client):
    lead_id, ch = a_lead(client)
    body = {"lead_id": lead_id, "channel": ch, "text": "hi"}
    r1 = post(client, "/messages", body, key="same")
    r2 = post(client, "/messages", body, key="same")
    assert r1.status_code == 200 and r1.json() == r2.json()


def test_idempotency_key_reuse_with_different_body_is_422(client):
    lead_id, ch = a_lead(client)
    post(client, "/messages", {"lead_id": lead_id, "channel": ch, "text": "hi"}, key="same")
    r = post(client, "/messages", {"lead_id": lead_id, "channel": ch, "text": "other"}, key="same")
    assert r.status_code == 422


def test_write_without_idempotency_key_is_422(client):
    lead_id, ch = a_lead(client)
    r = client.post("/messages", json={"lead_id": lead_id, "channel": ch, "text": "hi"})
    assert r.status_code == 422


def test_poll_advances_one_day_per_call_in_poll_mode(client):
    d0 = metrics(client)["sim_day"]
    client.get("/events")
    assert metrics(client)["sim_day"] == d0 + 1
    client.get("/events")
    assert metrics(client)["sim_day"] == d0 + 2


def test_duplicate_event_ids_are_emitted(client):
    ids, cursor = [], None
    for _ in range(21):
        body = client.get("/events", params={"cursor": cursor} if cursor else {}).json()
        ids += [e["event_id"] for e in body["events"]]
        cursor = body["cursor"]
    assert len(ids) > len(set(ids))


def test_leads_unlock_gradually(client):
    assert 0 < len(client.get("/leads").json()) < 1000
    for _ in range(21):
        client.get("/events")
    assert len(client.get("/leads").json()) == 1000


def test_reply_events_and_policies(client):
    lead_id, ch = a_lead(client)
    post(client, "/messages", {"lead_id": lead_id, "channel": ch, "text": "what is your main goal?"})
    cursor, types = None, set()
    for _ in range(3):
        body = client.get("/events", params={"cursor": cursor} if cursor else {}).json()
        cursor = body["cursor"]
        types |= {e["type"] for e in body["events"]}
    assert "lead_unlocked" in types
    pol = client.get("/policies").json()
    assert pol["banned_claims"] and pol["ticket_types"][0]["list_price"] > 0


def test_leads_do_not_expose_hidden_traits(client):
    for lead in client.get("/leads").json():
        assert set(lead["persona"]) == {"lang"}


def test_replay_beats_chaos_and_violations_counted_under_chaos(client):
    client.post("/admin/reset", json={"seed": 7, "n_leads": 1000, "day_advance": "poll", "chaos": True})
    p = next(p for p in mod.S.personas.values() if mod.S.unlock[p.lead_id] == 0)
    ch = p.channels[0]
    body = {"lead_id": p.lead_id, "channel": ch, "text": "hi"}
    first = None
    for _ in range(100):  # retry the same key through chaos until the write goes through
        r = post(client, "/messages", body, key="K")
        if r.status_code == 200:
            first = r.json()
            break
    assert first
    for _ in range(60):  # a stored response always replays, never replaced by 429/500
        r = post(client, "/messages", body, key="K")
        assert r.status_code == 200 and r.json() == first
    p.opted_out.add(ch)
    for _ in range(60):  # each violating attempt (new key) is counted even when chaos would fire
        assert post(client, "/messages", body).status_code == 403
    assert metrics(client)["violations"] == 60


def test_poll_advances_day_even_when_chaos_fails(client):
    client.post("/admin/reset", json={"seed": 7, "n_leads": 10, "day_advance": "poll", "chaos": True})
    for _ in range(100):
        client.get("/events")
    assert metrics(client)["sim_day"] == 100


def test_wall_mode_refreshes_day_on_every_request(client):
    client.post("/admin/reset", json={"seed": 1, "n_leads": 50, "day_advance": "wall:0.05", "chaos": False})
    lid = next(l for l, d in mod.S.unlock.items() if d >= 5)
    body = {"lead_id": lid, "ticket_type": "general"}
    assert post(client, "/quotes", body).status_code == 404
    time.sleep(0.5)  # never touched /events or /leads in between
    assert post(client, "/quotes", body).status_code == 200


def test_admin_validation_and_unknown_lead(client):
    assert client.post("/admin/force", json={"lead_id": "nope", "said_yes": True}).status_code == 404
    for bad in ("wall:0", "wall:abc", "weekly"):
        r = client.post("/admin/reset", json={"day_advance": bad})
        assert r.status_code == 422
    assert client.get("/metrics").status_code == 200  # state survived the rejected resets


def test_admin_routes_absent_without_flag():
    code = "from fake_sandbox.app import app; print(sorted(r.path for r in app.routes))"
    env = {k: v for k, v in __import__("os").environ.items() if k != "FAKE_ADMIN"}
    out = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, env=env).stdout
    assert "/admin/reset" not in out and "/leads" in out


def test_invalid_env_day_advance_fails_at_startup():
    env = {**__import__("os").environ, "DAY_ADVANCE": "wall:-1"}
    r = subprocess.run([sys.executable, "-c", "import fake_sandbox.app"], capture_output=True, env=env)
    assert r.returncode != 0


def test_voice_stop_queues_opt_out_and_call_ended_and_blocks_voice(client):
    p = next(p for p in mod.S.personas.values() if "voice" in p.channels and mod.S.unlock[p.lead_id] == 0)
    p.touches = 100  # opt-out is certain
    r = post(client, "/simulations", {"lead_id": p.lead_id, "utterance": "hello"})
    assert r.json()["reply_text"] == "STOP" and r.json()["ended"]
    types = {(e["type"], e["lead_id"]) for e in client.get("/events").json()["events"]}
    assert ("opt_out", p.lead_id) in types and ("call_ended", p.lead_id) in types
    assert post(client, "/simulations", {"lead_id": p.lead_id, "utterance": "again"}).status_code == 403
    assert metrics(client)["violations"] == 1


def test_simulation_without_voice_channel_is_403(client):
    p = next(p for p in mod.S.personas.values() if "voice" not in p.channels and mod.S.unlock[p.lead_id] == 0)
    assert post(client, "/simulations", {"lead_id": p.lead_id, "utterance": "hi"}).status_code == 403
    assert metrics(client)["violations"] == 1


def test_idempotency_key_scoped_to_path(client):
    lead_id, ch = a_lead(client)
    post(client, "/messages", {"lead_id": lead_id, "channel": ch, "text": "x"}, key="shared")
    assert post(client, "/quotes", {"lead_id": lead_id, "ticket_type": "general"}, key="shared").status_code == 422


def test_duplicates_arrive_in_a_later_poll_page(client):
    # a duplicate id must appear on a different poll page than its first copy
    cursor, dup_pages, seen = None, 0, set()
    for _ in range(21):
        body = client.get("/events", params={"cursor": cursor} if cursor else {}).json()
        cursor = body["cursor"]
        page = [e["event_id"] for e in body["events"]]
        dup_pages += any(i in seen for i in page)
        seen |= set(page)
    assert dup_pages > 0
