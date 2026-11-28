"""Sandbox error classes live in agent.contracts (frozen); re-exported here with the status classifier."""
from agent.contracts import (  # noqa: F401
    SandboxError, SandboxFatal, SandboxForbidden, SandboxRetryable, SandboxUnprocessable,
)


def is_retryable(status: int) -> bool:
    return status == 429 or status >= 500


def error_for(status: int, body: str) -> SandboxError:
    if status == 403:
        return SandboxForbidden(status, body)
    if status == 422:
        return SandboxUnprocessable(status, body)
    if is_retryable(status):
        return SandboxRetryable(status, body)
    return SandboxFatal(status, body)
