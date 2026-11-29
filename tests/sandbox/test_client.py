import json
import re
from decimal import Decimal
from pathlib import Path

import httpx
import pytest
import respx

from agent.contracts import SandboxFatal, SandboxForbidden, SandboxRetryable, SandboxUnprocessable
from agent.sandbox import client as mod
from agent.sandbox.client import HttpSandbox, is_retryable

BASE = "http://sandbox.test"
EPOCH = "2026-11-23T08:00:00Z"


@pytest.fixture(autouse=True)
def no_backoff(monkeypatch):
    monkeypatch.setattr(mod, "RETRY_BACKOFF_S", (0, 0))


@pytest.fixture
def sb():
    return HttpSandbox(BASE, "sbx_team_x", concurrency=2, epoch=EPOCH)


def err(status, code, retryable=False):
    return httpx.Response(status, json={"error": {"code": code, "message": code, "request_id": "r1",
                                                  "retryable": retryable}})


def body(route, i=-1):
    return json.loads(route.calls[i].request.content)


@respx.mock
async def test_send_message_sets_idempotency_and_auth_and_reads_202(sb):
    route = respx.post(f"{BASE}/messages").mock(return_value=httpx.Response(
        202, json={"message_id": "msg_1", "thread_id": "t1", "lead_id": "lead_001", "channel": "email",
                   "status": "queued"}))
    assert await sb.send_message("lead_001", "email", "hi", "idem-1") == "msg_1"
    req = route.calls.last.request
    assert req.headers["Idempotency-Key"] == "idem-1" and req.headers["Authorization"] == "Bearer sbx_team_x"
    # live 422 on 29.11: a new e-mail thread needs a subject
    assert body(route) == {"lead_id": "lead_001", "channel": "email", "text": "hi", "subject": "Global Connect Istanbul"}


@respx.mock
async def test_whatsapp_has_no_subject_and_a_validation_422_is_our_bug_not_the_leads(sb):
    route = respx.post(f"{BASE}/messages").mock(side_effect=[
        httpx.Response(202, json={"message_id": "m1"}),
        httpx.Response(422, json={"error": {"code": "VALIDATION_ERROR", "message": "x", "request_id": "r",
                                            "retryable": False}})])
    await sb.send_message("lead_001", "whatsapp", "hi", "k1")
    assert "subject" not in body(route)
    with pytest.raises(SandboxFatal):  # dead letter, the lead is not frozen
        await sb.send_message("lead_001", "email", "hi", "k2")


@respx.mock
@pytest.mark.parametrize("code", ["OPTED_OUT", "CHANNEL_CONSENT_REQUIRED"])
async def test_403_is_forbidden_with_code_and_never_retried(sb, code):
    route = respx.post(f"{BASE}/messages").mock(return_value=err(403, code, retryable=True))
    with pytest.raises(SandboxForbidden) as e:
        await sb.send_message("lead_001", "email", "hi", "k")
    assert e.value.status == 403 and e.value.code == code and route.call_count == 1


@respx.mock
async def test_guest_confirmation_missing_is_unprocessable_and_never_retried(sb):
    respx.post(f"{BASE}/ticket-holds").mock(return_value=httpx.Response(201, json={"hold_id": "hold_1"}))
    route = respx.post(f"{BASE}/orders/confirm").mock(return_value=err(422, "GUEST_CONFIRMATION_MISSING"))
    with pytest.raises(SandboxUnprocessable) as e:
        await sb.confirm_order("lead_001", "quote_1", "k")
    assert e.value.code == "GUEST_CONFIRMATION_MISSING" and route.call_count == 1


@respx.mock
async def test_retryable_5xx_is_retried_with_the_same_key_then_succeeds(sb):
    route = respx.post(f"{BASE}/messages").mock(side_effect=[
        err(503, "TEMPORARILY_OVERLOADED", True), httpx.Response(429, headers={"Retry-After": "0"}),
        httpx.Response(202, json={"message_id": "msg_1"})])
    assert await sb.send_message("lead_001", "email", "hi", "k1") == "msg_1"
    assert [c.request.headers["Idempotency-Key"] for c in route.calls] == ["k1", "k1", "k1"]


@respx.mock
async def test_retries_used_up_raise_retryable(sb):
    route = respx.get(f"{BASE}/policies").mock(return_value=httpx.Response(503))
    with pytest.raises(SandboxRetryable) as e:
        await sb.get_policies()
    assert e.value.status == 503 and route.call_count == 3


