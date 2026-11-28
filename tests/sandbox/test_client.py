import httpx
import pytest
import respx

from agent.contracts import SandboxFatal, SandboxForbidden, SandboxRetryable, SandboxUnprocessable
from agent.sandbox.client import HttpSandbox, is_retryable

BASE = "http://sandbox.test"


@pytest.fixture
def sb():
    return HttpSandbox(BASE, "key", concurrency=2)


@respx.mock
async def test_send_message_sets_idempotency_header(sb):
    route = respx.post(f"{BASE}/messages").mock(return_value=httpx.Response(200, json={"message_id": "m1"}))
    assert await sb.send_message("L1", "email", "hi", "idem-1") == "m1"
    assert route.calls.last.request.headers["Idempotency-Key"] == "idem-1"
    assert route.calls.last.request.headers["Authorization"] == "Bearer key"


@respx.mock
async def test_403_raises_forbidden(sb):
    respx.post(f"{BASE}/messages").mock(return_value=httpx.Response(403, text="opted out"))
    with pytest.raises(SandboxForbidden) as e:
        await sb.send_message("L1", "email", "hi", "k")
    assert e.value.status == 403


@respx.mock
async def test_422_raises_unprocessable(sb):
    respx.post(f"{BASE}/orders/confirm").mock(return_value=httpx.Response(422, text="no yes"))
    with pytest.raises(SandboxUnprocessable):
        await sb.confirm_order("L1", "q1", "k")


@respx.mock
async def test_503_raises_retryable(sb):
    respx.get(f"{BASE}/policies").mock(return_value=httpx.Response(503))
    with pytest.raises(SandboxRetryable) as e:
        await sb.get_policies()
    assert e.value.status == 503


@respx.mock
async def test_timeout_raises_retryable_status_0(sb):
    respx.get(f"{BASE}/policies").mock(side_effect=httpx.ReadTimeout("slow"))
    with pytest.raises(SandboxRetryable) as e:
        await sb.get_policies()
    assert e.value.status == 0


@respx.mock
async def test_poll_events_maps_payload_to_events(sb):
    ev = {"event_id": "e1", "lead_id": "L1", "type": "reply", "channel": "email", "text": "hello",
          "sim_day": 3, "payload": {}}
    route = respx.get(f"{BASE}/events").mock(return_value=httpx.Response(200, json={"events": [ev], "cursor": "7"}))
    events, cursor = await sb.poll_events("5")
    assert cursor == "7" and events[0].event_id == "e1" and events[0].sim_day == 3
    assert route.calls.last.request.url.params["cursor"] == "5"


@respx.mock
async def test_quote_and_call_turn_keep_raw(sb):
    q = {"quote_id": "q1", "lead_id": "L1", "ticket_type": "general", "price": 450, "currency": "USD", "expires_day": 9}
    respx.post(f"{BASE}/quotes").mock(return_value=httpx.Response(200, json=q))
    quote = await sb.create_quote("L1", "general", "k")
    assert str(quote.price) == "450" and quote.raw == q
    respx.post(f"{BASE}/simulations").mock(
        return_value=httpx.Response(200, json={"call_id": "c1", "reply_text": "hi", "ended": False}))
    turn = await sb.call_turn("L1", None, "hello", "k2")
    assert turn.call_id == "c1" and not turn.ended


@respx.mock
async def test_404_raises_fatal(sb):
    respx.get(f"{BASE}/policies").mock(return_value=httpx.Response(404, text="nope"))
    with pytest.raises(SandboxFatal) as e:
        await sb.get_policies()
    assert e.value.status == 404


@respx.mock
async def test_non_json_2xx_raises_fatal(sb):
    respx.get(f"{BASE}/policies").mock(return_value=httpx.Response(200, text="<html>oops</html>"))
    with pytest.raises(SandboxFatal):
        await sb.get_policies()


@respx.mock
async def test_missing_keys_and_validation_errors_raise_fatal(sb):
    respx.post(f"{BASE}/messages").mock(return_value=httpx.Response(200, json={"id": "x"}))
    with pytest.raises(SandboxFatal):
        await sb.send_message("L1", "email", "hi", "k")
    respx.get(f"{BASE}/leads").mock(return_value=httpx.Response(200, json=[{"lead_id": "L1"}]))
    with pytest.raises(SandboxFatal):
        await sb.list_leads()


@respx.mock
async def test_empty_2xx_body_becomes_empty_dict(sb):
    respx.post(f"{BASE}/leads/L1").mock(return_value=httpx.Response(200))
    assert await sb.upsert_crm("L1", "contacted", "n", None, "k") is None
    respx.post(f"{BASE}/orders/confirm").mock(return_value=httpx.Response(204))
    assert await sb.confirm_order("L1", "q1", "k") == {}


@respx.mock
async def test_unknown_event_type_and_channel_degrade_not_block(sb):
    odd = {"event_id": "e9", "lead_id": "L1", "type": "carrier_pigeon", "channel": "pigeon", "text": "coo", "sim_day": 4}
    ok = {"event_id": "e10", "lead_id": "L1", "type": "reply", "channel": "email", "text": "hi", "sim_day": 4, "payload": {}}
    respx.get(f"{BASE}/events").mock(return_value=httpx.Response(200, json={"events": [odd, ok], "cursor": "2"}))
    events, cursor = await sb.poll_events(None)
    assert cursor == "2" and events[0].type == "other" and events[0].channel is None
    assert events[0].payload["type"] == "carrier_pigeon" and events[1].type == "reply"


@respx.mock
@pytest.mark.parametrize("key", ["", None])
async def test_write_rejects_empty_idem_key(sb, key):
    route = respx.post(f"{BASE}/messages").mock(return_value=httpx.Response(200, json={"message_id": "m"}))
    with pytest.raises(ValueError):
        await sb.send_message("L1", "email", "hi", key)
    assert not route.called


def test_is_retryable():
    assert is_retryable(429) and is_retryable(500) and is_retryable(503)
    assert not is_retryable(403) and not is_retryable(422) and not is_retryable(404)


@respx.mock
async def test_empty_api_key_sends_no_authorization_header():
    sb = HttpSandbox(BASE, "", concurrency=2)
    route = respx.get(f"{BASE}/policies").mock(return_value=httpx.Response(200, json={}))
    await sb.get_policies()
    assert "Authorization" not in route.calls.last.request.headers  # "Bearer " is an illegal header value
    await sb.aclose()
