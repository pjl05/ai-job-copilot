"""Feedback ORM model — 2026-09-08 用户反馈 / 反馈圈。

设计要点：
- 一条 Feedback = 一份用户反馈（含文本 + 多张图片）。
- 管理员可对反馈填写 reply（作者回复）和 reward（反馈奖励），只填其一或都填。
- status 仅用于标记「PENDING（待处理）/ REPLIED（已回复）」，由管理员写入回复时
  自动从 PENDING 切换到 REPLIED；管理员删除反馈不影响其他字段。
- images 以 JSON 列表存 OSS public URL（最多 9 张，每张 ≤ 5MB，限 jpg/png/webp/gif）。
- 隐私：对外列表里的用户邮箱统一做"中间数字用 * 加密"展示，只在管理端保留明文。
"""
from __future__ import annotations

from datetime import datetime
from enum import Enum as PyEnum

from sqlalchemy import DateTime, ForeignKey, String, Text, func
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base


class FeedbackStatus(str, PyEnum):
    PENDING = "PENDING"   # 待管理员处理
    REPLIED = "REPLIED"   # 已回复


class Feedback(Base):
    __tablename__ = "feedbacks"

    id: Mapped[str] = mapped_column(String(32), primary_key=True)

    # 谁提的反馈。无 FK（与 OperationLog 一致，便于匿名/被删用户残留数据保留）。
    user_id: Mapped[str] = mapped_column(String(32), index=True, nullable=False)
    # 冗余存邮箱，便于管理端展示，避免 N+1 JOIN。
    user_email: Mapped[str] = mapped_column(String(255), nullable=False)

    content: Mapped[str] = mapped_column(Text, nullable=False)
    # 图片 URL 列表（JSON array of str）。为空时存 "[]"。
    images: Mapped[str] = mapped_column(Text, nullable=False, default="[]")

    status: Mapped[str] = mapped_column(
        String(16), nullable=False, default=FeedbackStatus.PENDING.value, index=True,
    )

    # 管理员回复 / 奖励
    reply: Mapped[str | None] = mapped_column(Text, nullable=True)
    reward: Mapped[str | None] = mapped_column(String(255), nullable=True)
    # 历史冗余：记录是哪位管理员回复的（便于审计 + 显示"运营-管理员"标签）。
    replied_by_admin_id: Mapped[str | None] = mapped_column(
        String(32), ForeignKey("users.id", ondelete="SET NULL"), nullable=True,
    )
    replied_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False, index=True,
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        onupdate=func.now(),
        nullable=False,
    )
