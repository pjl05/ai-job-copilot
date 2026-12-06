"""API contracts for the canonical personal knowledge base."""
from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator


KnowledgeCategory = Literal[
    "internship", "work", "project", "campus", "practice", "skill"
]


class KnowledgeEntryRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    category: str
    label: str
    content: str
    position_x: int | None = None
    position_y: int | None = None
    source_count: int = 0
    created_at: datetime
    updated_at: datetime


class KnowledgeConflictRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    existing_entry_id: str
    existing_category: str = ""
    existing_label: str = ""
    existing_content: str = ""
    candidate_category: str
    candidate_label: str
    candidate_content: str
    candidate_source_type: str
    source_resume_id: str | None = None
    source_resume_name: str | None = None
    similarity_score: float
    status: str
    created_at: datetime


class KnowledgeOverview(BaseModel):
    entries: list[KnowledgeEntryRead] = Field(default_factory=list)
    conflicts: list[KnowledgeConflictRead] = Field(default_factory=list)
    pending_conflict_count: int = 0


class KnowledgeEntryCreate(BaseModel):
    category: KnowledgeCategory
    content: str = Field(..., min_length=1, max_length=12000)

    @field_validator("content")
    @classmethod
    def trim_content(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("content cannot be blank")
        return value


class KnowledgeEntryCreateResult(BaseModel):
    status: Literal["created", "conflict", "merged_skill"]
    entry: KnowledgeEntryRead | None = None
    conflict: KnowledgeConflictRead | None = None


class KnowledgeEntryUpdate(BaseModel):
    content: str = Field(..., min_length=1, max_length=12000)

    @field_validator("content")
    @classmethod
    def trim_content(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("content cannot be blank")
        return value


class KnowledgeLayoutItem(BaseModel):
    id: str
    x: int
    y: int


class KnowledgeLayoutUpdate(BaseModel):
    items: list[KnowledgeLayoutItem] = Field(default_factory=list, max_length=500)


class ConflictResolution(BaseModel):
    action: Literal["merge", "keep_existing", "keep_candidate", "not_duplicate"]

