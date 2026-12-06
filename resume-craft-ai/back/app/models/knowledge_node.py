"""Knowledge node model.

A knowledge node is one logical unit of the user's personal knowledge
base — either extracted from an uploaded resume (one node per
`ResumeSection`) or manually added by the user via the "补充知识库"
button.

`resume`-sourced nodes keep `source_section_id` so the detail view can
join back to `section_focus_points` without duplicating them here.
`manual`-sourced nodes only carry `content` (no focus points).

This table is the single source of truth the job-matching pipeline
reads to inject "用户根基信息" into the LLM context.
"""
from __future__ import annotations

from datetime import datetime
from enum import Enum

from sqlalchemy import (
    DateTime,
    Enum as SAEnum,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    func,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base


class KnowledgeNodeSource(str, Enum):
    RESUME = "resume"   # 从用户上传的简历 sections 自动同步
    MANUAL = "manual"   # 用户在知识库界面手动补充


class KnowledgeNode(Base):
    __tablename__ = "knowledge_nodes"
    __table_args__ = (
        Index("ix_knowledge_nodes_user_category", "user_id", "category"),
        Index("ix_knowledge_nodes_source_resume", "source_resume_id"),
    )

    id: Mapped[str] = mapped_column(String(32), primary_key=True)
    user_id: Mapped[str] = mapped_column(
        String(32), ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True
    )

    # 来源：resume（自动同步）/ manual（手动补充）
    source: Mapped[KnowledgeNodeSource] = mapped_column(
        SAEnum(
            KnowledgeNodeSource,
            name="knowledge_node_source",
            native_enum=True,
            length=20,
            values_callable=lambda x: [member.value for member in x],
        ),
        default=KnowledgeNodeSource.MANUAL,
        nullable=False,
    )

    # resume 来源时记录溯源信息；manual 来源均为 NULL。
    # source_resume_id 加 FK CASCADE：简历物理清除时连带删节点。
    source_resume_id: Mapped[str | None] = mapped_column(
        String(32),
        ForeignKey("resumes.id", ondelete="CASCADE"),
        nullable=True,
        index=True,
    )
    # 关联原 section，用于查 focus_points 和重新解析时定位。
    # 无 FK（section 重解析时先删后插，id 会变），仅作软关联。
    source_section_id: Mapped[str | None] = mapped_column(
        String(32), nullable=True
    )

    # 大类，取值与 resume_sections.category 一致 + 新增 advantage：
    # personal_info | education | internship | project | skill | award | summary | advantage | other
    category: Mapped[str] = mapped_column(String(32), nullable=False)
    # 节点简短名（用户能看懂），如 "新世相实习 2024.07-2024.09"
    label: Mapped[str] = mapped_column(String(128), nullable=False)
    # 节点正文：resume 来源 = section.raw_text；manual 来源 = 用户输入文本
    content: Mapped[str] = mapped_column(Text, default="", nullable=False)

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False
    )
