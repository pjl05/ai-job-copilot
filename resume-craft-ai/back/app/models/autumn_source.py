"""Autumn recruitment source ORM models.

Persists the company directory shown on the public 「秋招信息源」page.
After the 0006 refactor each row is just company + official website url
(+ optional job_category for filtering), plus the admin-side crawl-source
blacklist kept for the future crawler.

See doc/v2/2026-07-17-秋招信息源-design.md for the original spec.
"""
from __future__ import annotations

from datetime import datetime

from sqlalchemy import DateTime, String, func
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base


class AutumnSourceItem(Base):
    __tablename__ = "autumn_source_items"

    id: Mapped[str] = mapped_column(String(32), primary_key=True)
    company: Mapped[str] = mapped_column(String(100), nullable=False)
    url: Mapped[str] = mapped_column(String(500), nullable=False)
    job_category: Mapped[str | None] = mapped_column(String(50), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        onupdate=func.now(),
        nullable=False,
    )


class AutumnSourceBlacklist(Base):
    __tablename__ = "autumn_source_blacklist"

    id: Mapped[str] = mapped_column(String(32), primary_key=True)
    crawl_source: Mapped[str] = mapped_column(String(200), nullable=False, unique=True)
    reason: Mapped[str | None] = mapped_column(String(200), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
