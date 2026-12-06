"""OperationLog ORM model - records user operations for audit."""
from __future__ import annotations

from datetime import datetime
from enum import Enum as PyEnum

from sqlalchemy import DateTime, String, Text, func
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base


class OperationType(str, PyEnum):
    LOGIN = "LOGIN"
    LOGOUT = "LOGOUT"
    REGISTER = "REGISTER"
    DEMO_LOGIN = "DEMO_LOGIN"
    UPLOAD_RESUME = "UPLOAD_RESUME"
    DELETE_RESUME = "DELETE_RESUME"
    RESTORE_RESUME = "RESTORE_RESUME"
    PURGE_RESUME = "PURGE_RESUME"
    PARSE_RESUME = "PARSE_RESUME"
    JOB_MATCHING = "JOB_MATCHING"
    INTERVIEW_GUIDE = "INTERVIEW_GUIDE"
    CHAT = "CHAT"
    UPDATE_PROFILE = "UPDATE_PROFILE"
    CHANGE_PASSWORD = "CHANGE_PASSWORD"
    # 2026-09-08：忘记密码 → 临时验证码流程下的密码重置。
    # 与 CHANGE_PASSWORD（已登录用户在个人中心改密）区分，便于审计追溯。
    RESET_PASSWORD = "RESET_PASSWORD"
    GENERATE_RESUME = "GENERATE_RESUME"
    ADMIN_VIEW_USER = "ADMIN_VIEW_USER"
    # 2026-09-08：用户反馈圈
    SUBMIT_FEEDBACK = "SUBMIT_FEEDBACK"
    ADMIN_REPLY_FEEDBACK = "ADMIN_REPLY_FEEDBACK"


class OperationLog(Base):
    __tablename__ = "operation_logs"

    id: Mapped[str] = mapped_column(String(32), primary_key=True)
    # Nullable on purpose: anonymous / pre-auth actions (e.g. PAGE_VIEW
    # heartbeat, failed login) have no user. No FK so NULL rows and
    # cross-user audit rows don't conflict with the constraint.
    user_id: Mapped[str | None] = mapped_column(
        String(32), nullable=True, index=True
    )
    operation_type: Mapped[str] = mapped_column(String(50), nullable=False, index=True)
    detail: Mapped[str | None] = mapped_column(Text, nullable=True)
    ip_address: Mapped[str | None] = mapped_column(String(50), nullable=True)
    user_agent: Mapped[str | None] = mapped_column(String(255), nullable=True)
    path: Mapped[str | None] = mapped_column(String(255), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False, index=True
    )
