"""Per-user inflight LLM call concurrency limiter (Redis-backed).

Prevents a single user from flooding the LLM backend with many simultaneous
requests (e.g. by opening several chat panels and sending in parallel). Each
"slot" is acquired before an LLM call starts and released when it completes
(including on error / client disconnect).

The counter is a simple Redis INCR/DECR pair with a safety TTL — if the
process crashes without decrementing, the key expires on its own instead of
permanently blocking the user.

2026-08-24: 新增**全局** LLM 并发上限（``MAX_CONCURRENT_LLM_GLOBAL``）——
单用户 3 个 slot 只能防单人多开，无法防"几百用户同时触发"的场景。
全局计数让整个服务同一时刻最多只有 N 个 LLM 调用在途，超出者直接拒绝
（返回 False），避免打爆 DeepSeek 上游、避免服务器内存被大量 SSE 流占满。
"""
from __future__ import annotations

from app.db.redis import get_redis

MAX_CONCURRENT_LLM_PER_USER = 3
# 2核2G 服务器 + DeepSeek 上游：同一时刻最多 30 个 LLM 调用在途。
# 超出的请求被立即拒绝（前端提示"已有进行中的对话"），稍后重试即可。
MAX_CONCURRENT_LLM_GLOBAL = 30
_TTL_SECONDS = 120  # safety net — if a slot is never released


def _key(user_id: str) -> str:
    return f"inflight:llm:{user_id}"


def _global_key() -> str:
    return "inflight:llm:global"


async def acquire_inflight_slot(
    user_id: str,
    *,
    max_concurrent: int = MAX_CONCURRENT_LLM_PER_USER,
    global_max: int = MAX_CONCURRENT_LLM_GLOBAL,
) -> bool:
    """Try to acquire an inflight LLM slot for ``user_id``.

    Returns ``True`` if acquired (caller MUST call ``release_inflight_slot``
    when done), or ``False`` if the user already has ``max_concurrent``
    in-flight calls **or** the global in-flight count exceeds ``global_max``.
    On Redis failure we fail open (return ``True``) — a degraded Redis
    shouldn't block legitimate users.
    """
    redis = get_redis()
    try:
        pipe = redis.pipeline()
        pipe.incr(_key(user_id))
        pipe.expire(_key(user_id), _TTL_SECONDS)
        pipe.incr(_global_key())
        pipe.expire(_global_key(), _TTL_SECONDS)
        results = await pipe.execute()
        user_count = int(results[0])
        global_count = int(results[2])
    except Exception:
        # Fail open — Redis being down shouldn't block users.
        return True

    if global_count > global_max:
        # Over the global cap — roll back both counters.
        try:
            await redis.decr(_global_key())
        except Exception:
            pass
        try:
            await redis.decr(_key(user_id))
        except Exception:
            pass
        return False

    if user_count > max_concurrent:
        # Over the per-user limit — undo the INCRs so the counters stay accurate.
        try:
            await redis.decr(_key(user_id))
        except Exception:
            pass
        try:
            await redis.decr(_global_key())
        except Exception:
            pass
        return False
    return True


async def release_inflight_slot(user_id: str) -> None:
    """Release an inflight LLM slot previously acquired."""
    redis = get_redis()
    try:
        # Guard against going negative (double-release / crash recovery).
        current = await redis.decr(_key(user_id))
        if current < 0:
            await redis.set(_key(user_id), 0, ex=_TTL_SECONDS)
    except Exception:
        pass
    try:
        current_global = await redis.decr(_global_key())
        if current_global < 0:
            await redis.set(_global_key(), 0, ex=_TTL_SECONDS)
    except Exception:
        pass


__all__ = [
    "MAX_CONCURRENT_LLM_PER_USER",
    "MAX_CONCURRENT_LLM_GLOBAL",
    "acquire_inflight_slot",
    "release_inflight_slot",
]
