"""Redis-backed sliding-window rate limiter (pure ASGI)."""
from __future__ import annotations

import json
import time
from collections.abc import MutableSequence
from typing import Literal

from app.db.redis import get_redis

Scope = Literal["user", "ip"]

DEFAULT_LIMIT = 120
DEFAULT_WINDOW = 60


class RateLimitMiddleware:
    def __init__(self, app, *, limit: int = DEFAULT_LIMIT, window: int = DEFAULT_WINDOW, scope: Scope = "user"):
        self.app = app
        self.limit = limit
        self.window = window
        self.scope = scope

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        path = scope.get("path", "")
        if path in ("/api/v1/health", "/healthz", "/"):
            await self.app(scope, receive, send)
            return

        key = self._key_for(scope)
        redis = get_redis()
        try:
            allowed, remaining, reset_at = await self._check(redis, key)
        except Exception:
            await self.app(scope, receive, send)
            return

        if not allowed:
            body = json.dumps({"code": "rate_limited", "message": "rate limit exceeded"}).encode()
            await send(
                {
                    "type": "http.response.start",
                    "status": 429,
                    "headers": [
                        (b"content-type", b"application/json"),
                        (b"x-ratelimit-limit", str(self.limit).encode()),
                        (b"x-ratelimit-remaining", b"0"),
                        (b"x-ratelimit-reset", str(reset_at).encode()),
                    ],
                }
            )
            await send({"type": "http.response.body", "body": body})
            return

        async def send_wrapper(message):
            if message["type"] == "http.response.start":
                headers: MutableSequence = list(message.get("headers", []))
                headers.append((b"x-ratelimit-limit", str(self.limit).encode()))
                headers.append((b"x-ratelimit-remaining", str(remaining).encode()))
                headers.append((b"x-ratelimit-reset", str(reset_at).encode()))
                message["headers"] = headers
            await send(message)

        await self.app(scope, receive, send_wrapper)

    def _key_for(self, scope) -> str:
        if self.scope == "user":
            for k, v in scope.get("headers", []):
                if k == b"authorization":
                    val = v.decode().strip()
                    if val.lower().startswith("bearer "):
                        return f"rl:u:{val[7:17]}"
        client = scope.get("client")
        if client:
            return f"rl:ip:{client[0]}"
        return "rl:ip:unknown"

    async def _check(self, redis, key: str) -> tuple[bool, int, int]:
        now_ms = int(time.time() * 1000)
        window_ms = self.window * 1000
        cutoff = now_ms - window_ms
        member = f"{now_ms}-{key}"
        pipe = redis.pipeline()
        pipe.zremrangebyscore(key, 0, cutoff)
        pipe.zadd(key, {member: now_ms})
        pipe.zcard(key)
        pipe.expire(key, self.window + 1)
        results = await pipe.execute()
        count = results[2]
        remaining = max(0, self.limit - count)
        reset_at = int((now_ms + window_ms) / 1000)
        return count <= self.limit, remaining, reset_at


__all__ = ["RateLimitMiddleware"]
