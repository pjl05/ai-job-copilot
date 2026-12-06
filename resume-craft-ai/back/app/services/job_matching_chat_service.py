"""Read-only matching pipeline message helpers.

The matching result area stores stage messages in JobMatchingChatMessage,
but no longer exposes a user/AI conversation endpoint.
"""
from __future__ import annotations

import json
import secrets
import string

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.core.exceptions import NotFoundError
from app.models import JobMatching, JobMatchingChatMessage

_ALPHABET = string.ascii_lowercase + string.digits


def _new_id(prefix: str) -> str:
    return f"{prefix}_" + "".join(secrets.choice(_ALPHABET) for _ in range(20))


def _sse(event: str, data: dict) -> str:
    """Format one server-sent event used by the matching pipeline."""
    return f"event: {event}\ndata: {json.dumps(data, ensure_ascii=False)}\n\n"


async def _get_owned_job_matching(
    db: AsyncSession,
    *,
    job_matching_id: str,
    current_user_id: str,
) -> JobMatching:
    """Fetch a JobMatching with its Resume eagerly loaded and enforce ownership.

    Returns the JobMatching if it exists and belongs to current_user_id.
    Raises NotFoundError (404) otherwise — never 403, to avoid leaking
    the existence of other users' job_matching IDs.
    """
    stmt = (
        select(JobMatching)
        .where(JobMatching.id == job_matching_id)
        .options(selectinload(JobMatching.resume))
    )
    jm = (await db.scalars(stmt)).one_or_none()
    if jm is None or jm.user_id != current_user_id:
        raise NotFoundError(f"Job matching {job_matching_id} not found")
    return jm


async def get_messages(
    db: AsyncSession,
    *,
    job_matching_id: str,
    current_user_id: str,
) -> list[JobMatchingChatMessage]:
    """Return all matching pipeline messages, oldest first.

    Raises NotFoundError if the job_matching doesn't exist or doesn't
    belong to current_user_id.
    """
    await _get_owned_job_matching(
        db,
        job_matching_id=job_matching_id,
        current_user_id=current_user_id,
    )
    rows = await db.scalars(
        select(JobMatchingChatMessage)
        .where(JobMatchingChatMessage.job_matching_id == job_matching_id)
        .order_by(JobMatchingChatMessage.created_at.asc())
    )
    return list(rows)
