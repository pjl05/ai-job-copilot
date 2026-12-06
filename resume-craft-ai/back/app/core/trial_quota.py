"""体验模式（trial）核心功能额度控制。

2026-09-03 v2：
  - 所有新注册用户默认 is_trial=True，受 trial 限额
  - trial 限额用尽或 plan='free' 用户，**所有核心功能直接禁止**
  - trial plan（1 元档）激活当天 24:00 整点过期，过期后 plan='free'，
    所有功能也禁止

统一规则（不分 trial 身份 / free 用户，凡是未开通付费档都走同一套限额）：

  - ``resume_upload``     简历上传：最多 1 份（source='upload'/'pdf_upload'，
                          软删除也计一次）
  - ``guided_generate``   从 0 生成简历：最多 1 份（source='guided'），
                          禁止「重新生成」
  - ``analysis_message``  简历分析对话：最多 2 条用户消息
                          （chat_messages.role='user'，仅 region/section chat）
  - ``matching_jd``       岗位匹配：直接禁止创建 JobMatching
  - ``matching_chat``     岗位匹配迭代对话：完全禁止（不按数量）
  - ``matching_modify``   预设驱动迭代修改：完全禁止（不按数量）

trial plan 用户购买后 is_trial 仍可能为 True（不再限制），但 plan='trial'
期间享受更高额度（具体限额在 QuotaMiddleware 中按 plan 字段走，不在本模块）。

额度用尽统一返回 TRIAL_QUOTA_MESSAGE（引导用户订阅）。
"""
from __future__ import annotations

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.exceptions import TrialQuotaExceededError
from app.llm.providers import has_custom_llm_override
from app.models import Chat, ChatMessage, JobMatching, Resume, User


def _ensure_utc_aware(dt):
    """2026-09-03 bugfix：MySQL DATETIME 列不存储时区信息，SQLAlchemy 读出来的
    datetime 是 naive（无 tzinfo），直接和 ``datetime.now(timezone.utc)`` 比较
    会抛 ``can't compare offset-naive and offset-aware datetimes``。

    处理策略：
      - aware datetime：原样返回
      - naive datetime：把系统本地时区作为"原意时区"处理，再 .astimezone(UTC)

    服务器侧如果时区是 UTC，naive 被解读为 UTC；如果服务器是上海时区
    （更常见），naive 被解读为上海时间（+08:00）。这两种解读都符合
    ``compute_plan_expires`` 写入时的本意（"当天 23:59:59"，本意是
    中国时区的当天，存进 MySQL 会被截掉时区信息）。
    """
    from datetime import datetime, timezone

    if dt is None:
        return None
    if dt.tzinfo is not None:
        return dt.astimezone(timezone.utc)
    # naive：当作系统本地时间
    return datetime(
        dt.year, dt.month, dt.day, dt.hour, dt.minute, dt.second, dt.microsecond,
        tzinfo=datetime.now(timezone.utc).astimezone().tzinfo,
    ).astimezone(timezone.utc)

TRIAL_QUOTA_MESSAGE = (
    "你的体验额度已到，可升级订阅套餐或在右上角「AI 模型设置」中配置自定义 API Key 继续使用。"
)

# 2026-08-24: 体验模式匹配「选择修改方向」（预设驱动迭代修改）的独立提示文案。
TRIAL_MATCHING_MODIFY_MESSAGE = (
    "你的体验额度已到，可升级订阅套餐或在右上角「AI 模型设置」中配置自定义 API Key 继续使用。"
)

# 2026-09-03 v2：所有未付费用户（trial 身份 + free）都受此限额
TRIAL_RESUME_UPLOAD_LIMIT = 1  # 简历上传次数（docx + PDF 合并计数）
TRIAL_GUIDED_GENERATE_LIMIT = 1  # 从 0 生成简历次数
TRIAL_ANALYSIS_MESSAGE_LIMIT = 2  # 简历分析对话用户消息条数
TRIAL_MATCHING_JD_LIMIT = 0  # 岗位匹配 JD 创建次数（直接禁止）


async def _count(db: AsyncSession, *, user_id: str, kind: str) -> int:
    """统计体验模式用户当前已使用的额度。"""
    if kind == "resume_upload":
        # 2026-08-31: 合并 docx 上传（source='upload'）与 PDF 上传（source='pdf_upload'）计数，
        # 软删除（回收站）也计入一次上传行为。
        return (
            await db.scalar(
                select(func.count(Resume.id)).where(
                    Resume.user_id == user_id,
                    Resume.source.in_(["upload", "pdf_upload"]),
                )
            )
            or 0
        )
    if kind == "analysis_message":
        # 统计用户在简历分析对话（section/region chat）中发送的用户消息。
        return (
            await db.scalar(
                select(func.count(ChatMessage.id))
                .join(Chat, Chat.id == ChatMessage.chat_id)
                .where(Chat.user_id == user_id, ChatMessage.role == "user")
            )
            or 0
        )
    if kind == "matching_jd":
        return (
            await db.scalar(
                select(func.count(JobMatching.id)).where(
                    JobMatching.user_id == user_id
                )
            )
            or 0
        )
    if kind == "guided_generate":
        return (
            await db.scalar(
                select(func.count(Resume.id)).where(
                    Resume.user_id == user_id, Resume.source == "guided"
                )
            )
            or 0
        )
    raise ValueError(f"unknown trial quota kind: {kind}")


