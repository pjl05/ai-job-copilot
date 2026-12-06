"""Resume service: create, parse, list, fetch, soft-delete + recycle bin."""
from __future__ import annotations

import secrets
import string
from datetime import datetime, timedelta
from typing import Any

from sqlalchemy import delete, or_, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import NotFoundError, QuotaExceededError
from app.core.logging import get_logger
from app.llm.chains.resume_parser import parse_resume_text
from app.models import (
    ApplicationPack,
    Chat,
    Document,
    InterviewGuide,
    JobMatching,
    KnowledgeConflict,
    KnowledgeEntrySource,
    KnowledgeNode,
    Resume,
    ResumeStatus,
    User,
)
from app.storage.oss import delete_object, public_url

log = get_logger("resume")

# 回收站保留期：删除后 7 天内可恢复，到期由 cleanup_expired_resumes 物理清除。
RECYCLE_BIN_TTL_DAYS = 7

_ALPHABET = string.ascii_lowercase + string.digits


def _new_id(prefix: str) -> str:
    return f"{prefix}_" + "".join(secrets.choice(_ALPHABET) for _ in range(20))


async def create_resume(
    db: AsyncSession,
    *,
    user: User,
    file_key: str,
    file_type: str,
    file_size: int,
    source: str = "upload",
    photo_key: str | None = None,
) -> Resume:
    # 2026-08-06: 放开"一人一简历"约束，支持多份简历（上传 + 引导生成）。
    # 旧版 assert_no_existing_resume 已移除；DB 本来就没有 UNIQUE(user_id) 约束。
    # quota 限流仍在 Redis 中间件 (app/core/quota.py) 处理。
    # 2026-08-24: 体验模式用户最多上传 2 份简历（source='upload'）。
    # 2026-08-31: 拓展 PDF 上传（source='pdf_upload'），trial_quota 计数合并到 resume_upload。
    from app.core.trial_quota import raise_if_trial_exceeded
    from app.core.feature_quota import (
        check_and_incr_feature_quota,
        FEATURE_QUOTA_MESSAGE,
    )
    from app.core.exceptions import FeatureQuotaExceededError

    await raise_if_trial_exceeded(db, user_id=user.id, kind="resume_upload")
    # 2026-09-03：付费档（9/19/99）每日上传 1 次上限
    feature_result = await check_and_incr_feature_quota(
        db, user_id=user.id, kind="resume_upload"
    )
    if feature_result is not None:
        _, msg = feature_result
        raise FeatureQuotaExceededError(msg)

    photo_url = public_url(photo_key) if photo_key else None
    resume = Resume(
        id=_new_id("r"),
        user_id=user.id,
        file_key=file_key,
        file_url=public_url(file_key),
        file_type=file_type,
        file_size=file_size,
        source=source,
        source_kind=source,
        status=ResumeStatus.UPLOADED,
        photo_key=photo_key,
        photo_url=photo_url,
    )
    db.add(resume)
    await db.commit()
    await db.refresh(resume)
    return resume


def backfill_file_url(resume: Resume) -> Resume:
    """If a row predates the file_url column, compute it from file_key on read."""
    if resume.file_key and not resume.file_url:
        resume.file_url = public_url(resume.file_key)
    return resume


async def list_resumes(
    db: AsyncSession,
    *,
    user_id: str,
    limit: int = 50,
    include_deleted: bool = False,
) -> list[Resume]:
    """List resumes for a user.

    默认排除已软删除的简历（deleted_at 非 NULL）。
    回收站视图（include_deleted=True）会同时返回未删除与已删除行。
    """
    stmt = select(Resume).where(Resume.user_id == user_id)
    if not include_deleted:
        stmt = stmt.where(Resume.deleted_at.is_(None))
    stmt = stmt.order_by(Resume.created_at.desc()).limit(limit)
    rows = await db.scalars(stmt)
    return [backfill_file_url(r) for r in rows]


async def get_resume(
    db: AsyncSession,
    *,
    resume_id: str,
    user_id: str,
    include_deleted: bool = False,
) -> Resume:
    """Fetch a single resume. 默认过滤软删除行；恢复接口需要传 include_deleted=True。"""
    resume = await db.scalar(select(Resume).where(Resume.id == resume_id))
    if resume is None or resume.user_id != user_id:
        raise NotFoundError("resume not found")
    if not include_deleted and resume.deleted_at is not None:
        raise NotFoundError("resume not found")
    return backfill_file_url(resume)


