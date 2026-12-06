"""Job matching service — CRUD + analysis orchestration."""
from __future__ import annotations

import asyncio
import json
import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import and_, delete, exists, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import JobContentExtractionError, NotFoundError
from app.core.logging import get_logger
from app.models import (
    ApplicationPack,
    Document,
    InterviewGuide,
    JobMatching,
    JobMatchingStatus,
    Resume,
    User,
)
from app.services.docx_service import _extract_paragraphs
from app.storage.oss import download_bytes, public_url

log = get_logger("job_service")


def _generate_id() -> str:
    return "jm_" + uuid.uuid4().hex[:29]


async def create_job_matching(
    db: AsyncSession,
    *,
    user: User,
    resume: Resume,
    resume_version_id: str | None = None,
    job_image_key: str | None = None,
    job_image_keys: list[str] | None = None,
    jd_text: str | None = None,
    company_name: str | None = None,
    position_title: str | None = None,
    page_preference: str = "one_page",
) -> JobMatching:
    """Create a new job matching record.

    V2 module 6 / task 6-7: accepts an ordered list of OSS keys
    representing all screenshots of the SAME company + position. The
    first key is mirrored to `job_image_key` so the legacy single-image
    code paths (OCR retry, etc.) still work. Order matters — OCR
    results are concatenated in the same order.

    Phase C（区域编辑与匹配模式）：支持纯文本 JD。当 ``jd_text`` 提供而无
    图片时，``job_image_key`` 置空，``job_content`` 直接写入文本，匹配管线
    （``_real_pipeline``）的 ``if not jm.job_content:`` 分支会跳过 OCR。
    图片与文本至少提供一项（由 API 层校验）。

    ``resume_version_id`` 只是旧客户端字段名。统一模型下，匹配生成简历是
    独立 Resume，应直接作为 ``resume``
    传入。若旧前端仍把 match_generated 的自身 id 同时作为 version id 传入，
    此处会归一化为独立简历，避免错误地按上一层源简历归属校验。
    """
    # 兼容旧客户端字段名：resume_version_id 现在只能指向独立 Resume。
    if resume_version_id:
        selected_resume = await db.scalar(
            select(Resume).where(
                Resume.id == resume_version_id,
                Resume.user_id == user.id,
                Resume.deleted_at.is_(None),
            )
        )
        if selected_resume is None:
            raise NotFoundError("指定的简历版本不存在或无权使用")
        resume = selected_resume

    # Get resume image URL from resume record.
    # 版本场景：快照指向版本的 docx（file_key/file_url 是该版本生成/渲染产物）。
    # 原版场景：走 resume 自身。
    resume_image_key = resume.file_key if resume else None
    resume_image_url = resume.file_url if resume else None

    # 2026-08-24: 体验模式用户最多上传 2 个岗位 JD。
    from app.core.trial_quota import raise_if_trial_exceeded
    from app.core.feature_quota import check_and_incr_feature_quota
    from app.core.exceptions import FeatureQuotaExceededError

    await raise_if_trial_exceeded(db, user_id=user.id, kind="matching_jd")
    # 2026-09-03：付费档每日 matching_jd 6 次上限
    feature_result = await check_and_incr_feature_quota(
        db, user_id=user.id, kind="matching_jd"
    )
    if feature_result is not None:
        _, msg = feature_result
        raise FeatureQuotaExceededError(msg)

    # Normalise: ensure list is non-empty and starts with the primary key.
    # 文本模式下 job_image_key 为 None，keys 保持空列表。
    keys: list[str] = list(job_image_keys) if job_image_keys else []
    if job_image_key:
        if not keys or keys[0] != job_image_key:
            keys = [job_image_key, *keys]

    # 文本模式：无图片时直接落 job_content，跳过 OCR（_real_pipeline 据此
    # 短路）。若同时提供图片与文本，优先走图片 OCR（信号更丰富），文本忽略。
    has_image = bool(job_image_key) or bool(keys)
    prefill_content = (
        jd_text.strip()
        if (not has_image and jd_text and jd_text.strip())
        else None
    )

    jm = JobMatching(
        id=_generate_id(),
        resume_id=resume.id,
        resume_version_id=None,
        user_id=user.id,
        resume_image_key=resume_image_key,
        resume_image_url=resume_image_url,
        job_image_key=job_image_key,
        job_image_url=(public_url(job_image_key) if job_image_key else None),
        job_image_keys=(keys or None),
        company_name=(company_name or None),
        position_title=(position_title or None),
        job_content=prefill_content,
        status=JobMatchingStatus.PENDING,
        # 简历页数偏好（默认 one_page）；非法值回退 one_page。
        page_preference=(
            page_preference
            if page_preference in ("one_page", "two_pages_ok")
            else "one_page"
        ),
    )
    db.add(jm)
    await db.commit()
    await db.refresh(jm)
    return jm


