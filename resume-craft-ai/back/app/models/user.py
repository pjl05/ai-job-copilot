"""User ORM model - simplified to email + password auth.

Per V2 cleanup (2026-07-12): quota_used / quota_limit were dead fields —
quota is now entirely enforced via Redis (see app/core/quota.py). The DB
columns are removed from the schema; if a future plan reintroduces a
DB-side quota, do it via Redis-backed counters rather than ORM
columns so we don't have to ship a migration.
"""
from datetime import datetime
from enum import Enum as PyEnum

from sqlalchemy import Boolean, DateTime, String, func
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base


class UserRole(str, PyEnum):
    USER = "USER"
    ADMIN = "ADMIN"


class User(Base):
    __tablename__ = "users"

    id: Mapped[str] = mapped_column(String(32), primary_key=True)
    email: Mapped[str] = mapped_column(String(255), unique=True, index=True, nullable=False)
    password_hash: Mapped[str] = mapped_column(String(255), nullable=False)

    role: Mapped[str] = mapped_column(
        String(20), nullable=False, default=UserRole.USER.value
    )

    is_active: Mapped[bool] = mapped_column(default=True, nullable=False)
    is_demo: Mapped[bool] = mapped_column(default=False, nullable=False)

    # 2026-08-24：体验模式。通过邀请码注册的用户标记为 True，受核心功能
    # 额度限制（简历上传 2 份 / 分析对话 5 条 / 匹配 JD 2 个 / 从0生成 1 次），
    # 额度用尽提示联系管理员。管理员可在后台关闭该标记解除限制。
    is_trial: Mapped[bool] = mapped_column(default=False, nullable=False)

    # 2026-08-04：注册后必填 4 类个人信息（basic/education/awards/socials）。
    # =True 表示尚未完成必填，前端路由守卫强制跳 /onboarding/profile；
    # user_profile_source_service.patch 在 is_complete=True 时置 False。
    must_complete_profile: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)

    # 2026-08-28：付费订阅档位（free / trial / 9 / 19 / 99）。
    # - free：默认未订阅
    # - trial：1 元当天体验档（一次性，购买后不再显示给该用户）
    # - 9 / 19 / 99：周卡 / 月卡 / 永久
    # 由用户在订阅弹窗提交订单号后自动写入；配额（上传/匹配/导出次数）
    # 由前端订阅卡片展示，实际扣减由 Redis QuotaMiddleware 限制每日 200 次。
    plan: Mapped[str] = mapped_column(String(16), nullable=False, default="free", server_default="free")
    # 套餐到期时间：trial→+1天 / 9→+7天 / 19→+30天；永久(99) 设为 NULL。
    plan_expires: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    # 最近一次开通时间（不论 plan 是否相同），便于后台追溯。
    plan_activated_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    # 2026-09-03：是否已使用过 trial 档。一次性标记，用于订阅弹窗对该用户
    # 隐藏 1 元档（已购后不再出现）。admin reset_user_plan 不会清这个字段，
    # 避免被误清后又能 1 元体验一次。
    has_used_trial_plan: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False
    )

    @property
    def is_admin(self) -> bool:
        return self.role == UserRole.ADMIN.value
