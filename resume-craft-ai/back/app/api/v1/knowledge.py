"""Knowledge base endpoints."""
from __future__ import annotations

from fastapi import APIRouter, Query, status
from sqlalchemy import func, select

from app.core.deps import CurrentUser, DbSession
from app.core.exceptions import ForbiddenError, NotFoundError
from app.models import KnowledgeEntrySource
from app.schemas.knowledge_entry import (
    ConflictResolution,
    KnowledgeEntryCreate,
    KnowledgeEntryCreateResult,
    KnowledgeEntryRead,
    KnowledgeEntryUpdate,
    KnowledgeLayoutUpdate,
    KnowledgeOverview,
)
from app.schemas.knowledge_node import (
    KnowledgeNodeCreate,
    KnowledgeNodeDetail,
    KnowledgeNodeRead,
    KnowledgeNodeUpdate,
    KnowledgeNodesGrouped,
    KnowledgeSyncResult,
)
from app.schemas.resume_section import FocusPointRead
from app.services import knowledge_entry_service, knowledge_node_service

router = APIRouter(tags=["knowledge"])


@router.get("/knowledge/overview", response_model=KnowledgeOverview)
async def get_knowledge_overview(db: DbSession, user: CurrentUser):
    """Canonical entries plus unresolved duplicate candidates."""
    return await knowledge_entry_service.list_overview(db, user_id=user.id)


@router.get("/knowledge/attention")
async def get_knowledge_attention(db: DbSession, user: CurrentUser):
    """Small badge payload used by the resume library."""
    from app.services import user_profile_source_service

    overview = await knowledge_entry_service.list_overview(db, user_id=user.id)
    profile = await user_profile_source_service.serialize_for_user(db, user_id=user.id)
    missing = list(profile.incomplete_sections)
    if not profile.avatar_url:
        missing.append("avatar")
    return {
        "missing_profile_sections": missing,
        "pending_conflict_count": overview["pending_conflict_count"],
        "conflict_resume_ids": sorted({
            item["source_resume_id"] for item in overview["conflicts"]
            if item.get("source_resume_id")
        }),
        "needs_attention": bool(missing or overview["pending_conflict_count"]),
    }


@router.post("/knowledge/entries", response_model=KnowledgeEntryCreateResult)
async def create_knowledge_entry(
    payload: KnowledgeEntryCreate, db: DbSession, user: CurrentUser
):
    status_value, item = await knowledge_entry_service.ingest_candidate(
        db, user_id=user.id, category=payload.category, label="",
        content=payload.content, source_type="manual",
    )
    await db.commit()
    overview = await knowledge_entry_service.list_overview(db, user_id=user.id)
    if status_value == "conflict":
        conflict = next((c for c in overview["conflicts"] if c["id"] == item.id), None)
        return {"status": "conflict", "conflict": conflict}
    entry = next((e for e in overview["entries"] if e.id == item.id), item)
    return {"status": status_value, "entry": entry}


@router.patch("/knowledge/entries/{entry_id}", response_model=KnowledgeEntryRead)
async def patch_knowledge_entry(
    entry_id: str, payload: KnowledgeEntryUpdate, db: DbSession, user: CurrentUser
):
    entry = await knowledge_entry_service.update_entry(
        db, user_id=user.id, entry_id=entry_id, content=payload.content
    )
    entry.source_count = await db.scalar(
        select(func.count()).select_from(KnowledgeEntrySource).where(
            KnowledgeEntrySource.entry_id == entry.id
        )
    ) or 0
    return entry