@respx.mock
async def test_409_retried_only_when_the_envelope_says_retryable(sb):
    route = respx.post(f"{BASE}/messages").mock(side_effect=[
        err(409, "IDEMPOTENCY_IN_PROGRESS", True), httpx.Response(202, json={"message_id": "m"})])
    assert await sb.send_message("lead_001", "email", "hi", "k") == "m" and route.call_count == 2
    respx.post(f"{BASE}/ticket-holds").mock(return_value=httpx.Response(201, json={"hold_id": "h"}))
    confirm = respx.post(f"{BASE}/orders/confirm").mock(return_value=err(409, "HOLD_EXPIRED"))
    with pytest.raises(SandboxFatal) as e:
        await sb.confirm_order("lead_001", "q", "k2")
    assert e.value.code == "HOLD_EXPIRED" and confirm.call_count == 1


@respx.mock
async def test_timeout_raises_retryable_status_0(sb):
    respx.get(f"{BASE}/policies").mock(side_effect=httpx.ReadTimeout("slow"))
    with pytest.raises(SandboxRetryable) as e:
        await sb.get_policies()
    assert e.value.status == 0


@respx.mock
async def test_poll_events_follows_pages_and_maps_shapes(sb):
    p1 = {"data": [
        {"id": "evt_1", "type": "message.received", "occurred_at": "2026-11-25T09:00:00Z", "lead_id": "lead_001",
         "data": {"channel": "whatsapp", "text": "Evet alıyorum", "direction": "inbound"}},
        {"id": "evt_2", "type": "lead.opted_out", "occurred_at": "2026-11-25T10:00:00Z",
         "data": {"lead_id": "lead_002", "channel": "email"}}],
        "next_cursor": "c2", "has_more": True}
    p2 = {"data": [
        {"id": "evt_3", "type": "consent.channel_opted_out", "lead_id": "lead_003"},
        {"id": "evt_4", "type": "carrier.pigeon", "lead_id": "lead_001", "data": {"channel": "pigeon", "text": "coo"}},
        {"id": "evt_5", "type": "message.received", "lead_id": "lead_001",
         "data": {"channel": "email", "text": "our own copy", "direction": "outbound"}}],
        "next_cursor": None, "has_more": False, "poll_after_ms": 1000}
    route = respx.get(f"{BASE}/events").mock(side_effect=[httpx.Response(200, json=p1), httpx.Response(200, json=p2)])
    events, cursor = await sb.poll_events("c1")
    assert [c.request.url.params.get("after") for c in route.calls] == ["c1", "c2"]
    assert cursor == "c2"  # the server had nothing newer: keep our place
    assert [(e.event_id, e.type, e.lead_id, e.channel) for e in events] == [
        ("evt_1", "reply", "lead_001", "whatsapp"), ("evt_2", "opt_out", "lead_002", "email"),
        ("evt_3", "opt_out", "lead_003", None), ("evt_4", "other", "lead_001", None),
        ("evt_5", "other", "lead_001", "email")]
    assert events[0].text == "Evet alıyorum" and events[0].sim_day == 2
    assert events[2].sim_day == 2  # no timestamp: the newest day seen
    assert events[3].payload["raw"]["type"] == "carrier.pigeon" and "signal" not in events[3].payload


@respx.mock
async def test_epoch_defaults_to_the_run_clock():
    sb = HttpSandbox(BASE, "k")
    respx.get(f"{BASE}/runs/current").mock(return_value=httpx.Response(200, json={
        "kind": "dev", "status": "active", "business_version": 1,
        "clock": {"mode": "real", "offset_ms": 0, "now": "2026-11-29T12:00:00.000Z"}}))
    respx.get(f"{BASE}/events").mock(return_value=httpx.Response(200, json={"data": [
        {"id": "e1", "type": "message.received", "occurred_at": "2026-12-01T13:00:00Z", "lead_id": "lead_001"}],
        "next_cursor": "c", "has_more": False}))
    events, _ = await sb.poll_events(None)
    assert events[0].sim_day == 2


@respx.mock
async def test_list_leads_joins_run_state_permissions(sb):
    def lead(i, country, lang):
        return {"id": f"lead_00{i}", "name": "Elif", "location": {"city": "Austin", "state": None,
                                                                  "country": country, "time_zone": None},
                "segment": "founder", "interested_tier": "pass_founder", "preferred_language": lang,
                "also_speaks": [lang], "contact": {"email": "g@example.test"}}
    pages = respx.get(f"{BASE}/leads").mock(side_effect=[
        httpx.Response(200, json={"data": [lead(1, "US", "tr-TR")], "next_cursor": "n", "has_more": True}),
        httpx.Response(200, json={"data": [lead(2, "DE", "en-US"), lead(3, "TR", "tr-TR")],
                                  "next_cursor": None, "has_more": False})])
    respx.get(f"{BASE}/me").mock(return_value=httpx.Response(200, json={"team_id": "t", "run_id": "run_1"}))
    respx.get(f"{BASE}/runs/run_1/state").mock(return_value=httpx.Response(200, json={"leads": [
        {"lead_id": "lead_001", "permissions": {"voice": True, "whatsapp": False, "email": True,
                                                "opted_out_all": False}},
        {"lead_id": "lead_002", "permissions": {"voice": True, "whatsapp": True, "email": True,
                                                "opted_out_all": True}}]}))
    leads = await sb.list_leads()
    assert pages.calls[1].request.url.params["cursor"] == "n"
    assert [(x.lead_id, x.region, x.channels) for x in leads] == [
        ("lead_001", "US", ["voice", "email"]), ("lead_002", "EU", []), ("lead_003", "other", [])]
    assert leads[0].persona["lang"] == "tr" and leads[0].persona["city"] == "Austin"
    assert leads[0].persona["interested_tier"] == "pass_founder"
    assert all("has_order" not in x.persona for x in leads)  # no orders key in the state: unknown


