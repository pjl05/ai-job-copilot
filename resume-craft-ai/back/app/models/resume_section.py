"""Resume section + focus point models.

A resume is decomposed by the LLM into a variable number of "parts"
(per-internship, per-project, per education entry, per skill cluster,
basic info, etc.). Each part is a row in `resume_sections`; each
extracted fact/skill/observation within a part is a row in
`section_focus_points`. Labels and point text are free-form text so
the LLM has full flexibility.
"""
from __future__ import annotations

from datetime import datetime

from sqlalchemy import (
    DateTime,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    func,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base


class ResumeSection(Base):
    __tablename__ = "resume_sections"

    id: Mapped[str] = mapped_column(String(32), primary_key=True)
    resume_id: Mapped[str] = mapped_column(
        String(32), ForeignKey("resumes.id", ondelete="CASCADE"), nullable=False, index=True
    )
    # Free-form label emitted by the LLM, e.g. "实习_新世相_2024" or
    # "技术栈_后端". No longer a fixed enum.
    section_type: Mapped[str] = mapped_column(String(64), nullable=False)
    category: Mapped[str | None] = mapped_column(String(32), nullable=True)
    raw_text: Mapped[str] = mapped_column(Text, default="", nullable=False)
    analysis_text: Mapped[str] = mapped_column(Text, default="", nullable=False)
    focus_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    order: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False
    )

    focus_points: Mapped[list["SectionFocusPoint"]] = relationship(
        back_populates="section",
        cascade="all, delete-orphan",
        order_by="SectionFocusPoint.order",
    )

    # Back-reference from Resume.sections
    resume: Mapped["Resume"] = relationship(back_populates="sections")


class SectionFocusPoint(Base):
    __tablename__ = "section_focus_points"
    __table_args__ = (
        Index("ix_section_focus_points_section_order", "section_id", "order"),
        Index("ix_section_focus_points_point_type", "point_type"),
    )

    id: Mapped[str] = mapped_column(String(32), primary_key=True)
    section_id: Mapped[str] = mapped_column(
        String(32),
        ForeignKey("resume_sections.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    # Full text of the extracted point (no longer truncated to 80 chars).
    point_text: Mapped[str] = mapped_column(Text, nullable=False)
    # Optional tag the LLM assigns: "fact" | "skill" | "metric" | "responsibility" | "achievement" | ...
    point_type: Mapped[str] = mapped_column(String(32), default="fact", nullable=False)
    # Optional original sentence from the resume this point was derived from.
    source_quote: Mapped[str | None] = mapped_column(Text, nullable=True)
    order: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )

    section: Mapped[ResumeSection] = relationship(back_populates="focus_points")
