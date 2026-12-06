"""UserProfileSource model — 个人源信息表.

One row per user (1:1 with users via UNIQUE(user_id)). 替代旧
``QuickFillProfile`` 中的 4 类「个人源信息」字段：

  basic            {name, gender, birth, phone, email, location, ...}（网申包快照源 1）
  education        [{school, degree, major, start, end, gpa}]    （网申包快照源 2）
  awards           str（自由文本，区别于旧 text_json.awards）       （网申包快照源 3）
  socials          [{platform, account, url}]                    （网申包快照源 4）

设计动机（见 design doc 2026-08-04-user-profile-source-refactor-design.md）：
  - 信息墙收敛为 4 类个人源信息，不再展示经验/技能/自我评价等「匹配输入源」
  - 「匹配输入源」字段从信息墙剥离后，由每次 JD 匹配独立生成（见 application_pack_extractor）
  - 取消 backfill_from_resume：上传简历不再自动预填信息墙

application_packs 通过 user_profile_source_id（nullable FK）追溯生成时所依据的源。
**快照语义**：网申包 pack_json 仍存完整副本，不实时读 FK 行；源表后续修改不影响历史网申包。
"""
from __future__ import annotations

from datetime import datetime

from sqlalchemy import JSON, Boolean, DateTime, ForeignKey, String, Text, UniqueConstraint, func
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base


class UserProfileSource(Base):
    __tablename__ = "user_profile_sources"
    __table_args__ = (
        UniqueConstraint("user_id", name="uniq_ups_user"),
    )

    id: Mapped[str] = mapped_column(String(32), primary_key=True)

    user_id: Mapped[str] = mapped_column(
        String(32),
        ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )

    # —— 4 类个人源信息（中英双语，中文可写，英文只读 LLM 翻译缓存）——
    basic_json: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    education_json: Mapped[list | None] = mapped_column(JSON, nullable=True)
    # 区别于旧 text_json.awards：独立成 TEXT 列，前端只操作单一字段
    awards_text: Mapped[str | None] = mapped_column(Text, nullable=True)
    socials_json: Mapped[list | None] = mapped_column(JSON, nullable=True)

    basic_en_json: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    education_en_json: Mapped[list | None] = mapped_column(JSON, nullable=True)
    awards_en_text: Mapped[str | None] = mapped_column(Text, nullable=True)
    socials_en_json: Mapped[list | None] = mapped_column(JSON, nullable=True)

    # —— 信息墙卡片位置（InfoWall UI 持久化）——
    card_positions_json: Mapped[dict | None] = mapped_column(JSON, nullable=True)

    # —— 简历画板位置（ResumeCanvas UI 持久化）——
    # 结构：{ "resumes": {<resume_id>:{x,y}}, "stacks": {<job_matching_id>:{x,y}} }
    resume_canvas_positions_json: Mapped[dict | None] = mapped_column(JSON, nullable=True)

    # —— 个人头像（base64 data URL 或 OSS URL，wall 中心展示）——
    avatar_url: Mapped[str | None] = mapped_column(Text, nullable=True)

    # —— 信息墙完整度缓存（2026-08-04 强制补充功能）——
    # 4 类核心字段全填时为 True，由 service 在每次 PATCH 后重算。
    # 前端据此决定是否进入「强制补充」流程。
    is_complete: Mapped[bool] = mapped_column(
        Boolean, default=False, nullable=False
    )

    # —— 元数据 ——
    # backfill 已取消，source 永远为 'manual'；保留字段仅为兼容迁移。
    source: Mapped[str] = mapped_column(String(20), default="manual", nullable=False)
    backfilled_from_resume_id: Mapped[str | None] = mapped_column(
        String(32), nullable=True
    )
    backfilled_field_count: Mapped[int] = mapped_column(default=0, nullable=False)

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        onupdate=func.now(),
        nullable=False,
    )