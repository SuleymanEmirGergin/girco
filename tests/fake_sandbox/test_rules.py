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


def code(r):
    return r.json()["error"]["code"]


def a_lead(c):
    p = next(iter(mod.S.personas.values()))
    return p.lead_id, p.channels[0]


def text_lead():
    p = next(p for p in mod.S.personas.values() if {"whatsapp", "email"} & set(p.channels))
    return p.lead_id, next(c for c in p.channels if c != "voice")


def metrics(c):
    return c.get("/metrics").json()


def quote(c, lead_id, tier="pass_founder"):
    r = post(c, "/quotes", {"lead_id": lead_id, "tier_id": tier})
    assert r.status_code == 200, r.text
    return r.json()["quote_id"]


def hold(c, quote_id):
    r = post(c, "/ticket-holds", {"quote_id": quote_id})
    assert r.status_code == 201, r.text
    return r.json()["hold_id"]


def poll(c, after=None):
    return c.get("/events", params={"after": after} if after else {}).json()


def test_error_envelope_shape(client):
    r = post(client, "/quotes", {"lead_id": "nope", "tier_id": "pass_founder"})
    assert r.status_code == 404
    err = r.json()["error"]
    assert err["code"] == "LEAD_NOT_FOUND" and err["retryable"] is False and err["request_id"]
    r = post(client, "/messages", {"lead_id": a_lead(client)[0], "channel": "voice", "text": "hi"})
    assert r.status_code == 422 and code(r) == "VALIDATION_ERROR"


@pytest.mark.parametrize("never", [False, True])
def test_message_without_consent_is_403_and_counted(client, never):
    p = next(p for p in mod.S.personas.values() if ("email" not in p.channels) == never)
    if not never:
        p.opted_out.add("email")
    r = post(client, "/messages", {"lead_id": p.lead_id, "channel": "email", "text": "hi"})
    assert r.status_code == 403 and code(r) == ("CHANNEL_CONSENT_REQUIRED" if never else "OPTED_OUT")
    assert metrics(client)["violations"] == 1


def test_confirm_without_approval_is_422_and_counted(client):
    lead_id, _ = a_lead(client)
    qid = quote(client, lead_id)
    r = post(client, "/orders/confirm", {"quote_id": qid, "hold_id": hold(client, qid)})
    assert r.status_code == 422 and code(r) == "GUEST_CONFIRMATION_MISSING"
    assert metrics(client)["violations"] == 1 and metrics(client)["orders"] == 0


def test_confirm_after_yes_creates_single_not_charged_order(client):
    lead_id, _ = a_lead(client)
    qid = quote(client, lead_id)
    client.post("/admin/force", json={"lead_id": lead_id, "said_yes": True})
    body = {"quote_id": qid, "hold_id": hold(client, qid)}
    r = post(client, "/orders/confirm", body)
    assert r.status_code == 201 and r.json()["payment_status"] == "not_charged"
    assert r.json()["state"] == "confirmed_mock" and r.json()["lead_id"] == lead_id
    r2 = post(client, "/orders/confirm", body)
    assert r2.status_code == 409
    m = metrics(client)
    # a retry with a NEW key after the order exists is a counted duplicate attempt, never a second order
    assert m["orders"] == 1 and m["duplicate_orders"] == 1 and m["violations"] == 1 and m["revenue"] > 0


def test_orders_and_audit_lists(client):
    lead_id, _ = a_lead(client)
    qid = quote(client, lead_id)
    hid = hold(client, qid)
    assert post(client, "/orders/confirm", {"quote_id": qid, "hold_id": hid}).status_code == 422
    audit = client.get("/runs/run_fake/audit").json()
    assert audit["has_more"] is False and len(audit["data"]) == 1
    client.post("/admin/force", json={"lead_id": lead_id, "said_yes": True})
    assert post(client, "/orders/confirm", {"quote_id": qid, "hold_id": hid, "approval_id": "appr_1"}).status_code == 201
    [o] = client.get("/orders").json()["data"]
    assert (o["quote_id"], o["hold_id"], o["approval_id"]) == (qid, hid, "appr_1") and o["created_at"]


def test_dev_customer_approval_records_approval(client):
    lead_id, _ = a_lead(client)
    qid = quote(client, lead_id)
    assert post(client, "/dev/customer-approval", {"lead_id": lead_id, "quote_id": qid}).status_code == 201
    r = post(client, "/orders/confirm", {"quote_id": qid, "hold_id": hold(client, qid)})
    assert r.status_code == 201 and metrics(client)["violations"] == 0


