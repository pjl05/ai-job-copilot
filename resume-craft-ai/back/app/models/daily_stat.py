"""DailyStat ORM model - one row per (date, metric). Populated by
lazily backfilling from Redis counters on admin read (see
stats_service.backfill_daily_stats). Persists historical daily trends
so the stats page can render a 30-day chart without hitting Redis for
old data (Redis only keeps 7-day TTL).
"""
from __future__ import annotations

from datetime import date, datetime

from sqlalchemy import Date, DateTime, Integer, String, UniqueConstraint, func
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base


class DailyStat(Base):
    __tablename__ = "daily_stats"
    __table_args__ = (
        UniqueConstraint("stat_date", "metric_name", name="ux_daily_stats_date_metric"),
    )

    id: Mapped[str] = mapped_column(String(32), primary_key=True)
    stat_date: Mapped[date] = mapped_column(Date, nullable=False)
    metric_name: Mapped[str] = mapped_column(String(50), nullable=False)
    metric_value: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        onupdate=func.now(),
        nullable=False,
    )
