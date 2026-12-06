"""独立投递记录册与纯文本个人记录模型。

One ``ApplicationRecord`` row = one user-maintained 投递记录。新记录在记录册
内手动创建，不依赖 ApplicationPack；application_pack_id 仅为历史数据保留。
resume_id 用 ON DELETE SET NULL，删简历后记录仍保留（用户资产，不应丢失）。

One ``ReviewNote`` row = one纯文本个人记录 attached to a record。category / title /
note_time 是兼容现有数据库的历史列，新接口只维护 content。
- application_record_id 用 ON DELETE CASCADE：删记录则连带删笔记

详见 docs/superpowers/specs/2026-08-18-delivery-records-and-review-notes-design.md
"""
from __future__ import annotations

from datetime import datetime
from enum import Enum

from sqlalchemy import DateTime, ForeignKey, String, Text, func
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base


class RecordStatus(str, Enum):
    """用户在独立记录册中维护的投递阶段。"""
    SUBMITTED = "已投递"
    WRITTEN_TEST = "待笔试"
    INTERVIEWING = "待面试"


class RecordResult(str, Enum):
    """投递结果。两字段独立可改（status / result），不强制联动。"""
    IN_PROGRESS = "进行中"
    PASSED = "通过"
    REJECTED = "未通过"


class ApplicationRecord(Base):
    __tablename__ = "application_records"

    id: Mapped[str] = mapped_column(String(32), primary_key=True)

    user_id: Mapped[str] = mapped_column(
        String(32),
        ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    # 历史记录可能来源于网申包；新建记录固定为 NULL。
    application_pack_id: Mapped[str | None] = mapped_column(
        String(32),
        ForeignKey("application_packs.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    # 关联简历；删简历后记录保留
    resume_id: Mapped[str | None] = mapped_column(
        String(32),
        ForeignKey("resumes.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )

    # 用户手动维护的公司、岗位与官网字段。
    company_name: Mapped[str] = mapped_column(String(255), nullable=False)
    position_title: Mapped[str] = mapped_column(String(255), nullable=False)
    url: Mapped[str] = mapped_column(String(1024), nullable=False)

    status: Mapped[str] = mapped_column(
        String(20),
        default=RecordStatus.SUBMITTED.value,
        nullable=False,
        index=True,
    )
    result: Mapped[str] = mapped_column(
        String(20),
        default=RecordResult.IN_PROGRESS.value,
        nullable=False,
    )

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        onupdate=func.now(),
        nullable=False,
    )

    notes: Mapped[list["ReviewNote"]] = relationship(
        back_populates="application_record",
        cascade="all, delete-orphan",
        order_by="ReviewNote.note_time.desc()",
    )


class ReviewNote(Base):
    __tablename__ = "review_notes"

    id: Mapped[str] = mapped_column(String(32), primary_key=True)

    application_record_id: Mapped[str] = mapped_column(
        String(32),
        ForeignKey("application_records.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    # 冗余 user_id 便于 ownership 校验，避免 JOIN；与 record 同步生命周期
    user_id: Mapped[str] = mapped_column(
        String(32),
        ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )

    category: Mapped[str] = mapped_column(String(20), nullable=False)
    title: Mapped[str | None] = mapped_column(String(255), nullable=True)
    content: Mapped[str] = mapped_column(Text, nullable=False)
    note_time: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        onupdate=func.now(),
        nullable=False,
    )

    application_record = relationship(
        "ApplicationRecord", foreign_keys=[application_record_id], back_populates="notes"
    )
    user = relationship("User", foreign_keys=[user_id])
