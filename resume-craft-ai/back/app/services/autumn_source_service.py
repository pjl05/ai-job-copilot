"""Autumn recruitment source service.

Owns all DB reads/writes for the autumn-source module. After the 0006
refactor the items are a plain company directory (company + url +
job_category): no lifecycle state machine, no deadlines, no counters.
Blacklist management is kept for the future crawler.

See doc/v2/2026-07-17-秋招信息源-design.md for the original spec.
"""
from __future__ import annotations

import uuid

from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import NotFoundError
from app.models import AutumnSourceBlacklist, AutumnSourceItem
from app.schemas.autumn_source import (
    AutumnSourceAdminItem,
    AutumnSourceBlacklistCreatePayload,
    AutumnSourceBlacklistItem,
    AutumnSourceCreatePayload,
    AutumnSourcePublicItem,
    AutumnSourceUpdatePayload,
)


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _new_id() -> str:
    return uuid.uuid4().hex[:32]


# ---------------------------------------------------------------------------
# Public list (frontend 「秋招信息源」page)
# ---------------------------------------------------------------------------


async def list_public(
    db: AsyncSession,
    *,
    page: int = 1,
    page_size: int = 20,
    job_category: str | None = None,
) -> dict:
    """Company directory, ordered by insertion order (created_at, id)."""
    query = select(AutumnSourceItem)
    if job_category:
        query = query.where(AutumnSourceItem.job_category == job_category)
    query = query.order_by(
        AutumnSourceItem.created_at.asc(), AutumnSourceItem.id.asc()
    )

    total = await db.scalar(select(func.count()).select_from(query.subquery()))
    offset = (page - 1) * page_size
    rows = await db.scalars(query.offset(offset).limit(page_size))
    items = [
        AutumnSourcePublicItem.model_validate(r).model_dump(mode="json")
        for r in rows.all()
    ]
    return {
        "items": items,
        "total": total or 0,
        "page": page,
        "page_size": page_size,
    }


# ---------------------------------------------------------------------------
# Admin: list + CRUD
# ---------------------------------------------------------------------------


async def list_admin(
    db: AsyncSession,
    *,
    page: int = 1,
    page_size: int = 20,
    search: str | None = None,
) -> dict:
    """Admin list with optional keyword search over company / url."""
    query = select(AutumnSourceItem)
    if search:
        kw = f"%{search}%"
        query = query.where(
            or_(
                AutumnSourceItem.company.ilike(kw),
                AutumnSourceItem.url.ilike(kw),
            )
        )
    query = query.order_by(AutumnSourceItem.created_at.desc())

    total = await db.scalar(select(func.count()).select_from(query.subquery()))
    offset = (page - 1) * page_size
    rows = await db.scalars(query.offset(offset).limit(page_size))
    items = [AutumnSourceAdminItem.model_validate(r) for r in rows.all()]
    return {
        "items": items,
        "total": total or 0,
        "page": page,
        "page_size": page_size,
    }


async def create_item(
    db: AsyncSession, *, payload: AutumnSourceCreatePayload
) -> AutumnSourceAdminItem:
    item = AutumnSourceItem(
        id=_new_id(),
        company=payload.company,
        url=payload.url,
        job_category=payload.job_category,
    )
    db.add(item)
    await db.commit()
    await db.refresh(item)
    return AutumnSourceAdminItem.model_validate(item)


async def update(
    db: AsyncSession, *, item_id: str, payload: AutumnSourceUpdatePayload
) -> AutumnSourceAdminItem:
    """Patch an existing item (fix typos, change url / category)."""
    item = await _get_or_404(db, item_id)
    data = payload.model_dump(exclude_unset=True)
    for key, value in data.items():
        setattr(item, key, value)
    await db.commit()
    await db.refresh(item)
    return AutumnSourceAdminItem.model_validate(item)


async def delete_permanent(db: AsyncSession, *, item_id: str) -> None:
    item = await _get_or_404(db, item_id)
    await db.delete(item)
    await db.commit()


# ---------------------------------------------------------------------------
# Admin: blacklist
# ---------------------------------------------------------------------------


async def list_blacklist(db: AsyncSession) -> list[AutumnSourceBlacklistItem]:
    rows = await db.scalars(
        select(AutumnSourceBlacklist).order_by(
            AutumnSourceBlacklist.created_at.desc()
        )
    )
    return [AutumnSourceBlacklistItem.model_validate(r) for r in rows.all()]


async def add_blacklist(
    db: AsyncSession, *, payload: AutumnSourceBlacklistCreatePayload
) -> AutumnSourceBlacklistItem:
    # Upsert: if the crawl_source already exists, update the reason.
    existing = await db.scalar(
        select(AutumnSourceBlacklist).where(
            AutumnSourceBlacklist.crawl_source == payload.crawl_source
        )
    )
    if existing is not None:
        if payload.reason is not None:
            existing.reason = payload.reason
        await db.commit()
        await db.refresh(existing)
        return AutumnSourceBlacklistItem.model_validate(existing)

    entry = AutumnSourceBlacklist(
        id=_new_id(),
        crawl_source=payload.crawl_source,
        reason=payload.reason,
    )
    db.add(entry)
    await db.commit()
    await db.refresh(entry)
    return AutumnSourceBlacklistItem.model_validate(entry)


async def remove_blacklist(db: AsyncSession, *, blacklist_id: str) -> None:
    entry = await db.get(AutumnSourceBlacklist, blacklist_id)
    if entry is None:
        raise NotFoundError("blacklist entry not found")
    await db.delete(entry)
    await db.commit()


# ---------------------------------------------------------------------------
# Internal helper
# ---------------------------------------------------------------------------


async def _get_or_404(db: AsyncSession, item_id: str) -> AutumnSourceItem:
    item = await db.get(AutumnSourceItem, item_id)
    if item is None:
        raise NotFoundError("autumn source item not found")
    return item
