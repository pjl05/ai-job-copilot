"""Public autumn-source endpoints (frontend 「秋招信息源」page).

  - GET /api/v1/autumn-source
      Company directory (company + url + job_category), ordered by
      insertion order, with pagination and optional category filter.

Auth: requires a logged-in user (no admin needed).
"""
from __future__ import annotations

from fastapi import APIRouter, Query

from app.core.deps import CurrentUser, DbSession
from app.services import autumn_source_service

router = APIRouter(tags=["autumn-source"])


@router.get("/autumn-source")
async def list_autumn_source(
    _user: CurrentUser,
    db: DbSession,
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=200),
    job_category: str | None = Query(
        None, description="分类筛选：互联网/半导体硬件/央企能源/金融/消费外企"
    ),
) -> dict:
    """Company directory for the public 「秋招信息源」page."""
    return await autumn_source_service.list_public(
        db,
        page=page,
        page_size=page_size,
        job_category=job_category,
    )
