"""Subscription business logic — 2026-09-03 (trial 档 + 后6位订单号).

公共 API（service 层无 FastAPI 依赖）：
  - submit_order(...)    ：创建工单 + 立即写入 users.plan（一站式开通）
  - get_user_status(...) ：查询某邮箱当前 plan + 工单
  - list_available_plans(...)：返回当前用户可见的套餐列表（按用户维度隐藏 trial）
  - list_subscribed_users(...) ：admin 列出已开通用户
  - reset_user_plan(...)：admin 把用户套餐手动重置为 free（用于发现
                          假订单时回退）
  - compute_plan_expires(plan)：根据 plan 计算到期时间

业务规则（详见函数 docstring）：
  1. 订单号取用户输入的后 6 位数字保存到 DB（截断），不再校验长度≥4 / 全局唯一
  2. email 必须已注册于 users 表（邮箱大小写不敏感）→ 否则 404
  3. 同 email 同 plan 已开通 → 不能再开 → 409
  4. trial 档每个用户只能购买 1 次；购买后 has_used_trial_plan=True，
     订阅弹窗对该用户永久隐藏 trial 档（admin reset_user_plan 不会清这个标记）
  5. 同 email 不同 plan 已开通 → 允许升级/降级，新提交直接覆盖 users.plan
  6. plan_expires = trial→+1天 / 9→+7天 / 19→+30天 / 99→NULL

无审核流程：用户提交后立即生效套餐。管理员通过「用户套餐管理」页手动
核对，发现假订单时把该用户的 plan 重置为 free（清空 plan_expires 和
plan_activated_at）。reset_user_plan 不会清 has_used_trial_plan。
"""
from __future__ import annotations

import re
from datetime import datetime, timedelta, timezone
from typing import Any

import secrets

from sqlalchemy import desc, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.exceptions import ConflictError, NotFoundError, ValidationError
from app.core.logging import get_logger
from app.models import (
    PAID_PLANS,
    SubscriptionOrder,
    SubscriptionOrderStatus,
    User,
)

log = get_logger("subscription_service")

_ALPHABET = "0123456789abcdefghijklmnopqrstuvwxyz"

# 2026-09-03：订单号仅保留用户输入的后 6 位数字。
#   - 校验：必须是纯数字 6 位（前端 pattern='\\d{6}'，后端兜底）
#   - DB 存的是截断后的 6 位字符串；同一档位 + 同一用户下唯一（避免被
#     同一用户用同一订单号重复刷）
_ORDER_NO_LEN = 6
_ORDER_NO_PATTERN = re.compile(r"^\d{6}$")


def _new_order_id() -> str:
    return "sub_" + "".join(secrets.choice(_ALPHABET) for _ in range(22))


def _normalize_email(email: str) -> str:
    return email.strip().lower()


def _normalize_order_no(raw: str) -> str:
    """订单号归一化：去空白 → 取后 6 位纯数字。

    任何空白 / 非数字字符都会被剥掉后再校验，必须是 6 位数字。
    """
    digits = re.sub(r"\D", "", raw or "")
    return digits[-_ORDER_NO_LEN:] if digits else ""


def compute_plan_expires(plan: str, *, now: datetime | None = None) -> datetime | None:
    """根据套餐代号返回到期时间。

    trial（1 元当天体验）→ 当天本地 23:59:59.999999（次日 0:00 整点过期）。
    9（体验周卡）→ now + 7 天。
    19（标准月卡）→ now + 30 天。
    99（永久服务）→ None（永不过期）。

    2026-09-03 v2：trial 档严格按"当天 24:00 整点"过期，而不是激活后 24h。
    实现：在 UTC 当前时间基础上，取"中国时区当天 23:59:59.999999"
    （时区固定 +8，避免海外用户搞不清；产品面向国内用户）。
    """
    from zoneinfo import ZoneInfo

    base = now or datetime.now(timezone.utc)
    if plan == "trial":
        # 2026-09-03 v2：严格"当天 24:00 整点"过期。
        # 取当前中国时区日期的 23:59:59.999999 → 用户当天任意时刻激活，
        # 都在当日 24:00 失效。
        cn_tz = ZoneInfo("Asia/Shanghai")
        cn_now = base.astimezone(cn_tz)
        # 当天 23:59:59.999999（带时区）
        end_of_day = cn_now.replace(hour=23, minute=59, second=59, microsecond=999999)
        return end_of_day
    if plan == "9":
        return base + timedelta(days=7)
    if plan == "19":
        return base + timedelta(days=30)
    if plan == "99":
        return None
    raise ValidationError(f"未知套餐档位: {plan}", code="invalid_plan")


