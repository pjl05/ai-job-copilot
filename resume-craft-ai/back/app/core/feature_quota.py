"""付费档（trial / 9 / 19 / 99）每日功能额度控制。

2026-09-04 v5：
  - 99 永久档每日上传次数由 1 次提升至 3 次，其它额度与 9 / 19 档保持一致
  - 2026-09-03 v4：
    - trial plan 用户也纳入日额度控制（plan='trial'，激活后到当天 24:00）
    - 9 / 19 共享同一套日额度；99 永久档有独立更宽松的 resume_upload 额度
    - 按 Redis 按日期 key 自动重置：``feature:{user_id}:{kind}:{yyyymmdd}``，
      TTL 48h 自动过期，无需定时任务

日配额表（trial plan）：
  - resume_upload     2  次/天
  - guided_generate   2  次/天
  - matching_jd       5  次/天
  - analysis_message  25 次/天

日配额表（9 / 19 两档共享）：
  - resume_upload     1  次/天  （docx + PDF 合并）
  - guided_generate   2  次/天  （从 0 生成简历）
  - matching_jd       6  次/天  （创建 JobMatching）
  - analysis_message  25 次/天  （简历分析对话用户消息条数）

日配额表（99 永久档，2026-09-04 起放宽）：
  - resume_upload     3  次/天  （docx + PDF 合并，永久档独有）
  - guided_generate   2  次/天
  - matching_jd       6  次/天
  - analysis_message  25 次/天

free / 未付费用户已经在 trial_quota.py 中被禁止所有功能，不走本模块。
"""
from __future__ import annotations

import time

from app.core.config import settings
from app.core.exceptions import FeatureQuotaExceededError
from app.db.redis import get_redis
from app.llm.providers import has_custom_llm_override
from app.models import User

# 日配额表：trial plan 单独一套（2026-09-03 v4）
TRIAL_PLAN_DAILY_LIMITS: dict[str, int] = {
    "resume_upload": 2,
    "guided_generate": 2,
    "matching_jd": 5,
    "analysis_message": 25,
}

# 日配额表：9 / 19 两档完全一致
PAID_PLAN_DAILY_LIMITS: dict[str, int] = {
    "resume_upload": 1,
    "guided_generate": 2,
    "matching_jd": 6,
    "analysis_message": 25,
}

# 日配额表：99 永久档独有（2026-09-04 起放宽）
PERMANENT_PLAN_DAILY_LIMITS: dict[str, int] = {
    "resume_upload": 3,
    "guided_generate": 2,
    "matching_jd": 6,
    "analysis_message": 25,
}

# Redis key TTL：48h 余量（跨过自然日 0:00 也保证旧 key 不会在请求中途失效）
FEATURE_TTL_SECONDS = 48 * 60 * 60

FEATURE_QUOTA_MESSAGE = (
    "今日该功能的使用次数已达上限（每天额度固定），请明天再试或升级更高级别套餐。"
)


def _is_trial_plan_active(user: User) -> bool:
    """判断用户是否在 trial plan 激活期内（plan='trial'，激活后 24h 内）。
    2026-09-04 v4：判断方式改为「激活时刻起 24h 窗口」。
    之前的 v3 用"激活日 == 今天"有 bug：9/3 16:00 激活的用户 9/4 0:00 就过期，
    实际只过了 8h。改成 (now - activated_at) < timedelta(hours=24)：
    差值与时区无关（只要两端同源 naive/aware）。
    """
    if user.plan != "trial":
        return False
    activated_at = getattr(user, "plan_activated_at", None)
    if activated_at is None:
        return False
    try:
        from datetime import datetime, timedelta
        now = datetime.now()
        if (activated_at.tzinfo is None) != (now.tzinfo is None):
            if activated_at.tzinfo is not None:
                activated_at = activated_at.replace(tzinfo=None)
            else:
                now = now.replace(tzinfo=None)
        return (now - activated_at) < timedelta(hours=24)
    except Exception:
        return False


