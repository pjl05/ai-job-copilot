"""Job recommendation endpoints.

V2 module 9:
  * task 9-4: POST /api/v1/job-recommendations runs LLM analysis
  * task 9-5: GET/PUT/DELETE under the same prefix persist + retrieve
    the latest result so the page can reopen directly to the
    "已分析" view.

The LLM response is run through ``JobRecommendation.model_validate``
per item and ``JobRecommendationResponse.model_validate`` for the
wrapper. Bad items are filtered out (with a warning log) so the
user still gets a usable response; only a top-level structural
failure surfaces as ``recommendation_invalid`` (HTTP 422).
"""
from __future__ import annotations

import logging
from typing import Any

from fastapi import APIRouter, Response, status
from pydantic import ValidationError as PydanticValidationError

from app.core.deps import CurrentUser, DbSession
from app.core.exceptions import JobRecommendationValidationError, NotFoundError
from app.models import Resume
from app.schemas.job_recommendation import (
    JobRecommendation,
    JobRecommendationRequest,
    JobRecommendationResponse,
    ReasoningNode,
)
from app.services import resume_service, job_recommendation_service
from app.llm.chains.job_recommender import (
    JobRecommendationLLMError,
    recommend_jobs,
    get_job_recommendation_summary,
)

router = APIRouter(tags=["job-recommendations"])
log = logging.getLogger(__name__)

# `recommend_jobs` returns at most this many jobs; if the LLM
# generates fewer we still try to use them. If the LLM generates more
# we trim to this — keeps the UI predictable.
MAX_JOBS = 6


@router.post(
    "/job-recommendations",
    response_model=JobRecommendationResponse,
    status_code=status.HTTP_200_OK,
)
async def analyze_job_recommendations(
    payload: JobRecommendationRequest,
    user: CurrentUser,
    db: DbSession,
) -> JobRecommendationResponse:
    """Analyze user background and recommend suitable job directions.

    On success, the response is also persisted as the user's
    *current* record (one row per user — subsequent calls overwrite).
    The frontend's localStorage cache is the fast path; the DB row
    is the cross-device/cross-session source of truth.
    """
    resume = await resume_service.get_resume(
        db, resume_id=payload.resume_id, user_id=user.id
    )
    if resume is None:
        raise JobRecommendationValidationError("找不到你的简历记录，请先在首页上传简历")

    try:
        raw = await recommend_jobs(
            personal_info=payload.personal_info.model_dump(),
            education=payload.education.model_dump(),
            courses=payload.courses,
            skills=payload.skills,
            experiences=payload.experiences,
        )
    except JobRecommendationLLMError as e:
        # Explicit, user-facing error from the chain. Do NOT mask it
        # behind a generic "service unavailable" message — the user
        # needs to know whether it was a config issue, a model call
        # failure, or an unparseable response.
        log.warning("job_recommendation_llm_failed", error=str(e))
        raise JobRecommendationValidationError(str(e)) from e
    except Exception as e:
        log.exception("job_recommendation_llm_call_failed", error=str(e))
        raise JobRecommendationValidationError(
            "岗位推荐服务暂时不可用，请稍后重试"
        ) from e

    validated_jobs, dropped = _validate_jobs(raw.get("jobs", []))
    validated_path = _validate_reasoning_path(raw.get("reasoning_path", []))

    if not validated_jobs:
        log.warning(
            f"job_recommendation_all_jobs_filtered dropped={dropped} raw_len={len(raw.get('jobs', []))}"
        )
        raise JobRecommendationValidationError(
            "推荐结果未能解析，已为你保留推导路径作为参考"
        )

    summary = await get_job_recommendation_summary(validated_jobs)

    extra_msg = ""
    if dropped:
        log.warning(
            f"job_recommendation_some_jobs_filtered dropped={dropped} kept={len(validated_jobs)}"
        )
        extra_msg = f"（其中 {dropped} 条因字段不完整被过滤）"

    response = JobRecommendationResponse(
        jobs=validated_jobs,
        reasoning_path=validated_path,
        summary=(summary + extra_msg) if (summary and extra_msg) else summary,
    )

    # Persist as the user's "current" record. Failures here must NOT
    # take down the response — the caller still has a valid payload
    # to render, and the next page load will fall back to whatever
    # was on disk (or trigger a re-submit if you really care).
    try:
        await job_recommendation_service.upsert_record(
            db,
            user_id=user.id,
            resume_id=payload.resume_id,
            result=response.model_dump(),
        )
    except Exception as e:  # noqa: BLE001
        log.warning("job_recommendation_persist_failed", error=str(e))

    return response


@router.get(
    "/job-recommendations/me",
    response_model=JobRecommendationResponse,
)
async def get_my_job_recommendation(
    user: CurrentUser,
    db: DbSession,
) -> JobRecommendationResponse:
    """Return the user's most recent persisted analysis.

    Used by the frontend on /job-recommendation mount: if a record
    exists, we jump straight to the result view instead of forcing
    the user to re-submit the form.
    """
    row = await job_recommendation_service.get_record_for_user(db, user_id=user.id)
    # Re-validate the stored JSON so the frontend gets the same shape
    # whether the record was just written or fetched cold.
    try:
        return JobRecommendationResponse.model_validate(row.result_json)
    except PydanticValidationError as e:
        log.warning(
            "job_recommendation_record_corrupted",
            error=str(e),
            user_id=user.id,
        )
        raise NotFoundError(
            "Cached job recommendation is malformed; please re-run analysis",
            code="job_recommendation_corrupt",
        ) from e


@router.delete(
    "/job-recommendations/me",
    status_code=status.HTTP_204_NO_CONTENT,
)
async def delete_my_job_recommendation(
    user: CurrentUser,
    db: DbSession,
) -> Response:
    """Clear the user's cached record.

    Idempotent: returns 204 whether or not a record existed. The
    frontend calls this when the user explicitly chooses to
    "重新分析" so that the next page mount reliably falls back to
    the form (even if localStorage still holds a stale payload).
    """
    await job_recommendation_service.delete_record(db, user_id=user.id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


def _validate_jobs(raw_jobs: list[Any]) -> tuple[list[JobRecommendation], int]:
    """Validate each job through Pydantic. Drop the ones that fail.

    Returns (valid_jobs, dropped_count). We do *not* raise here —
    the route raises JobRecommendationValidationError if the result
    is empty so the caller gets a useful 422 instead of silent data
    loss.
    """
    valid: list[JobRecommendation] = []
    dropped = 0
    for raw in raw_jobs:
        try:
            valid.append(JobRecommendation.model_validate(raw))
        except PydanticValidationError as e:
            dropped += 1
            first = e.errors()[0] if e.errors() else {}
            log.warning(
                "job_recommendation_item_rejected: loc=%s msg=%s raw_type=%s",
                first.get("loc"),
                first.get("msg"),
                type(raw).__name__,
            )
        except Exception as e:
            dropped += 1
            log.warning(
                "job_recommendation_item_unexpected_error: error=%s raw_type=%s",
                e,
                type(raw).__name__,
            )
    return valid[:MAX_JOBS], dropped


def _validate_reasoning_path(raw_path: list[Any]) -> list[ReasoningNode]:
    valid: list[ReasoningNode] = []
    for raw in raw_path:
        try:
            valid.append(ReasoningNode.model_validate(raw))
        except PydanticValidationError:
            continue
    return valid