"""Dev-only endpoints for testing the resume paragraph extractor.

DEBUG-ONLY: only registered when ``settings.debug and not settings.is_production``.
Returns 404 in production (mirrors ``health.py /dev/quota/reset`` posture).

Usage:
  POST /api/v1/dev/test/extract-paragraphs               (multipart file upload)
  POST /api/v1/dev/test/extract-paragraphs-by-resume/{resume_id}  (auth required)

Both call the same ``_extract_paragraphs`` / ``_get_resume_paragraphs`` used
by the RESUME_GENERATE pipeline so the test exercises the production code
path verbatim.
"""
from __future__ import annotations

import asyncio
from typing import Any

from fastapi import APIRouter, Depends, File, HTTPException, UploadFile
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.deps import CurrentUser, DbSession
from app.models import Resume
from app.services.docx_service import _extract_paragraphs
from app.services.job_service import _get_resume_paragraphs

router = APIRouter(prefix="/dev/test", tags=["dev-test"])


def _guard_debug() -> None:
    """Block the endpoint in production (mirrors health.py /dev/quota/reset)."""
    if settings.is_production:
        raise HTTPException(status_code=404, detail="not found")


def _paragraph_summary(paragraphs: list[dict[str, Any]]) -> dict[str, Any]:
    """Compact summary for a quick eyeball check (no need to scroll the full list)."""
    total = len(paragraphs)
    bold_count = sum(1 for p in paragraphs if p.get("bold"))
    hint_counts: dict[str, int] = {}
    for p in paragraphs:
        hint = p.get("style_hint") or "(none)"
        hint_counts[hint] = hint_counts.get(hint, 0) + 1
    length_buckets = {"0-50": 0, "51-150": 0, "151-300": 0, "301+": 0}
    for p in paragraphs:
        n = len(p.get("text", ""))
        if n <= 50:
            length_buckets["0-50"] += 1
        elif n <= 150:
            length_buckets["51-150"] += 1
        elif n <= 300:
            length_buckets["151-300"] += 1
        else:
            length_buckets["301+"] += 1
    return {
        "total_paragraphs": total,
        "bold_paragraphs": bold_count,
        "by_style_hint": hint_counts,
        "by_length": length_buckets,
    }


@router.post("/extract-paragraphs")
async def extract_paragraphs_from_upload(
    file: UploadFile = File(...),
) -> dict[str, Any]:
    """上传一份 docx → 直接跑 ``_extract_paragraphs``，返回完整段落列表。

    完全脱离 LLM/OSS/DB，方便单独验证段落提取是否正确（顺序/加粗/
    annotated_text/style_hint/表格嵌套段落是否抓全）。
    """
    _guard_debug()
    if not file.filename or not file.filename.lower().endswith(".docx"):
        raise HTTPException(status_code=400, detail="仅支持 .docx 文件")

    docx_bytes = await file.read()
    if not docx_bytes:
        raise HTTPException(status_code=400, detail="上传文件为空")

    try:
        paragraphs = await asyncio.to_thread(_extract_paragraphs, docx_bytes)
    except Exception as e:  # noqa: BLE001
        raise HTTPException(
            status_code=400, detail=f"段落提取失败：{type(e).__name__}: {e}"
        ) from e

    return {
        "filename": file.filename,
        "summary": _paragraph_summary(paragraphs),
        "paragraphs": paragraphs,
    }


@router.post("/extract-paragraphs-by-resume/{resume_id}")
async def extract_paragraphs_by_resume(
    resume_id: str,
    user: CurrentUser,
    db: DbSession,
) -> dict[str, Any]:
    """从已上传的简历直接调段落提取，复用 ``_get_resume_paragraphs`` 取数路径。

    验证落库后的简历（documents.paragraphs_json 优先 → 回退下载原 docx）经
    ``_extract_paragraphs`` 后的输出。需要登录鉴权，且仅返回当前用户自己的简历。
    """
    from sqlalchemy import select

    from app.core.exceptions import NotFoundError

    _guard_debug()

    resume = await db.scalar(
        select(Resume).where(Resume.id == resume_id, Resume.user_id == user.id)
    )
    if resume is None:
        raise NotFoundError("简历不存在或不属于当前用户")

    try:
        paragraphs = await _get_resume_paragraphs(
            db, resume=resume, user_id=user.id
        )
    except Exception as e:  # noqa: BLE001
        raise HTTPException(
            status_code=400,
            detail=f"段落提取失败：{type(e).__name__}: {e}",
        ) from e

    return {
        "resume_id": resume.id,
        "resume_file_key": resume.file_key,
        "summary": _paragraph_summary(paragraphs),
        "paragraphs": paragraphs,
    }