async def submit_order(
    db: AsyncSession,
    *,
    email: str,
    plan: str,
    order_no: str,
) -> SubscriptionOrder:
    """提交一个订阅工单，立即生效套餐。

    行为变更（2026-09-03）：
      - 订单号改为后 6 位数字（去非数字后取末 6 位）
      - trial 档每个用户只能购买一次（has_used_trial_plan 守护）
    """
    email_norm = _normalize_email(email)
    order_no_norm = _normalize_order_no(order_no)

    if plan not in PAID_PLANS:
        raise ValidationError(
            f"非法套餐档位: {plan}",
            code="invalid_plan",
            status_code=400,
        )
    if not _ORDER_NO_PATTERN.match(order_no_norm):
        raise ValidationError(
            "订单号格式不正确：取后 6 位数字",
            code="invalid_order_no",
            status_code=400,
        )

    # 1. 邮箱必须已注册
    user = await db.scalar(select(User).where(User.email == email_norm))
    if user is None:
        raise NotFoundError(
            "该邮箱尚未注册 FResume 账号，请先注册后再开通套餐",
            code="email_not_registered",
        )
    if not user.is_active:
        raise ValidationError(
            "账号已被禁用，无法开通套餐",
            code="account_disabled",
            status_code=403,
        )

    # 2. trial 档每个用户只能买一次
    if plan == "trial" and user.has_used_trial_plan:
        raise ConflictError(
            "1 元体验档每位用户仅可购买 1 次",
            code="trial_already_used",
        )

    # 3. 同 email 同 plan 已开通 → 不能再开
    if user.plan == plan:
        raise ConflictError(
            f"您已是 {plan} 档用户，无需重复开通",
            code="already_subscribed_same_plan",
        )

    # 4. 全部通过 → 立即生效套餐 + 写一条 approved 工单
    #    同时把 is_trial=False（已付费用户不再是体验模式，解除核心功能额度限制）
    now = datetime.now(timezone.utc)
    new_expires = compute_plan_expires(plan, now=now)
    user.plan = plan
    user.plan_expires = new_expires
    user.plan_activated_at = now
    user.is_trial = False
    if plan == "trial":
        # 永久标记该用户已使用过 trial 档；admin reset_user_plan 也不会清这个字段
        user.has_used_trial_plan = True

    order = SubscriptionOrder(
        id=_new_order_id(),
        email=email_norm,
        user_id=user.id,
        plan=plan,
        order_no=order_no_norm,
        status=SubscriptionOrderStatus.APPROVED.value,
    )
    db.add(order)
    await db.commit()
    await db.refresh(order)
    log.info(
        "subscription_order_auto_activated",
        order_id=order.id,
        email=email_norm,
        plan=plan,
        user_id=user.id,
    )
    return order


async def get_user_status(db: AsyncSession, *, email: str) -> dict:
    """查询某邮箱的开通状态：是否存在账号、当前 plan + 到期时间、所有工单。"""
    email_norm = _normalize_email(email)
    user = await db.scalar(select(User).where(User.email == email_norm))

    all_orders_stmt = (
        select(SubscriptionOrder)
        .where(SubscriptionOrder.email == email_norm)
        .order_by(desc(SubscriptionOrder.created_at))
        .limit(50)
    )
    all_orders = list((await db.scalars(all_orders_stmt)).all())

    return {
        "email": email_norm,
        "has_account": user is not None,
        "plan": user.plan if user else "free",
        "plan_expires": user.plan_expires if user else None,
        "plan_activated_at": user.plan_activated_at if user else None,
        "orders": all_orders,
    }


# 2026-09-03 v4：套餐元数据（前端订阅弹窗从此处拉，避免硬编码）。
# 每档含展示用字段（标题/副标题/价格/配色/配额），与前端 SubscriptionPlan 类型对齐。
#
# trial 档配额（激活后到当天 24:00，业务 + LLM 双限额）：
#   - LLM 全局调用 20 次（走 Redis QuotaMiddleware，激活后 24h 窗口）
#   - 每天上传简历 2 次
#   - 每天从 0 生成 2 次
#   - 每天岗位匹配 5 次
#   - 每天简历分析对话 25 条
#
# 9 / 19 两档共享同一套每日额度（仅时长不同）：
#   - 简历上传 1 次/天
#   - 从 0 生成 2 次/天
#   - 岗位匹配 6 次/天
#   - 简历分析对话 25 次/天
#   - LLM 全局 200 次/天（QuotaMiddleware 强制）
#
# 99 永久档独有每日额度（2026-09-04 起放宽）：
#   - 简历上传 3 次/天（其它功能与 9 / 19 一致）
def _build_qr_url(filename: str) -> str:
    """根据环境变量 SUBSCRIPTION_QR_BASE_URL 构造收款二维码地址；未配置时返回空字符串。"""
    base = (settings.subscription_qr_base_url or "").strip().rstrip("/")
    if not base:
        return ""
    return f"{base}/{filename.lstrip('/')}"


