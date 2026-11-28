"""HTTP adapter for the organizer sandbox. The ONLY place that knows paths and JSON shapes.

Paths and shapes are our assumption until the real docs arrive. It never retries: the executor does.
"""
import asyncio
from typing import get_args

import httpx
from pydantic import ValidationError

from agent.contracts import (
    CallTurn, Channel, Event, Lead, Quote, SandboxFatal, SandboxPort, SandboxRetryable,
)
from agent.sandbox.errors import error_for, is_retryable  # noqa: F401

_EVENT_TYPES = set(get_args(Event.model_fields["type"].annotation))
_CHANNELS = set(get_args(Channel))


def _event(e: dict) -> Event:
    # one odd event must never block the cursor: unknown type/channel degrade, the original dict is kept in payload
    odd = e.get("type") not in _EVENT_TYPES or (e.get("channel") is not None and e["channel"] not in _CHANNELS)
    if odd:
        e = {**e, "type": e["type"] if e.get("type") in _EVENT_TYPES else "other",
             "channel": e.get("channel") if e.get("channel") in _CHANNELS else None, "payload": dict(e)}
    return Event(**{k: e.get(k) for k in ("event_id", "lead_id", "type", "channel", "text")},
                 sim_day=e["sim_day"], payload=e.get("payload") or {})


def _need_key(idem_key: str | None) -> str:
    if not idem_key:
        raise ValueError("idem_key is required for write calls")
    return idem_key


class HttpSandbox(SandboxPort):
    def __init__(self, base_url: str, api_key: str, concurrency: int = 8):
        self._http = httpx.AsyncClient(
            base_url=base_url.rstrip("/"), timeout=20.0,
            headers={"Authorization": f"Bearer {api_key}"} if api_key else None,  # "Bearer " is an illegal value
        )
        self._sem = asyncio.Semaphore(concurrency)

    async def aclose(self) -> None:
        await self._http.aclose()

    async def _call(self, method: str, path: str, *, idem_key: str | None = None,
                    json: dict | None = None, params: dict | None = None, parse=lambda d: d):
        headers = {"Idempotency-Key": idem_key} if idem_key else None
        async with self._sem:
            try:
                r = await self._http.request(method, path, json=json, params=params, headers=headers)
            except httpx.TimeoutException as e:
                raise SandboxRetryable(0, f"timeout: {e!r}") from e
            except httpx.TransportError as e:
                raise SandboxRetryable(0, f"connection error: {e!r}") from e
        if r.status_code >= 400:
            raise error_for(r.status_code, r.text)
        try:
            return parse(r.json() if r.content.strip() else {})
        except (ValueError, KeyError, TypeError, AttributeError, ValidationError) as e:
            raise SandboxFatal(r.status_code, r.text) from e  # a malformed 2xx never escapes raw

    async def list_leads(self) -> list[Lead]:
        return await self._call("GET", "/leads", parse=lambda d: [Lead(**x) for x in d])

    async def poll_events(self, cursor: str | None) -> tuple[list[Event], str | None]:
        return await self._call("GET", "/events", params={"cursor": cursor} if cursor else None,
                                parse=lambda d: ([_event(e) for e in d["events"]], d.get("cursor")))

    async def get_policies(self) -> dict:
        return await self._call("GET", "/policies")

    async def create_quote(self, lead_id: str, ticket_type: str, idem_key: str) -> Quote:
        return await self._call(
            "POST", "/quotes", idem_key=_need_key(idem_key), json={"lead_id": lead_id, "ticket_type": ticket_type},
            parse=lambda d: Quote(**{k: d[k] for k in ("quote_id", "lead_id", "ticket_type", "price", "currency")},
                                  expires_day=d.get("expires_day"), raw=d))

    async def send_message(self, lead_id: str, channel: Channel, text: str, idem_key: str) -> str:
        return await self._call("POST", "/messages", idem_key=_need_key(idem_key),
                                json={"lead_id": lead_id, "channel": channel, "text": text},
                                parse=lambda d: d["message_id"])

    async def call_turn(self, lead_id: str, call_id: str | None, utterance: str, idem_key: str) -> CallTurn:
        return await self._call(
            "POST", "/simulations", idem_key=_need_key(idem_key),
            json={"lead_id": lead_id, "call_id": call_id, "utterance": utterance},
            parse=lambda d: CallTurn(call_id=d["call_id"], reply_text=d.get("reply_text"), ended=d["ended"]))

    async def confirm_order(self, lead_id: str, quote_id: str, idem_key: str) -> dict:
        return await self._call("POST", "/orders/confirm", idem_key=_need_key(idem_key),
                                json={"lead_id": lead_id, "quote_id": quote_id})

    async def upsert_crm(self, lead_id: str, status: str, notes: str, quote_id: str | None, idem_key: str) -> None:
        await self._call("POST", f"/leads/{lead_id}", idem_key=_need_key(idem_key),
                         json={"status": status, "notes": notes, "quote_id": quote_id})
