"""Resume + upload credentials endpoints."""
from __future__ import annotations

from datetime import datetime
from math import ceil
from typing import Any, Literal

from fastapi import APIRouter, HTTPException, Request, status
from pydantic import BaseModel, ConfigDict, Field

from app.core.deps import CurrentUser, DbSession
from app.core.exceptions import ValidationError
from app.core.http import request_meta
from app.db.session import AsyncSessionLocal
from app.models import (
    OperationType,
    Resume,
)
from app.schemas.resume import ResumeRead
from app.schemas.resume_section import FocusPointRead, ResumeSectionRead
from app.services import resume_section_service, resume_service
from app.services.operation_log_service import log_operation_independent
from app.storage.oss import STSCredential, generate_sts_credential

router = APIRouter(tags=["resumes"])


class STSRequest(BaseModel):
    # 2026-08-06: 新增 'avatars' 用于引导流程上传证件照。
    # 2026-08-17: 新增 'appack-screenshots' 用于方式A网申界面截图上传（与
    # job-postings 隔离存储目录，避免与 JD 截图混淆）。
    upload_dir: Literal[
        "resumes", "job-postings", "fragments", "avatars",
        "appack-screenshots",
    ] = "resumes"
    suffix: str | None = Field(default=None, description="Optional file suffix, e.g. pdf/jpg")


class STSResponse(BaseModel):
    access_key_id: str
    access_key_secret: str
    security_token: str
    region: str
    bucket: str
    endpoint: str
    upload_dir: str
    key_prefix: str
    expiration: str


class CreateResumeRequest(BaseModel):
    file_key: str
    file_type: str
    file_size: int = 0
    page_count: int = 1
    # 2026-08-31: PDF 上传链路扩展字段
    # - source: 'upload'（docx 原有）| 'pdf_upload'（PDF 路径，触发 docx_builder 重建）
    # - photo_key: 用户一并上传的证件照 OSS key（可选；不传则简历无照片）
    source: Literal["upload", "pdf_upload"] = "upload"
    photo_key: str | None = None


def _attach_days_until_purge(resume) -> None:
    """为回收站中的简历计算 days_until_purge（不足一天按一天展示）。

    直接挂到 ORM 实例上，作为临时属性。Pydantic from_attributes 会读取到。
    """
    if resume.deleted_at is None:
        resume.days_until_purge = None
        return
    from datetime import datetime, timedelta

    age = datetime.utcnow() - resume.deleted_at
    remaining = timedelta(days=resume_service.RECYCLE_BIN_TTL_DAYS) - age
    resume.days_until_purge = max(0, ceil(remaining.total_seconds() / 86400))


def _ensure_resume_file_suffix(suffix: str | None) -> None:
    """For the `resumes` upload dir, allow .docx or .pdf (v3 + 2026-08-31 PDF 拓展).

    Raises ValidationError (HTTP 422) when the suffix is missing or not
    in {"docx", "pdf"}. Other upload dirs (job-postings, fragments)
    accept images and are unaffected.
    """
    if not suffix:
        raise ValidationError(
            "简历必须上传 .docx 或 .pdf 格式文件", code="resume_format_required"
        )
    normalized = suffix.lstrip(".").lower()
    if normalized not in ("docx", "pdf"):
        raise ValidationError(
            "简历仅支持 .docx 或 .pdf 格式", code="resume_format_required"
        )


def _ensure_resume_file_format(file_key: str, file_type: str) -> None:
    """Validate that a resume record points to a .docx or .pdf file.

    Checks both the OSS key suffix and the MIME type reported by the client.
    Raises ValidationError (HTTP 422) on mismatch.
    """
    key_lower = file_key.lower().split("?")[0]
    if key_lower.endswith(".pdf"):
        # PDF 上传：MIME 必须为 application/pdf（或归一化后的 'pdf'）
        if file_type and file_type.lower() not in ("application/pdf", "pdf"):
            raise ValidationError(
                "PDF 简历文件类型必须为 application/pdf", code="resume_format_required"
            )
        return
    if key_lower.endswith(".docx"):
        if file_type and file_type.lower() not in (
            "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
            "docx",
        ):
            raise ValidationError(
                "简历文件类型必须为 Word .docx", code="resume_format_required"
            )
        return
    raise ValidationError(
        "简历文件必须为 .docx 或 .pdf 格式", code="resume_format_required"
    )


# 向后兼容别名（docx 上传路径仍引用旧名）
_ensure_docx_suffix = _ensure_resume_file_suffix
_ensure_docx_resume = _ensure_resume_file_format


