"""HTTP request helpers shared across routers."""
from __future__ import annotations

from fastapi import Request


def request_meta(request: Request) -> tuple[str | None, str | None, str]:
    """Extract (ip, user_agent, path) from a request.

    Prefers X-Forwarded-For (BaoTa reverse-proxies nginx in front of
    uvicorn, so request.client.host would always be 127.0.0.1) and falls
    back to the direct client host. User-Agent is truncated to fit the
    operation_logs.user_agent column (255 chars).
    """
    forwarded = request.headers.get("x-forwarded-for", "")
    if forwarded:
        ip = forwarded.split(",")[0].strip() or None
    else:
        ip = request.client.host if request.client else None
    ua = request.headers.get("user-agent", "")[:255] or None
    return ip, ua, request.url.path
