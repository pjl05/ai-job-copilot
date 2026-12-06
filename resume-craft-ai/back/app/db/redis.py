"""Async Redis client (single instance).

2026-09-08 修复：
- redis-py 8.0+ 默认使用 RESP3 协议，握手时会先发 `HELLO 3 AUTH ...`。
- 部分老版本 Redis 或 Redis 兼容服务（如 Redis < 6.0）不支持 `HELLO` 命令，
  会抛 `unknown command 'HELLO'`，导致所有 Redis 操作 500。
- 这里显式固定 `protocol=2`（RESP2，传统协议，所有版本都支持），
  避免项目里任何用到 Redis 的接口（包括新增的 forgot-password 流程）受影响。
"""
from redis.asyncio import Redis

from app.core.config import settings

_redis: Redis | None = None


def get_redis() -> Redis:
    global _redis
    if _redis is None:
        # protocol=2 → 使用 RESP2，不发 HELLO 握手；兼容老 Redis / 兼容服务
        _redis = Redis.from_url(
            settings.redis_url,
            decode_responses=True,
            protocol=2,
        )
    return _redis


async def close_redis() -> None:
    global _redis
    if _redis is not None:
        await _redis.aclose()
        _redis = None
