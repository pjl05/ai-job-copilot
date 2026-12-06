"""Service layer for persisted job recommendation records.

V2 module 9 / task 9-5. Owns all read/upsert/delete logic for the
``JobRecommendationRecord`` table so the route stays thin.

The "one row per user" invariant is enforced both at the DB layer
(unique index on ``user_id``) and at this service layer (we
``SELECT ... FOR UPDATE`` before insert-or-update to dodge the
SQLAlchemy IntegrityError race when two saves arrive concurrently).
"""
from __future__ import annotations

import logging

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import NotFoundError
from app.models import JobRecommendationRecord

log = logging.getLogger(__name__)


async def get_record_for_user(
    db: AsyncSession, *, user_id: str
) -> JobRecommendationRecord:
    """Return the user's current job recommendation record.

    Raises ``NotFoundError`` (HTTP 404) if the user has never run
    an analysis. Callers map that to the "no cached result" UX
    (which then either shows the form or stays on the previous
    client-side cache — see JobRecommendationPage for the policy).
    """
    row = await db.scalar(
        select(JobRecommendationRecord).where(
            JobRecommendationRecord.user_id == user_id
        )
    )
    if row is None:
        raise NotFoundError(
            "No cached job recommendation for this user",
            code="job_recommendation_not_found",
        )
    return row


async def upsert_record(
    db: AsyncSession,
    *,
    user_id: str,
    resume_id: str | None,
    result: dict,
) -> JobRecommendationRecord:
    """Create-or-update the user's single recommendation record.

    We do a SELECT-then-INSERT/UPDATE rather than an ``INSERT ...
    ON DUPLICATE KEY UPDATE`` because:

      1. SQLAlchemy 2.0 async doesn't have a one-liner for MySQL
         upsert that's both portable and easy to read.
      2. We want ORM-level events (e.g. ``updated_at``) to fire
         naturally.

    The ``SELECT ... FOR UPDATE`` serializes concurrent writers
    within a transaction so two parallel ``save`` calls don't
    race on the unique index.
    """
    existing = await db.scalar(
        select(JobRecommendationRecord)
        .where(JobRecommendationRecord.user_id == user_id)
        .with_for_update()
    )
    if existing is None:
        # ID generation: keep it consistent with other tables —
        # we generate a 32-char id here rather than auto-increment.
        import secrets
        row = JobRecommendationRecord(
            id=secrets.token_hex(16),
            user_id=user_id,
            resume_id=resume_id,
            result_json=result,
        )
        db.add(row)
        log.info(
            "job_recommendation_record_created",
            extra={"user_id": user_id, "resume_id": resume_id},
        )
    else:
        existing.resume_id = resume_id
        existing.result_json = result
        row = existing
        log.info(
            "job_recommendation_record_updated",
            extra={"user_id": user_id, "resume_id": resume_id},
        )
    await db.commit()
    await db.refresh(row)
    return row


async def delete_record(db: AsyncSession, *, user_id: str) -> None:
    """Drop the user's record. Idempotent: a no-op if none exists.

    Used by the frontend when the user explicitly chooses to
    "重新分析" — clearing the row first forces the next page load
    to fall back to the form, even if the localStorage cache is
    stale.
    """
    row = await db.scalar(
        select(JobRecommendationRecord).where(
            JobRecommendationRecord.user_id == user_id
        )
    )
    if row is None:
        return
    await db.delete(row)
    await db.commit()
    log.info("job_recommendation_record_deleted", extra={"user_id": user_id})