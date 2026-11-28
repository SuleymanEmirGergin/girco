"""Sandbox error classes live in agent.contracts (frozen); re-exported here with the status classifier.

The real sandbox answers every error as {error: {code, message, details?, request_id, retryable}}. error_for maps
it onto our classes and keeps the code on the exception (`.code`, None when the body is not the envelope).
"""
import json

from agent.contracts import (  # noqa: F401
    SandboxError, SandboxFatal, SandboxForbidden, SandboxRetryable, SandboxUnprocessable,
)


def is_retryable(status: int) -> bool:
    return status == 429 or status >= 500


def envelope(body: str) -> tuple[str | None, bool]:
    """(code, retryable) from the error envelope; (None, False) for anything else."""
    try:
        err = json.loads(body).get("error")
    except (ValueError, AttributeError):
        return None, False
    if not isinstance(err, dict):
        return None, False
    return (err["code"] if isinstance(err.get("code"), str) else None), err.get("retryable") is True


def error_for(status: int, body: str) -> SandboxError:
    code, retryable = envelope(body)
    if status == 403:  # CHANNEL_CONSENT_REQUIRED, OPTED_OUT, ...: never retried, whatever the body says
        e = SandboxForbidden(status, body)
    elif status == 422 and code == "VALIDATION_ERROR":  # our request is malformed: says nothing about the lead
        e = SandboxFatal(status, body)
    elif status == 422:  # GUEST_CONFIRMATION_MISSING, IDEMPOTENCY_CONFLICT, ...: never retried
        e = SandboxUnprocessable(status, body)
    elif retryable or is_retryable(status):  # 429, 5xx, 409 IDEMPOTENCY_IN_PROGRESS
        e = SandboxRetryable(status, body)
    else:
        e = SandboxFatal(status, body)
    e.code = code
    return e
