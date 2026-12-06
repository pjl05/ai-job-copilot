"""Service layer for persisted company-job recommendation records.

Mirrors ``job_recommendation_service``:
  - one row per user (unique index on user_id)
  - SELECT ... FOR UPDATE then INSERT/UPDATE for concurrent safety
  - JSON blob in ``result_json``; the route re-validates via the Pydantic
    schema on read
"""
from __future__ import annotations

import logging
import secrets

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import NotFoundError
from app.models import CompanyJobRecommendationRecord

log = logging.getLogger(__name__)


async def get_record_for_user(
    db: AsyncSession, *, user_id: str
) -> CompanyJobRecommendationRecord:
    row = await db.scalar(
        select(CompanyJobRecommendationRecord).where(
            CompanyJobRecommendationRecord.user_id == user_id
        )
    )
    if row is None:
        raise NotFoundError(
            "No cached company-job recommendation for this user",
            code="company_job_recommendation_not_found",
        )
    return row


async def upsert_record(
    db: AsyncSession,
    *,
    user_id: str,
    resume_id: str | None,
    job_recommendation_id: str | None,
    fingerprint: str,
    result: dict,
) -> CompanyJobRecommendationRecord:
    existing = await db.scalar(
        select(CompanyJobRecommendationRecord)
        .where(CompanyJobRecommendationRecord.user_id == user_id)
        .with_for_update()
    )
    if existing is None:
        row = CompanyJobRecommendationRecord(
            id=secrets.token_hex(16),
            user_id=user_id,
            resume_id=resume_id,
            job_recommendation_id=job_recommendation_id,
            fingerprint=fingerprint,
            result_json=result,
        )
        db.add(row)
        log.info("company_job_recommendation_record_created", extra={"user_id": user_id})
    else:
        existing.resume_id = resume_id
        existing.job_recommendation_id = job_recommendation_id
        existing.fingerprint = fingerprint
        existing.result_json = result
        row = existing
        log.info("company_job_recommendation_record_updated", extra={"user_id": user_id})
    await db.commit()
    await db.refresh(row)
    return row


async def delete_record(db: AsyncSession, *, user_id: str) -> None:
    row = await db.scalar(
        select(CompanyJobRecommendationRecord).where(
            CompanyJobRecommendationRecord.user_id == user_id
        )
    )
    if row is None:
        return
    await db.delete(row)
    await db.commit()
    log.info("company_job_recommendation_record_deleted", extra={"user_id": user_id})
