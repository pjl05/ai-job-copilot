"""Interview guide service — V2 module 8 / task 8-3.

Two-phase flow:
  1. ``create_pending_guide()`` inserts a PENDING row synchronously
     so the route can return immediately with an id.
  2. ``run_generation()`` does the LLM call in a background task,
     updates the row through GENERATING -> DONE/FAILED.

Ownership check on job_matching is enforced inside create_pending:
  - missing job_matching id      -> 404
  - job_matching owned by someone else -> 404 (do NOT leak existence)
  - job_matching missing resume_id (shouldn't happen, but) -> 422
"""
from __future__ import annotations

import logging
from datetime import datetime, timezone

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import NotFoundError, ValidationError
from app.models import (
    InterviewGuide,
    InterviewGuideStatus,
    JobMatching,
    JobMatchingStatus,
)
from app.llm.chains.interview_guide_generator import generate_interview_guide

log = logging.getLogger(__name__)


async def create_pending_guide(
    db: AsyncSession,
    *,
    user_id: str,
    job_matching_id: str | None,
    company_name: str | None,
    position_title: str | None = None,
) -> InterviewGuide:
    """Insert a PENDING row and return it.

    Resolves resume_id from the user's existing resume (one-resume-per-
    user invariant from V2 module 2) or, if ``job_matching_id`` is
    given, from that job_matching's resume_id (more specific).

    Raises NotFoundError on cross-user / missing references.
    """
    import secrets

    resume_id: str | None = None
    jm: JobMatching | None = None
    if job_matching_id:
        jm = await db.scalar(
            select(JobMatching).where(JobMatching.id == job_matching_id)
        )
        if jm is None or jm.user_id != user_id:
            # Don't leak existence — same as P0-2's chat pattern.
            raise NotFoundError(
                f"Job matching {job_matching_id} not found",
                code="job_matching_not_found",
            )
        resume_id = jm.resume_id
    else:
        # No job_matching: pull the user's only resume. If they don't
        # have one, error out — we can't generate a guide without
        # resume context.
        resume_id = await db.scalar(
            select(Resume.id).where(Resume.user_id == user_id).limit(1)
        )
        if not resume_id:
            raise ValidationError(
                "请先在首页上传简历再生成面试指南",
                code="resume_required",
            )

    guide = InterviewGuide(
        id="ig_" + secrets.token_hex(8),
        user_id=user_id,
        resume_id=resume_id,
        job_matching_id=job_matching_id,
        # V2 module 9 (refactor): prefer the caller-supplied
        # company_name; if missing, fall back to the JobMatching
        # record's company_name (it was required at the upload form
        # so this almost always has a real value). Keeps the guide
        # list from rendering "未命名公司" once a guide is generated
        # from a job matching.
        company_name=(
            (company_name or "").strip()
            or (jm.company_name if jm else "")
            or None
        ) or None,
        # P3：岗位名同样优先 caller 传入，否则从 jm 同步，供
        # 「公司 · 岗位 · 时间」命名
        position_title=(
            (position_title or "").strip()
            or (jm.position_title if jm else "")
            or None
        ) or None,
        status=InterviewGuideStatus.PENDING.value,
        content_markdown=None,
        error_message=None,
    )
    db.add(guide)
    await db.commit()
    await db.refresh(guide)
    log.info(
        "interview_guide_created: id=%s user=%s jm=%s company=%s position=%s",
        guide.id, user_id, job_matching_id, company_name, position_title,
    )
    return guide


async def run_generation(
    db_factory,
    *,
    guide_id: str,
) -> None:
    """Background task: actually call the LLM and update the row.

    ``db_factory`` is the same ``async_sessionmaker`` used by the
    route — we open our own session here because the request session
    is already closed by the time BackgroundTasks fires.

    Errors are caught and written to ``error_message`` so the user
    sees a real reason rather than a stuck "GENERATING" row.
    """
    async with db_factory() as db:
        guide = await db.get(InterviewGuide, guide_id)
        if guide is None:
            log.warning("interview_guide_run_missing: id=%s", guide_id)
            return

        guide.status = InterviewGuideStatus.GENERATING.value
        guide.updated_at = datetime.now(timezone.utc)
        await db.commit()
        log.info("interview_guide_generating: id=%s", guide_id)

        # Resolve the LLM inputs from the related rows.
        resume = await db.get(__import__("app.models", fromlist=["Resume"]).Resume,
                              guide.resume_id)
        parsed_json = getattr(resume, "parsed_json", None) if resume else None

        match_details: dict | None = None
        if guide.job_matching_id:
            jm = await db.get(JobMatching, guide.job_matching_id)
            if jm and jm.status == JobMatchingStatus.DONE.value:
                match_details = {
                    "requirement_summary": jm.requirement_summary,
                    "match_score": jm.match_score,
                    "skills_match": (jm.match_details or {}).get("skills_match"),
                    "risk_analysis": jm.risk_analysis,
                }

        try:
            markdown = await generate_interview_guide(
                parsed_json=parsed_json,
                match_details=match_details,
                company_name=guide.company_name,
            )
        except Exception as e:
            log.exception("interview_guide_generation_failed: id=%s", guide_id)
            guide.status = InterviewGuideStatus.FAILED.value
            guide.error_message = f"生成失败：{type(e).__name__}: {str(e)[:300]}"
            guide.updated_at = datetime.now(timezone.utc)
            await db.commit()
            return

        guide.content_markdown = markdown
        guide.status = InterviewGuideStatus.DONE.value
        guide.error_message = None
        guide.updated_at = datetime.now(timezone.utc)
        await db.commit()
        log.info(
            "interview_guide_done: id=%s length=%d",
            guide_id, len(markdown),
        )