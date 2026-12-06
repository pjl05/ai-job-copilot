"""Aliyun NLS (one-sentence ASR) proxy.

V2 module: 简历分析追问对话的语音输入。

职责：
  1. 调 Aliyun ``CreateToken`` RPC 接口（走 ``AcsClient`` + ``CommonRequest``）拿短期 Token，
     进程内缓存（TTL = ``settings.aliyun_nls_token_ttl_seconds``）。
  2. 调 Aliyun 一句话识别 REST（直接 HTTP POST 到 ``/stream/v1/asr``）把音频字节流送进去，
     返回识别文本。

设计取舍：
  - CreateToken 走标准 RPC 签名，复用项目里 OCR 已经在用的 ``AcsClient`` /
    ``CommonRequest``，避免重复造签名代码。
  - 一句话识别走纯 REST（header ``X-NLS-Token`` + body 是裸音频流），不能套 SDK 的
    ``CommonRequest`` —— 因为 SDK 会按 ``action`` 拼 URL 路径，与 NLS 的 URL 风格不一致。
    这里直接用 ``httpx``（项目已有依赖）调。
  - 所有阻塞调用包到 ``asyncio.to_thread`` 里再用 ``asyncio.wait_for`` 兜底超时。
  - Token 缓存用 ``(token, expires_at)`` 单例；以后要多实例共享迁移到 ``app/db/redis.py``。
"""
from __future__ import annotations

import asyncio
import json
import threading
import time
from dataclasses import dataclass

import httpx
from aliyunsdkcore.client import AcsClient
from aliyunsdkcore.request import CommonRequest

from app.core.config import settings
from app.core.logging import get_logger

log = get_logger(__name__)


# ---------------------------------------------------------------------------
# Errors
# ---------------------------------------------------------------------------


class AsrConfigError(RuntimeError):
    """Missing NLS credentials in .env."""


class AsrProviderError(RuntimeError):
    """Upstream Aliyun NLS returned a non-success status."""

    def __init__(
        self,
        code: str | int,
        message: str,
        status_code: int = 502,
    ) -> None:
        super().__init__(f"NLS error {code}: {message}")
        self.code = code
        self.message = message
        self.status_code = status_code


# ---------------------------------------------------------------------------
# Token cache (process-local)
# ---------------------------------------------------------------------------


@dataclass
class _CachedToken:
    token: str
    expires_at: float  # epoch seconds


class _TokenCache:
    """线程安全的进程内 Token 缓存。

    NLS Token 官方 ~24h 过期；缓存 TTL 取 ``settings.aliyun_nls_token_ttl_seconds``，
    比官方标称短一点（默认 23h），避免边缘过期。
    """

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._cached: _CachedToken | None = None

    def get_if_fresh(self) -> _CachedToken | None:
        with self._lock:
            if self._cached and self._cached.expires_at > time.time():
                return self._cached
            return None

    def set(self, token: str, ttl_seconds: int) -> None:
        with self._lock:
            self._cached = _CachedToken(
                token=token,
                expires_at=time.time() + max(ttl_seconds, 60),
            )


_token_cache = _TokenCache()


# ---------------------------------------------------------------------------
# Token acquisition (RPC via AcsClient)
# ---------------------------------------------------------------------------


def _ensure_credentials() -> None:
    if not settings.aliyun_nls_app_key:
        raise AsrConfigError("ALIYUN_NLS_APP_KEY not configured")
    if not settings.aliyun_nls_access_key_id or not settings.aliyun_nls_access_key_secret:
        raise AsrConfigError(
            "ALIYUN_NLS_ACCESS_KEY_ID / ALIYUN_NLS_ACCESS_KEY_SECRET not configured"
        )


def _build_token_client() -> AcsClient:
    _ensure_credentials()
    return AcsClient(
        settings.aliyun_nls_access_key_id,
        settings.aliyun_nls_access_key_secret,
        settings.aliyun_nls_region,
    )