async def get_job_matching(
    db: AsyncSession,
    *,
    job_matching_id: str,
    user_id: str,
) -> JobMatching | None:
    """Get a job matching by ID, scoped to the owning user.

    Ownership is enforced at the SQL level: a non-existent id AND an id that
    belongs to another user both return None, so callers cannot tell the two
    cases apart. This is intentional — do NOT loosen this to a plain
    `db.get(JobMatching, id)` lookup, or you reintroduce a cross-user
    information leak (P0-2 fix).
    """
    return await db.scalar(
        select(JobMatching).where(
            JobMatching.id == job_matching_id,
            JobMatching.user_id == user_id,
        )
    )


async def list_job_matchings(
    db: AsyncSession,
    *,
    user_id: str,
    resume_id: str | None = None,
) -> list[JobMatching]:
    """List all job matchings for a user, optionally filtered by resume.

    匹配历史只属于输入简历 A。输出简历 B 不展示生成自身的那条记录；只有
    后续真正以 B 为输入发起的新匹配，才会出现在 B 的历史里。
    """
    query = select(JobMatching).where(JobMatching.user_id == user_id)
    if resume_id:
        selected_is_matching_output = exists(
            select(Resume.id).where(
                Resume.id == resume_id,
                Resume.user_id == user_id,
                Resume.source_matching_id == JobMatching.id,
            )
        )
        generated_from_selected = exists(
            select(Resume.id).where(
                Resume.user_id == user_id,
                Resume.source_matching_id == JobMatching.id,
                Resume.source_upload_resume_id == resume_id,
            )
        )
        query = query.where(
            or_(
                # 排除过渡代码曾产生的错误关系：jm.resume_id=B 且 B 正是该
                # jm 的输出。这种记录应归到 B.source_upload_resume_id（A）。
                and_(
                    JobMatching.resume_id == resume_id,
                    ~selected_is_matching_output,
                ),
                # 即使数据库里仍是上述错绑状态，A 也可通过输出 B 的来源关系
                # 找回这条历史；执行 0008 后会持久化修正 jm.resume_id。
                generated_from_selected,
            )
        )
    query = query.order_by(JobMatching.created_at.desc())
    result = await db.scalars(query)
    return list(result.all())


