"""Announcement ORM model - system announcements."""
from __future__ import annotations

from datetime import datetime
from enum import Enum as PyEnum

from sqlalchemy import DateTime, String, Text, func
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base


class AnnouncementCategory(str, PyEnum):
    SYSTEM_MAINTENANCE = "SYSTEM_MAINTENANCE"
    FEATURE_UPDATE = "FEATURE_UPDATE"
    ACTIVITY = "ACTIVITY"
    OTHER = "OTHER"


class AnnouncementStatus(str, PyEnum):
    DRAFT = "DRAFT"
    PUBLISHED = "PUBLISHED"
    WITHDRAWN = "WITHDRAWN"


class Announcement(Base):
    __tablename__ = "announcements"

    id: Mapped[str] = mapped_column(String(32), primary_key=True)
    title: Mapped[str] = mapped_column(String(255), nullable=False)
    content: Mapped[str] = mapped_column(Text, nullable=False)
    category: Mapped[str] = mapped_column(
        String(50), nullable=False, default=AnnouncementCategory.OTHER.value
    )
    status: Mapped[str] = mapped_column(
        String(20), nullable=False, default=AnnouncementStatus.DRAFT.value
    )
    publish_time: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False
    )