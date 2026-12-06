"""Subscription order ORM model — 2026-08-28 (auto-activate version).

无审核流程：用户提交即开通套餐，同时写入本表用于追溯。
管理员通过「用户套餐管理」页手动核对订单，发现假订单时调用 admin API
把用户 plan 重置为 free（不写本表，只改 users 表）。

业务约束：
  - order_no 全局唯一（已 submit 即幂等）
  - 邮箱必须已注册于 users 表
  - 同 email 同 plan 已开通 → 不能再开
  - 同 email 不同 plan 已开通 → 允许升级/降级（覆盖）
"""
from datetime import datetime
from enum import Enum as PyEnum

from sqlalchemy import DateTime, String, func
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base


class SubscriptionPlan(str, PyEnum):
    """订阅档位代号。值即 users.plan 写入值。

    2026-09-03 调整：
      - trial 1 元当天体验档（一次性，购买后对该用户隐藏）
      - 9     体验周卡
      - 19    标准月卡
      - 99    永久服务
    """

    FREE = "free"
    TRIAL = "trial"  # 1 元当天体验
    WEEK = "9"      # 体验周卡
    MONTH = "19"    # 标准月卡
    LIFETIME = "99"  # 永久服务


# 业务上允许作为付费档位的代号集合（不含 free）。
PAID_PLANS: frozenset[str] = frozenset({
    SubscriptionPlan.TRIAL.value,
    SubscriptionPlan.WEEK.value,
    SubscriptionPlan.MONTH.value,
    SubscriptionPlan.LIFETIME.value,
})


class SubscriptionOrderStatus(str, PyEnum):
    """工单状态。简化后只有一种：approved（提交即开通）。"""

    APPROVED = "approved"


class SubscriptionOrder(Base):
    __tablename__ = "subscription_orders"

    id: Mapped[str] = mapped_column(String(32), primary_key=True)
    # 用户提交的邮箱（必须已存在于 users 表）
    email: Mapped[str] = mapped_column(String(255), nullable=False)
    # 提交时已绑定（邮箱必须已注册）
    user_id: Mapped[str] = mapped_column(String(32), nullable=False)
    # 套餐代号（见 SubscriptionPlan）
    plan: Mapped[str] = mapped_column(String(16), nullable=False)
    # 用户填写的闲鱼订单号；UNIQUE，重复直接 409
    order_no: Mapped[str] = mapped_column(String(128), nullable=False, unique=True)
    # 工单状态（始终 approved）
    status: Mapped[str] = mapped_column(
        String(16), nullable=False, default=SubscriptionOrderStatus.APPROVED.value
    )

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False
    )