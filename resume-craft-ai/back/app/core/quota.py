"""Per-user AI quota middleware (pure ASGI).

Counts AI-related calls (anything that talks to the LLM, OCR, or ASR) and rejects when the
user exceeds the cap for their plan. Backed by Redis with a per-day (FREE/PRO) or per-activation
(trial plan) counter.

Implemented as a pure ASGI middleware to avoid the BaseHTTPMiddleware class which has known
issues with httpx/uvicorn in-process testing.

2026-09-03：trial plan（1 元档，激活后到当天 24:00）走单独 Redis key
``quota:trial:{user_id}:{activation_date}``，激活后 24h 内 20 次用完即拒。
其他用户（free / 9 / 19 / 99）继续走每日配额 free_daily / pro_daily。
"""
from __future__ import annotations

import json
import time
from typing import Literal

from app.core.config import settings
from app.core.security import decode_token
from app.db.redis import get_redis
from app.llm.providers import has_custom_llm_override

# 兼容旧 token：plan 字段缺失或非 trial/free/9/19/99 视为 free
Plan = Literal["FREE", "PRO"]
_TRIAL_PLAN = "trial"

_QUOTA_PREFIXES = (
    "/api/v1/resumes",
    "/api/v1/chats",  # only the deeper paths under /chats/ consume LLM quota
    "/api/v1/job-matchings",  # V2 module 7 chat — POST /messages hits the LLM
    "/api/v1/jobs/match",
    "/api/v1/jobs",
)
# Paths that are pure DB ops (idempotent upsert / creation) and MUST NOT
# count against the AI quota — only the deeper LLM-invoking paths do.
#
# Region-based chat CRUD (POST /chats/by-region, GET /by-region/{id},
# GET /region-chats, POST /by-region/{id}/archive) is pure DB and does
# NOT call the LLM — only POST /chats/{id}/messages/stream does.
# Use exact + prefix matching: any path starting with one of these
# prefixes is exempted (covers {id} and /archive suffix).
_CHAT_NO_QUOTA_PREFIXES = (
    "/api/v1/chats",                                # POST creating / lookup of section chat
    "/api/v1/chats/by-region",                      # region chat create + lookup (POST/GET)
    "/api/v1/chats/by-section/",                    # GET section chat by section_id
    "/api/v1/chats/region-chats",                   # region chat list
    "/api/v1/chats/by-region/",                     # /archive + /{id} lookups under by-region
)
# POST/GET /resumes/guided/session + /session/state + /messages +
# /session/switch-version 都是纯 DB 操作，不会调用 LLM，必须免扣配额
# （也不能因为 quota 中间件给 demo 用户报 402，导致持久化功能整体不可用）。
# LLM 仍计费的 guided 路径（白名单（计费，这里没列出来的 guided 前缀全部免配额）：
#   POST /resumes/guided/suggest-direction          NODE_3 调用 LLM 分析方向
#   POST /resumes/guided/analyze-experience           NODE_4 自由文本 → 结构化调用 LLM
#   POST /resumes/guided/draft-experience           NODE_4 AI 生成 2 条项目
#   POST /resumes/guided-stream                     NODE_5 SSE 生成简历（真正的 LLM 调用）
#   POST /resumes/guided/session/chat               NODE_5+ SSE 自由改版 chat
#   POST /resumes/guided/generate                  NODE_5 一次性 generate（旧接口，保留兼容）
_GUIDED_NO_QUOTA_PREFIXES = (
    "/api/v1/resumes/guided/session",               # GET session / POST session/state / GET switch-version
    "/api/v1/resumes/guided/messages",            # POST /resumes/guided/messages 追加消息
    "/api/v1/resumes/guided/reset",               # POST 重置会话回第1步（纯 DB，重新生成入口）
)
# 注意 /resumes/guided/session 前缀会把 /session/chat 也包含了，但 /session/chat 是 SSE 自由改版
#（会调用 LLM），必须单独排除，计配额
_GUIDED_STILL_QUOTA_EXACT = (
    "/api/v1/resumes/guided/session/chat",
)
_POST_ONLY = True

FREE_DAILY = 200
PRO_DAILY = 200
# 2026-09-03：trial plan 用户（plan='trial'）激活后 24h 窗口配额
TRIAL_PLAN_LIMIT = 20
# Redis key 过期时间：trial plan 激活后 24h + 2h 余量，保证用户 23:59 激活也能跑满
TRIAL_PLAN_TTL_SECONDS = 26 * 60 * 60


