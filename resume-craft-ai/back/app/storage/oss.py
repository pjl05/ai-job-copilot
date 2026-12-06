"""Aliyun OSS + STS helpers.

Exposes two entry points:
- `build_oss_client()`: long-lived client for server-side ops (upload from server, signed URL).
- `generate_sts_credential()`: returns a temporary AccessKey pair for browser-side direct upload.

We use `alibabacloud-sts` 2015-04-01 to AssumeRole.

2026-09-01: 所有出向 HTTPS (OSS / STS) 统一走一个共享的 ``httpx.AsyncClient``，
带连接池 (max_connections=100, max_keepalive=20)，避免每次请求都做 TCP/TLS 握手
造成高并发下端口耗尽 / CPU 飙升。``close_oss_client()`` 在 app shutdown 时调用。
"""
from __future__ import annotations

import json
import time
import uuid
from dataclasses import dataclass
from datetime import datetime, timezone
from functools import lru_cache

import httpx

from app.core.config import settings
from app.core.logging import get_logger

log = get_logger("oss")

_STS_ENDPOINT = "https://sts.aliyuncs.com"

# ---------------------------------------------------------------------------
# 共享 HTTP 客户端（连接池复用）
# ---------------------------------------------------------------------------
# OSS 域名对 HTTP/2 兼容性不佳，统一走 HTTP/1.1；keepalive 让多个请求复用同一条
# TCP/TLS 连接。``max_connections`` 留 100 主要是为了在突发并发下不要过早失败，
# 实际稳态下 httpx 的 semaphore 会把并发压在 keepalive 数量附近。
_OSS_LIMITS = httpx.Limits(
    max_connections=100,
    max_keepalive_connections=20,
    keepalive_expiry=30.0,
)

_OSS_CLIENT: httpx.AsyncClient | None = None


def _get_oss_client() -> httpx.AsyncClient:
    """返回进程级共享的 AsyncClient（懒加载），首次调用时构造。"""
    global _OSS_CLIENT
    if _OSS_CLIENT is None:
        _OSS_CLIENT = httpx.AsyncClient(
            limits=_OSS_LIMITS,
            http2=False,
            headers={"User-Agent": "ResumeDNA-OSS/1.0"},
        )
    return _OSS_CLIENT


async def close_oss_client() -> None:
    """在 FastAPI lifespan shutdown 时调用，释放底层连接池。"""
    global _OSS_CLIENT
    if _OSS_CLIENT is not None:
        try:
            await _OSS_CLIENT.aclose()
        except Exception:  # noqa: BLE001
            pass
        _OSS_CLIENT = None


@dataclass
class STSCredential:
    access_key_id: str
    access_key_secret: str
    security_token: str
    expiration: str
    region: str
    bucket: str
    endpoint: str
    upload_dir: str


def _common_params(action: str) -> list[tuple[str, str]]:
    return [
        ("Action", action),
        ("Format", "JSON"),
        ("Version", "2015-04-01"),
        ("AccessKeyId", settings.aliyun_oss_access_key_id),
        ("SignatureMethod", "HMAC-SHA1"),
        ("SignatureVersion", "1.0"),
    ]


def _sign(query: list[tuple[str, str]], secret: str) -> str:
    import base64
    import hmac
    import hashlib
    from urllib.parse import quote

    sorted_q = sorted(query)
    canonical = "&".join(f"{quote(k, safe='~')}={quote(v, safe='~')}" for k, v in sorted_q)
    string_to_sign = f"POST&%2F&{quote(canonical, safe='~')}"
    sig = base64.b64encode(
        hmac.new((secret + "&").encode(), string_to_sign.encode(), hashlib.sha1).digest()
    ).decode()
    return sig


