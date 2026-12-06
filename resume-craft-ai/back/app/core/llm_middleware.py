"""Custom LLM request-header middleware (pure ASGI).

从请求头读取 `X-LLM-Base-URL`、`X-LLM-API-Key`、`X-LLM-Model`、`X-LLM-Full-URL`，
校验合法性后写入 `providers._request_llm_override` ContextVar，并在请求结束时重置。
严禁在任何日志中输出 `X-LLM-API-Key`。
"""
from __future__ import annotations

import json

from app.core.logging import get_logger
from app.llm.providers import (
    parse_custom_llm_headers,
    reset_llm_override,
    set_llm_override,
)

logger = get_logger(__name__)

_HEADER_BASE_URL = b"x-llm-base-url"
_HEADER_API_KEY = b"x-llm-api-key"
_HEADER_MODEL = b"x-llm-model"
_HEADER_FULL_URL = b"x-llm-full-url"


class CustomLLMMiddleware:
    """按请求注入用户自定义 LLM 配置的纯 ASGI 中间件。"""

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        base_url: str | None = None
        api_key: str | None = None
        model: str | None = None
        full_url = False

        for key, value in scope.get("headers", []):
            key_lower = key.lower()
            if key_lower == _HEADER_BASE_URL:
                base_url = value.decode("utf-8", errors="ignore")
            elif key_lower == _HEADER_API_KEY:
                api_key = value.decode("utf-8", errors="ignore")
            elif key_lower == _HEADER_MODEL:
                model = value.decode("utf-8", errors="ignore")
            elif key_lower == _HEADER_FULL_URL:
                full_url_raw = value.decode("utf-8", errors="ignore").strip().lower()
                full_url = full_url_raw in ("true", "1")

        try:
            config = parse_custom_llm_headers(
                base_url,
                api_key,
                model,
                full_url=full_url,
            )
        except ValueError as exc:
            # 绝不记录 api_key 原文
            logger.warning("invalid_custom_llm_headers", error=str(exc))
            await self._reject_invalid(send, str(exc))
            return

        if config is None:
            await self.app(scope, receive, send)
            return

        token = set_llm_override(config)
        try:
            await self.app(scope, receive, send)
        finally:
            reset_llm_override(token)

    async def _reject_invalid(self, send, message: str) -> None:
        body = json.dumps(
            {"code": "invalid_llm_config", "message": message},
            ensure_ascii=False,
        ).encode("utf-8")
        await send(
            {
                "type": "http.response.start",
                "status": 400,
                "headers": [(b"content-type", b"application/json; charset=utf-8")],
            }
        )
        await send({"type": "http.response.body", "body": body})


__all__ = ["CustomLLMMiddleware"]
