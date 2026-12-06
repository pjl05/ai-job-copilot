"""GuidedSession model — 引导式「从0生成简历」会话持久化.

每个用户至多一条会话（uq_guided_sessions_user 唯一约束）。

- ``current_node``：当前步骤节点，STEP1_PROFILE … STEP8_DONE。
- ``state_json``：各步收集的结构化数据（profile/directions/experiences/
  soft/photo/preview/generated）。
- ``active_resume_id``：Step8 生成后写入生成的简历 id；非空即视为「已锁定」，
  不允许再次进入向导或重复生成。

注意：本 model 不声明 SQLAlchemy ForeignKey —— 项目用裸 SQL 迁移建表
（startup_migrations.py），ORM 的 ForeignKey 仅在 metadata.create_all 时
才会发 DDL，这里不触发；且规避 users/resumes 与本表 collation 不一致导致
ADD CONSTRAINT 失败的教训（见 project_memory）。
"""
from __future__ import annotations

from datetime import datetime

from sqlalchemy import JSON, DateTime, String, func
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base


class GuidedSession(Base):
    __tablename__ = "guided_sessions"

    id: Mapped[str] = mapped_column(String(32), primary_key=True)
    user_id: Mapped[str] = mapped_column(
        String(32), unique=True, index=True, nullable=False
    )
    current_node: Mapped[str] = mapped_column(
        String(32), nullable=False, default="STEP1_PROFILE"
    )
    state_json: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)
    active_resume_id: Mapped[str | None] = mapped_column(
        String(32), nullable=True, index=True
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


__all__ = ["GuidedSession"]