async def generate_sts_credential(*, upload_dir: str = "uploads") -> STSCredential:
    """AssumeRole to issue a temporary credential bound to `upload_dir` prefix."""
    if not settings.aliyun_oss_sts_role_arn:
        raise RuntimeError("ALIYUN_OSS_STS_ROLE_ARN not configured")

    now = datetime.now(timezone.utc)
    params: list[tuple[str, str]] = _common_params("AssumeRole")
    params.extend(
        [
            ("RoleArn", settings.aliyun_oss_sts_role_arn),
            ("RoleSessionName", f"resumedna-{int(time.time())}"),
            ("DurationSeconds", "3600"),
            # STS API requires ISO-8601 UTC timestamp in this exact format.
            ("Timestamp", now.strftime("%Y-%m-%dT%H:%M:%SZ")),
            # Unique nonce per request (uuid4 is sufficient).
            ("SignatureNonce", str(uuid.uuid4())),
            ("Policy", json.dumps(
                {
                    "Version": "1",
                    "Statement": [
                        {
                            "Effect": "Allow",
                            "Action": ["oss:PutObject", "oss:GetObject"],
                            "Resource": [
                                f"acs:oss:*:*:{settings.aliyun_oss_bucket}/{upload_dir}/*",
                                f"acs:oss:*:*:{settings.aliyun_oss_bucket}/{upload_dir}/*/*",
                            ],
                        }
                    ],
                }
            )),
        ]
    )
    params.append(("Signature", _sign(params, settings.aliyun_oss_access_key_secret)))

    # STS call is fast (single POST to a public endpoint). We use a sync client
    # so we don't fight with httpx's async lifecycle inside ASGI handlers.
    # Wrap the synchronous call in asyncio.to_thread so we don't block the loop.
    import asyncio
    from urllib.parse import urlencode

    def _do_sts_call() -> dict:
        # httpx 0.28 + h11 has trouble with list[tuple] bodies; flatten to a
        # urlencoded string instead. STS API accepts both forms.
        body = urlencode(params)
        with httpx.Client(timeout=10) as client:
            r = client.post(
                _STS_ENDPOINT,
                content=body,
                headers={"Content-Type": "application/x-www-form-urlencoded"},
            )
            if r.status_code >= 400:
                log.error("sts_assume_role_failed", status=r.status_code, body=r.text)
            r.raise_for_status()
            return r.json().get("Credentials", {})

    data = await asyncio.to_thread(_do_sts_call)

    return STSCredential(
        access_key_id=data["AccessKeyId"],
        access_key_secret=data["AccessKeySecret"],
        security_token=data["SecurityToken"],
        expiration=data["Expiration"],
        region=settings.aliyun_oss_region,
        bucket=settings.aliyun_oss_bucket,
        endpoint=f"https://{settings.aliyun_oss_bucket}.{settings.aliyun_oss_endpoint}",
        upload_dir=upload_dir,
    )


def public_url(key: str) -> str:
    """Public-style URL for an OSS object (works for read; for write use signed URL)."""
    return f"https://{settings.aliyun_oss_bucket}.{settings.aliyun_oss_endpoint}/{key.lstrip('/')}"


def url_to_key(url: str) -> str:
    """从 public_url 的产物还原 OSS key。

    统一简历模型 apply 双写时，versions 侧缓存的是完整 preview_urls，
    documents.preview_keys 按约定必须存 key（读取时会再拼 public_url）。
    该函数把误存/来源为完整 URL 的字符串转回 key，同时去掉 ?v= 缓存戳。
    """
    prefix = f"https://{settings.aliyun_oss_bucket}.{settings.aliyun_oss_endpoint}/"
    key = url.replace(prefix, "", 1) if url.startswith(prefix) else url.lstrip("/")
    return key.split("?", 1)[0]


def _signed_url_uncached(key: str, expiration: int) -> str:
    """无缓存版本：按 (key, expiration) 重新计算签名 URL。"""
    import base64
    import hmac
    import hashlib
    from urllib.parse import quote

    resource = f"/{settings.aliyun_oss_bucket}/{key.lstrip('/')}"
    string_to_sign = f"GET\n\n\n{expiration}\n{resource}"

    signature = base64.b64encode(
        hmac.new(
            settings.aliyun_oss_access_key_secret.encode("utf-8"),
            string_to_sign.encode("utf-8"),
            hashlib.sha1,
        ).digest()
    ).decode("utf-8")

    return (
        f"https://{settings.aliyun_oss_bucket}.{settings.aliyun_oss_endpoint}/{key.lstrip('/')}"
        f"?OSSAccessKeyId={settings.aliyun_oss_access_key_id}"
        f"&Expires={expiration}"
        f"&Signature={quote(signature, safe='')}"
    )


# 2026-09-01: signed_url 加上 LRU 缓存，避免同一 key 在 expires_in 窗口内被重复
# 计算 HMAC 签名。cache key 用 (key, expiration_bucket) —— 把 expiration 按 60s
# 对齐成桶，相邻两次签名结果完全一致（直到跨过桶边界才失效），缓存命中率高
# 且对最终 URL 有效期影响 < 60s（在原 expires_in 通常为 3600s 的场景下可忽略）。
_SIGNED_URL_CACHE: lru_cache = lru_cache(maxsize=4096)(_signed_url_uncached)