async def list_match_generated_versions(
    db: AsyncSession,
    *,
    user_id: str,
) -> list[dict]:
    """列出当前用户所有独立的匹配生成简历，并附带匹配产物信息。"""
    rows = list(await db.scalars(
        select(Resume).where(
            Resume.user_id == user_id,
            Resume.source_kind == "match_generated",
            Resume.deleted_at.is_(None),
        ).order_by(Resume.created_at.desc())
    ))
    versions = [
        {
            "version_id": resume.id,
            "version_name": (resume.parsed_json or {}).get("version_name") or "JD 适配版",
            "resume_id": resume.source_upload_resume_id or resume.id,
            "job_matching_id": resume.source_matching_id,
            "parent_version_id": None,
            "created_at": resume.created_at,
        }
        for resume in rows
    ]
    version_ids = [v["version_id"] for v in versions]

    # 2. 收集 job_matching_id，一次性查 jm 元信息（company/position/score）
    jm_ids = {v["job_matching_id"] for v in versions if v["job_matching_id"]}
    jm_map: dict[str, dict] = {}
    if jm_ids:
        jm_stmt = select(
            JobMatching.id,
            JobMatching.company_name,
            JobMatching.position_title,
            JobMatching.match_score,
        ).where(JobMatching.id.in_(jm_ids))
        jm_result = await db.execute(jm_stmt)
        for row in jm_result.all():
            m = dict(row._mapping)
            jm_map[m["id"]] = m

    # 2b. 查每个 jm 对应的面试指南 id（jm 可能有多版本简历但通常一份指南；
    #     取该 jm 下最新一份指南）。同样拆查询避 collation 冲突。
    guide_map: dict[str, str] = {}
    if jm_ids:
        guide_stmt = (
            select(InterviewGuide.job_matching_id, InterviewGuide.id)
            .where(InterviewGuide.job_matching_id.in_(jm_ids))
            .order_by(InterviewGuide.created_at.desc())
        )
        guide_result = await db.execute(guide_stmt)
        for row in guide_result.all():
            m = dict(row._mapping)
            # 同一 jm 多份指南时取最新（DESC 第一个），后续重复跳过
            if m["job_matching_id"] not in guide_map:
                guide_map[m["job_matching_id"]] = m["id"]

    # 2c. resume_version_id 是兼容字段，值已统一为独立 Resume.id。
    version_pack_map: dict[str, str] = {}  # version_id -> pack_id
    jm_pack_latest_map: dict[str, str] = {}  # jm_id -> 最新 DONE pack_id
    if version_ids or jm_ids:
        # 查所有相关的 ApplicationPack（按 resume_version_id 或 job_matching_id）
        pack_stmt = (
            select(
                ApplicationPack.id,
                ApplicationPack.resume_version_id,
                ApplicationPack.job_matching_id,
                ApplicationPack.status,
                ApplicationPack.created_at,
            )
            .where(
                (ApplicationPack.user_id == user_id)
                & (
                    (ApplicationPack.resume_version_id.in_(version_ids))
                    | (ApplicationPack.job_matching_id.in_(list(jm_ids)))
                )
            )
            .order_by(ApplicationPack.created_at.desc())
        )
        pack_result = await db.execute(pack_stmt)
        for row in pack_result.all():
            m = dict(row._mapping)
            # 规则1：按 resume_version_id 精确匹配（不区分状态，有包就关联）
            if m["resume_version_id"] and m["resume_version_id"] not in version_pack_map:
                version_pack_map[m["resume_version_id"]] = m["id"]
            # 规则2：为每个 jm 记录最新 DONE 的包作为兜底
            jm_id = m["job_matching_id"]
            if jm_id and jm_id not in jm_pack_latest_map and m["status"] == "DONE":
                jm_pack_latest_map[jm_id] = m["id"]

    # 3. 合并：jm 已删除时 company/position/score 为 None；指南/网申包未生成时 None
    items: list[dict] = []
    for v in versions:
        jm = jm_map.get(v["job_matching_id"]) if v["job_matching_id"] else None
        # 网申包查找：优先 version_id 精确匹配 → 兜底 jm 下最新 DONE
        pack_id = version_pack_map.get(v["version_id"])
        if pack_id is None and v["job_matching_id"]:
            pack_id = jm_pack_latest_map.get(v["job_matching_id"])
        items.append(
            {
                "version_id": v["version_id"],
                "version_name": v["version_name"],
                "resume_id": v["resume_id"],
                "job_matching_id": v["job_matching_id"],
                # Phase 1.1：跨简历列表也要带 parent_version_id，画板据此
                # 渲染多级枝状隶属关系。
                "parent_version_id": v["parent_version_id"],
                "company_name": jm["company_name"] if jm else None,
                "position_title": jm["position_title"] if jm else None,
                "match_score": jm["match_score"] if jm else None,
                "interview_guide_id": guide_map.get(v["job_matching_id"])
                if v["job_matching_id"]
                else None,
                "application_pack_id": pack_id,
                "created_at": v["created_at"],
            }
        )
    return items


async def delete_job_matching(
    db: AsyncSession,
    *,
    job_matching_id: str,
    user_id: str,
) -> bool:
    """Delete a job matching record owned by ``user_id``.

    V2 module 6 / task 6-8: history cleanup. Returns True if a row was
    actually deleted, False if the id is missing or belongs to another
    user. The API layer maps False to a 404 (intentionally
    indistinguishable from a missing id, to avoid leaking that the id
    exists — same posture as the other endpoints, P0-2 fix).

    删除匹配历史时保留已经进入简历库的独立匹配简历；面试指南显式删除，
    ApplicationPack 和 JobMatchingChatMessage 由 FK ``ON DELETE CASCADE``
    自动级联删除。

    Related chat messages are removed automatically by the FK
    ``ON DELETE CASCADE`` constraint (see model definitions).
    """
    jm = await get_job_matching(
        db, job_matching_id=job_matching_id, user_id=user_id
    )
    if jm is None:
        return False

    # 匹配生成简历是独立资产，删除匹配历史时保留简历本身及文件。
    await db.execute(
        delete(InterviewGuide).where(
            InterviewGuide.job_matching_id == job_matching_id
        )
    )
    # ApplicationPack、JobMatchingChatMessage 由 FK CASCADE 自动删除。

    await db.delete(jm)
    await db.commit()

    return True


