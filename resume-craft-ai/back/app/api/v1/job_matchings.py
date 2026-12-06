"""Job matching endpoints."""
from __future__ import annotations

from fastapi import APIRouter, HTTPException, Request, status

from app.core.deps import CurrentUser, DbSession
from app.core.http import request_meta
from app.db.session import AsyncSessionLocal
from app.models import OperationType, Resume, JobMatching
from app.schemas.job_matching import (
    CreateJobMatchingRequest,
    JobMatchingRead,
    JobMatchingListResponse,
)
from app.services import job_service, resume_service
from app.services.operation_log_service import log_operation_independent

router = APIRouter(tags=["job-matchings"])


@router.post(
    "/job-matchings",
    response_model=JobMatchingRead,
    status_code=status.HTTP_201_CREATED,
)
async def create_job_matching(
    payload: CreateJobMatchingRequest,
    user: CurrentUser,
    db: DbSession,
    request: Request,
) -> JobMatchingRead:
    """Create a new job matching record and start analysis.

    Phase C（区域编辑与匹配模式）：图片与文本二选一。
      - 图片模式：job_image_key / job_image_keys 提供，走 OCR 抽取 job_content。
      - 文本模式：jd_text 提供，直接写入 job_content，跳过 OCR。
    二者至少一项，否则 400。
    """
    has_image = bool(payload.job_image_key) or bool(payload.job_image_keys)
    has_text = bool(payload.jd_text and payload.jd_text.strip())
    if not has_image and not has_text:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="job_image_key 与 jd_text 至少提供一项",
        )

    resume = await resume_service.get_resume(
        db, resume_id=payload.resume_id, user_id=user.id
    )

    jm = await job_service.create_job_matching(
        db,
        user=user,
        resume=resume,
        resume_version_id=payload.resume_version_id,
        job_image_key=payload.job_image_key,
        job_image_keys=payload.job_image_keys,
        jd_text=payload.jd_text,
        company_name=payload.company_name,
        position_title=payload.position_title,
        page_preference=payload.page_preference,
    )

    await job_service.run_job_analysis(db, job_matching_id=jm.id)
    await db.refresh(jm)

    ip, ua, path = request_meta(request)
    await log_operation_independent(
        AsyncSessionLocal,
        user_id=user.id,
        operation_type=OperationType.JOB_MATCHING,
        detail=f"job_matching_id={jm.id}",
        ip_address=ip,
        user_agent=ua,
        path=path,
    )
    return JobMatchingRead.model_validate(jm)


@router.get("/job-matchings", response_model=JobMatchingListResponse)
async def list_job_matchings(
    user: CurrentUser,
    db: DbSession,
    resume_id: str | None = None,
) -> JobMatchingListResponse:
    """List all job matchings for the current user."""
    items = await job_service.list_job_matchings(
        db, user_id=user.id, resume_id=resume_id
    )
    return JobMatchingListResponse(
        items=[JobMatchingRead.model_validate(jm) for jm in items],
        total=len(items),
    )


@router.get("/job-matchings/{job_matching_id}", response_model=JobMatchingRead)
async def get_job_matching(
    job_matching_id: str,
    user: CurrentUser,
    db: DbSession,
) -> JobMatchingRead:
    """Get a specific job matching by ID.

    Ownership check is enforced inside `job_service.get_job_matching` via
    `WHERE user_id = current_user_id` — a non-owned (or non-existent) id
    returns None and is converted to 404 here, deliberately indistinguishable
    from a missing record (no 403, to avoid leaking that the id exists).
    """
    jm = await job_service.get_job_matching(
        db, job_matching_id=job_matching_id, user_id=user.id
    )
    if jm is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Job matching not found",
        )
    return JobMatchingRead.model_validate(jm)


@router.post(
    "/job-matchings/{job_matching_id}/analyze",
    response_model=JobMatchingRead,
)
async def reanalyze_job_matching(
    job_matching_id: str,
    user: CurrentUser,
    db: DbSession,
) -> JobMatchingRead:
    """Re-run analysis for an existing job matching.

    Same ownership check as GET /job-matchings/{id} — see note above.
    """
    jm = await job_service.get_job_matching(
        db, job_matching_id=job_matching_id, user_id=user.id
    )
    if jm is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Job matching not found",
        )

    await job_service.run_job_analysis(db, job_matching_id=jm.id)
    await db.refresh(jm)

    return JobMatchingRead.model_validate(jm)


@router.delete(
    "/job-matchings/{job_matching_id}",
    status_code=status.HTTP_204_NO_CONTENT,
)
async def delete_job_matching(
    job_matching_id: str,
    user: CurrentUser,
    db: DbSession,
) -> None:
    """Delete a job matching record.

    V2 module 6 / task 6-8: history list lets the user clean up records
    they no longer need. Ownership is enforced by
    ``job_service.delete_job_matching`` via ``WHERE user_id = current_user_id``
    — same indirection as the other endpoints (404 for both "not found" and
    "not yours", to avoid leaking that the id exists). Cascade-deletes
    related chat messages via the FK constraint set up in the model layer.

    We intentionally do NOT delete the OSS images here: storage cost is
    negligible and we want to keep the option to re-analyze from the same
    screenshots later.
    """
    deleted = await job_service.delete_job_matching(
        db, job_matching_id=job_matching_id, user_id=user.id
    )
    if not deleted:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Job matching not found",
        )