async def get_nls_token() -> str:
    """Return a fresh (or cached) NLS access token.

    Cached on first successful ``CreateToken`` call; refreshed lazily on miss / expiry.
    """
    cached = _token_cache.get_if_fresh()
    if cached:
        return cached.token

    def _do_create_token() -> dict:
        client = _build_token_client()
        req = CommonRequest()
        # CreateToken 走 nls-meta 域名（不是 nls-gateway）
        req.set_domain(f"nls-meta.{settings.aliyun_nls_region}.aliyuncs.com")
        req.set_version("2019-02-28")
        req.set_action_name("CreateToken")
        req.set_method("POST")
        req.add_query_param("AppKey", settings.aliyun_nls_app_key)
        resp = client.do_action_with_exception(req)
        return json.loads(resp)

    try:
        data = await asyncio.wait_for(
            asyncio.to_thread(_do_create_token),
            timeout=10,
        )
    except asyncio.TimeoutError:
        raise AsrProviderError(
            "timeout", "create token timeout", status_code=504
        ) from None
    except AsrConfigError:
        raise
    except Exception as e:  # noqa: BLE001
        log.error("asr_create_token_error", exc_type=type(e).__name__, exc_info=True)
        raise AsrProviderError("create_token_failed", str(e)) from e

    # 官方响应：{"Token": {"Id": "...", "ExpireTime": 1234567890}, ...}
    token_obj = data.get("Token") or data
    token = (
        token_obj.get("Id")
        if isinstance(token_obj, dict)
        else data.get("Token") or data.get("token")
    )
    if not token:
        log.error("asr_create_token_empty", keys=list(data.keys()))
        raise AsrProviderError("create_token_empty", "empty token in response")

    # ExpireTime 是绝对 epoch 秒；TTL = ExpireTime - now（保底至少 60s）
    expire_time = (
        token_obj.get("ExpireTime")
        if isinstance(token_obj, dict)
        else data.get("ExpireTime")
    )
    if isinstance(expire_time, (int, float)) and expire_time > time.time():
        ttl = int(expire_time - time.time())
    else:
        ttl = settings.aliyun_nls_token_ttl_seconds
    _token_cache.set(token, ttl)
    log.info("asr_token_refreshed", ttl=ttl)
    return token


# ---------------------------------------------------------------------------
# One-sentence ASR (REST)
# ---------------------------------------------------------------------------


# 官方支持：pcm / opus / wav / amr / mp3 / aac / speex（OGG 封装）。
# 本服务只要 OPUS / PCM / WAV / AMR，与前端 MediaRecorder 默认产出对齐。
_SUPPORTED_FORMATS = {"OPUS", "PCM", "WAV", "AMR"}


async def recognize(audio_bytes: bytes, fmt: str = "OPUS") -> str:
    """Run one-sentence ASR on raw audio bytes; return the recognized text.

    Parameters
    ----------
    audio_bytes:
        Raw audio file body (e.g. ``audio/webm; codecs=opus`` from MediaRecorder).
    fmt:
        One of ``OPUS`` / ``PCM`` / ``WAV`` / ``AMR``. Browser default is ``OPUS``.
    """
    fmt = (fmt or "OPUS").upper()
    if fmt not in _SUPPORTED_FORMATS:
        raise AsrProviderError(
            "unsupported_format", f"format={fmt}", status_code=400
        )
    if not audio_bytes:
        raise AsrProviderError("audio_empty", "audio is empty", status_code=400)

    token = await get_nls_token()

    url = (
        f"https://nls-gateway-{settings.aliyun_nls_region}.aliyuncs.com"
        f"/stream/v1/asr"
        f"?appkey={settings.aliyun_nls_app_key}"
        f"&format={fmt}"
        f"&sample_rate=16000"
        f"&enable_punctuation_prediction=true"
        f"&enable_inverse_text_normalization=true"
        f"&enable_voice_detection=false"
    )
    headers = {
        "X-NLS-Token": token,
        "Content-Type": "application/octet-stream",
    }
    timeout_seconds = settings.asr_request_timeout_seconds

    try:
        async with httpx.AsyncClient(timeout=timeout_seconds) as client:
            resp = await client.post(url, headers=headers, content=audio_bytes)
        status_code = resp.status_code
        body_text = resp.text
    except httpx.TimeoutException:
        raise AsrProviderError(
            "timeout", "recognize timeout", status_code=504
        ) from None
    except Exception as e:  # noqa: BLE001
        log.error(
            "asr_recognize_exception", exc_type=type(e).__name__, exc_info=True
        )
        raise AsrProviderError("recognize_failed", str(e)) from e

    if status_code >= 500:
        log.warning("asr_recognize_http_5xx", http_status=status_code)
        raise AsrProviderError(
            f"http_{status_code}", "upstream 5xx", status_code=502
        )
    if status_code >= 400:
        log.warning(
            "asr_recognize_http_4xx", http_status=status_code, body=body_text[:200]
        )
        raise AsrProviderError(
            f"http_{status_code}", body_text[:200], status_code=400
        )

    try:
        data = json.loads(body_text)
    except json.JSONDecodeError:
        log.error("asr_recognize_invalid_json", preview=body_text[:200])
        raise AsrProviderError("invalid_json", "upstream returned non-JSON body") from None

    status = data.get("status") or data.get("Status")
    if status is None:
        log.error("asr_recognize_no_status", keys=list(data.keys()))
        raise AsrProviderError("invalid_response", "missing status field")
    try:
        status_int = int(status)
    except (TypeError, ValueError):
        status_int = -1
    if status_int != 20000000:
        log.warning("asr_recognize_nok", upstream_status=status)
        raise AsrProviderError(
            str(status), str(data.get("message") or "upstream nok")
        )

    text = (data.get("result") or data.get("Result") or "").strip()
    log.info("asr_recognize_ok", length=len(text))
    return text


__all__ = [
    "AsrConfigError",
    "AsrProviderError",
    "get_nls_token",
    "recognize",
]