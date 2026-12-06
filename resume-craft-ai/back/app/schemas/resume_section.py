"""Pydantic schemas for resume sections and focus points."""
from __future__ import annotations

from datetime import datetime

from pydantic import BaseModel, ConfigDict


class FocusPointRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    point_text: str
    point_type: str = "fact"
    source_quote: str | None = None
    order: int
    created_at: datetime


class ResumeSectionRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    section_type: str
    category: str | None = None
    raw_text: str
    analysis_text: str
    focus_count: int
    order: int
    created_at: datetime
    updated_at: datetime
    focus_points: list[FocusPointRead] = []
