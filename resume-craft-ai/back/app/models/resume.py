"""Resume + Analysis models."""
from __future__ import annotations

from datetime import datetime
from enum import Enum

from sqlalchemy import (
    JSON,
    DateTime,
    Enum as SAEnum,
    ForeignKey,
    Integer,
    String,
    Text,
    func,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base


class ResumeStatus(str, Enum):
    UPLOADED = "UPLOADED"
    OCRING = "OCRING"
    OCR_DONE = "OCR_DONE"
    PARSING = "PARSING"
    PARSED = "PARSED"
    ANALYZING = "ANALYZING"
    ANALYZED = "ANALYZED"
    FAILED = "FAILED"


class Resume(Base):
    __tablename__ = "resumes"

    id: Mapped[str] = mapped_column(String(32), primary_key=True)
    user_id: Mapped[str] = mapped_column(String(32), ForeignKey("users.id", ondelete="CASCADE"), index=True)

    file_key: Mapped[str] = mapped_column(String(512))
    file_url: Mapped[str | None] = mapped_column(String(1024), nullable=True)
    file_type: Mapped[str] = mapped_column(String(20))
    file_size: Mapped[int] = mapped_column(Integer, default=0)
    page_count: Mapped[int] = mapped_column(Integer, default=1)

    # 简历来源：'upload'（用户上传 docx）或 'guided'（引导式 LLM 生成）。
    # 默认 'upload' 覆盖所有历史行；guided_resume_service 创建时写 'guided'。
    # 区分来源用于 onboarding 流程路由（guided 完成后直接进 wall，不走 parse pipeline）。
    source: Mapped[str] = mapped_column(String(20), default="upload", nullable=False, index=True)

    # 2026-09-13: 匹配生成简历改写为独立 Resume —— 彻底去版本表。
    # 把 MATCH_GENERATED 简历也写进 resumes 表作为独立简历，regions/regions_json
    # 复用 documents.regions_json 一套存储。简历库画板不再有「版本」概念。
    # - source_kind: 'upload' | 'pdf_upload' | 'guided' | 'match_generated'
    #   默认 'upload' 覆盖所有历史行；guided/match_generated 由对应 service 写值。
    # - source_matching_id: 仅 match_generated 简历写入，关联 job_matchings.id
    #   用于按匹配记录反查 / 撤回后清理。
    # - source_upload_resume_id: 仅 match_generated 简历写入，关联生成该版本的源
    #   上传简历 id，便于「这份简历从哪个原版生成」追溯。
    source_kind: Mapped[str] = mapped_column(
        String(20), default="upload", nullable=False, index=True,
    )
    source_matching_id: Mapped[str | None] = mapped_column(
        String(32), ForeignKey("job_matchings.id", ondelete="SET NULL"),
        nullable=True, index=True,
    )
    source_upload_resume_id: Mapped[str | None] = mapped_column(
        String(32), ForeignKey("resumes.id", ondelete="SET NULL"),
        nullable=True,
    )

    # MySQL native ENUM. SQLAlchemy's SAEnum maps to a real MySQL ENUM
    # column (native_enum=True by default) so writes outside the
    # allowed values are rejected by the DB itself, not just by the ORM.
    # We keep `length=20` to mirror the previous VARCHAR(20) width hint
    # (it doesn't affect MySQL ENUM storage but keeps any future
    # migration to a non-native enum compatible).
    status: Mapped[ResumeStatus] = mapped_column(
        SAEnum(
            ResumeStatus,
            name="resume_status",
            native_enum=True,
            length=20,
            values_callable=lambda x: [member.value for member in x],
        ),
        default=ResumeStatus.UPLOADED,
        nullable=False,
        index=True,
    )
    error_message: Mapped[str | None] = mapped_column(Text, nullable=True)

    raw_text: Mapped[str | None] = mapped_column(Text, nullable=True)
    parsed_json: Mapped[dict | None] = mapped_column(JSON, nullable=True)

    processed_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False
    )

    # 回收站（软删除）：deleted_at 非 NULL 即处于"已删除待恢复"状态。
    # - 删除时写入当前时间戳（7 天后由后台定时任务物理清除）
    # - 恢复时置 NULL
    # - 列表查询默认排除已删除行（service 层 where deleted_at IS NULL）
    deleted_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True, index=True
    )

    # 2026-08-31: PDF 上传链路新增字段
    # - converted_key/url: PDF 解析 → LLM 结构化 → docx_builder 重建后的 .docx
    #   保留在工作台后续"区域编辑回填"链路复用，避免原 PDF 难以被 python-docx 修改。
    # - photo_key/url: 用户上传的证件照，docx_builder 头部布局插入。
    #   仅 source='pdf_upload' 的简历会写入这两个字段。
    converted_key: Mapped[str | None] = mapped_column(String(512), nullable=True)
    converted_url: Mapped[str | None] = mapped_column(String(1024), nullable=True)
    photo_key: Mapped[str | None] = mapped_column(String(512), nullable=True)
    photo_url: Mapped[str | None] = mapped_column(String(1024), nullable=True)

    # 生成型简历所使用的模板。无 FK，避免历史库 collation 差异；删除策略由
    # resume_template_service 在应用层控制。snapshot 保证模板后续修改不影响追溯。
    template_id: Mapped[str | None] = mapped_column(String(32), nullable=True, index=True)
    template_version: Mapped[int | None] = mapped_column(Integer, nullable=True)
    template_snapshot_json: Mapped[dict | None] = mapped_column(JSON, nullable=True)

    analysis: Mapped["Analysis | None"] = relationship(
        back_populates="resume", cascade="all, delete-orphan", uselist=False
    )
    sections: Mapped[list["ResumeSection"]] = relationship(
        back_populates="resume", cascade="all, delete-orphan", order_by="ResumeSection.order"
    )


class Analysis(Base):
    __tablename__ = "analyses"

    id: Mapped[str] = mapped_column(String(32), primary_key=True)
    resume_id: Mapped[str] = mapped_column(
        String(32), ForeignKey("resumes.id", ondelete="CASCADE"), unique=True, index=True
    )

    graph_json: Mapped[dict] = mapped_column(JSON, default=dict)
    # NOTE: `dimensions` and `risk_summary` were removed in V2 cleanup
    # (2026-07-12). The graph_json + risk_score pair covers what the UI
    # actually consumes; the other two columns had no write path and
    # only ever held default values.
    risk_score: Mapped[int] = mapped_column(Integer, default=0)

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False
    )

    resume: Mapped[Resume] = relationship(back_populates="analysis")


# Avoid circular import — reference ResumeSection as a string
from app.models.resume_section import ResumeSection  # noqa: E402