def _is_paid_plan_active(user: User) -> bool:
    """判断用户是否在 9/19/99 付费档激活期内。
    2026-09-14 bugfix：9/19 档改为按 plan_expires 判断有效期（7 天 / 30 天）。
    之前的 v4 对 9/19 也用"激活后 24h 窗口"，导致周卡/月卡用户超过 24h 后
    日额度直接失效不再限制（与套餐有效期不符）。
    99 永久档 plan_expires=None 直接生效。
    """
    if user.plan not in ("9", "19", "99"):
        return False
    # 99 永久档：plan_expires 为 NULL，永久有效
    if user.plan == "99":
        return True
    # 9 / 19：按 plan_expires 判断（MySQL DATETIME 读出为 naive → 按 UTC 解读，
    # 写入时均为 aware UTC 值，见 subscription_service.compute_plan_expires）
    expires = getattr(user, "plan_expires", None)
    if expires is None:
        # 异常情况（付费档没有到期时间），防御性按有效处理
        return True
    from datetime import datetime, timezone

    if expires.tzinfo is None:
        expires = expires.replace(tzinfo=timezone.utc)
    return datetime.now(timezone.utc) < expires


def _resolve_daily_limits(user: User) -> dict[str, int] | None:
    """根据用户 plan 返回对应的日配额表；非付费档用户返回 None。

    2026-09-04：99 永久档独立使用 PERMANENT_PLAN_DAILY_LIMITS，
    9 / 19 仍使用 PAID_PLAN_DAILY_LIMITS。
    """
    if _is_trial_plan_active(user):
        return TRIAL_PLAN_DAILY_LIMITS
    if user.plan == "99":
        return PERMANENT_PLAN_DAILY_LIMITS
    if _is_paid_plan_active(user):
        return PAID_PLAN_DAILY_LIMITS
    return None


async def check_and_incr_feature_quota(
    db, *, user_id: str, kind: str
) -> tuple[str, str] | None:
    """付费档 / trial plan 日额度检查 + 计数 +1。

    仅对 trial plan / 9 / 19 / 99 档用户生效。free / trial 身份用户
    返回 None（由 trial_quota 处理）。

    返回 ``(code, message)`` 二元组表示超限；未超限返回 None。
    调用方据此：
      - 普通请求：raise FeatureQuotaExceededError(msg, code=...) → HTTP 403
      - SSE 流：先 yield error 事件（含 code）再 return

    计数方式：先 INCR，再判定是否超限；超限时回滚（DECR），
    避免「拒绝时仍占额度」的问题。
    """
    from datetime import datetime
    from zoneinfo import ZoneInfo

    user = await db.get(User, user_id)
    if user is None:
        return None
    if settings.custom_llm_exempt_quota and has_custom_llm_override():
        return None
    limits = _resolve_daily_limits(user)
    if limits is None:
        # 不是有效付费档 / trial plan 用户，不在日额度控制范围
        return None
    limit = limits.get(kind)
    if limit is None:
        # 未配置日配额的 kind，跳过检查
        return None

    # 按上海时区计算当天日期，避免海外用户跨时区困惑
    cn_tz = ZoneInfo("Asia/Shanghai")
    today = datetime.now(cn_tz).strftime("%Y%m%d")
    key = f"feature:{user_id}:{kind}:{today}"

    redis = get_redis()
    try:
        count = await redis.incr(key)
        if count == 1:
            await redis.expire(key, FEATURE_TTL_SECONDS)
    except Exception:
        # Redis 异常时 fail-open：不限制（避免 Redis 故障导致全站不可用）
        return None

    if int(count) > limit:
        # 超限，回滚（避免「拒绝时仍占额度」）
        try:
            await redis.decr(key)
        except Exception:
            pass
        return ("feature_quota_exceeded", FEATURE_QUOTA_MESSAGE)
    return None


async def get_feature_usage(
    user_id: str, *, kind: str
) -> dict[str, int | str]:
    """查询付费档用户当日某功能的使用情况（用于前端展示，不强制调用）。

    返回 ``{"used": int, "limit": int, "date": "yyyymmdd"}``。
    非付费档用户返回 ``{"used": 0, "limit": 0, "date": "..."}``。
    """
    from datetime import datetime
    from zoneinfo import ZoneInfo

    cn_tz = ZoneInfo("Asia/Shanghai")
    today = datetime.now(cn_tz).strftime("%Y%m%d")
    key = f"feature:{user_id}:{kind}:{today}"
    redis = get_redis()
    try:
        used = int(await redis.get(key) or 0)
    except Exception:
        used = 0
    # 不知道具体 plan，默认返回 used；limit 由调用方查 _resolve_daily_limits
    return {"used": used, "limit": 0, "date": today}


