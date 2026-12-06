"""Pydantic schemas for the autumn recruitment source module.

After the 0006 refactor the public schema is just company + url +
job_category; the admin schema adds timestamps. Blacklist schemas are
unchanged.
"""
from __future__ import annotations

from datetime import datetime

from pydantic import BaseModel, ConfigDict


# ---------------------------------------------------------------------------
# Public response (frontend 「秋招信息源」page)
# ---------------------------------------------------------------------------


class AutumnSourcePublicItem(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    company: str
    url: str
    job_category: str | None


class AutumnSourceListResponse(BaseModel):
    items: list[AutumnSourcePublicItem]
    total: int
    page: int
    page_size: int


# ---------------------------------------------------------------------------
# Admin response (admin console 「秋招信息源」page)
# ---------------------------------------------------------------------------


class AutumnSourceAdminItem(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    company: str
    url: str
    job_category: str | None
    created_at: datetime
    updated_at: datetime


class AutumnSourceAdminListResponse(BaseModel):
    items: list[AutumnSourceAdminItem]
    total: int
    page: int
    page_size: int


# ---------------------------------------------------------------------------
# Admin write payloads
# ---------------------------------------------------------------------------


class AutumnSourceCreatePayload(BaseModel):
    company: str
    url: str
    job_category: str | None = None


class AutumnSourceUpdatePayload(BaseModel):
    """Patch-style update. All fields optional."""

    company: str | None = None
    url: str | None = None
    job_category: str | None = None


class AutumnSourceBlacklistCreatePayload(BaseModel):
    crawl_source: str
    reason: str | None = None


class AutumnSourceBlacklistItem(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    crawl_source: str
    reason: str | None
    created_at: datetime


class AutumnSourceBlacklistListResponse(BaseModel):
    items: list[AutumnSourceBlacklistItem]
    total: int
