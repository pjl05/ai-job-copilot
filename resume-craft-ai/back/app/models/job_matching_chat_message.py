"""Job-matching pipeline message model.

These messages live in a separate table from per-section resume-analysis
chats and rebuild the read-only matching result timeline.

Ownership is enforced at the service layer (task 7-2) by looking up
the parent ``JobMatching.user_id``; we don't need a redundant
``user_id`` column because every row already has an FK to
``job_matchings``.

岗位匹配新流程（2026-07-28）：扩展 ``kind`` 字段以支持阶段流水线消息分发。
旧消息默认 ``kind=CHAT``，新流程按 kind 在前端选择不同的渲染组件：
- ANALYSIS：流式整体分析 markdown
- RESUME_CARD：匹配生成简历卡片（兼容字段 resume_version_id 保存 Resume.id）
- GUIDE_CARD：面试指南卡片（关联 interview_guide_id）
- APP_PACK_CARD：岗位网申包卡片（关联 application_pack_id），与 GUIDE_CARD
  同构，每次生成都追加新卡片，历史可追溯
- SYSTEM_NOTICE：阶段衔接的居中浅色提示条
- CHAT / SUPPLEMENT_*：仅兼容历史数据，新流程不再创建
"""
from __future__ import annotations

from datetime import datetime
from enum import Enum

from sqlalchemy import DateTime, ForeignKey, String, Text, func
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base


class JobMatchingChatMessageKind(str, Enum):
    """消息渲染类型（前端按 kind 分发到不同组件）。"""

    CHAT = "CHAT"
    ANALYSIS = "ANALYSIS"
    RESUME_CARD = "RESUME_CARD"
    GUIDE_CARD = "GUIDE_CARD"
    # 岗位网申包卡片：关联 application_pack_id，与 GUIDE_CARD 同构，
    # 每次生成都追加新卡片，历史可追溯。
    APP_PACK_CARD = "APP_PACK_CARD"
    # 网申包生成方式选择卡片：面试指南 DONE 后插入，由用户点选方式A/B。
    # phase 停在 APPLICATION_PACK_GENERATE 等待用户选择；选择后该卡片置灰。
    PACK_METHOD_CHOICE = "PACK_METHOD_CHOICE"
    # 网申包补充表单卡片：方式A OCR+LLM 识别后插入，关联 application_pack_id。
    # 用户在卡片填写缺失字段后确认生成 → PATCH /supplement → status=DONE。
    PACK_SUPPLEMENT_CARD = "PACK_SUPPLEMENT_CARD"
    SYSTEM_NOTICE = "SYSTEM_NOTICE"
    # 旧补充对话类型仅为历史数据兼容保留。
    SUPPLEMENT_USER = "SUPPLEMENT_USER"
    SUPPLEMENT_AI = "SUPPLEMENT_AI"


class JobMatchingChatMessage(Base):
    __tablename__ = "job_matching_chat_messages"

    id: Mapped[str] = mapped_column(String(32), primary_key=True)
    job_matching_id: Mapped[str] = mapped_column(
        String(32),
        ForeignKey("job_matchings.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    # "user" or "assistant" — kept as a plain VARCHAR rather than an
    # ENUM so future roles (e.g. "system") don't require a migration.
    role: Mapped[str] = mapped_column(String(20), nullable=False)
    content: Mapped[str] = mapped_column(Text, nullable=False)
    # 消息渲染类型，见 JobMatchingChatMessageKind。旧消息默认 CHAT；
    # 新流程 ANALYSIS/RESUME_CARD/GUIDE_CARD/APP_PACK_CARD/SYSTEM_NOTICE 各自走独立渲染组件。
    kind: Mapped[str] = mapped_column(
        String(20),
        default=JobMatchingChatMessageKind.CHAT.value,
        nullable=False,
        index=True,
    )
    # 兼容旧字段名，实际保存匹配生成的独立 Resume.id。这里不再声明旧表外键，
    # 删除简历时由 service 清理引用并保留消息文本。
    resume_version_id: Mapped[str | None] = mapped_column(
        String(32),
        nullable=True,
    )
    # GUIDE_CARD 消息关联的面试指南；其他 kind 为 NULL。
    interview_guide_id: Mapped[str | None] = mapped_column(
        String(32),
        ForeignKey("interview_guides.id", ondelete="SET NULL"),
        nullable=True,
    )
    # APP_PACK_CARD 消息关联的岗位网申包；其他 kind 为 NULL。
    # ondelete=SET NULL：网申包被删时消息保留（仅丢失卡片交互能力，文本仍在）。
    application_pack_id: Mapped[str | None] = mapped_column(
        String(32),
        ForeignKey("application_packs.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )

    interview_guide = relationship("InterviewGuide", foreign_keys=[interview_guide_id])
    application_pack = relationship("ApplicationPack", foreign_keys=[application_pack_id])
