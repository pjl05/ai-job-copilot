"""LLM upstream circuit breaker (Redis-backed).

Protects the application from hammering a failing LLM backend. After
``FAILURE_THRESHOLD`` consecutive failures the circuit "opens" for
``COOLDOWN_SECONDS`` — during that window all LLM calls are
short-circuited immediately instead of waiting for a timeout.

States:
  - CLOSED:    requests go through. Failures are counted.
  - OPEN:      requests rejected (CircuitOpenError). After the cooldown
               the ``llm:circuit:open`` key expires, transitioning to
               HALF-OPEN.
  - HALF-OPEN: the first request is allowed through. If it succeeds the
               counter resets (CLOSED). If it fails the circuit reopens.

The failure counter is NOT reset when the circuit opens — so after the
cooldown, a single failure is enough to reopen it. This is intentionally
conservative: a flaky upstream should not be retried aggressively.
"""
from __future__ import annotations

from contextlib import asynccontextmanager
from typing import AsyncIterator

from app.core.exceptions import CircuitOpenError
from app.db.redis import get_redis

FAILURE_THRESHOLD = 5
COOLDOWN_SECONDS = 30

_KEY_OPEN = "llm:circuit:open"
_KEY_FAILURES = "llm:circuit:failures"


async def is_circuit_open() -> bool:
    """True if the circuit is currently OPEN (calls should be rejected)."""
    redis = get_redis()
    try:
        return bool(await redis.exists(_KEY_OPEN))
    except Exception:
        # Fail open — a degraded Redis shouldn't block users.
        return False


async def record_llm_success() -> None:
    """Reset the failure counter and close the circuit."""
    redis = get_redis()
    try:
        await redis.delete(_KEY_FAILURES, _KEY_OPEN)
    except Exception:
        pass


async def record_llm_failure() -> None:
    """Increment the failure counter; open the circuit if threshold reached."""
    redis = get_redis()
    try:
        count = await redis.incr(_KEY_FAILURES)
        if count >= FAILURE_THRESHOLD:
            await redis.set(_KEY_OPEN, "1", ex=COOLDOWN_SECONDS)
    except Exception:
        pass


@asynccontextmanager
async def llm_call_guard() -> AsyncIterator[None]:
    """Wrap an LLM call with circuit-breaker protection.

    Raises ``CircuitOpenError`` if the circuit is open. On success the
    failure counter is reset; on failure it is incremented (and the
    circuit may open). ``GeneratorExit`` (client disconnect during
    streaming) is NOT counted as a failure — it's not an LLM issue.
    """
    if await is_circuit_open():
        raise CircuitOpenError(
            "AI 服务暂时过载，请稍后重试。",
        )
    try:
        yield
    except Exception:
        await record_llm_failure()
        raise
    else:
        await record_llm_success()


__all__ = [
    "FAILURE_THRESHOLD",
    "COOLDOWN_SECONDS",
    "is_circuit_open",
    "record_llm_success",
    "record_llm_failure",
    "llm_call_guard",
]
