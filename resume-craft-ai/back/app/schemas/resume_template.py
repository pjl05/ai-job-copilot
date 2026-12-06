"""Schemas for public and admin resume-template APIs."""
from __future__ import annotations

from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field


TemplateStatus = Literal["DRAFT", "PUBLISHED", "ARCHIVED"]


class ResumeTemplateRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    code: str
    name: str
    description: str | None = None
    category: str
    renderer_key: str
    config_json: dict[str, Any] = Field(default_factory=dict)
    thumbnail_url: str | None = None
    status: str
    is_default: bool
    sort_order: int
    supports_photo: bool
    version: int
    created_at: datetime
    updated_at: datetime


class ResumeTemplateCreate(BaseModel):
    code: str = Field(min_length=2, max_length=64, pattern=r"^[a-z0-9_-]+$")
    name: str = Field(min_length=1, max_length=100)
    description: str | None = None
    category: str = Field(default="general", max_length=32)
    renderer_key: str = Field(default="classic_single", max_length=64)
    config_json: dict[str, Any] = Field(default_factory=dict)
    thumbnail_url: str | None = None
    status: TemplateStatus = "DRAFT"
    is_default: bool = False
    sort_order: int = 0
    supports_photo: bool = True


class ResumeTemplateUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=100)
    description: str | None = None
    category: str | None = Field(default=None, max_length=32)
    renderer_key: str | None = Field(default=None, max_length=64)
    config_json: dict[str, Any] | None = None
    thumbnail_url: str | None = None
    status: TemplateStatus | None = None
    is_default: bool | None = None
    sort_order: int | None = None
    supports_photo: bool | None = None