async def _purge_resume_associated(db: AsyncSession, resume: Resume) -> list[str]:
    """物理清除简历的关联资源（DB 行 + OSS 对象）。

    被 purge_resume（用户手动彻底删除）和 cleanup_expired_resumes（7 天过期清理）调用。
    返回已删除的 OSS key 列表（best-effort 删除，失败仅记录日志）。
    """
    resume_id = resume.id
    await _rehome_independent_descendants(db, resume)

    oss_keys: list[str] = [
        key for key in (resume.file_key, resume.converted_key, resume.photo_key) if key
    ]

    # 收集该简历的全部 Document，兼容历史上重复渲染留下多行的情况。
    documents = await db.scalars(
        select(Document).where(Document.resume_id == resume_id)
    )
    for doc in list(documents):
        if doc.original_key:
            oss_keys.append(doc.original_key)
        oss_keys.extend(k for k in (doc.preview_keys or []) if k)
        if doc.metadata_key:
            oss_keys.append(doc.metadata_key)
        if doc.modified_key:
            oss_keys.append(doc.modified_key)

    # 收集仅属于当前简历的匹配输入截图和网申截图。已经转交给独立子简历的
    # matching 不再命中 resume_id，因此不会在这里被误删。
    matching_filter = JobMatching.resume_id == resume_id
    if resume.source_matching_id:
        matching_filter = or_(
            matching_filter,
            JobMatching.id == resume.source_matching_id,
        )
    matchings = list(await db.scalars(select(JobMatching).where(matching_filter)))
    matching_ids = [matching.id for matching in matchings]
    for matching in matchings:
        if matching.resume_image_key:
            oss_keys.append(matching.resume_image_key)
        if matching.job_image_key:
            oss_keys.append(matching.job_image_key)
        oss_keys.extend(key for key in (matching.job_image_keys or []) if key)

    pack_filter = ApplicationPack.resume_id == resume_id
    if matching_ids:
        pack_filter = or_(
            pack_filter,
            ApplicationPack.job_matching_id.in_(matching_ids),
        )
    packs = list(await db.scalars(select(ApplicationPack).where(pack_filter)))
    for pack in packs:
        oss_keys.extend(key for key in (pack.screenshot_keys or []) if key)

    # 删除关联 DB 行。
    await db.execute(delete(Document).where(Document.resume_id == resume_id))
    guide_filter = InterviewGuide.resume_id == resume_id
    application_pack_filter = ApplicationPack.resume_id == resume_id
    if matching_ids:
        guide_filter = or_(
            guide_filter,
            InterviewGuide.job_matching_id.in_(matching_ids),
        )
        application_pack_filter = or_(
            application_pack_filter,
            ApplicationPack.job_matching_id.in_(matching_ids),
        )
    await db.execute(delete(InterviewGuide).where(guide_filter))
    await db.execute(delete(ApplicationPack).where(application_pack_filter))
    await db.execute(delete(JobMatching).where(matching_filter))
    await db.execute(
        delete(KnowledgeNode).where(KnowledgeNode.source_resume_id == resume_id)
    )
    # Chat.resume_id / resume_version_id 与知识库溯源字段没有 FK，需要显式清理，
    # 否则物理删除后会留下无法访问的孤儿记录。
    await db.execute(
        delete(Chat).where(
            or_(Chat.resume_id == resume_id, Chat.resume_version_id == resume_id)
        )
    )
    await db.execute(
        delete(KnowledgeEntrySource).where(
            KnowledgeEntrySource.source_resume_id == resume_id
        )
    )
    await db.execute(
        delete(KnowledgeConflict).where(KnowledgeConflict.source_resume_id == resume_id)
    )

    # Best-effort OSS 清理。
    unique_oss_keys = list(dict.fromkeys(oss_keys))
    for key in unique_oss_keys:
        try:
            await delete_object(key)
        except Exception:
            log.warning("oss_delete_failed", key=key, exc_info=True)

    return unique_oss_keys