def leads_with_state(orders):
    respx.get(f"{BASE}/leads").mock(return_value=httpx.Response(200, json={
        "data": [{"id": "lead_001"}, {"id": "lead_002"}], "next_cursor": None, "has_more": False}))
    respx.get(f"{BASE}/me").mock(return_value=httpx.Response(200, json={"team_id": "t", "run_id": "run_1"}))
    respx.get(f"{BASE}/runs/run_1/state").mock(return_value=httpx.Response(200, json={
        "leads": [{"lead_id": "lead_001"}, {"lead_id": "lead_002"}], "orders": orders}))


@respx.mock
async def test_list_leads_marks_has_order_from_the_run_state_orders(sb):
    leads_with_state({"items": [{"order_id": "o1", "lead_id": "lead_001", "state": "cancelled"}], "truncated": False})
    leads = await sb.list_leads()
    assert [x.persona["has_order"] for x in leads] == [True, False]


@respx.mock
async def test_list_leads_reads_truncated_orders_from_the_orders_list(sb):
    leads_with_state({"items": [], "truncated": True})
    route = respx.get(f"{BASE}/orders").mock(return_value=httpx.Response(200, json={
        "data": [{"order_id": "o2", "lead_id": "lead_002"}], "next_cursor": None, "has_more": False}))
    leads = await sb.list_leads()
    assert route.called and [x.persona["has_order"] for x in leads] == [False, True]


@respx.mock
@pytest.mark.parametrize("orders", [None, [], {"truncated": False}, {"items": [{"order_id": "o1"}]}])
async def test_list_leads_without_a_readable_order_list_leaves_has_order_unknown(sb, orders):
    leads_with_state(orders)
    assert all("has_order" not in x.persona for x in await sb.list_leads())


@respx.mock
async def test_list_leads_survives_a_failing_orders_read(sb):
    leads_with_state({"items": [], "truncated": True})
    respx.get(f"{BASE}/orders").mock(return_value=httpx.Response(500, json={"error": {"code": "X"}}))
    leads = await sb.list_leads()
    assert len(leads) == 2 and all("has_order" not in x.persona for x in leads)


@respx.mock
async def test_an_order_list_cut_at_max_pages_leaves_has_order_unknown(sb, monkeypatch):
    monkeypatch.setattr(mod, "MAX_PAGES", 1)
    leads_with_state({"items": [], "truncated": True})
    respx.get(f"{BASE}/orders").mock(return_value=httpx.Response(200, json={
        "data": [{"order_id": "o2", "lead_id": "lead_002"}], "next_cursor": "n", "has_more": True}))
    assert all("has_order" not in x.persona for x in await sb.list_leads())
    assert await sb.list_orders() == [{"order_id": "o2", "lead_id": "lead_002"}]  # other callers: unchanged


@respx.mock
async def test_list_orders_merges_pages_with_the_limit(sb):
    route = respx.get(f"{BASE}/orders").mock(side_effect=[
        httpx.Response(200, json={"data": [{"order_id": "o1"}], "next_cursor": "n", "has_more": True}),
        httpx.Response(200, json={"data": [{"order_id": "o2"}], "next_cursor": None, "has_more": False})])
    assert await sb.list_orders() == [{"order_id": "o1"}, {"order_id": "o2"}]
    assert route.calls[0].request.url.params["limit"] == "200"
    assert route.calls[1].request.url.params["cursor"] == "n"


@respx.mock
async def test_list_audit_uses_the_run_id_from_me_and_merges_pages(sb):
    respx.get(f"{BASE}/me").mock(return_value=httpx.Response(200, json={"team_id": "t", "run_id": "run_1"}))
    route = respx.get(f"{BASE}/runs/run_1/audit").mock(side_effect=[
        httpx.Response(200, json={"data": [{"type": "a"}], "next_cursor": "n", "has_more": True}),
        httpx.Response(200, json={"data": [{"type": "b"}], "next_cursor": None, "has_more": False})])
    assert await sb.list_audit() == [{"type": "a"}, {"type": "b"}]
    assert route.calls[0].request.url.params["limit"] == "200"
    assert route.calls[1].request.url.params["cursor"] == "n"


