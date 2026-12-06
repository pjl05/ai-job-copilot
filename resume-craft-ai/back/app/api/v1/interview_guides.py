"""Interview guide routes — V2 module 8 / task 8-3 + 8-4.

Async create + status read pattern:

  POST /api/v1/interview-guides
    body: {job_matching_id?, company_name?}
    -> 201 {id, status: "PENDING"}
    BackgroundTasks runs the LLM and flips status -> GENERATING -> DONE/FAILED

  GET /api/v1/interview-guides/{id}
    -> 200 InterviewGuideRead (including content_markdown when DONE)

  GET /api/v1/interview-guides
    -> 200 InterviewGuideListResponse (history list, lightweight rows)

  DELETE /api/v1/interview-guides/{id}
    -> 204 No Content
    Ownership enforced via service-level user_id check (404 for both
    missing and not-yours, same posture as the other endpoints).

Cross-user access returns 404 (existence not leaked).
"""
from __future__ import annotations

from fastapi import APIRouter, BackgroundTasks, Request, status
from sqlalchemy import func, select

from app.core.deps import CurrentUser, DbSession
from app.core.exceptions import NotFoundError
from app.core.http import request_meta
from app.db.session import AsyncSessionLocal
from app.models import InterviewGuide, OperationType
from app.schemas.interview_guide import (
    CreateInterviewGuideRequest,
    InterviewGuideCreateResponse,
    InterviewGuideListResponse,
    InterviewGuideRead,
    InterviewGuideSummary,
)
from app.services import interview_guide_service
from app.services.operation_log_service import log_operation_independent

router = APIRouter(tags=["interview-guides"])


@router.post(
    "/interview-guides",
    response_model=InterviewGuideCreateResponse,
    status_code=status.HTTP_201_CREATED,
)
async def create_interview_guide(
    payload: CreateInterviewGuideRequest,
    user: CurrentUser,
    db: DbSession,
    background_tasks: BackgroundTasks,
    request: Request,
) -> InterviewGuideCreateResponse:
    """Kick off async generation of an interview guide.

    Inserts a PENDING row synchronously, returns its id immediately,
    and lets a BackgroundTask drive the LLM call + status flips.
    """
    guide = await interview_guide_service.create_pending_guide(
        db,
        user_id=user.id,
        job_matching_id=payload.job_matching_id,
        company_name=payload.company_name,
    )
    background_tasks.add_task(
        interview_guide_service.run_generation,
        AsyncSessionLocal,
        guide_id=guide.id,
    )
    ip, ua, path = request_meta(request)
    await log_operation_independent(
        AsyncSessionLocal,
        user_id=user.id,
        operation_type=OperationType.INTERVIEW_GUIDE,
        detail=f"guide_id={guide.id}",
        ip_address=ip,
        user_agent=ua,
        path=path,
    )
    return InterviewGuideCreateResponse(id=guide.id, status=guide.status)


@router.get(
    "/interview-guides",
    response_model=InterviewGuideListResponse,
)
async def list_interview_guides(
    user: CurrentUser,
    db: DbSession,
) -> InterviewGuideListResponse:
    """List the current user's interview guides, newest first.

    The ``user_id`` filter is enforced at the SQL level — we never
    query other users' rows in the first place. There is no need
    for a cross-user 404 here because the WHERE clause already
    excludes them.

    Note: must be declared BEFORE the ``/{guide_id}`` route so
    FastAPI doesn't treat "list" as a guide id.
    """
    total = await db.scalar(
        select(func.count(InterviewGuide.id)).where(InterviewGuide.user_id == user.id)
    ) or 0
    rows = await db.scalars(
        select(InterviewGuide)
        .where(InterviewGuide.user_id == user.id)
        .order_by(InterviewGuide.created_at.desc())
    )
    items = [InterviewGuideSummary.model_validate(r) for r in rows.all()]
    return InterviewGuideListResponse(items=items, total=int(total))


@router.get(
    "/interview-guides/{guide_id}",
    response_model=InterviewGuideRead,
)
async def get_interview_guide(
    guide_id: str,
    user: CurrentUser,
    db: DbSession,
) -> InterviewGuideRead:
    """Fetch a guide by id. 404 for missing OR not-yours."""
    guide = await db.get(InterviewGuide, guide_id)
    if guide is None or guide.user_id != user.id:
        raise NotFoundError(
            f"Interview guide {guide_id} not found",
            code="interview_guide_not_found",
        )
    return InterviewGuideRead.model_validate(guide)


@router.delete(
    "/interview-guides/{guide_id}",
    status_code=status.HTTP_204_NO_CONTENT,
)
async def delete_interview_guide(
    guide_id: str,
    user: CurrentUser,
    db: DbSession,
) -> None:
    """Delete a guide owned by the current user.

    V2 module 9 (refactor): the dashboard's history list now lets
    the user clean up old guides. Ownership is enforced by checking
    ``user_id`` directly on the row — a not-yours id surfaces as 404
    (intentionally indistinguishable from a missing id, to avoid
    leaking existence, P0-2 posture).
    """
    guide = await db.get(InterviewGuide, guide_id)
    if guide is None or guide.user_id != user.id:
        raise NotFoundError(
            f"Interview guide {guide_id} not found",
            code="interview_guide_not_found",
        )
    await db.delete(guide)
    await db.commit()