async def _rehome_independent_descendants(db: AsyncSession, resume: Resume) -> None:
    """物理删除父简历前，把仍存在的匹配生成简历从父记录上解耦。

    匹配生成简历已经是独立 Resume，但历史 JobMatching、Guide 和 Pack 仍可能
    以其生成输入简历作为 resume_id。若直接删除父简历，
    DB CASCADE 会让子简历丢失匹配元数据甚至共用的文件。这里把每个 matching
    及其产物转到对应的独立子简历，保证“删除哪一份，只清理哪一份”。
    """
    children = list(
        await db.scalars(
            select(Resume).where(
                Resume.user_id == resume.user_id,
                Resume.source_upload_resume_id == resume.id,
                Resume.source_kind == "match_generated",
            )
        )
    )
    for child in children:
        child.source_upload_resume_id = None
        matching_id = child.source_matching_id
        if not matching_id:
            continue
        matching = await db.get(JobMatching, matching_id)
        if matching is None or matching.user_id != resume.user_id:
            continue
        matching.resume_id = child.id
        await db.execute(
            update(InterviewGuide)
            .where(InterviewGuide.job_matching_id == matching_id)
            .values(resume_id=child.id)
        )
        await db.execute(
            update(ApplicationPack)
            .where(ApplicationPack.job_matching_id == matching_id)
            .values(resume_id=child.id)
        )
    await db.flush()


async def delete_resume(db: AsyncSession, *, resume_id: str, user_id: str) -> None:
    """软删除简历到回收站（保留所有关联资源，可完整恢复）。

    行为：
      - 仅写 deleted_at，列表查询自动隐藏
      - **不删除**任何 OSS 对象或关联 DB 行（Document / InterviewGuide /
        ApplicationPack / JobMatching / KnowledgeNode 均保留）
      - 7 天保留期内可调用 restore_resume 完整恢复
      - 到期或用户手动「彻底删除」时，由 purge_resume 物理清除关联资源

    Raises ``NotFoundError`` when resume 不存在、已删除或不属于 user。
    """
    # 默认过滤已删除 —— 重复删除返回 404，避免覆盖既有 deleted_at（保留 ttl 起点）。
    resume = await get_resume(db, resume_id=resume_id, user_id=user_id)

    resume.deleted_at = datetime.utcnow()
    resume.updated_at = resume.deleted_at
    await db.commit()


async def restore_resume(db: AsyncSession, *, resume_id: str, user_id: str) -> Resume:
    """恢复回收站中的简历（必须在 7 天保留期内调用）。

    行为：
      - deleted_at 置 NULL，简历重新出现在列表中
      - 关联资源（Document / InterviewGuide / ApplicationPack /
        JobMatching / KnowledgeNode 及 OSS 对象）在 delete_resume 时均保留，
        恢复后简历完整可用

    Raises ``NotFoundError`` when resume 不存在或不属于 user。
    Raises ``ValidationError`` when 简历未处于已删除状态，或已超过 7 天保留期。
    """
    from app.core.exceptions import ValidationError

    resume = await get_resume(
        db, resume_id=resume_id, user_id=user_id, include_deleted=True
    )
    if resume.deleted_at is None:
        raise ValidationError("简历未处于已删除状态", code="resume_not_deleted")

    # 7 天保留期检查
    age = datetime.utcnow() - resume.deleted_at
    if age > timedelta(days=RECYCLE_BIN_TTL_DAYS):
        raise ValidationError(
            f"简历已超过 {RECYCLE_BIN_TTL_DAYS} 天保留期，无法恢复", code="resume_restore_expired"
        )

    resume.deleted_at = None
    resume.updated_at = datetime.utcnow()
    await db.commit()
    await db.refresh(resume)
    return backfill_file_url(resume)


async def list_recycle_bin(
    db: AsyncSession, *, user_id: str, limit: int = 100
) -> list[Resume]:
    """回收站视图：仅返回已软删除、未过期的简历（按删除时间 DESC）。"""
    threshold = datetime.utcnow() - timedelta(days=RECYCLE_BIN_TTL_DAYS)
    stmt = (
        select(Resume)
        .where(
            Resume.user_id == user_id,
            Resume.deleted_at.isnot(None),
            Resume.deleted_at >= threshold,
        )
        .order_by(Resume.deleted_at.desc())
        .limit(limit)
    )
    rows = await db.scalars(stmt)
    return [backfill_file_url(r) for r in rows]