@respx.mock
async def test_policies_merge_tickets_no_approval_cheapest_first(sb):
    respx.get(f"{BASE}/policies").mock(return_value=httpx.Response(200, json={"guarantees_forbidden": True,
                                                                              "ticket_hold_minutes": 15}))
    respx.get(f"{BASE}/tickets").mock(return_value=httpx.Response(200, json={"data": [
        {"id": "pass_student", "price_usd": 49, "requires_approval": True},
        {"id": "pass_founder", "price_usd": 289, "requires_approval": False},
        {"id": "pass_community", "price_usd": 149, "requires_approval": False}]}))
    pol = await sb.get_policies()
    assert [t["ticket_type"] for t in pol["ticket_types"]] == ["pass_community", "pass_founder", "pass_student"]
    assert pol["banned_claims"] == [] and pol["ticket_hold_minutes"] == 15


@respx.mock
async def test_quote_maps_server_price_and_expiry(sb):
    q = {"quote_id": "quote_1", "lead_id": "lead_001", "tier_id": "pass_founder", "quantity": 1,
         "base_price_usd": 289, "final_price_usd": 231.2, "expires_at": "2026-11-24T10:00:00.000Z"}
    route = respx.post(f"{BASE}/quotes").mock(return_value=httpx.Response(200, json=q))
    quote = await sb.create_quote("lead_001", "pass_founder", "k")
    assert body(route) == {"lead_id": "lead_001", "tier_id": "pass_founder", "quantity": 1}
    assert (quote.ticket_type, str(quote.price), quote.currency, quote.expires_day) == ("pass_founder", "231.2",
                                                                                       "USD", 1)
    assert quote.raw == q


@respx.mock
async def test_call_turn_starts_session_drops_greeting_and_ends_left_one(sb):
    start = respx.post(f"{BASE}/simulations/start").mock(side_effect=[
        httpx.Response(202, json={"simulation_id": "sim_1", "state": "in_progress",
                                  "next": {"speaker": "customer", "text": "Evet, buyrun."}}),
        httpx.Response(202, json={"simulation_id": "sim_2", "state": "in_progress", "next": None})])
    turns1 = respx.post(f"{BASE}/simulations/sim_1/turns").mock(side_effect=[
        httpx.Response(202, json={"turn_id": "t1", "state": "in_progress",
                                  "next": {"speaker": "customer", "text": "Tabii"}}),
        httpx.Response(202, json={"turn_id": "t2", "state": "in_progress",
                                  "next": {"speaker": "customer", "text": "Konum?"}})])
    end1 = respx.post(f"{BASE}/simulations/sim_1/end").mock(return_value=httpx.Response(200, json={}))
    respx.post(f"{BASE}/simulations/sim_2/turns").mock(return_value=httpx.Response(
        202, json={"turn_id": "t3", "state": "completed", "next": {"speaker": "customer", "text": "hayır"}}))
    t = await sb.call_turn("lead_001", None, "Merhaba", "k1")
    assert (t.call_id, t.reply_text, t.ended) == ("sim_1", "Tabii", False)
    assert start.calls[0].request.headers["Idempotency-Key"] == "k1|start" and body(start, 0) == {"lead_id": "lead_001"}
    assert body(turns1, 0) == {"text": "Merhaba"} and turns1.calls[0].request.headers["Idempotency-Key"] == "k1"
    t = await sb.call_turn("lead_001", "sim_1", "Bilet...", "k2")
    assert start.call_count == 1 and t.reply_text == "Konum?"
    t = await sb.call_turn("lead_001", None, "Tekrar merhaba", "k3")  # the loop hung up on sim_1 earlier
    assert end1.call_count == 1 and body(end1) == {"disposition": "completed"}
    assert (t.call_id, t.reply_text, t.ended) == ("sim_2", "hayır", True)


@respx.mock
async def test_confirm_order_holds_then_confirms(sb):
    hold = respx.post(f"{BASE}/ticket-holds").mock(return_value=httpx.Response(
        201, json={"hold_id": "hold_1", "state": "active", "expires_at": "2026-11-23T10:15:00.000Z"}))
    order = {"order_id": "order_1", "lead_id": "lead_001", "amount_usd": 231.2, "state": "confirmed_mock",
             "payment_status": "not_charged"}
    confirm = respx.post(f"{BASE}/orders/confirm").mock(return_value=httpx.Response(201, json=order))
    assert await sb.confirm_order("lead_001", "quote_1", "k") == order
    assert body(hold) == {"quote_id": "quote_1"} and hold.calls.last.request.headers["Idempotency-Key"] == "k|hold"
    assert body(confirm) == {"quote_id": "quote_1", "hold_id": "hold_1"}
    assert confirm.calls.last.request.headers["Idempotency-Key"] == "k"


