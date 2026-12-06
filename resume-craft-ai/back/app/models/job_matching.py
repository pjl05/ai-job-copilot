"""JobMatching model — resume ↔ job matching analysis."""
from __future__ import annotations

from datetime import datetime
from enum import Enum

from sqlalchemy import DateTime, ForeignKey, Integer, String, Text, JSON, func
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base


class JobMatchingStatus(str, Enum):
    PENDING = "PENDING"
    EXTRACTING = "EXTRACTING"
    ANALYZING = "ANALYZING"
    DONE = "DONE"
    FAILED = "FAILED"


class JobMatchingPhase(str, Enum):
    """用户流程阶段（与 status 正交）。

    status 是分析任务的执行态（PENDING→EXTRACTING→ANALYZING→DONE/FAILED）；
    phase 是用户视角的流程阶段，分析任务 DONE 后开始推进：
    ANALYZE（流式分析）→ RESUME_GENERATE（按 JD 重写简历）→
    GUIDE_GENERATE（生成面试指南）→ APPLICATION_PACK_GENERATE（生成岗位网申包）
    → CHAT_OPEN（匹配流程完成，只读展示结果）。
    """

    ANALYZE = "ANALYZE"
    RESUME_GENERATE = "RESUME_GENERATE"
    GUIDE_GENERATE = "GUIDE_GENERATE"
    APPLICATION_PACK_GENERATE = "APPLICATION_PACK_GENERATE"
    CHAT_OPEN = "CHAT_OPEN"


class JobMatching(Base):
    __tablename__ = "job_matchings"

    id: Mapped[str] = mapped_column(String(32), primary_key=True)
    resume_id: Mapped[str] = mapped_column(
        String(32), ForeignKey("resumes.id", ondelete="CASCADE"), index=True
    )
    # 历史兼容字段名。若非空，其值也是独立 Resume.id；实际匹配输入始终以
    # resume_id 为准。暂时保留列以兼容旧客户端和历史数据，不再关联版本表。
    resume_version_id: Mapped[str | None] = mapped_column(
        String(32), nullable=True, index=True
    )
    user_id: Mapped[str] = mapped_column(
        String(32), ForeignKey("users.id", ondelete="CASCADE"), index=True
    )

    # NOTE: resume_image_key / resume_image_url are deliberately kept
    # as denormalized fields. They snapshot the resume PDF/URL at the
    # moment the matching was triggered, so historical matchings stay
    # viewable even if the user later replaces their canonical resume
    # (which V2 allows via re-upload paths) or the original OSS object
    # is rotated. Don't drop these without a separate archival plan.
    resume_image_key: Mapped[str | None] = mapped_column(String(512), nullable=True)
    resume_image_url: Mapped[str | None] = mapped_column(String(1024), nullable=True)

    # Phase C（区域编辑与匹配模式）：放宽为可空，支持纯文本 JD。
    # 文本模式下没有岗位截图，job_image_key 置 NULL，job_content 直接写入
    # 用户粘贴的 JD 文本，匹配管线跳过 OCR（见 _real_pipeline 的
    # `if not jm.job_content:` 分支）。迁移见 sql/job_matchings_jd_text.sql。
    job_image_key: Mapped[str | None] = mapped_column(String(512), nullable=True)
    job_image_url: Mapped[str | None] = mapped_column(String(1024), nullable=True)

    # V2 module 6 / task 6-7: multi-image support. Multiple screenshots
    # of the same company/position are concatenated into one analysis
    # because users cannot always fit a full JD into a single screenshot.
    # `job_image_key` stays as the primary key for backwards compatibility;
    # `job_image_keys` is the full ordered list (first item == job_image_key
    # when at least one image is uploaded).
    job_image_keys: Mapped[list[str] | None] = mapped_column(JSON, nullable=True)

    # V2 module 6 / task 6-7: human-readable identifiers so the history
    # list can show "公司 · 岗位" instead of just an id.
    company_name: Mapped[str | None] = mapped_column(String(255), nullable=True)
    position_title: Mapped[str | None] = mapped_column(String(255), nullable=True)

    job_content: Mapped[str | None] = mapped_column(Text, nullable=True)
    requirement_summary: Mapped[str | None] = mapped_column(Text, nullable=True)

    match_score: Mapped[int] = mapped_column(Integer, default=0)
    match_details: Mapped[dict | None] = mapped_column(JSON, nullable=True)

    risk_analysis: Mapped[str | None] = mapped_column(Text, nullable=True)
    strategy: Mapped[str | None] = mapped_column(Text, nullable=True)

    status: Mapped[str] = mapped_column(String(20), default="PENDING", nullable=False, index=True)
    # 用户流程阶段（见 JobMatchingPhase）。与 status 正交：status 是分析任务
    # 执行态，phase 是用户视角流程阶段。默认 ANALYZE，分析任务 DONE 后推进。
    phase: Mapped[str] = mapped_column(
        String(20), default=JobMatchingPhase.ANALYZE.value, nullable=False, index=True
    )
    # 简历页数偏好（迁移 sql/job_matchings_add_page_preference.sql）：
    # - one_page：1 页约束，RESUME_GENERATE 后走自适应压缩管线
    #   （排版压缩 → 内容精简 → 降级到标准模板）
    # - two_pages_ok：可接受 2 页，保留原模板与完整内容
    # 旧记录默认 one_page（迁移后旧行为升级为 1 页约束）。
    page_preference: Mapped[str] = mapped_column(
        String(20), default="one_page", nullable=False
    )
    error_message: Mapped[str | None] = mapped_column(Text, nullable=True)

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False
    )

    resume = relationship("Resume", foreign_keys=[resume_id])
    user = relationship("User", foreign_keys=[user_id])
