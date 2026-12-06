"""Chat session + message models."""
from __future__ import annotations

from datetime import datetime

from sqlalchemy import JSON, DateTime, ForeignKey, String, Text, func
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base


class Chat(Base):
    __tablename__ = "chats"

    id: Mapped[str] = mapped_column(String(32), primary_key=True)
    user_id: Mapped[str] = mapped_column(
        String(32), ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True
    )
    # Region-based chat support (区域列表与AI对话 §3.2):
    # - section_id 与 region_id 互斥（应用层保证）：section chat 时 section_id 非空，
    #   region chat 时 section_id 为空、region_id 非空。
    # - section_id 改 nullable=True 是为支持 region-only 行；既有 section 链路不变。
    section_id: Mapped[str | None] = mapped_column(
        String(32),
        ForeignKey("resume_sections.id", ondelete="CASCADE"),
        nullable=True,
        index=True,
    )
    # region_id：前端 ResumeRegion.id（uuid 字符串，可超过 32）；DB 层不建 FK
    # （region 是 documents.regions_json 的逻辑概念，不存在物理表）。
    region_id: Mapped[str | None] = mapped_column(String(64), nullable=True, index=True)
    region_type: Mapped[str | None] = mapped_column(String(32), nullable=True)
    # 中文标签（如"项目经历"），归档后列表展示用
    region_type_label: Mapped[str | None] = mapped_column(String(64), nullable=True)
    # 区域完整快照：page/x0/y0/x1/y1/paragraph_indices/type/type_label，
    # 归档后 RegionListPanel 仍可显示原位置 + 绑定的段落数。
    region_snapshot_json: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    # 软删除时间；非空 = 只读历史，stream_message 直接返回 error 拒绝继续对话
    region_archived_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    # 简历关联：region chats 绑定到创建时对应的 resume_id（section chats 可通过
    # section.resume_id 反查，此处留 NULL）。用于 RegionListPanel 按当前简历
    # 过滤 chats，避免切换简历时把其他简历的历史误显示出来。
    # 旧数据为 NULL，由后端 GET /region-chats?resume_id= 通过 Document 反查兼容过滤。
    # NOTE: 不建 FK 约束，避免 chats / resumes 两表 collation 不一致导致
    # ALTER TABLE 加 FOREIGN KEY 失败（Illegal mix of collations）。
    resume_id: Mapped[str | None] = mapped_column(
        String(32),
        nullable=True,
        index=True,
    )
    # 历史兼容字段名，若非空则值为独立 Resume.id；不再关联版本表。
    resume_version_id: Mapped[str | None] = mapped_column(
        String(32),
        nullable=True,
        index=True,
    )
    title: Mapped[str] = mapped_column(String(128), default="", nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False
    )

    messages: Mapped[list["ChatMessage"]] = relationship(
        back_populates="chat",
        cascade="all, delete-orphan",
        order_by="ChatMessage.created_at",
    )
    section: Mapped["ResumeSection | None"] = relationship()


class ChatMessage(Base):
    __tablename__ = "chat_messages"

    id: Mapped[str] = mapped_column(String(32), primary_key=True)
    chat_id: Mapped[str] = mapped_column(
        String(32),
        ForeignKey("chats.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    role: Mapped[str] = mapped_column(String(16), nullable=False)
    content: Mapped[str] = mapped_column(Text, nullable=False)
    focused_point_id: Mapped[str | None] = mapped_column(
        String(32),
        ForeignKey("section_focus_points.id", ondelete="SET NULL"),
        nullable=True,
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )

    chat: Mapped[Chat] = relationship(back_populates="messages")