def _limit(kind: str) -> int | None:
    """返回该额度项的上限；None 表示该 kind 不走数量限制（按业务规则另判）。

    matching_jd=0 表示体验模式完全禁止创建 JobMatching（任何 used>=0 都视为超限）。
    matching_chat / matching_modify 在 check_trial_quota 中单独拦截，不走 _limit。
    """
    if kind == "resume_upload":
        return TRIAL_RESUME_UPLOAD_LIMIT
    if kind == "analysis_message":
        return TRIAL_ANALYSIS_MESSAGE_LIMIT
    if kind == "matching_jd":
        return TRIAL_MATCHING_JD_LIMIT
    if kind == "guided_generate":
        return TRIAL_GUIDED_GENERATE_LIMIT
    return None


def _has_paid_plan(user: User) -> bool:
    """判断用户是否在有效付费档。

    2026-09-03 v2：trial plan（1 元档）激活期间 plan='trial'，视为付费档，
    不受 trial 基础额度限制。9/19/99 同理。free 用户视为未付费。
    plan_expires 为 NULL 表示永久；非 NULL 则需校验未过期。
    """
    if user.plan in ("trial", "9", "19", "99"):
        # 9.9 永久服务 plan_expires=NULL；trial/9/19 都有过期时间
        return True
    return False


async def check_trial_quota(
    db: AsyncSession, *, user_id: str, kind: str
) -> tuple[str, str] | None:
    """体验模式额度检查。

    2026-09-03 v2：
      - trial 身份用户 + free 用户都视为「未付费」，都走 trial 基础额度
      - 付费档用户（plan='trial'/'9'/'19'/'99'）返回 None，不拦截
        （具体业务限额由 trial_quota 之外的模块处理，例如：
        trial plan 的 LLM 限额在 QuotaMiddleware，付费档的功能额度按业务规则）
      - trial plan 用户（plan='trial'）即使未刷新用户表，只要 plan_expires
        已过期（Asia/Shanghai 当天 24:00 整点后），也按 free 用户处理，
        所有功能禁止。

    返回 ``(code, message)`` 二元组；非体验模式用户 / 未超限返回 None。
    调用方据此：
      - 普通请求：raise TrialQuotaExceededError(msg, code=...) → HTTP 403
      - SSE 流：先 yield error 事件（含 code）再 return
    """
    from datetime import datetime, timedelta

    user = await db.get(User, user_id)
    if user is None:
        return None
    if settings.custom_llm_exempt_quota and has_custom_llm_override() and not getattr(user, "is_demo", False):
        return None
    if _has_paid_plan(user):
        # 2026-09-04 v4：trial plan 过期判断改为「激活后 24h 窗口」。
        # 之前的 v3 用"激活日 == 今天"字符串比较有个致命问题：
        # 9/3 16:00 激活的用户，9/4 0:00 就被判定为过期（实际只过了 8h）。
        # 用户真实需求是"激活后 24h 整"才失效（如 9/3 16:00 激活 → 9/4 16:00 过期）。
        # 改成 (now - activated_at).total_seconds() < 86400：差值与时区无关，
        # 只要 now 和 activated_at 同源（都 naive 或都 aware），差值就正确。
        if user.plan == "trial":
            activated_at = getattr(user, "plan_activated_at", None)
            if activated_at is not None:
                try:
                    now = datetime.now()
                    # 防御性：naive/aware 混用时转成一致
                    if (activated_at.tzinfo is None) != (now.tzinfo is None):
                        # 一个 naive 一个 aware，统一成 naive（服务器本地时区）
                        if activated_at.tzinfo is not None:
                            activated_at = activated_at.replace(tzinfo=None)
                        else:
                            now = now.replace(tzinfo=None)
                    delta = now - activated_at
                    if delta < timedelta(hours=24):
                        # 还在 24h 窗口内
                        return None
                    # else: 已过期，fall through 到下面统一禁止分支
                except Exception:
                    # 防御性：解析失败按过期处理（fall through）
                    pass
            else:
                # 没有激活时间记录（异常情况），防御性放行
                return None
        else:
            # 9/19/99 视为永久有效（99）或由 QuotaMiddleware / feature_quota 处理过期
            return None
    # trial 身份用户 + free 用户 + 过期的 trial plan 用户 → 统一禁止基础功能
    if kind == "matching_chat":
        return ("trial_quota_exceeded", TRIAL_QUOTA_MESSAGE)
    if kind == "matching_modify":
        return ("trial_modify_blocked", TRIAL_MATCHING_MODIFY_MESSAGE)
    limit = _limit(kind)
    if limit is None:
        return None
    if limit <= 0:
        # matching_jd=0 等场景：直接禁止
        return ("trial_quota_exceeded", TRIAL_QUOTA_MESSAGE)
    used = await _count(db, user_id=user_id, kind=kind)
    if used >= limit:
        return ("trial_quota_exceeded", TRIAL_QUOTA_MESSAGE)
    return None


async def raise_if_trial_exceeded(
    db: AsyncSession, *, user_id: str, kind: str
) -> None:
    """额度超限时抛 TrialQuotaExceededError（HTTP 403，含 code 字段）。"""
    result = await check_trial_quota(db, user_id=user_id, kind=kind)
    if result:
        code, msg = result
        raise TrialQuotaExceededError(msg, code=code)


__all__ = [
    "TRIAL_QUOTA_MESSAGE",
    "check_trial_quota",
    "raise_if_trial_exceeded",
]
