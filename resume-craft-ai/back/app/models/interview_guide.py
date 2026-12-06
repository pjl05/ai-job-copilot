"""InterviewGuide model — V2 module 8 / task 8-1.

One row = one company-specific interview guide generated for a user.
A guide can optionally be tied to a specific job_matching (so the
guide is "针对这次岗位匹配结果" rather than the user's resume in
general). When the parent job_matching is deleted, the guide's
``job_matching_id`` is set NULL — the guide itself is preserved
because it's still a valid artifact the user paid for.
"""
from __future__ import annotations

from datetime import datetime
from enum import Enum

from sqlalchemy import DateTime, ForeignKey, String, Text, func
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base


class InterviewGuideStatus(str, Enum):
    PENDING = "PENDING"
    GENERATING = "GENERATING"
    DONE = "DONE"
    FAILED = "FAILED"


class InterviewGuide(Base):
    __tablename__ = "interview_guides"

    id: Mapped[str] = mapped_column(String(32), primary_key=True)

    user_id: Mapped[str] = mapped_column(
        String(32),
        ForeignKey("users.id", ondelete="CASCADE"),
        index=True,
    )
    resume_id: Mapped[str] = mapped_column(
        String(32),
        ForeignKey("resumes.id", ondelete="CASCADE"),
        index=True,
    )
    job_matching_id: Mapped[str | None] = mapped_column(
        String(32),
        ForeignKey("job_matchings.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )

    company_name: Mapped[str | None] = mapped_column(String(255), nullable=True)
    # P3：目标岗位名，与 company_name 一起构成「公司 · 岗位 · 时间」命名。
    # 创建时从关联的 job_matchings.position_title 同步；独立创建的指南为 NULL。
    position_title: Mapped[str | None] = mapped_column(String(255), nullable=True)

    status: Mapped[str] = mapped_column(
        String(20),
        default=InterviewGuideStatus.PENDING.value,
        nullable=False,
        index=True,
    )
    content_markdown: Mapped[str | None] = mapped_column(Text, nullable=True)
    error_message: Mapped[str | None] = mapped_column(Text, nullable=True)

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        onupdate=func.now(),
        nullable=False,
    )

    user = relationship("User", foreign_keys=[user_id])
    resume = relationship("Resume", foreign_keys=[resume_id])
    job_matching = relationship("JobMatching", foreign_keys=[job_matching_id])