@respx.mock
async def test_upsert_crm_logs_activity_and_moves_stage(sb):
    act = respx.post(f"{BASE}/activities").mock(return_value=httpx.Response(201, json={"activity_id": "a"}))
    patch = respx.patch(f"{BASE}/leads/lead_001").mock(return_value=httpx.Response(200, json={}))
    assert await sb.upsert_crm("lead_001", "offered", "day 3: offer x", "quote_1", "k|crm") is None
    assert body(act) == {"lead_id": "lead_001", "type": "touchpoint", "summary": "day 3: offer x"}
    assert [json.loads(c.request.content) for c in patch.calls] == [{"notes": "day 3: offer x"},
                                                                     {"deal_stage": "proposal_sent"}]
    assert patch.calls.last.request.headers["Idempotency-Key"] == "k|crm|stage"
    await sb.upsert_crm("lead_001", "won", "day 4: confirm_order yes", None, "k2", "call_summary")  # booked: server
    assert patch.call_count == 3 and body(act)["type"] == "call_summary"


@respx.mock
async def test_upsert_crm_tolerates_a_stage_that_cannot_move_back(sb):
    respx.post(f"{BASE}/activities").mock(return_value=httpx.Response(201, json={"activity_id": "a"}))
    patch = respx.patch(f"{BASE}/leads/lead_014").mock(side_effect=[
        httpx.Response(200, json={}),
        httpx.Response(409, json={"error": {"code": "CONFLICT", "message": "stage only moves forward",
                                            "request_id": "r", "retryable": False}})])
    assert await sb.upsert_crm("lead_014", "new", "day 1: ask", None, "k3") is None
    assert patch.call_count == 2


@respx.mock
async def test_non_json_or_missing_keys_in_2xx_raise_fatal(sb):
    respx.get(f"{BASE}/policies").mock(return_value=httpx.Response(200, text="<html>oops</html>"))
    with pytest.raises(SandboxFatal):
        await sb.get_policies()
    respx.post(f"{BASE}/messages").mock(return_value=httpx.Response(202, json={"id": "x"}))
    with pytest.raises(SandboxFatal):
        await sb.send_message("lead_001", "email", "hi", "k")
    respx.get(f"{BASE}/leads").mock(return_value=httpx.Response(200, json=[{"id": "lead_001"}]))
    with pytest.raises(SandboxFatal):
        await sb.list_leads()


@respx.mock
async def test_404_raises_fatal(sb):
    respx.get(f"{BASE}/policies").mock(return_value=err(404, "NOT_FOUND"))
    with pytest.raises(SandboxFatal) as e:
        await sb.get_policies()
    assert e.value.status == 404 and e.value.code == "NOT_FOUND"


@respx.mock
@pytest.mark.parametrize("key", ["", None])
async def test_write_rejects_empty_idem_key(sb, key):
    route = respx.post(f"{BASE}/messages").mock(return_value=httpx.Response(202, json={"message_id": "m"}))
    with pytest.raises(ValueError):
        await sb.send_message("lead_001", "email", "hi", key)
    assert not route.called


@respx.mock
async def test_voice_message_is_dead_not_sent(sb):
    route = respx.post(f"{BASE}/messages").mock(return_value=httpx.Response(202, json={"message_id": "m"}))
    with pytest.raises(SandboxFatal):
        await sb.send_message("lead_001", "voice", "hi", "k")
    assert not route.called


def test_is_retryable():
    assert is_retryable(429) and is_retryable(500) and is_retryable(503)
    assert not is_retryable(403) and not is_retryable(422) and not is_retryable(404)


@respx.mock
async def test_empty_api_key_sends_no_authorization_header():
    sb = HttpSandbox(BASE, "", concurrency=2)
    route = respx.get(f"{BASE}/me").mock(return_value=httpx.Response(200, json={"run_id": "r"}))
    await sb._run()
    assert "Authorization" not in route.calls.last.request.headers  # "Bearer " is an illegal header value
    await sb.aclose()


