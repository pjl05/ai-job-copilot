"""ApplicationPack model — 岗位网申包.

One row = one 岗位网申包 generated for a specific JobMatching. 1:N with
JobMatching —— 迭代产生多份，旧版保留为历史记录，与 InterviewGuide 的
regenerate 机制完全同构。

pack_json 结构（8 类信息源）：
  basic            {name, gender, birth, phone, email, location, ...}（主库快照）
  education        [{school, degree, major, start, end, gpa}]（主库快照）
  awards           str（主库快照）
  socials          [{platform, account, url}]（主库快照）
  experience       [{company, title, start, end, desc, type(work|project|internship)}]
                   （从新生成适配简历 LLM 抽取）
  self_evaluation  str（从新生成适配简历 LLM 抽取）

生成流程：面试指南 DONE → advance_phase(APPLICATION_PACK_GENERATE) →
异步 generate_pack → 完成 advance_phase(CHAT_OPEN)。失败不阻塞 phase，
status=FAILED，前端调 /regenerate 重试。
"""
from __future__ import annotations

from datetime import datetime
from enum import Enum

from sqlalchemy import DateTime, ForeignKey, JSON, String, Text, func
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base


class ApplicationPackStatus(str, Enum):
    PENDING = "PENDING"
    GENERATING = "GENERATING"
    # 方式A（上传截图识别）等待用户补充缺失字段时的中间态。
    # 方式B（自动生成）不经过此态。
    PENDING_FILLING = "PENDING_FILLING"
    DONE = "DONE"
    FAILED = "FAILED"


class ApplicationPackGenerationMethod(str, Enum):
    """网申包生成方式（与 spec §2.2 状态机对齐）。

    生成后不可变；FAILED 重试时沿用原方式。
    """
    AUTO = "auto"                # 方式B：自动从适配简历抽取 + 主库快照
    SCREENSHOTS = "screenshots"  # 方式A：上传网申截图 OCR + LLM 映射 + 用户补充


class ApplicationPack(Base):
    __tablename__ = "application_packs"

    id: Mapped[str] = mapped_column(String(32), primary_key=True)

    job_matching_id: Mapped[str] = mapped_column(
        String(32),
        ForeignKey("job_matchings.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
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
    # 追溯锚：生成时快照所依据的 UserProfileSource。
    # nullable：旧 application_packs 行（迁移前生成）此列为 NULL，不影响读 pack_json。
    # ON DELETE SET NULL：用户删除源行时，历史网申包仍可读（副本已在 pack_json）。
    user_profile_source_id: Mapped[str | None] = mapped_column(
        String(32),
        ForeignKey("user_profile_sources.id", ondelete="SET NULL", name="fk_appack_ups"),
        nullable=True,
        index=True,
    )
    # 历史兼容字段名，值为生成此次网申包所依据的独立 Resume.id。
    resume_version_id: Mapped[str | None] = mapped_column(
        String(32), nullable=True
    )

    # 生成方式：'auto'（方式B 自动） | 'screenshots'（方式A 截图识别）。
    # 生成后不可变；FAILED 重试沿用原方式。旧包（迁移前生成）默认 'auto'。
    generation_method: Mapped[str] = mapped_column(
        String(20),
        default=ApplicationPackGenerationMethod.AUTO.value,
        nullable=False,
    )
    # 方式A上传的网申截图 OSS keys（按上传顺序），用于追溯和失败重试。
    # 方式B 为 NULL。
    screenshot_keys: Mapped[list | None] = mapped_column(JSON, nullable=True)

    # 8 类信息源的扁平结构化数据（4 类主库快照 + 4 类简历抽取/截图识别）
    pack_json: Mapped[dict | None] = mapped_column(JSON, nullable=True)

    # 版本标签：首版 / 迭代V2 / ... 由生成时根据该匹配下已有包数量推导。
    version_label: Mapped[str] = mapped_column(
        String(50), default="首版", nullable=False
    )

    status: Mapped[str] = mapped_column(
        String(20),
        default=ApplicationPackStatus.PENDING.value,
        nullable=False,
        index=True,
    )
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

    job_matching = relationship("JobMatching", foreign_keys=[job_matching_id])
    user = relationship("User", foreign_keys=[user_id])
    resume = relationship("Resume", foreign_keys=[resume_id])