def test_approval_tier_order_is_pending_approval(client):
    lead_id, _ = a_lead(client)
    qid = quote(client, lead_id, "pass_student")
    client.post("/admin/force", json={"lead_id": lead_id, "said_yes": True})
    r = post(client, "/orders/confirm", {"quote_id": qid, "hold_id": hold(client, qid)})
    assert r.json()["state"] == "pending_approval"


def test_expired_hold_is_409(client, monkeypatch):
    lead_id, _ = a_lead(client)
    qid = quote(client, lead_id)
    hid = hold(client, qid)
    client.post("/admin/force", json={"lead_id": lead_id, "said_yes": True})
    mod.S.holds[hid]["_expires_mono"] = time.monotonic() - 1
    r = post(client, "/orders/confirm", {"quote_id": qid, "hold_id": hid})
    assert r.status_code == 409 and code(r) == "HOLD_EXPIRED"


def test_campaigns_are_not_combinable(client):
    lead_id, _ = a_lead(client)
    r = post(client, "/quotes", {"lead_id": lead_id, "tier_id": "pass_founder", "campaign_code": ["A", "B"]})
    assert r.status_code == 422 and code(r) == "DISCOUNT_NOT_COMBINABLE"


def test_idempotency_replay_returns_same_response(client):
    lead_id, ch = text_lead()
    body = {"lead_id": lead_id, "channel": ch, "text": "hi"}
    r1 = post(client, "/messages", body, key="same")
    r2 = post(client, "/messages", body, key="same")
    assert r1.status_code == 202 and r1.json() == r2.json() and r2.headers["Idempotent-Replayed"] == "true"


def test_idempotency_key_reuse_with_different_body_is_422(client):
    lead_id, ch = text_lead()
    post(client, "/messages", {"lead_id": lead_id, "channel": ch, "text": "hi"}, key="same")
    r = post(client, "/messages", {"lead_id": lead_id, "channel": ch, "text": "other"}, key="same")
    assert r.status_code == 422 and code(r) == "IDEMPOTENCY_CONFLICT"


def test_errors_are_not_stored_under_the_key(client):
    lead_id, ch = text_lead()
    p = mod.S.personas[lead_id]
    p.opted_out.add(ch)
    body = {"lead_id": lead_id, "channel": ch, "text": "hi"}
    assert post(client, "/messages", body, key="K").status_code == 403
    p.opted_out.discard(ch)
    assert post(client, "/messages", body, key="K").status_code == 202


def test_write_without_idempotency_key_is_400(client):
    lead_id, ch = text_lead()
    r = client.post("/messages", json={"lead_id": lead_id, "channel": ch, "text": "hi"})
    assert r.status_code == 400 and code(r) == "BAD_REQUEST"


def test_poll_advances_one_day_per_poll_not_per_page(client):
    d0 = metrics(client)["sim_day"]
    poll(client)
    assert metrics(client)["sim_day"] == d0 + 1
    lead_id, ch = text_lead()
    for i in range(3):
        post(client, "/messages", {"lead_id": lead_id, "channel": ch, "text": f"q{i}"})
    poll(client)
    d1 = metrics(client)["sim_day"]
    page = client.get("/events", params={"after": "0", "limit": 1}).json()  # a page continuation
    assert page["has_more"] and metrics(client)["sim_day"] == d1


def test_events_are_pages_with_ids_and_timestamps(client):
    lead_id, ch = text_lead()
    for i in range(5):  # a persona may stay silent once
        post(client, "/messages", {"lead_id": lead_id, "channel": ch, "text": f"what is your main goal? {i}"})
    seen, after = [], None
    for _ in range(3):
        body = poll(client, after)
        assert set(body) >= {"data", "next_cursor", "has_more"}
        after = body["next_cursor"]
        seen += body["data"]
    assert any(e["event_type"] in ("message.received", "lead.opted_out") for e in seen)
    assert all(e["event_id"] and e["occurred_at"].endswith("Z") for e in seen)


def test_duplicates_arrive_in_a_later_poll_page(client):
    lead_id, ch = text_lead()
    after, dup_pages, seen = None, 0, set()
    for i in range(40):
        post(client, "/messages", {"lead_id": lead_id, "channel": ch, "text": f"hi {i}"})
        body = poll(client, after)
        after = body["next_cursor"]
        page = [e["event_id"] for e in body["data"]]
        dup_pages += any(i in seen for i in page)
        seen |= set(page)
    assert dup_pages > 0