@respx.mock
async def test_poll_events_reads_the_live_event_shape(sb):
    """Captured from the real dev run on 29.11: event_type + payload, not type + data."""
    live = {"data": [{"event_id": "evt_4", "event_type": "message.received", "run_id": "r1", "lead_id": "lead_001",
                      "sequence": 4, "occurred_at": "2026-11-28T22:01:58.894Z",
                      "payload": {"text": "Hello. Will the networking really be relevant to my field?",
                                  "sender": "synthetic_customer_ai", "channel": "whatsapp", "direction": "inbound",
                                  "thread_id": "thread_x", "message_id": "msg_x", "in_reply_to": "msg_y"}},
                     {"event_id": "evt_2", "event_type": "message.delivered", "run_id": "r1", "lead_id": "lead_001",
                      "sequence": 2, "occurred_at": "2026-11-28T22:01:57.731Z",
                      "payload": {"status": "delivered", "channel": "whatsapp"}}],
            "next_cursor": "eyJzZXEiOjR9", "has_more": False, "poll_after_ms": 1000}
    respx.get(f"{BASE}/events").mock(return_value=httpx.Response(200, json=live))
    events, cursor = await sb.poll_events(None)
    assert cursor == "eyJzZXEiOjR9"
    assert [(e.event_id, e.type, e.channel) for e in events] == [("evt_4", "reply", "whatsapp"), ("evt_2", "other", "whatsapp")]
    assert events[0].text.startswith("Hello. Will the networking")


@respx.mock
async def test_day_seconds_shortens_the_sim_day():
    """21 rounds in hours: with 40-minute days, 2h05m after the epoch is day 3."""
    sb = HttpSandbox(BASE, "k", epoch="2026-11-29T00:00:00Z", day_seconds=2400)
    assert sb._day("2026-11-29T02:05:00Z") == 3 and sb._day("2026-11-28T23:00:00Z") == 0


@respx.mock
async def test_clock_day_reads_the_run_clock():
    sb = HttpSandbox(BASE, "k", epoch="2026-11-29T00:00:00Z", day_seconds=2400)
    respx.get(f"{BASE}/runs/current").mock(return_value=httpx.Response(200, json={
        "run_id": "r", "clock": {"mode": "real", "offset_ms": 0, "now": "2026-11-29T01:25:00Z"}}))
    assert await sb.clock_day() == 2



def _q(qid, price, code=None, offers=()):
    return {"quote_id": qid, "lead_id": "lead_014", "tier_id": "pass_founder", "quantity": 1, "base_price_usd": 289,
            "campaign_code": code, "discount_usd": 289 - price, "final_price_usd": price, "combinable": False,
            "eligible_campaigns": list(offers), "state": "offered", "expires_at": "2026-11-30T10:00:00Z"}


OFFERS = [{"code": "EARLY20", "discount_usd": 57.8}, {"code": "USFOUNDER40", "discount_usd": 40}]


@respx.mock
async def test_quote_takes_the_single_best_listed_campaign():
    """Open scenario sc_02: Founder $289, EARLY20 -> $231.20, never combined with USFOUNDER40."""
    sb = HttpSandbox(BASE, "k", epoch=EPOCH, campaigns=True)
    route = respx.post(f"{BASE}/quotes").mock(side_effect=[
        httpx.Response(201, json=_q("q1", 289, offers=OFFERS)), httpx.Response(201, json=_q("q2", 231.2, "EARLY20", OFFERS))])
    q = await sb.create_quote("lead_014", "pass_founder", "k1")
    assert q.quote_id == "q2" and q.price == Decimal("231.2")
    assert json.loads(route.calls[1].request.content)["campaign_code"] == "EARLY20"
    assert route.calls[1].request.headers["Idempotency-Key"] == "k1|campaign"


@respx.mock
async def test_refused_campaign_keeps_the_list_price_quote():
    sb = HttpSandbox(BASE, "k", epoch=EPOCH, campaigns=True)
    respx.post(f"{BASE}/quotes").mock(side_effect=[
        httpx.Response(201, json=_q("q1", 289, offers=OFFERS)),
        httpx.Response(422, json={"error": {"code": "CAMPAIGN_NOT_ELIGIBLE", "message": "no", "request_id": "r",
                                            "retryable": False}})])
    assert (await sb.create_quote("lead_014", "pass_founder", "k1")).quote_id == "q1"


@respx.mock
async def test_campaigns_off_sends_one_quote():
    sb = HttpSandbox(BASE, "k", epoch=EPOCH)
    route = respx.post(f"{BASE}/quotes").mock(return_value=httpx.Response(201, json=_q("q1", 289, offers=OFFERS)))
    assert (await sb.create_quote("lead_014", "pass_founder", "k1")).quote_id == "q1" and route.call_count == 1


