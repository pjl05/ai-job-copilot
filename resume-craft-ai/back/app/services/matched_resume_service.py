"""匹配生成简历服务。

匹配结果直接落为独立 Resume + Document，不再经过 ResumeVersion 中间模型。
"""
from __future__ import annotations

import secrets
import string
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import ConflictError, NotFoundError
from app.models import Document, DocumentStatus, JobMatchingPhase, Resume, ResumeStatus
from app.services.job_matching_chat_service import _get_owned_job_matching
from app.services.job_matching_orchestrator import advance_phase, emit_system_notice
from app.storage.oss import url_to_key

_ALPHABET = string.ascii_lowercase + string.digits


def _new_doc_id() -> str:
    return "d_g" + "".join(secrets.choice(_ALPHABET) for _ in range(19))


async def create_matched_resume(
    db: AsyncSession,
    *,
    resume_id: str,
    user_id: str,
    job_matching_id: str,
    source_resume_id: str,
    file_key: str,
    file_url: str | None,
    parsed_json: dict[str, Any],
    version_name: str = "待命名",
) -> Resume:
    """把一次匹配生成结果直接写成独立 Resume + Document。"""
    payload = {**parsed_json, "version_name": version_name}
    resume = Resume(
        id=resume_id,
        user_id=user_id,
        file_key=file_key,
        file_url=file_url,
        file_type="docx",
        file_size=0,
        page_count=int(payload.get("page_count") or 1),
        source="upload",
        source_kind="match_generated",
        source_matching_id=job_matching_id,
        source_upload_resume_id=source_resume_id,
        status=ResumeStatus.PARSED,
        parsed_json=payload,
    )
    db.add(resume)
    await db.flush()

    raw_keys = payload.get("preview_keys") or payload.get("preview_urls") or []
    preview_keys = [url_to_key(str(key)) for key in raw_keys if key]
    document = Document(
        id=_new_doc_id(),
        user_id=user_id,
        resume_id=resume_id,
        original_key=file_key,
        preview_keys=preview_keys,
        status=DocumentStatus.READY,
        page_count=int(payload.get("page_count") or 1),
        page_width=int(payload.get("page_width") or 0),
        page_height=int(payload.get("page_height") or 0),
        paragraphs_json={"items": payload.get("paragraphs") or []},
        text_blocks_json={"items": payload.get("text_blocks") or []},
        regions_json=None,
    )
    db.add(document)
    await db.commit()
    await db.refresh(resume)
    return resume


async def confirm_matched_resume(
    db: AsyncSession,
    *,
    job_matching_id: str,
    resume_id: str,
    version_name: str,
    current_user_id: str,
) -> Resume:
    """命名已生成简历并推进到“简历已就绪”状态。"""
    jm = await _get_owned_job_matching(
        db,
        job_matching_id=job_matching_id,
        current_user_id=current_user_id,
    )
    if jm.phase != JobMatchingPhase.RESUME_GENERATE.value:
        raise ConflictError(
            f"当前阶段 {jm.phase} 不允许确认生成简历",
            code="invalid_phase",
        )
    resume = await db.scalar(
        select(Resume).where(
            Resume.id == resume_id,
            Resume.user_id == current_user_id,
            Resume.source_matching_id == job_matching_id,
            Resume.source_kind == "match_generated",
        )
    )
    if resume is None:
        raise NotFoundError("匹配生成简历不存在")
    resume.parsed_json = {**(resume.parsed_json or {}), "version_name": version_name}
    # JobMatching.resume_id 始终记录“本次匹配使用的输入简历”。生成结果通过
    # Resume.source_matching_id 反向关联，不能把历史归属从 A 移到输出简历 B。
    jm.resume_version_id = None
    await db.commit()
    await db.refresh(resume)
    await advance_phase(
        db,
        job_matching_id=job_matching_id,
        current_user_id=current_user_id,
        target_phase=JobMatchingPhase.GUIDE_GENERATE.value,
    )
    await emit_system_notice(
        db,
        job_matching_id=job_matching_id,
        content="匹配简历已生成并确认。你可以按需生成面试指南或岗位网申包。",
    )
    return resume