class QuotaMiddleware:
    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        path = scope.get("path", "")
        method = scope.get("method", "GET")
        if _POST_ONLY and method != "POST":
            await self.app(scope, receive, send)
            return
        if not any(path.startswith(p) for p in _QUOTA_PREFIXES):
            await self.app(scope, receive, send)
            return

        # —— 免配额前缀判断（必须放在 plan/demo 判断之前！纯 DB 操作：
        #    即使 demo 账号也应该允许保存消息、保存 session state 等持久化操作）——
        # 1) Chat 侧免配额：chat 创建 / 查询 / 归档 纯 DB
        chat_exempt = any(path.startswith(p) for p in _CHAT_NO_QUOTA_PREFIXES)
        # 2) Guided 侧免配额：messages/session/state 纯 DB
        guided_prefix_hit = any(path.startswith(p) for p in _GUIDED_NO_QUOTA_PREFIXES)
        #    但 /guided/session/chat 是 SSE 自由对话（会调用 LLM），必须排除掉，仍然计配额
        guided_still_quota_exact = any(path == p for p in _GUIDED_STILL_QUOTA_EXACT)
        guided_exempt = guided_prefix_hit and not guided_still_quota_exact
        if chat_exempt or guided_exempt:
            await self.app(scope, receive, send)
            return

        plan, user_id, is_demo = self._resolve_plan(scope.get("headers", []))
        if user_id is None:
            await self.app(scope, receive, send)
            return

        if is_demo:
            await self._reject(send, "demo account cannot use this feature", limit=0, used=0)
            return

        # 用户自带自定义 AI 模型 Key 时（且允许豁免），跳过平台 AI 调用配额扣除与拦截
        if settings.custom_llm_exempt_quota and has_custom_llm_override():
            await self.app(scope, receive, send)
            return

        # 2026-09-04 v4：trial plan 过期判断改为"激活后 24h 窗口"。
        # 之前的 v3 用"激活日 == 今天"有 bug：9/3 16:00 激活的用户 9/4 0:00 就过期。
        # 现在 token 传激活 unix 时间戳（plan_activated_at_ts），中间件判断
        # now_ts - ts < 86400。两端都是 time.time() 浮点数，时区一致。
        # 中间件层面校验过期：过期则强制按 free 处理（让 trial_quota 禁止功能）。
        if plan == _TRIAL_PLAN:
            activated_ts = self._resolve_plan_activated_ts(scope.get("headers", []))
            if activated_ts is not None and time.time() - activated_ts >= 86400:
                # trial plan 已过期（激活后 24h 已过），强制按 free 处理
                plan = "free"

        # 2026-09-03：trial plan（plan='trial'）走独立 Redis key。
        # 限额 20 次，激活后 24h 窗口；自然日切换不影响（用户可能在 23:50 激活，
        # 需要一直跑到次日 23:50 才失效）。
        if plan == _TRIAL_PLAN:
            limit = TRIAL_PLAN_LIMIT
            today = time.strftime("%Y%m%d")
            key = f"quota:trial:{user_id}:{today}"
            redis = get_redis()
            try:
                count = await redis.incr(key)
                if count == 1:
                    await redis.expire(key, TRIAL_PLAN_TTL_SECONDS)
            except Exception:
                await self.app(scope, receive, send)
                return
            if int(count) > limit:
                await self._reject(
                    send,
                    f"trial plan quota ({limit}) reached",
                    limit=limit,
                    used=int(count) - 1,
                )
                return
            # 2026-09-04 bugfix：之前写成
            #   await self.app(scope, self._wrap_send(send, limit, int(count)))
            # 漏了 receive 参数，导致下游 DemoAccountMiddleware.__call__(scope, receive, send)
            # 报错 "missing 1 required positional argument: 'send'"（send_wrapper
            # 实际上被作为 receive 传过去了）。
            # 修正为标准三参数：(scope, receive, send_wrapper)
            await self.app(scope, receive, self._wrap_send(send, limit, int(count)))
            return

        # 其他 plan（free / 9 / 19 / 99）走每日配额
        # 9/19/99 视为 PRO，享受每日 200 次；free 视为 FREE。
        is_paid = plan in ("9", "19", "99")
        limit = PRO_DAILY if is_paid else FREE_DAILY
        if limit <= 0:
            await self._reject(send, "plan quota exhausted", limit=limit, used=0)
            return

        key = f"quota:{user_id}:{time.strftime('%Y%m%d')}"
        redis = get_redis()
        try:
            count = await redis.incr(key)
            if count == 1:
                await redis.expire(key, 60 * 60 * 26)
        except Exception:
            await self.app(scope, receive, send)
            return

        if int(count) > limit:
            await self._reject(
                send,
                f"daily quota ({limit}) reached for {plan} plan",
                limit=limit,
                used=int(count) - 1,
            )
            return

        # 2026-09-04 bugfix：之前写成
        #   await self.app(scope, self._wrap_send(send, limit, int(count)))
        # 漏了 receive 参数，导致下游 DemoAccountMiddleware.__call__(scope, receive, send)
        # 报错 "missing 1 required positional argument: 'send'"（send_wrapper
        # 实际上被作为 receive 传过去了）。
        # 修正为标准三参数：(scope, receive, send_wrapper)
        await self.app(scope, receive, self._wrap_send(send, limit, int(count)))

    def _wrap_send(self, send, limit: int, used: int):
        """构造 send_wrapper，在响应头里加 quota 信息。"""
        async def send_wrapper(message):
            if message["type"] == "http.response.start":
                headers = list(message.get("headers", []))
                headers.append((b"x-quota-limit", str(limit).encode()))
                headers.append((b"x-quota-used", str(used).encode()))
                message["headers"] = headers
            await send(message)
        return send_wrapper

    def _resolve_plan(self, headers) -> tuple[str, str | None, bool]:
        """从 token payload 解析 plan / user_id / is_demo。

        2026-09-03：plan 字段从字面值（包括 trial / 9 / 19 / 99）原样返回。
        返回值约定：plan 是字符串（trial/free/9/19/99/...），user_id 为 sub 字段。
        旧 token 仅有 plan='FREE' / 'PRO' 的二元枚举 → 兼容为 free / paid。
        """
        for k, v in headers:
            if k == b"authorization":
                val = v.decode().strip()
                if val.lower().startswith("bearer "):
                    try:
                        payload = decode_token(val[7:].strip())
                    except ValueError:
                        return "free", None, False
                    sub = payload.get("sub")
                    plan_raw = payload.get("plan") or "free"
                    # 兼容旧 token：FREE/PRO → free/付费档（统一映射成字面值）
                    if isinstance(plan_raw, str):
                        plan_upper = plan_raw.upper()
                        if plan_upper == "FREE":
                            plan = "free"
                        elif plan_upper == "PRO":
                            # 旧 token 没有具体档位，按 PRO 处理（每日 200）
                            plan = "9"  # 视为最低付费档
                        else:
                            plan = plan_raw.lower()
                    else:
                        plan = "free"
                    is_demo = bool(payload.get("is_demo", False))
                    return plan, sub, is_demo
        return "free", None, False

    def _resolve_plan_activated_ts(self, headers) -> float | None:
        """从 token payload 解析 plan_activated_at_ts，返回 unix 时间戳（秒）。

        2026-09-04 v4：trial plan 过期判断改为"激活后 24h 窗口"。
        token 传的是 ``plan_activated_at_ts``（用户激活时刻的 unix 时间戳），
        中间件比较 ``time.time() - ts < 86400``。
        缺失或解析失败时返回 None（视为无过期时间，永不过期）。
        """
        for k, v in headers:
            if k == b"authorization":
                val = v.decode().strip()
                if val.lower().startswith("bearer "):
                    try:
                        payload = decode_token(val[7:].strip())
                    except ValueError:
                        return None
                    ts = payload.get("plan_activated_at_ts")
                    if ts is None:
                        return None
                    try:
                        return float(ts)
                    except (TypeError, ValueError):
                        return None
        return None

    async def _reject(self, send, message: str, *, limit: int, used: int):
        body = json.dumps({"code": "quota_exceeded", "message": message}).encode()
        await send(
            {
                "type": "http.response.start",
                "status": 402,
                "headers": [
                    (b"content-type", b"application/json"),
                    (b"x-quota-limit", str(limit).encode()),
                    (b"x-quota-used", str(used).encode()),
                ],
            }
        )
        await send({"type": "http.response.body", "body": body})


__all__ = [
    "QuotaMiddleware",
    "FREE_DAILY",
    "PRO_DAILY",
    "TRIAL_PLAN_LIMIT",
    "TRIAL_PLAN_TTL_SECONDS",
]