@router.delete("/knowledge/entries/{entry_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_knowledge_entry(entry_id: str, db: DbSession, user: CurrentUser):
    """Delete one user-confirmed experience or skill entry."""
    await knowledge_entry_service.delete_entry(
        db, user_id=user.id, entry_id=entry_id
    )
    return None


@router.patch("/knowledge/layout", status_code=status.HTTP_204_NO_CONTENT)
async def patch_knowledge_layout(
    payload: KnowledgeLayoutUpdate, db: DbSession, user: CurrentUser
):
    await knowledge_entry_service.update_layout(db, user_id=user.id, items=payload.items)
    return None


@router.post("/knowledge/conflicts/{conflict_id}/resolve", response_model=KnowledgeEntryRead)
async def resolve_knowledge_conflict(
    conflict_id: str, payload: ConflictResolution, db: DbSession, user: CurrentUser
):
    entry = await knowledge_entry_service.resolve_conflict(
        db, user_id=user.id, conflict_id=conflict_id, action=payload.action
    )
    overview = await knowledge_entry_service.list_overview(db, user_id=user.id)
    return next((e for e in overview["entries"] if e.id == entry.id), entry)


@router.get("/knowledge/nodes", response_model=KnowledgeNodesGrouped)
async def list_knowledge_nodes(
    db: DbSession,
    user: CurrentUser,
    category: str | None = Query(default=None, description="按大类筛选"),
):
    """查当前用户全部知识节点（按 category 聚合 + 按 source_resume 聚合）。"""
    grouped = await knowledge_node_service.list_nodes_grouped(db, user_id=user.id)

    # 可选 category 筛选（仅过滤 by_category，by_resume 仍返回全量供外圈展示）
    if category:
        grouped["by_category"] = {
            k: v for k, v in grouped["by_category"].items() if k == category
        }
    return grouped


@router.post(
    "/knowledge/nodes",
    response_model=KnowledgeNodeRead,
    status_code=status.HTTP_201_CREATED,
)
async def create_knowledge_node(
    db: DbSession,
    user: CurrentUser,
    payload: KnowledgeNodeCreate,
):
    """手动补充知识库节点。"""
    node = await knowledge_node_service.create_manual_node(
        db, user_id=user.id, payload=payload
    )
    return node


@router.patch("/knowledge/nodes/{node_id}", response_model=KnowledgeNodeRead)
async def update_knowledge_node(
    db: DbSession,
    user: CurrentUser,
    node_id: str,
    payload: KnowledgeNodeUpdate,
):
    """编辑手动节点（仅 source=manual 可改）。"""
    node = await knowledge_node_service.update_manual_node(
        db, node_id=node_id, user_id=user.id, payload=payload
    )
    if node is None:
        # 不存在 or resume 来源只读
        existing = await knowledge_node_service.get_node_detail(
            db, node_id=node_id, user_id=user.id
        )
        if existing is None:
            raise NotFoundError("knowledge node not found")
        raise ForbiddenError("resume-sourced nodes are read-only")
    return node


@router.delete("/knowledge/nodes/{node_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_knowledge_node(
    db: DbSession,
    user: CurrentUser,
    node_id: str,
):
    """删除节点（resume 来源也允许删，物理删）。"""
    ok = await knowledge_node_service.delete_node(db, node_id=node_id, user_id=user.id)
    if not ok:
        raise NotFoundError("knowledge node not found")
    return None


@router.get("/knowledge/nodes/{node_id}/details", response_model=KnowledgeNodeDetail)
async def get_knowledge_node_details(
    db: DbSession,
    user: CurrentUser,
    node_id: str,
):
    """节点详情：resume 来源附带关联的 focus_points；manual 来源只返 content。"""
    node = await knowledge_node_service.get_node_detail(
        db, node_id=node_id, user_id=user.id
    )
    if node is None:
        raise NotFoundError("knowledge node not found")

    focus_points = await knowledge_node_service.load_focus_points_for_node(
        db, node=node
    )

    # 取来源简历名（若有）
    source_resume_name = None
    if node.source_resume_id:
        from app.models import Resume

        resume = await db.get(Resume, node.source_resume_id)
        if resume is not None:
            base = (resume.file_key or "").rsplit("/", 1)[-1]
            if "." in base:
                base = base.rsplit(".", 1)[0]
            source_resume_name = base or f"简历 {resume.id[-6:]}"

    return KnowledgeNodeDetail(
        id=node.id,
        source=node.source.value if hasattr(node.source, "value") else str(node.source),
        source_resume_id=node.source_resume_id,
        source_section_id=node.source_section_id,
        category=node.category,
        label=node.label,
        content=node.content,
        created_at=node.created_at,
        updated_at=node.updated_at,
        focus_points=[FocusPointRead.model_validate(fp) for fp in focus_points],
        source_resume_name=source_resume_name,
    )


@router.post(
    "/knowledge/resumes/{resume_id}/sync",
    response_model=KnowledgeSyncResult,
)
async def sync_resume_knowledge(
    db: DbSession,
    user: CurrentUser,
    resume_id: str,
):
    """手动触发某简历同步到知识库（管理/调试用，正常流程自动触发）。"""
    from app.models import Resume

    resume = await db.get(Resume, resume_id)
    if resume is None or resume.user_id != user.id:
        raise NotFoundError("resume not found")

    inserted = await knowledge_node_service.sync_resume_to_knowledge(
        db, resume_id=resume_id
    )
    return KnowledgeSyncResult(resume_id=resume_id, inserted=inserted)
