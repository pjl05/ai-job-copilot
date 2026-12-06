"""Canonical personal knowledge entries and duplicate-review records.

Uploaded resumes are evidence sources.  ``KnowledgeEntry`` rows are the
user-facing, canonical facts that may be used by resume matching.  A
candidate that looks like an existing experience is kept in
``KnowledgeConflict`` until the user resolves it, so duplicate wording never
silently enters the matching prompt.
"""
from __future__ import annotations

from datetime import datetime

from sqlalchemy import DateTime, Float, Index, Integer, String, Text, func
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base


class KnowledgeEntry(Base):
    __tablename__ = "knowledge_entries"
    __table_args__ = (
        Index("ix_knowledge_entries_user_category", "user_id", "category"),
    )

    id: Mapped[str] = mapped_column(String(32), primary_key=True)
    user_id: Mapped[str] = mapped_column(String(32), nullable=False, index=True)
    category: Mapped[str] = mapped_column(String(32), nullable=False)
    label: Mapped[str] = mapped_column(String(128), nullable=False, default="")
    content: Mapped[str] = mapped_column(Text, nullable=False)
    position_x: Mapped[int | None] = mapped_column(Integer, nullable=True)
    position_y: Mapped[int | None] = mapped_column(Integer, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False
    )


class KnowledgeEntrySource(Base):
    __tablename__ = "knowledge_entry_sources"
    __table_args__ = (
        Index("ix_knowledge_entry_sources_entry", "entry_id"),
        Index("ix_knowledge_entry_sources_resume", "source_resume_id"),
        Index("ix_knowledge_entry_sources_section", "source_section_id"),
    )

    id: Mapped[str] = mapped_column(String(32), primary_key=True)
    entry_id: Mapped[str] = mapped_column(String(32), nullable=False)
    user_id: Mapped[str] = mapped_column(String(32), nullable=False, index=True)
    source_type: Mapped[str] = mapped_column(String(20), nullable=False)
    source_resume_id: Mapped[str | None] = mapped_column(String(32), nullable=True)
    source_section_id: Mapped[str | None] = mapped_column(String(32), nullable=True)
    original_content: Mapped[str] = mapped_column(Text, nullable=False, default="")
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )


class KnowledgeConflict(Base):
    __tablename__ = "knowledge_conflicts"
    __table_args__ = (
        Index("ix_knowledge_conflicts_user_status", "user_id", "status"),
        Index("ix_knowledge_conflicts_entry", "existing_entry_id"),
        Index("ix_knowledge_conflicts_resume", "source_resume_id"),
    )

    id: Mapped[str] = mapped_column(String(32), primary_key=True)
    user_id: Mapped[str] = mapped_column(String(32), nullable=False, index=True)
    existing_entry_id: Mapped[str] = mapped_column(String(32), nullable=False)
    candidate_category: Mapped[str] = mapped_column(String(32), nullable=False)
    candidate_label: Mapped[str] = mapped_column(String(128), nullable=False, default="")
    candidate_content: Mapped[str] = mapped_column(Text, nullable=False)
    candidate_source_type: Mapped[str] = mapped_column(String(20), nullable=False)
    source_resume_id: Mapped[str | None] = mapped_column(String(32), nullable=True)
    source_section_id: Mapped[str | None] = mapped_column(String(32), nullable=True)
    similarity_score: Mapped[float] = mapped_column(Float, nullable=False, default=0)
    status: Mapped[str] = mapped_column(String(20), nullable=False, default="pending")
    resolution: Mapped[str | None] = mapped_column(String(24), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    resolved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


__all__ = ["KnowledgeEntry", "KnowledgeEntrySource", "KnowledgeConflict"]