async def purge_resume(db: AsyncSession, *, resume_id: str, user_id: str) -> None:
    """物理清除回收站中的简历（不依赖定时任务，立即删除）。

    与 delete_resume 的区别：本函数删除的是**已经在回收站**的简历行本身。
    关联资源（Document / InterviewGuide / ApplicationPack /
    JobMatching / KnowledgeNode + OSS 对象）在 delete_resume 时保留，
    此处统一物理清除。

    Raises ``NotFoundError`` when resume 不存在、不属于 user 或未处于已删除状态。
    """
    resume = await get_resume(
        db, resume_id=resume_id, user_id=user_id, include_deleted=True
    )
    if resume.deleted_at is None:
        from app.core.exceptions import ValidationError

        raise ValidationError("简历未处于已删除状态", code="resume_not_deleted")

    await _purge_resume_associated(db, resume)
    await db.delete(resume)
    await db.commit()

    # 失效该用户的岗位匹配知识库上下文缓存（节点已删，旧缓存作废）。
    from app.services.knowledge_node_service import invalidate_knowledge_cache
    invalidate_knowledge_cache(resume.user_id)


async def cleanup_expired_resumes(db: AsyncSession) -> int:
    """清理超过 7 天保留期的软删除简历（由 lifespan 定时触发）。

    返回物理删除的简历数量。
    """
    threshold = datetime.utcnow() - timedelta(days=RECYCLE_BIN_TTL_DAYS)
    expired = await db.scalars(
        select(Resume).where(
            Resume.deleted_at.isnot(None),
            Resume.deleted_at < threshold,
        )
    )
    count = 0
    user_ids_to_invalidate: set[str] = set()
    for resume in list(expired):
        await _purge_resume_associated(db, resume)
        await db.delete(resume)
        user_ids_to_invalidate.add(resume.user_id)
        count += 1
    if count:
        await db.commit()
        log.info("recycle_bin_cleanup", purged=count)
        from app.services.knowledge_node_service import invalidate_knowledge_cache
        for uid in user_ids_to_invalidate:
            invalidate_knowledge_cache(uid)
    return count


async def run_parse(db: AsyncSession, *, resume: Resume) -> Resume:
    """Parse resume text via LLM (v3: Word .docx pipeline).

    v3 改动（决策1）：raw_text 不再由前端 pdf.js 提供，也不走 OCR 兜底。
    当 raw_text 为空时，后端从 OSS 下载 .docx 并用 python-docx 提取文本。
    """
    # Ensure file_url is populated (legacy rows may lack it).
    if not resume.file_url:
        resume = backfill_file_url(resume)

    # v3: extract text on the backend if not already present.
    # - file_type='pdf' (PDF 上传): PyMuPDF 抽文本（不支持扫描件/加密 PDF）
    # - 其余（'docx'）: python-docx 抽文本
    if not resume.raw_text:
        resume.status = ResumeStatus.PARSING
        await db.commit()
        try:
            if resume.file_type == "pdf":
                from app.services.pdf_parser_service import extract_text_from_pdf
                resume.raw_text = await extract_text_from_pdf(resume.file_url)
            else:
                from app.services.docx_parser_service import extract_text_from_docx
                resume.raw_text = await extract_text_from_docx(resume.file_url)
            await db.commit()
        except Exception as e:
            log.exception("resume_extract_failed", resume_id=resume.id, file_type=resume.file_type)
            resume.status = ResumeStatus.FAILED
            resume.error_message = str(e)[:1000]
            resume.updated_at = datetime.utcnow()
            await db.commit()
            await db.refresh(resume)
            return resume

    resume.status = ResumeStatus.PARSING
    await db.commit()

    try:
        structured = await parse_resume_text(resume.raw_text)
        resume.parsed_json = structured.model_dump(mode="json")
        resume.status = ResumeStatus.PARSED
        resume.error_message = None
    except Exception as e:
        log.exception("resume_parse_failed", resume_id=resume.id)
        resume.status = ResumeStatus.FAILED
        resume.error_message = str(e)[:1000]
    resume.updated_at = datetime.utcnow()
    await db.commit()
    await db.refresh(resume)

    # 2026-08-04 重构：取消 backfill_from_resume。
    # 信息墙（UserProfileSource）只能用户主动手填，上传简历不再自动预填。

    return resume