def signed_url(key: str, expires_in: int = 3600) -> str:
    """Generate a signed URL for an OSS object that allows temporary access.

    2026-09-01: 增加 LRU 缓存。同一 key + 同一 60s 时间桶内直接返回命中值，
    跳过 HMAC-SHA1 计算。
    """
    expiration = int(time.time()) + expires_in
    # 60s 桶：相邻 60s 内的 (key, expiration) 共享同一个签名 URL。
    # 这样 1 分钟内同一个 key 多次请求只算一次 HMAC，且有效期最大偏差 < 60s。
    bucket_expiration = (expiration // 60) * 60
    return _SIGNED_URL_CACHE(key, bucket_expiration)


async def upload_bytes(key: str, data: bytes, content_type: str = "application/octet-stream") -> str:
    """Upload ``data`` to OSS under ``key`` via a signed PUT.

    Used by the server-side rendering pipeline (LibreOffice → PNG) to store
    generated artifacts, since those are produced on the server rather than
    uploaded directly by the browser. Returns the public URL of the object.

    Implements the OSS v1 signature: ``StringToSign = METHOD\\nContent-MD5\\n
    Content-Type\\nDate\\nCanonicalizedResource`` with HMAC-SHA1.

    2026-09-01: 改用共享 httpx.AsyncClient，复用 TCP/TLS 连接。
    """
    import base64
    import hmac
    import hashlib
    from email.utils import formatdate

    url = f"https://{settings.aliyun_oss_bucket}.{settings.aliyun_oss_endpoint}/{key.lstrip('/')}"
    date = formatdate(usegmt=True)
    resource = f"/{settings.aliyun_oss_bucket}/{key.lstrip('/')}"
    string_to_sign = f"PUT\n\n{content_type}\n{date}\n{resource}"
    signature = base64.b64encode(
        hmac.new(
            settings.aliyun_oss_access_key_secret.encode("utf-8"),
            string_to_sign.encode("utf-8"),
            hashlib.sha1,
        ).digest()
    ).decode("utf-8")
    headers = {
        "Content-Type": content_type,
        "Date": date,
        "Authorization": f"OSS {settings.aliyun_oss_access_key_id}:{signature}",
    }
    client = _get_oss_client()
    # 单次上传 timeout 通过 httpx.Timeout 局部覆盖（共享 client 的 default timeout=None，
    # 在此函数入口临时包一层 timeout，避免单文件上传拖死整池连接）。
    resp = await client.put(
        url,
        content=data,
        headers=headers,
        timeout=httpx.Timeout(120.0, connect=10.0),
    )
    if resp.status_code >= 400:
        log.error("oss_upload_failed", key=key, status=resp.status_code, body=resp.text)
        raise RuntimeError(f"OSS 上传失败: {resp.status_code} {resp.text[:200]}")
    return url


async def download_bytes(url: str) -> bytes:
    """Download bytes from a URL (OSS public/signed URL or any HTTP endpoint).

    Thin async wrapper around httpx; the docx parser already uses the same
    pattern inline. Centralized here so the rendering pipeline can reuse it.

    2026-09-01: 改用共享 httpx.AsyncClient，复用 TCP/TLS 连接。
    """
    client = _get_oss_client()
    resp = await client.get(url, timeout=httpx.Timeout(60.0, connect=10.0))
    resp.raise_for_status()
    return resp.content


async def delete_object(key: str) -> None:
    """Delete a single OSS object via a signed DELETE.

    Implements the OSS v1 signature for DELETE:
    ``StringToSign = DELETE\\n\\n\\n{Date}\\n{CanonicalizedResource}``
    (no Content-MD5 / Content-Type for DELETE). Best-effort — callers
    should catch and log failures rather than fail the user-facing op.

    2026-09-01: 改用共享 httpx.AsyncClient。
    """
    import base64
    import hmac
    import hashlib
    from email.utils import formatdate

    url = f"https://{settings.aliyun_oss_bucket}.{settings.aliyun_oss_endpoint}/{key.lstrip('/')}"
    date = formatdate(usegmt=True)
    resource = f"/{settings.aliyun_oss_bucket}/{key.lstrip('/')}"
    string_to_sign = f"DELETE\n\n\n{date}\n{resource}"
    signature = base64.b64encode(
        hmac.new(
            settings.aliyun_oss_access_key_secret.encode("utf-8"),
            string_to_sign.encode("utf-8"),
            hashlib.sha1,
        ).digest()
    ).decode("utf-8")
    headers = {
        "Date": date,
        "Authorization": f"OSS {settings.aliyun_oss_access_key_id}:{signature}",
    }
    client = _get_oss_client()
    resp = await client.delete(url, headers=headers, timeout=httpx.Timeout(30.0, connect=10.0))
    # 204 = deleted; 404 = already gone (treat as success for idempotency).
    if resp.status_code not in (204, 404):
        log.warning(
            "oss_delete_unexpected_status",
            key=key,
            status=resp.status_code,
            body=resp.text[:200],
        )
        raise RuntimeError(f"OSS 删除失败: {resp.status_code}")