async def run_job_analysis(
    db: AsyncSession,
    *,
    job_matching_id: str,
) -> JobMatching:
    """Run the full job analysis pipeline:
    1. Extract job content from image using Vision LLM (if not already provided)
    2. Analyze matching between resume and job
    """
    from app.llm.chains.job_analyzer import analyze_job_matching, extract_job_content
    from app.services.resume_service import backfill_file_url

    jm = await db.get(JobMatching, job_matching_id)
    if jm is None:
        raise ValueError("Job matching not found")

    resume = await db.get(Resume, jm.resume_id)
    if resume is None:
        raise ValueError("Resume not found")

    backfill_file_url(resume)

    try:
        await _real_pipeline(db, jm=jm, resume=resume)
    except JobContentExtractionError as e:
        # V2 module 6 / task 6-3: distinguish the two OCR failure
        # paths so the frontend / DB inspection can tell apart an
        # infrastructure problem from a user-uploaded wrong image.
        # Persist the message verbatim — it's already human-readable.
        jm.status = JobMatchingStatus.FAILED
        jm.error_message = e.message[:500]
        log.warning(
            "job_matching_failed_ocr",
            job_matching_id=jm.id,
            reason=e.reason,
            message=e.message,
        )
        await db.commit()
        # Re-raise as a domain exception so the HTTP layer surfaces
        # the right code (job_extraction_failed:ocr_unavailable /
        # job_extraction_failed:not_job_posting). The frontend uses
        # the code to decide whether to offer a retry button.
        raise
    except Exception as e:
        jm.status = JobMatchingStatus.FAILED
        jm.error_message = f"分析失败：{type(e).__name__}: {str(e)}"[:500]
        log.exception("job_matching_failed_unexpected", job_matching_id=jm.id)
        await db.commit()
        raise

    await db.refresh(jm)
    return jm


async def _get_resume_paragraphs(
    db: AsyncSession,
    *,
    resume: Resume,
    user_id: str,
) -> list[dict[str, Any]]:
    """获取简历段落列表，优先从 documents 表读（已渲染缓存），回退到 _extract_paragraphs。

    与 ANALYZE 阶段（job_matching_pipeline._analyze_stream_gen）保持一致的
    取数策略：docx 简历的 resumes.raw_text/parsed_json 可能为空（仅 documents
    表有 paragraphs_json），必须走 documents 表才能拿到完整简历内容，否则
    analyze_job_matching 拿到空简历 → match_score=0。

    回退路径下载原 docx 并提取段落 —— 仅在用户从未渲染预览时触发（罕见）。
    """
    doc = await db.scalar(
        select(Document)
        .where(Document.resume_id == resume.id, Document.user_id == user_id)
        .order_by(Document.created_at.desc())
        .limit(1)
    )
    if doc and doc.paragraphs_json:
        return list(doc.paragraphs_json.get("items", []))
    # 回退：下载原 docx 提取段落
    url = resume.file_url or public_url(resume.file_key)
    docx_bytes = await download_bytes(url)
    return await asyncio.to_thread(_extract_paragraphs, docx_bytes)


def _build_resume_text_for_analysis(
    resume: Resume,
    paragraphs: list[dict[str, Any]],
) -> str:
    """构造传给 analyze_job_matching 的简历文本。

    优先级：
      1. documents.paragraphs_json 的段落正文（docx 简历的主路径，预览渲染
         时填充；raw_text/parsed_json 为空时仍可用）
      2. resume.parsed_json（PDF 简历通常有值）
      3. resume.raw_text（最后兜底）

    任一非空即返回；全空返回 ""（调用方 LLM 会给出"简历内容缺失"的分析，
    而不是静默产生 match_score=0）。
    """
    if paragraphs:
        lines = [(p.get("text") or "").strip() for p in paragraphs]
        text = "\n".join(lines)
        if text.strip():
            return text
    if resume.parsed_json:
        return json.dumps(resume.parsed_json, ensure_ascii=False, indent=2)
    return resume.raw_text or ""