@respx.mock
async def test_policies_carry_the_organizers_facts_without_digits():
    snap = Path(__file__).resolve().parents[2] / "docs" / "sandbox" / "snapshot-2026-11-29"
    for path in ("event", "tickets", "campaigns", "faq", "agenda", "policies"):
        respx.get(f"{BASE}/{path}").mock(return_value=httpx.Response(
            200, json=json.loads((snap / f"{path}.json").read_text(encoding="utf-8"))))
    pol = await HttpSandbox(BASE, "k", epoch=EPOCH).get_policies()
    facts = pol["facts"]
    assert "FAQ:" in facts and "Agenda:" in facts and "NOT guaranteed" in facts
    assert not re.search(r"\d", facts)  # the writer may state no number: prices only via {{price}}
    assert "Vize veya seyahat kolaylığı" in pol["not_guaranteed"]


@respx.mock
async def test_policies_survive_missing_facts():
    respx.get(f"{BASE}/policies").mock(return_value=httpx.Response(200, json={"guarantees_forbidden": []}))
    respx.get(f"{BASE}/tickets").mock(return_value=httpx.Response(200, json={"data": []}))
    respx.get(url__regex=rf"{BASE}/(event|campaigns|faq|agenda)").mock(return_value=httpx.Response(500))
    pol = await HttpSandbox(BASE, "k", epoch=EPOCH).get_policies()
    assert pol["facts"] == "" and pol["not_guaranteed"] == []


@respx.mock
async def test_end_call_sends_disposition_drops_the_live_session_and_swallows_409(sb):
    end = respx.post(f"{BASE}/simulations/sim_1/end").mock(side_effect=[
        httpx.Response(200, json={}), err(409, "SIMULATION_NOT_ACTIVE")])
    sb._live_sim["lead_001"] = "sim_1"
    assert await sb.end_call("lead_001", "sim_1", "follow_up_requested", "k|end") is None
    assert body(end) == {"disposition": "follow_up_requested"}
    assert end.calls.last.request.headers["Idempotency-Key"] == "k|end" and "lead_001" not in sb._live_sim
    assert await sb.end_call("lead_001", "sim_1", "completed", "k2|end") is None  # already ended
    assert end.call_count == 2


@respx.mock
async def test_meeting_slots_and_matchmaking_requests_are_read(sb):
    slot = {"id": "meet_01", "date": "2027-05-15", "start_time": "15:00", "time_zone": "Europe/Istanbul",
            "type": "Investor matchmaking REQUEST", "capacity": 8, "available": 1, "request_only": True}
    respx.get(f"{BASE}/meeting-slots").mock(return_value=httpx.Response(200, json={"data": [slot]}))
    assert await sb.list_meeting_slots() == [{"slot_id": "meet_01", "type": "Investor matchmaking REQUEST",
                                              "date": "2027-05-15", "start_time": "15:00", "available": 1}]
    respx.get(f"{BASE}/matchmaking-requests").mock(return_value=httpx.Response(200, json={"data": [
        {"request_id": "orq_1", "lead_id": "lead_001", "slot_id": "meet_01", "state": "approved"},
        {"id": "orq_2", "lead_id": "lead_002", "slot_id": "meet_03", "status": "rejected"}]}))
    assert await sb.list_matchmaking_requests() == [
        {"request_id": "orq_1", "lead_id": "lead_001", "slot_id": "meet_01", "state": "approved"},
        {"request_id": "orq_2", "lead_id": "lead_002", "slot_id": "meet_03", "state": "rejected"}]


@respx.mock
@pytest.mark.parametrize("answer,expected", [
    ({"request_id": "orq_1", "kind": "matchmaking", "state": "requested"},
     {"request_id": "orq_1", "state": "requested"}),
    ({"id": "orq_2", "status": "pending"}, {"request_id": "orq_2", "state": "pending"}),
    ({"id": "orq_3"}, {"request_id": "orq_3", "state": "requested"}),
])
async def test_request_matchmaking_reads_either_shape(sb, answer, expected):
    route = respx.post(f"{BASE}/matchmaking-requests").mock(return_value=httpx.Response(201, json=answer))
    assert await sb.request_matchmaking("lead_001", "meet_01", "founder, Berlin", "k|mm") == expected
    assert body(route) == {"lead_id": "lead_001", "slot_id": "meet_01", "note": "founder, Berlin"}
    assert route.calls.last.request.headers["Idempotency-Key"] == "k|mm"


@respx.mock
async def test_request_matchmaking_without_an_id_is_fatal(sb):
    respx.post(f"{BASE}/matchmaking-requests").mock(return_value=httpx.Response(201, json={"state": "requested"}))
    with pytest.raises(SandboxFatal):
        await sb.request_matchmaking("lead_001", "meet_01", "n", "k")


