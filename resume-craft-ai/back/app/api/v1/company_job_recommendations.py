"""Company-job recommendation endpoints.

Frontend flow:
  - POST /api/v1/company-job-recommendations
      payload: { resume_id, fingerprint?, mode? }
      - If a persisted record exists AND its fingerprint matches the
        one sent by the client AND mode != "force", return the cached
        payload (no LLM call).
      - Otherwise, fetch resume + (optional) job recommendation,
        build a profile, call DeepSeek, persist, return.
  - GET  /api/v1/company-job-recommendations/me
      Returns the user's cached record (404 if none).
  - DELETE /api/v1/company-job-recommendations/me
      Clears the cached record.
"""
from __future__ import annotations

import logging
from typing import Any

from fastapi import APIRouter, Response, status
from pydantic import ValidationError as PydanticValidationError
from sqlalchemy import select

from app.core.deps import CurrentUser, DbSession
from app.core.exceptions import NotFoundError, ValidationError
from app.models import JobRecommendationRecord, Resume
from app.schemas.company_job_recommendation import CompanyJobRecommendationResponse
from app.services import (
    resume_service,
    company_job_recommendation_service,
)
from app.llm.chains.company_recommender import recommend_companies

router = APIRouter(tags=["company-job-recommendations"])
log = logging.getLogger(__name__)


@router.post(
    "/company-job-recommendations",
    response_model=CompanyJobRecommendationResponse,
    status_code=status.HTTP_200_OK,
)
async def analyze_company_jobs(
    payload: dict,
    user: CurrentUser,
    db: DbSession,
) -> CompanyJobRecommendationResponse:
    """Generate or fetch cached Top-18 company recommendations."""
    resume_id = (payload or {}).get("resume_id", "")
    if not resume_id:
        raise ValidationError("resume_id 不能为空")

    client_fingerprint = (payload or {}).get("fingerprint", "") or ""
    mode = (payload or {}).get("mode", "auto")

    # 1) Try cache short-circuit.
    cached = None
    try:
        cached = await company_job_recommendation_service.get_record_for_user(
            db, user_id=user.id
        )
    except NotFoundError:
        cached = None

    if (
        cached is not None
        and mode != "force"
        and client_fingerprint
        and cached.fingerprint == client_fingerprint
    ):
        try:
            return CompanyJobRecommendationResponse.model_validate(cached.result_json)
        except PydanticValidationError:
            # Corrupt cache row → fall through to recompute.
            log.warning("company_job_recommendation_cache_corrupt", user_id=user.id)

    # 2) Verify the resume belongs to this user.
    resume = await resume_service.get_resume(
        db, resume_id=resume_id, user_id=user.id
    )
    if resume is None:
        raise NotFoundError("找不到你的简历记录，请先在首页上传简历")

    # 3) Pull the latest job recommendation (optional but improves ranking).
    rec = await _fetch_latest_job_recommendation(db, user_id=user.id)
    profile = _build_profile(resume, rec, client_fingerprint)

    # 4) Call the LLM.
    result = await recommend_companies(profile=profile)

    # 5) Persist (best-effort; never break the response).
    try:
        await company_job_recommendation_service.upsert_record(
            db,
            user_id=user.id,
            resume_id=resume_id,
            job_recommendation_id=getattr(rec, "id", None) if rec else None,
            fingerprint=result.get("fingerprint", client_fingerprint),
            result=result,
        )
    except Exception as e:  # noqa: BLE001
        log.warning("company_job_recommendation_persist_failed", error=str(e))

    return CompanyJobRecommendationResponse.model_validate(result)


@router.get(
    "/company-job-recommendations/me",
    response_model=CompanyJobRecommendationResponse,
)
async def get_my_company_job_recommendation(
    user: CurrentUser,
    db: DbSession,
) -> CompanyJobRecommendationResponse:
    row = await company_job_recommendation_service.get_record_for_user(
        db, user_id=user.id
    )
    try:
        return CompanyJobRecommendationResponse.model_validate(row.result_json)
    except PydanticValidationError as e:
        log.warning("company_job_recommendation_record_corrupted", error=str(e))
        raise NotFoundError(
            "Cached company-job recommendation is malformed; please re-run analysis",
            code="company_job_recommendation_corrupt",
        ) from e


@router.delete(
    "/company-job-recommendations/me",
    status_code=status.HTTP_204_NO_CONTENT,
)
async def delete_my_company_job_recommendation(
    user: CurrentUser,
    db: DbSession,
) -> Response:
    await company_job_recommendation_service.delete_record(db, user_id=user.id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


# ---------------------------------------------------------------------------


async def _fetch_latest_job_recommendation(
    db: AsyncSession, *, user_id: str
) -> JobRecommendationRecord | None:
    row = await db.scalar(
        select(JobRecommendationRecord).where(
            JobRecommendationRecord.user_id == user_id
        )
    )
    return row


def _build_profile(
    resume: Resume,
    rec: JobRecommendationRecord | None,
    fingerprint: str,
) -> dict:
    parsed = (resume.parsed_json or {}) if hasattr(resume, "parsed_json") else {}
    parsed_dict: dict[str, Any] = parsed if isinstance(parsed, dict) else {}

    basic = parsed_dict.get("basic_info") or {}
    education_list = parsed_dict.get("education") or []
    edu = education_list[0] if isinstance(education_list, list) and education_list else {}

    top_skills: list[str] = []
    for s in (parsed_dict.get("skills") or [])[:12]:
        if isinstance(s, dict) and s.get("name"):
            top_skills.append(str(s["name"]))
        elif isinstance(s, str):
            top_skills.append(s)

    project_hints: list[str] = []
    for p in (parsed_dict.get("projects") or [])[:5]:
        if isinstance(p, dict):
            if p.get("name"):
                project_hints.append(str(p["name"]))
            if p.get("description"):
                project_hints.append(str(p["description"])[:60])

    recommended_roles: list[str] = []
    if rec and isinstance(rec.result_json, dict):
        for job in (rec.result_json.get("jobs") or []):
            if isinstance(job, dict) and job.get("name"):
                recommended_roles.append(str(job["name"]))
            if len(recommended_roles) >= 6:
                break

    return {
        "fingerprint": fingerprint,
        "resume_id": getattr(resume, "id", ""),
        "education": str(edu.get("school", "")) if isinstance(edu, dict) else "",
        "major": str(edu.get("major", "")) if isinstance(edu, dict) else "",
        "degree": str(edu.get("degree", "")) if isinstance(edu, dict) else "",
        "top_skills": top_skills,
        "project_hints": project_hints,
        "recommended_roles": recommended_roles,
    }
