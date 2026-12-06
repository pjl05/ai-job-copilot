"""Demo account middleware - blocks all write operations for demo accounts.

Demo accounts can only read data, not create, update, or delete anything.
This prevents concurrent users from interfering with each other's experience.
"""
import json

from app.core.security import decode_token


class DemoAccountMiddleware:
    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        method = scope.get("method", "GET")
        if method not in ("POST", "PUT", "DELETE", "PATCH"):
            await self.app(scope, receive, send)
            return

        is_demo = self._is_demo_account(scope.get("headers", []))
        if is_demo:
            await self._reject(send)
            return

        await self.app(scope, receive, send)

    def _is_demo_account(self, headers) -> bool:
        for k, v in headers:
            if k == b"authorization":
                val = v.decode().strip()
                if val.lower().startswith("bearer "):
                    try:
                        payload = decode_token(val[7:].strip())
                        return payload.get("is_demo", False)
                    except ValueError:
                        return False
        return False

    async def _reject(self, send):
        body = json.dumps({
            "code": "demo_account_forbidden",
            "message": "该账号是测试账号，仅展示已测试数据。如需体验完整功能，请注册正式账号。"
        }).encode()
        await send(
            {
                "type": "http.response.start",
                "status": 403,
                "headers": [
                    (b"content-type", b"application/json"),
                ],
            }
        )
        await send({"type": "http.response.body", "body": body})


__all__ = ["DemoAccountMiddleware"]