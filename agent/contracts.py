"""Shared domain types, the sandbox port and its error classes. Frozen for all lanes."""
from decimal import Decimal
from typing import Literal, Protocol

from pydantic import BaseModel

Channel = Literal["voice", "whatsapp", "email"]
Intent = Literal["yes", "no", "maybe", "question", "opt_out", "other"]
ActionType = Literal["ask", "offer", "follow_up", "confirm_order", "call", "human_message", "wait"]


class Lead(BaseModel):
    lead_id: str
    region: str
    persona: dict
    channels: list[Channel]


class Event(BaseModel):
    event_id: str
    lead_id: str | None
    type: Literal["reply", "opt_out", "call_ended", "lead_unlocked", "order_confirmed", "approval", "eligibility", "other"]
    channel: Channel | None
    text: str | None
    sim_day: int
    payload: dict


class Quote(BaseModel):
    quote_id: str
    lead_id: str
    ticket_type: str
    price: Decimal
    currency: str
    expires_day: int | None
    raw: dict


class AttrSignal(BaseModel):
    attr: str
    value: str
    strength: Literal["weak", "strong"]


class Signal(BaseModel):
    intent: Intent
    intent_confidence: float
    attrs: list[AttrSignal]


class CallTurn(BaseModel):
    call_id: str
    reply_text: str | None
    ended: bool


class ProposedAction(BaseModel):
    lead_id: str
    action_type: ActionType
    channel: Channel | None
    goal: str  # attribute asked, offer angle, or "human"
    ticket_type: str | None
    source: Literal["agent", "human"]
    text: str | None
    decision_id: int | None


class SandboxPort(Protocol):
    async def list_leads(self) -> list[Lead]: ...

    async def poll_events(self, cursor: str | None) -> tuple[list[Event], str | None]: ...

    async def get_policies(self) -> dict: ...

    async def create_quote(self, lead_id: str, ticket_type: str, idem_key: str) -> Quote: ...

    async def send_message(self, lead_id: str, channel: Channel, text: str, idem_key: str) -> str: ...

    async def call_turn(self, lead_id: str, call_id: str | None, utterance: str, idem_key: str) -> CallTurn: ...

    async def clock_day(self) -> int: ...

    async def request_eligibility(self, lead_id: str, tier_id: str, idem_key: str) -> None: ...

    async def confirm_order(self, lead_id: str, quote_id: str, idem_key: str,
                            approval_id: str | None = None) -> dict: ...

    async def upsert_crm(self, lead_id: str, status: str, notes: str, quote_id: str | None, idem_key: str,
                         kind: str = "touchpoint", fields: dict | None = None) -> None: ...

    async def end_call(self, lead_id: str, call_id: str, disposition: str, idem_key: str) -> None: ...

    async def list_meeting_slots(self) -> list[dict]: ...  # [{slot_id, type, date, start_time, available}]

    async def request_matchmaking(self, lead_id: str, slot_id: str, note: str,
                                  idem_key: str) -> dict: ...  # {request_id, state}

    async def list_matchmaking_requests(self) -> list[dict]: ...  # [{request_id, lead_id, slot_id, state}]


class SandboxError(Exception):
    def __init__(self, status: int, body: str):
        super().__init__(f"{status}: {body}")
        self.status = status
        self.body = body


class SandboxForbidden(SandboxError):
    """403: the sandbox refused the action (e.g. opted-out channel). Never retry."""


class SandboxUnprocessable(SandboxError):
    """422: the request was invalid. Never retry."""


class SandboxRetryable(SandboxError):
    """429, 5xx or timeout. Retry with the same body and idempotency key.

    Timeouts and connection errors have no HTTP status and use status=0.
    """


class SandboxFatal(SandboxError):
    """Any other 4xx."""
