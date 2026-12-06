"""Read-only job-matching pipeline message route.

Stage messages remain queryable so the result panel can rebuild analysis,
resume, guide, and application-pack cards. User conversation routes were removed.
"""
from __future__ import annotations

from fastapi import APIRouter

from app.core.deps import CurrentUser, DbSession
from app.schemas.job_matching import JobMatchingChatMessageRead
from app.services import job_matching_chat_service

router = APIRouter(tags=["job-matching-chat"])


@router.get(
    "/job-matchings/{job_matching_id}/messages",
    response_model=list[JobMatchingChatMessageRead],
)
async def list_job_matching_messages(
    job_matching_id: str,
    user: CurrentUser,
    db: DbSession,
) -> list[JobMatchingChatMessageRead]:
    """List all pipeline messages for a job matching, oldest first.

    Ownership is enforced inside the service layer
    (``_get_owned_job_matching``): a non-existent id AND an id that
    belongs to another user both raise NotFoundError (HTTP 404), so
    the two cases are indistinguishable to the caller.
    """
    rows = await job_matching_chat_service.get_messages(
        db,
        job_matching_id=job_matching_id,
        current_user_id=user.id,
    )
    return [JobMatchingChatMessageRead.model_validate(m) for m in rows]