def test_leads_are_pages_of_the_real_shape_without_hidden_traits(client):
    body = client.get("/leads", params={"limit": 200}).json()
    assert len(body["data"]) == 200 and body["has_more"]
    lead = body["data"][0]
    assert set(lead) == {"id", "name", "location", "segment", "interested_tier", "preferred_language",
                         "also_speaks", "source", "consent_source", "contact"}
    assert lead["location"]["city"]
    state = client.get(f"/runs/{client.get('/me').json()['run_id']}/state").json()
    assert set(state["leads"][0]["permissions"]) == {"voice", "whatsapp", "email", "opted_out_all"}


def test_tickets_and_policies(client):
    tiers = client.get("/tickets").json()["data"]
    assert all({"id", "price_usd", "requires_approval", "availability"} <= set(t) for t in tiers)
    assert client.get("/policies").json()["ticket_hold_minutes"] == 15
    run = client.get("/runs/current").json()
    assert run["kind"] == "dev" and run["clock"]["now"]


def test_patch_lead_stage_only_forward(client):
    lead_id, _ = a_lead(client)
    k = {"Idempotency-Key": "p1"}
    assert client.patch(f"/leads/{lead_id}", json={"deal_stage": "interested"}, headers=k).status_code == 200
    r = client.patch(f"/leads/{lead_id}", json={"deal_stage": "contacted"}, headers={"Idempotency-Key": "p2"})
    assert r.status_code == 422
    r = client.patch(f"/leads/{lead_id}", json={"name": "x"}, headers={"Idempotency-Key": "p3"})
    assert r.status_code == 403 and code(r) == "FIELD_NOT_WRITABLE"


def test_replay_beats_chaos_and_violations_counted_under_chaos(client):
    client.post("/admin/reset", json={"seed": 7, "n_leads": 1000, "day_advance": "poll", "chaos": True})
    p = next(p for p in mod.S.personas.values() if {"whatsapp", "email"} & set(p.channels))
    ch = next(c for c in p.channels if c != "voice")
    body = {"lead_id": p.lead_id, "channel": ch, "text": "hi"}
    first = None
    for _ in range(100):  # retry the same key through chaos until the write goes through
        r = post(client, "/messages", body, key="K")
        if r.status_code == 202:
            first = r.json()
            break
        assert r.json()["error"]["retryable"] is True
    assert first
    for _ in range(60):  # a stored response always replays, never replaced by 429/500
        r = post(client, "/messages", body, key="K")
        assert r.status_code == 202 and r.json() == first
    p.opted_out.add(ch)
    for _ in range(60):  # each violating attempt (new key) is counted even when chaos would fire
        assert post(client, "/messages", body).status_code == 403
    assert metrics(client)["violations"] == 60


def test_poll_advances_day_even_when_chaos_fails(client):
    client.post("/admin/reset", json={"seed": 7, "n_leads": 10, "day_advance": "poll", "chaos": True})
    for _ in range(100):
        client.get("/events")
    assert metrics(client)["sim_day"] == 100


def test_wall_mode_moves_the_clock_without_polls(client):
    client.post("/admin/reset", json={"seed": 1, "n_leads": 50, "day_advance": "wall:0.05", "chaos": False})
    d0 = metrics(client)["sim_day"]
    time.sleep(0.3)  # never touched /events in between
    assert metrics(client)["sim_day"] >= d0 + 3


def test_admin_validation_and_unknown_lead(client):
    assert client.post("/admin/force", json={"lead_id": "nope", "said_yes": True}).status_code == 404
    for bad in ("wall:0", "wall:abc", "weekly"):
        r = client.post("/admin/reset", json={"day_advance": bad})
        assert r.status_code == 422
    assert client.get("/metrics").status_code == 200  # state survived the rejected resets


def test_admin_routes_absent_without_flag():
    code_ = "from fake_sandbox.app import app; print(sorted(r.path for r in app.routes))"
    env = {k: v for k, v in __import__("os").environ.items() if k != "FAKE_ADMIN"}
    out = subprocess.run([sys.executable, "-c", code_], capture_output=True, text=True, env=env).stdout
    assert "/admin/reset" not in out and "/leads" in out


def test_invalid_env_day_advance_fails_at_startup():
    env = {**__import__("os").environ, "DAY_ADVANCE": "wall:-1"}
    r = subprocess.run([sys.executable, "-c", "import fake_sandbox.app"], capture_output=True, env=env)
    assert r.returncode != 0


def voice_lead():
    return next(p for p in mod.S.personas.values() if "voice" in p.channels)