async def _get_feature_used(user_id: str, *, kind: str) -> int:
    """读取当日某功能的已用次数（只读，不计数）。Redis 异常返回 0。"""
    from datetime import datetime
    from zoneinfo import ZoneInfo

    cn_tz = ZoneInfo("Asia/Shanghai")
    today = datetime.now(cn_tz).strftime("%Y%m%d")
    redis = get_redis()
    try:
        return int(await redis.get(f"feature:{user_id}:{kind}:{today}") or 0)
    except Exception:
        return 0


async def _get_llm_usage(user_id: str, *, trial_plan_active: bool) -> dict[str, int]:
    """读取当日 LLM 全局调用 used/limit。

    key 构造与 QuotaMiddleware（app/core/quota.py）保持一致：
      - trial plan 激活期内：``quota:trial:{uid}:{yyyymmdd}``，limit 20
      - 其他：``quota:{uid}:{yyyymmdd}``，limit 200
    Redis 异常时 used=0（fail-open，与中间件一致）。
    """
    import time as _time

    redis = get_redis()
    if trial_plan_active:
        key = f"quota:trial:{user_id}:{_time.strftime('%Y%m%d')}"
        limit = 20
    else:
        key = f"quota:{user_id}:{_time.strftime('%Y%m%d')}"
        limit = 200
    try:
        used = int(await redis.get(key) or 0)
    except Exception:
        used = 0
    return {"used": used, "limit": limit}


async def list_daily_usage(db, *, user_id: str) -> dict:
    """查询用户当前订阅的当日使用情况（供前端「查看使用情况」弹窗）。

    付费档（trial plan / 9 / 19 / 99）→ 走 feature_quota 日额度表；
    free / 未付费 / 过期用户 → 走 trial_quota 的累计额度（mode='total'），
    其中匹配类功能 limit=0 表示不可用。

    返回结构：
      {
        "plan": "free/trial/9/19/99",
        "plan_expires": datetime | None,
        "mode": "daily" | "total",       # daily=每日重置 / total=累计制
        "features": [ {kind, used, limit}, ... ],
        "llm": {used, limit}
      }
    """
    from app.core.trial_quota import (
        TRIAL_ANALYSIS_MESSAGE_LIMIT,
        TRIAL_GUIDED_GENERATE_LIMIT,
        TRIAL_RESUME_UPLOAD_LIMIT,
        _count,
    )

    user = await db.get(User, user_id)
    if user is None:
        return {
            "plan": "free", "plan_expires": None, "mode": "total",
            "features": [], "llm": {"used": 0, "limit": 200},
        }

    plan = user.plan or "free"
    # 判断付费档是否在有效期内（trial plan 24h 窗口；9/19 按 plan_expires；99 永久）
    if plan == "trial":
        paid_active = _is_trial_plan_active(user)
    elif plan == "99":
        paid_active = True
    else:
        paid_active = _is_paid_plan_active(user)

    if paid_active:
        limits = _resolve_daily_limits(user) or {}
        kinds = ("resume_upload", "guided_generate", "matching_jd", "analysis_message")
        features = []
        for k in kinds:
            used = await _get_feature_used(user_id, kind=k)
            features.append({"kind": k, "used": used, "limit": limits.get(k, 0)})
        llm = await _get_llm_usage(user_id, trial_plan_active=(plan == "trial"))
        return {
            "plan": plan,
            "plan_expires": user.plan_expires,
            "mode": "daily",
            "features": features,
            "llm": llm,
        }

    # free / 未付费 / 过期：trial_quota 累计额度
    free_specs = (
        ("resume_upload", TRIAL_RESUME_UPLOAD_LIMIT),
        ("guided_generate", TRIAL_GUIDED_GENERATE_LIMIT),
        ("analysis_message", TRIAL_ANALYSIS_MESSAGE_LIMIT),
        ("matching_jd", 0),  # 0 = 完全禁止
    )
    features = []
    for kind, limit in free_specs:
        used = await _count(db, user_id=user_id, kind=kind)
        features.append({"kind": kind, "used": used, "limit": limit})
    return {
        "plan": plan,
        "plan_expires": user.plan_expires,
        "mode": "total",
        "features": features,
        "llm": await _get_llm_usage(user_id, trial_plan_active=False),
    }


__all__ = [
    "TRIAL_PLAN_DAILY_LIMITS",
    "PAID_PLAN_DAILY_LIMITS",
    "PERMANENT_PLAN_DAILY_LIMITS",
    "FEATURE_TTL_SECONDS",
    "FEATURE_QUOTA_MESSAGE",
    "check_and_incr_feature_quota",
    "get_feature_usage",
    "list_daily_usage",
    "_resolve_daily_limits",
]
