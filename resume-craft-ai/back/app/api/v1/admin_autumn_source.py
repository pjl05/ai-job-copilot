"""Admin autumn-source endpoints.

Mounted at /admin/autumn-source/* (registered in app.main.create_app).
Covers:
  - company directory list (GET /admin/autumn-source, with search)
  - create (POST) / edit (PUT /{id}) / permanent delete (DELETE /{id})
  - blacklist CRUD (GET/POST/DELETE /admin/autumn-source/blacklist)

Auth: requires admin (CurrentAdmin).
"""
from __future__ import annotations

from datetime import datetime
from typing import Annotated

from fastapi import APIRouter, Body, Query, status

from app.core.deps import CurrentAdmin, DbSession
from app.schemas.autumn_source import (
    AutumnSourceBlacklistCreatePayload,
    AutumnSourceCreatePayload,
    AutumnSourceUpdatePayload,
)
from app.services import autumn_source_service

router = APIRouter(prefix="/admin/autumn-source", tags=["admin-autumn-source"])


# ---------------------------------------------------------------------------
# List
# ---------------------------------------------------------------------------


@router.get("")
async def admin_list_autumn_source(
    _admin: CurrentAdmin,
    db: DbSession,
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=100),
    search: str | None = Query(None),
) -> dict:
    return await autumn_source_service.list_admin(
        db,
        page=page,
        page_size=page_size,
        search=search,
    )


# ---------------------------------------------------------------------------
# Create / update / delete
# ---------------------------------------------------------------------------


@router.post("", status_code=status.HTTP_201_CREATED)
async def admin_create_autumn_source(
    _admin: CurrentAdmin,
    db: DbSession,
    company: Annotated[str, Body(embed=True)],
    url: Annotated[str, Body(embed=True)],
    job_category: Annotated[str | None, Body(embed=True)] = None,
) -> dict:
    payload = AutumnSourceCreatePayload(
        company=company,
        url=url,
        job_category=job_category,
    )
    item = await autumn_source_service.create_item(db, payload=payload)
    return item.model_dump(mode="json")


@router.put("/{item_id}")
async def admin_update_autumn_source(
    _admin: CurrentAdmin,
    db: DbSession,
    item_id: str,
    company: Annotated[str | None, Body(embed=True)] = None,
    url: Annotated[str | None, Body(embed=True)] = None,
    job_category: Annotated[str | None, Body(embed=True)] = None,
) -> dict:
    """Patch-style update. All fields optional."""
    payload = AutumnSourceUpdatePayload(
        company=company,
        url=url,
        job_category=job_category,
    )
    item = await autumn_source_service.update(db, item_id=item_id, payload=payload)
    return item.model_dump(mode="json")


@router.delete("/{item_id}")
async def admin_delete_autumn_source(
    _admin: CurrentAdmin,
    db: DbSession,
    item_id: str,
) -> dict:
    await autumn_source_service.delete_permanent(db, item_id=item_id)
    return {"message": "item deleted permanently"}


# ---------------------------------------------------------------------------
# Blacklist
# ---------------------------------------------------------------------------


@router.get("/blacklist")
async def admin_list_blacklist(
    _admin: CurrentAdmin,
    db: DbSession,
) -> dict:
    items = await autumn_source_service.list_blacklist(db)
    return {"items": [i.model_dump(mode="json") for i in items], "total": len(items)}


@router.post("/blacklist", status_code=status.HTTP_201_CREATED)
async def admin_add_blacklist(
    _admin: CurrentAdmin,
    db: DbSession,
    crawl_source: Annotated[str, Body(embed=True)],
    reason: Annotated[str | None, Body(embed=True)] = None,
) -> dict:
    payload = AutumnSourceBlacklistCreatePayload(
        crawl_source=crawl_source, reason=reason
    )
    item = await autumn_source_service.add_blacklist(db, payload=payload)
    return item.model_dump(mode="json")


@router.delete("/blacklist/{blacklist_id}")
async def admin_remove_blacklist(
    _admin: CurrentAdmin,
    db: DbSession,
    blacklist_id: str,
) -> dict:
    await autumn_source_service.remove_blacklist(db, blacklist_id=blacklist_id)
    return {"message": "blacklist entry removed"}