def _normalize_file_type(file_type: str) -> str:
    """Normalize verbose MIME types to short extensions for DB storage.

    docx 的完整 MIME 'application/vnd.openxmlformats-officedocument.wordprocessingml.document'
    长达 71 字符，超过数据库 VARCHAR(20) 限制。统一存储为短扩展名 'docx'/'pdf'，
    与 cleanup_pdf_resumes.sql 的查询风格保持一致。
    """
    ft = (file_type or "").lower().strip()
    if not ft:
        return ft
    if "wordprocessingml" in ft or ft == "docx":
        return "docx"
    if ft == "application/pdf" or ft == "pdf":
        return "pdf"
    return ft


@router.post("/uploads/sts", response_model=STSResponse)
async def create_upload_credentials(
    payload: STSRequest,
    user: CurrentUser,
    db: DbSession,
) -> STSResponse:
    if payload.upload_dir == "resumes":
        _ensure_docx_suffix(payload.suffix)
        # 2026-08-24: 体验模式额度检查提前到 STS 阶段，避免白传一份 OSS 对象。
        from app.core.trial_quota import raise_if_trial_exceeded

        await raise_if_trial_exceeded(db, user_id=user.id, kind="resume_upload")
    elif payload.upload_dir == "job-postings":
        # 岗位 JD 图片上传同样提前校验体验模式额度（最多 2 个 JD）。
        from app.core.trial_quota import raise_if_trial_exceeded

        await raise_if_trial_exceeded(db, user_id=user.id, kind="matching_jd")
    cred = await generate_sts_credential(upload_dir=payload.upload_dir)
    suffix = f".{payload.suffix.lstrip('.')}" if payload.suffix else ""
    return STSResponse(
        access_key_id=cred.access_key_id,
        access_key_secret=cred.access_key_secret,
        security_token=cred.security_token,
        region=cred.region,
        bucket=cred.bucket,
        endpoint=cred.endpoint,
        upload_dir=cred.upload_dir,
        key_prefix=f"{cred.upload_dir}/{user.id}/{datetime.utcnow().strftime('%Y%m%d%H%M%S')}{suffix}",
        expiration=cred.expiration,
    )


@router.post("/resumes", response_model=ResumeRead, status_code=status.HTTP_201_CREATED)
async def create_resume(payload: CreateResumeRequest, user: CurrentUser, db: DbSession, request: Request) -> ResumeRead:
    """Create a resume record bound to the current user.

    v3 改动（决策1）：客户端上传 .docx 到 OSS 后调用此接口。
    不再接收前端提取的 raw_text —— 后端统一从 OSS 下载 .docx 并用
    python-docx 提取文本，然后走 LLM 解析。OCR 兜底链路已移除。

    2026-08-31 拓展：接受 .pdf 上传，源标记 source='pdf_upload'，
    后端走 ``pdf_parser_service`` → LLM 解析 → ``pdf_to_docx_service``
    重建 docx。docx_builder 拼一份模板化简历写回 ``converted_key``，
    工作台后续"区域编辑回填"链路与 docx 上传路径一致。
    """
    _ensure_resume_file_format(payload.file_key, payload.file_type)
    resume = await resume_service.create_resume(
        db,
        user=user,
        file_key=payload.file_key,
        file_type=_normalize_file_type(payload.file_type),
        file_size=payload.file_size,
        source=payload.source,
        photo_key=payload.photo_key,
    )

    await _real_pipeline(db, resume=resume)

    await db.refresh(resume)
    ip, ua, path = request_meta(request)
    await log_operation_independent(
        AsyncSessionLocal,
        user_id=user.id,
        operation_type=OperationType.UPLOAD_RESUME,
        detail=f"resume_id={resume.id},source={payload.source}",
        ip_address=ip,
        user_agent=ua,
        path=path,
    )
    return ResumeRead.model_validate(resume)


async def _real_pipeline(db, *, resume) -> None:
    """v3 parse pipeline: download .docx from OSS → extract text → LLM parse.

    The text extraction happens inside ``resume_service.run_parse`` (it
    calls ``docx_parser_service.extract_text_from_docx`` when raw_text is
    empty), so this wrapper just kicks off the parse + section analysis.
    """
    from app.services.analysis_tasks import run_resume_parse

    await run_resume_parse(resume.id)
    await db.refresh(resume)


# =====================================================================
# 回收站接口：列表 / 物理删除
# 必须在 /resumes/{resume_id} 之前注册 —— FastAPI 按注册顺序匹配，
# 否则 /resumes/recycle-bin 会被当成 resume_id="recycle-bin" 走到 get_resume。
# =====================================================================