PLAN_CATALOG: list[dict[str, Any]] = [
    {
        "code": "trial",
        "planName": "1 元当天体验",
        "subtitle": "低成本体验 FResume 核心功能",
        "price": "¥1 / 1 天",
        "accent": "#f97316",
        "recommended": False,
        "serviceItems": ["付款后私信开通"],
        "quotaItems": [
            "LLM 对话 20 次",
            "每天上传简历 2 次",
            "每天从 0 生成 2 次",
            "每天岗位匹配 5 次",
            "每天简历分析对话 25 条",
        ],
        "rewardNote": "1 元体验档每位用户仅可购买 1 次，用于低成本体验完整功能。",
        "qrFilename": "1.png",
    },
    {
        "code": "9",
        "planName": "体验周卡",
        "subtitle": "新客首选 · 适合短期急用或尝鲜",
        "price": "¥9.9 / 7 天",
        "accent": "#6b7280",
        "recommended": False,
        "serviceItems": ["付款后私信开通"],
        "quotaItems": [
            "每天上传简历 1 次",
            "每天从 0 生成 2 次",
            "每天岗位匹配 6 次",
            "每天简历分析对话 25 次",
        ],
        "qrFilename": "9.jpeg",
    },
    {
        "code": "19",
        "planName": "标准月卡",
        "subtitle": "性价比之王 · 覆盖重度使用需求",
        "price": "¥19.9 / 30 天",
        "accent": "#0891b2",
        "recommended": False,
        "serviceItems": ["付款后私信开通"],
        "quotaItems": [
            "每天上传简历 1 次",
            "每天从 0 生成 2 次",
            "每天岗位匹配 6 次",
            "每天简历分析对话 25 次",
        ],
        "qrFilename": "19.jpeg",
    },
    {
        "code": "99",
        "planName": "14.9 永久服务",
        "subtitle": "强推荐 · 一起让 FResume 变得更好",
        "price": "¥14.9 / 永久",
        "accent": "#dc2626",
        "recommended": True,
        "serviceItems": [],
        "quotaItems": [
            "每天上传简历 3 次",
            "每天从 0 生成 2 次",
            "每天岗位匹配 6 次",
            "每天简历分析对话 25 次",
            "LLM 对话每天 200 次",
        ],
        "rewardNote": "支持项目长期维护与迭代升级，欢迎在反馈圈提出建议。",
        "qrFilename": "99.jpeg",
    },
]


async def list_available_plans(db: AsyncSession, *, email: str) -> dict[str, Any]:
    """返回某用户可见的套餐列表。

    2026-09-13 v5：trial 档「已用即隐藏」改为「已用即置灰」——
      - 若用户 has_used_trial_plan=True，trial 档仍返回，但附加 disabled=True，
        前端据此把卡片置灰并禁用开通按钮（每人限购 1 次的业务规则不变，
        service 层 submit_order 的 has_used_trial_plan 守护仍然兜底）。
      - 其他档位不受影响。

    返回结构（与前端 SubscriptionModal 对接）：
      {
        "email": "...",
        "has_account": True/False,
        "used_trial": True/False,
        "current_plan": "free/trial/9/19/99",
        "plans": [ {code, planName, ..., disabled?: true}, ... ]
      }
    """
    email_norm = _normalize_email(email)
    user = await db.scalar(select(User).where(User.email == email_norm))

    plans: list[dict[str, Any]] = []
    for p in PLAN_CATALOG:
        item = dict(p)  # 浅拷贝，避免污染模块级 PLAN_CATALOG
        qr_filename = item.pop("qrFilename", "")
        item["qrCodeUrl"] = _build_qr_url(qr_filename) if qr_filename else ""
        # trial 档已使用 → 置灰标记（不再隐藏，由前端禁用开通入口）
        if item["code"] == "trial" and user is not None and user.has_used_trial_plan:
            item["disabled"] = True
        plans.append(item)

    return {
        "email": email_norm,
        "has_account": user is not None,
        "used_trial": bool(user and user.has_used_trial_plan),
        "current_plan": user.plan if user else "free",
        "plan_expires": user.plan_expires if user else None,
        "plans": plans,
    }


async def list_subscribed_users(
    db: AsyncSession,
    *,
    plan_filter: str | None = None,
    limit: int = 100,
) -> list[User]:
    """admin 列已开通套餐的用户（plan != 'free'）。"""
    stmt = select(User).where(User.plan != "free")
    if plan_filter and plan_filter in PAID_PLANS:
        stmt = stmt.where(User.plan == plan_filter)
    stmt = stmt.order_by(desc(User.plan_activated_at)).limit(limit)
    return list((await db.scalars(stmt)).all())


async def reset_user_plan(db: AsyncSession, *, user_id: str) -> User:
    """admin 手动把某用户套餐重置为 free（用于发现假订单时回退）。

    同时把 plan_expires / plan_activated_at 清空。
    返回更新后的 User 对象。
    """
    user = await db.get(User, user_id)
    if user is None:
        raise NotFoundError("用户不存在", code="user_not_found")

    old_plan = user.plan
    user.plan = "free"
    user.plan_expires = None
    user.plan_activated_at = None
    await db.commit()
    await db.refresh(user)
    log.info(
        "subscription_plan_reset",
        user_id=user.id,
        email=user.email,
        from_plan=old_plan,
    )
    return user