@respx.mock
async def test_upsert_crm_fields_go_last_allow_listed_and_a_refusal_keeps_notes_and_stage(sb):
    respx.post(f"{BASE}/activities").mock(return_value=httpx.Response(201, json={"activity_id": "a"}))
    patch = respx.patch(f"{BASE}/leads/lead_001").mock(side_effect=[
        httpx.Response(200, json={}), httpx.Response(200, json={}), err(422, "VALIDATION_ERROR")])
    fields = {"next_action": "send quote", "budget_usd": 300.0, "preferred_language": "tr-TR",
              "key_objection": "price", "deal_stage": "booked", "notes": "x"}
    assert await sb.upsert_crm("lead_001", "offered", "day 3", "q", "k", fields=fields) is None
    assert [json.loads(c.request.content) for c in patch.calls] == [
        {"notes": "day 3"}, {"deal_stage": "proposal_sent"},
        {"next_action": "send quote", "budget_usd": 300.0, "preferred_language": "tr-TR", "key_objection": "price"}]
    assert patch.calls.last.request.headers["Idempotency-Key"] == "k|fields"


@respx.mock
@pytest.mark.parametrize("fields,sent", [
    ({"next_action": "x" * 600, "key_objection": "y" * 501}, {"next_action": "x" * 500, "key_objection": "y" * 500}),
    ({"next_action": "", "key_objection": None, "budget_usd": 300}, {"budget_usd": 300}),
    ({"budget_usd": True}, None),
    ({"budget_usd": -1}, None),
    ({"budget_usd": 1e8}, None),
    ({"budget_usd": "300"}, None),
    ({"budget_usd": 0, "preferred_language": "tr"}, {"budget_usd": 0, "preferred_language": "tr"}),
    ({"preferred_language": "tr-TR"}, {"preferred_language": "tr-TR"}),
    ({"preferred_language": "Turkish"}, None),
    ({"preferred_language": "tr_tr"}, None),
    ({"notes": "x", "deal_stage": "booked"}, None),
])
async def test_upsert_crm_fields_are_cut_to_the_openapi_limits_or_dropped(sb, fields, sent):
    respx.post(f"{BASE}/activities").mock(return_value=httpx.Response(201, json={"activity_id": "a"}))
    patch = respx.patch(f"{BASE}/leads/lead_001").mock(return_value=httpx.Response(200, json={}))
    await sb.upsert_crm("lead_001", "won", "n", None, "k", fields=fields)  # won: no stage call
    extra = [json.loads(c.request.content) for c in patch.calls][1:]
    assert extra == ([sent] if sent else [])


@respx.mock
@pytest.mark.parametrize("note,sent", [("", None), ("n" * 600, "n" * 500)])
async def test_request_matchmaking_sends_a_note_only_when_there_is_one(sb, note, sent):
    route = respx.post(f"{BASE}/matchmaking-requests").mock(return_value=httpx.Response(201, json={"id": "o"}))
    await sb.request_matchmaking("lead_001", "meet_01", note, "k")
    assert body(route) == {"lead_id": "lead_001", "slot_id": "meet_01", **({"note": sent} if sent else {})}


@respx.mock
@pytest.mark.parametrize("answer", [err(404, "SIMULATION_NOT_FOUND"), err(422, "SOMETHING")])
async def test_end_call_swallows_not_found_and_unprocessable(sb, answer):
    respx.post(f"{BASE}/simulations/sim_1/end").mock(return_value=answer)
    assert await sb.end_call("lead_001", "sim_1", "completed", "k") is None


@respx.mock
async def test_end_call_reraises_401_and_rejects_an_unknown_disposition(sb):
    end = respx.post(f"{BASE}/simulations/sim_1/end").mock(return_value=err(401, "UNAUTHENTICATED"))
    with pytest.raises(SandboxFatal) as e:
        await sb.end_call("lead_001", "sim_1", "completed", "k")
    assert e.value.status == 401
    with pytest.raises(ValueError):
        await sb.end_call("lead_001", "sim_1", "hung_up", "k2")
    assert end.call_count == 1


@respx.mock
async def test_end_call_keeps_a_newer_live_session(sb):
    respx.post(f"{BASE}/simulations/sim_1/end").mock(return_value=httpx.Response(200, json={}))
    sb._live_sim["lead_001"] = "sim_2"
    await sb.end_call("lead_001", "sim_1", "completed", "k")
    assert sb._live_sim == {"lead_001": "sim_2"}


@respx.mock
async def test_evaluate_posts_an_empty_body_with_the_key(sb):
    route = respx.post(f"{BASE}/dev/evaluate").mock(return_value=httpx.Response(200, json={"metrics": {}}))
    assert await sb.evaluate("eval-7") == {"metrics": {}}
    assert route.calls.last.request.headers["Idempotency-Key"] == "eval-7" and body(route) == {}


@respx.mock
async def test_list_scenarios_returns_the_data(sb):
    respx.get(f"{BASE}/scenarios").mock(return_value=httpx.Response(200, json={"data": [{"id": "sc_01"}]}))
    assert await sb.list_scenarios() == [{"id": "sc_01"}]