async def _real_pipeline(
    db: AsyncSession,
    *,
    jm: JobMatching,
    resume: Resume,
) -> None:
    """Real analysis pipeline using LLM."""
    from app.llm.chains.job_analyzer import analyze_job_matching, extract_job_content

    # Step 1: Extract job content from image(s) (if not already provided)
    if not jm.job_content:
        # V2 module 6 / task 6-7: prefer the explicit multi-key list
        # when present, otherwise fall back to the legacy single key.
        image_keys: list[str] = list(jm.job_image_keys or [])
        if not image_keys and jm.job_image_key:
            image_keys = [jm.job_image_key]
        if not image_keys:
            raise ValueError("No job content or image key provided")

        jm.status = JobMatchingStatus.EXTRACTING
        await db.commit()

        # Run OCR on every screenshot and concatenate in order so the
        # downstream LLM sees a single coherent JD even when the user
        # uploaded the same job posting in multiple screenshots.
        #
        # V2 module 6 / task 6-7: the heuristic job-posting check is
        # skipped per-image (passing skip_heuristic=True) because the
        # user can mix company-info screenshots (no recruitment
        # keywords) with the actual JD screenshots. We run the
        # heuristic on the concatenated content below — at least ONE
        # chunk passing is enough to accept the whole upload.
        from app.llm.chains.job_analyzer import (
            _looks_like_job_posting,
        )

        ocr_chunks: list[str] = []
        for key in image_keys:
            # Use the public OSS URL (not signed) for OCR access. The
            # signed variant includes ?OSSAccessKeyId=...&Signature=...
            # which gets serialized as a nested query param in the OCR
            # RecognizeGeneral request and exceeds the API gateway's
            # URL-length limit (~2KB), causing the gateway to reject with
            # `InvalidProduct.NotFound`. The public URL is short (~80
            # chars) and works as long as the bucket is public-read.
            image_url = public_url(key)
            chunk = await extract_job_content(image_url, skip_heuristic=True)
            if chunk:
                ocr_chunks.append(chunk)

        if not ocr_chunks:
            # extract_job_content already raised on failure paths; if
            # we got here with no chunks, every image silently
            # returned empty (shouldn't happen with the current OCR
            # impl, but defend against it). Re-raise a generic
            # extraction error so the matching is marked FAILED.
            from app.core.exceptions import JobContentExtractionError
            raise JobContentExtractionError(
                "所有岗位截图均未能识别出文字内容。",
                reason="ocr_unavailable",
            )

        combined = "\n\n".join(ocr_chunks)
        # Heuristic check on the COMBINED content. As long as the
        # combined text is long enough OR contains at least one
        # recruitment keyword, accept the upload. The previous
        # per-image check was too strict for the new "company +
        # position" upload layout, where the company-intro chunk
        # alone does not look like a job posting.
        looks_like_job, heuristic_reason = _looks_like_job_posting(combined)
        if not looks_like_job:
            log.warning(
                "combined_content_not_job_posting",
                reason=heuristic_reason,
                length=len(combined),
                chunk_count=len(ocr_chunks),
            )
            from app.core.exceptions import JobContentExtractionError
            raise JobContentExtractionError(
                "合并后的内容不像招聘信息。"
                f"原因：{heuristic_reason}。"
                "请确认上传的是招聘平台的岗位截图（包含岗位职责、要求、薪资等）。",
                reason="not_job_posting",
            )

        jm.job_content = combined
        await db.commit()

    # Step 2: Analyze matching
    jm.status = JobMatchingStatus.ANALYZING
    await db.commit()

    # 无论用户选择上传简历还是匹配生成简历，它们现在都是独立 Resume；
    # 统一从 Resume + Document 读取本体内容，避免再次匹配时回退到旧版本表。
    paragraphs = await _get_resume_paragraphs(
        db, resume=resume, user_id=jm.user_id
    )
    resume_text = _build_resume_text_for_analysis(resume, paragraphs)
    if not resume_text.strip():
        log.warning(
            "analyze_resume_text_empty",
            job_matching_id=jm.id,
            resume_id=resume.id,
            raw_text_len=len(resume.raw_text or ""),
            has_parsed_json=bool(resume.parsed_json),
            paragraphs_count=len(paragraphs),
        )

    analysis = await analyze_job_matching(resume_text, jm.job_content)

    jm.requirement_summary = analysis.get("requirement_summary", "")
    jm.match_score = analysis.get("match_score", 0)
    jm.match_details = analysis.get("match_details", {})
    jm.risk_analysis = analysis.get("risk_analysis", "")
    jm.strategy = analysis.get("strategy", "")

    jm.status = JobMatchingStatus.DONE
    await db.commit()