@router.get("/resumes/recycle-bin", response_model=list[ResumeRead])
async def list_recycle_bin(user: CurrentUser, db: DbSession) -> list[ResumeRead]:
    """列出当前用户回收站中的简历（未过期、按删除时间 DESC）。"""
    rows = await resume_service.list_recycle_bin(db, user_id=user.id)
    for r in rows:
        _attach_days_until_purge(r)
    return [ResumeRead.model_validate(r) for r in rows]


@router.get("/resumes", response_model=list[ResumeRead])
async def list_resumes(user: CurrentUser, db: DbSession) -> list[ResumeRead]:
    """List current user's active resumes (excludes soft-deleted rows)."""
    rows = await resume_service.list_resumes(db, user_id=user.id)
    return [ResumeRead.model_validate(r) for r in rows]


@router.get("/resumes/{resume_id}", response_model=ResumeRead)
async def get_resume(resume_id: str, user: CurrentUser, db: DbSession) -> ResumeRead:
    resume = await resume_service.get_resume(db, resume_id=resume_id, user_id=user.id)
    _attach_days_until_purge(resume)
    return ResumeRead.model_validate(resume)


@router.delete("/resumes/{resume_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_resume(
    resume_id: str, user: CurrentUser, db: DbSession, request: Request
) -> None:
    """将当前一份简历软删除到回收站，保留 7 天完整恢复窗口。

    上传与匹配生成简历都是独立记录；本接口不删除其他简历，也不在软删除时
    清除当前简历的关联资源。
    Returns 204 on success; 404 when the resume doesn't exist or isn't owned
    by the current user.
    """
    await resume_service.delete_resume(db, resume_id=resume_id, user_id=user.id)
    ip, ua, path = request_meta(request)
    await log_operation_independent(
        AsyncSessionLocal,
        user_id=user.id,
        operation_type=OperationType.DELETE_RESUME,
        detail=f"resume_id={resume_id}",
        ip_address=ip,
        user_agent=ua,
        path=path,
    )


@router.post("/resumes/{resume_id}/restore", response_model=ResumeRead)
async def restore_resume(
    resume_id: str, user: CurrentUser, db: DbSession, request: Request
) -> ResumeRead:
    """恢复回收站中的简历（必须未超过 7 天保留期）。

    软删除期间内容、分析结果和关联数据均保留，恢复后可以继续使用。
    """
    resume = await resume_service.restore_resume(db, resume_id=resume_id, user_id=user.id)
    ip, ua, path = request_meta(request)
    await log_operation_independent(
        AsyncSessionLocal,
        user_id=user.id,
        operation_type=OperationType.RESTORE_RESUME,
        detail=f"resume_id={resume_id}",
        ip_address=ip,
        user_agent=ua,
        path=path,
    )
    _attach_days_until_purge(resume)
    return ResumeRead.model_validate(resume)


@router.delete("/resumes/{resume_id}/purge", status_code=status.HTTP_204_NO_CONTENT)
async def purge_resume(
    resume_id: str, user: CurrentUser, db: DbSession, request: Request
) -> None:
    """立即物理删除回收站中的当前简历及其专属资源（不等 7 天）。

    其他独立简历不会被删除；仍依赖当前简历的匹配生成简历会先完成解耦。
    """
    await resume_service.purge_resume(db, resume_id=resume_id, user_id=user.id)
    ip, ua, path = request_meta(request)
    await log_operation_independent(
        AsyncSessionLocal,
        user_id=user.id,
        operation_type=OperationType.PURGE_RESUME,
        detail=f"resume_id={resume_id}",
        ip_address=ip,
        user_agent=ua,
        path=path,
    )


@router.post("/resumes/{resume_id}/parse", response_model=ResumeRead)
async def trigger_parse(resume_id: str, user: CurrentUser, db: DbSession) -> ResumeRead:
    """Re-trigger resume parse (v3: .docx text extraction + LLM parse).

    v3 改动：移除 OCR 步骤。run_parse 内部会从 OSS 下载 .docx 提取文本。
    """
    from app.services.analysis_tasks import run_resume_parse
    from app.services.resume_service import backfill_file_url

    resume = await resume_service.get_resume(db, resume_id=resume_id, user_id=user.id)
    backfill_file_url(resume)

    await run_resume_parse(resume.id)
    await db.refresh(resume)
    return ResumeRead.model_validate(resume)


@router.get("/resumes/{resume_id}/sections", response_model=list[ResumeSectionRead])
async def list_resume_sections(
    resume_id: str, user: CurrentUser, db: DbSession
) -> list[ResumeSectionRead]:
    """Return the 5 per-section rows + their focus points for a resume."""
    await resume_service.get_resume(db, resume_id=resume_id, user_id=user.id)
    rows = await resume_section_service.list_sections_for_resume(
        db, resume_id=resume_id
    )
    return [ResumeSectionRead.model_validate(r) for r in rows]