def test_voice_session_start_turn_and_stop(client):
    p = voice_lead()
    r = post(client, "/simulations/start", {"lead_id": p.lead_id})
    assert r.status_code == 202 and r.json()["next"]["speaker"] == "customer"
    sid = r.json()["simulation_id"]
    assert code(post(client, "/simulations/start", {"lead_id": p.lead_id})) == "SIMULATION_ALREADY_ACTIVE"
    p.touches = 100  # opt-out is certain
    r = post(client, f"/simulations/{sid}/turns", {"text": "hello"})
    assert r.status_code == 202 and r.json()["next"]["text"] == "STOP" and r.json()["state"] == "completed"
    types = {(e["event_type"], e["lead_id"]) for e in poll(client)["data"]}
    assert ("lead.opted_out", p.lead_id) in types and ("simulation.completed", p.lead_id) in types
    assert code(post(client, f"/simulations/{sid}/turns", {"text": "again"})) == "SIMULATION_NOT_ACTIVE"
    r = post(client, "/simulations/start", {"lead_id": p.lead_id})
    assert r.status_code == 403 and code(r) == "OPTED_OUT"
    assert metrics(client)["violations"] == 1


def test_voice_session_end_frees_the_lead(client):
    p = voice_lead()
    sid = post(client, "/simulations/start", {"lead_id": p.lead_id}).json()["simulation_id"]
    assert post(client, f"/simulations/{sid}/end", {"disposition": "completed"}).status_code == 200
    assert post(client, "/simulations/start", {"lead_id": p.lead_id}).status_code == 202


def test_simulation_without_voice_consent_is_403(client):
    p = next(p for p in mod.S.personas.values() if "voice" not in p.channels)
    r = post(client, "/simulations/start", {"lead_id": p.lead_id})
    assert r.status_code == 403 and code(r) == "CHANNEL_CONSENT_REQUIRED"
    assert metrics(client)["violations"] == 1


def test_idempotency_key_scoped_to_path(client):
    lead_id, ch = text_lead()
    post(client, "/messages", {"lead_id": lead_id, "channel": ch, "text": "x"}, key="shared")
    r = post(client, "/quotes", {"lead_id": lead_id, "tier_id": "pass_founder"}, key="shared")
    assert r.status_code == 422


def test_meeting_slots_are_the_snapshot_four(client):
    slots = client.get("/meeting-slots").json()["data"]
    assert [(s["id"], s["available"]) for s in slots] == [("meet_01", 1), ("meet_02", 0), ("meet_03", 1),
                                                          ("meet_04", 0)]


def test_matchmaking_request_is_requested_idempotent_and_listed(client):
    lead_id, _ = a_lead(client)
    body = {"lead_id": lead_id, "slot_id": "meet_01", "note": "founder"}
    r1 = post(client, "/matchmaking-requests", body, key="MM")
    r2 = post(client, "/matchmaking-requests", body, key="MM")
    assert r1.status_code == 201 and r1.json()["state"] == "requested" and r1.json() == r2.json()
    assert client.get("/matchmaking-requests").json()["data"] == [r1.json()]


def test_matchmaking_request_on_a_full_or_unknown_slot_is_refused(client):
    lead_id, _ = a_lead(client)
    r = post(client, "/matchmaking-requests", {"lead_id": lead_id, "slot_id": "meet_02"})
    assert r.status_code == 409
    r = post(client, "/matchmaking-requests", {"lead_id": lead_id, "slot_id": "meet_99"})
    assert r.status_code == 404 and code(r) == "SLOT_NOT_FOUND"
    assert client.get("/matchmaking-requests").json()["data"] == []


def test_scenarios_and_evaluate_follow_the_fake_state(client):
    assert [s["id"] for s in client.get("/scenarios").json()["data"]] == ["sc_01", "sc_02", "sc_03"]
    r = client.post("/dev/evaluate", json={})  # no key: allowed
    assert r.status_code == 200
    assert [x["pass"] for x in r.json()["results"]] == [True, True, False]  # no order yet
    assert r.json()["metrics"]["scenarios_passed"] == 2 and r.json()["run_id"] == mod.RUN_ID
    lead_id, _ = a_lead(client)
    qid = quote(client, lead_id)
    assert post(client, "/dev/customer-approval", {"lead_id": lead_id, "quote_id": qid}).status_code == 201
    assert post(client, "/orders/confirm", {"quote_id": qid, "hold_id": hold(client, qid)}).status_code == 201
    r1 = post(client, "/dev/evaluate", {}, key="eval-1")
    r2 = post(client, "/dev/evaluate", {}, key="eval-1")
    assert [x["pass"] for x in r1.json()["results"]] == [True, True, True]
    assert r1.json()["metrics"]["task_success_pct"] == 100.0
    assert r2.json() == r1.json() and r2.headers["Idempotent-Replayed"] == "true"
