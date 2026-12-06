"""Job-matching pipeline routes.

The right-side matching area automatically runs analysis → generated resume.
Interview guides and application packs are optional, independently triggered
artifacts after the resume is ready. Free conversation and post-generation
iterative resume modification are intentionally not exposed.
"""
from __future__ import annotations

import asyncio
import json
import re
from typing import Any

from fastapi import APIRouter, Query
from fastapi.responses import StreamingResponse
from sqlalchemy import select

from app.core.deps import CurrentUser, DbSession
from app.core.exceptions import ConflictError, NotFoundError, ValidationError
from app.core.logging import get_logger
from app.models import (
    InterviewGuide,
    InterviewGuideStatus,
    JobMatching,
    JobMatchingChatMessageKind,
    JobMatchingPhase,
    JobMatchingStatus,
    Resume,
    ResumeSection,
)
from app.schemas.resume import ResumeRead
from app.schemas.resume_version import (
    ApplyVersionRequest,
    ApplyVersionResponse,
    MatchedResumeVersionItem,
    MatchedResumeVersionListResponse,
    ResumeVersionListResponse,
    ResumeVersionRead,
    VersionPreviewResponse,
)
from app.services.docx_service import (
    _normalize,
    build_full_docx,
    count_pdf_pages,
    docx_to_pdf,
    render_version_preview,
)
from app.services.docx_builder import (
    apply_density_to_docx,
    build_docx_from_scratch,
)
from app.services.job_matching_chat_service import (
    _get_owned_job_matching,
    _new_id,
    _sse,
)
from app.services.job_matching_orchestrator import (
    advance_phase,
    assert_phase,
    emit_system_notice,
    persist_phase_message,
)
from app.services.job_service import _get_resume_paragraphs, list_match_generated_versions
from app.services.matched_resume_service import (
    confirm_matched_resume,
    create_matched_resume,
)
from app.storage.oss import download_bytes, public_url, signed_url, upload_bytes

log = get_logger("job_matching_pipeline")

router = APIRouter(tags=["job-matching-pipeline"])

_DOCX_CONTENT_TYPE = (
    "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
)
_PDF_CONTENT_TYPE = "application/pdf"


# ============================================================
# Feature flag: 区域驱动 JD 改写流程（REFACTORING PHASE）
#
# 控制 RESUME_GENERATE 阶段是否走新的「基于用户框选区域 + 按 region_type
# 专用策略」改写流程。True = 新流程优先（带 legacy_fallback 自动兜底），
# False = 完全走旧的 monolithic full_resume_rewriter。
#
# 上线初期保持 True，同时保留 legacy_fallback。如果新流程在任何一步降级
# （无 regions 数据），会自动回退到旧流程，不影响用户体验。稳定后可移除
# 此 flag 并删除旧 full_resume_rewriter 相关代码。
# ============================================================
USE_REGION_DRIVEN_REWRITE: bool = True


# ============================================================
# Helpers
# ============================================================


def _generate_version_id() -> str:
    return _new_id("rv")  # "rv_" + 20 chars


def _generate_guide_id() -> str:
    return _new_id("ig")  # "ig_" + 20 chars


# ============================================================
# 匹配模式 1 页约束：自适应压缩管线
# （详见 docs/superpowers/specs/2026-08-18-matched-resume-page-control-and-traceability-design.md §5）
#
# 阶段 B：apply_density_to_docx(compact)  → count_pdf_pages → 命中即止
# 阶段 C：apply_density_to_docx(ultra)    → count_pdf_pages → 命中即止
# 阶段 D：LLM compact_rewrites + build_full_docx + apply_density(ultra)
#                                              → count_pdf_pages → 命中即止
# 阶段 E：降级到 build_docx_from_scratch(ultra)（标准结构化模板）
#
# 失败降级：每个阶段失败时跳过进入下一阶段；全部失败时保留 new_docx 不变，
# compression_status 标记为最后尝试的状态（density_ultra / content_compacted / downgraded）。
# count_pdf_pages 返回 -1（LibreOffice 失败）时视为 1 页（跳过压缩）。
# ============================================================


async def _apply_compression_pipeline(
    *,
    db,
    new_docx: bytes,
    rewrites: list[dict[str, Any]],
    docx_bytes: bytes,
    jm,
    job_matching_id: str,
    emit_progress,
) -> tuple[bytes, list[dict[str, Any]], str, int]:
    """匹配模式 1 页约束压缩管线。

    阶段顺序：B 排版压缩(compact) → C 排版压缩(ultra) → D 内容精简 → E 降级标准模板。
    任一阶段命中 ≤1 页即返回。失败时跳过进入下一阶段。

    Args:
        db: AsyncSession（用于阶段 E 读取 user_profile_source）
        new_docx: build_full_docx 输出的初始 docx bytes
        rewrites: 当前 rewrites 列表（阶段 D 内容精简会更新此列表）
        docx_bytes: 原始 docx bytes（build_full_docx 与降级重新生成时使用）
        jm: JobMatching 记录（用于 jd_content / requirement_summary / user_id / resume）
        job_matching_id: 用于日志
        emit_progress: async callable，接收 str 进度文案（推到 SSE delta）

    Returns:
        (final_docx, final_rewrites, compression_status, final_page_count)
        - final_docx: 压缩后的 docx bytes（或原始 new_docx 若不需压缩）
        - final_rewrites: 压缩后 rewrites（阶段 D 内容精简会更新；其他阶段不变）
        - compression_status: "none" / "density_compact" / "density_ultra"
          / "content_compacted" / "downgraded_to_standard_template"
        - final_page_count: 最终页数（探测失败时返回 -1）
    """
    # 初始页数探测
    initial_pages = await count_pdf_pages(new_docx)
    if initial_pages != -1 and initial_pages <= 1:
        # 不需要压缩
        return new_docx, rewrites, "none", initial_pages

    final_docx = new_docx
    final_rewrites = rewrites
    compression_status = "none"
    final_page_count = initial_pages

    # 阶段 B/C：排版压缩（compact → ultra）
    for density in ("compact", "ultra"):
        await emit_progress(f"正在尝试 {density} 排版压缩…")
        try:
            compressed = await asyncio.to_thread(
                apply_density_to_docx, final_docx, density
            )
            pages = await count_pdf_pages(compressed)
            if pages != -1 and pages <= 1:
                final_docx = compressed
                compression_status = f"density_{density}"
                final_page_count = pages
                log.info(
                    "matched_resume_compressed_by_density",
                    density=density,
                    pages=pages,
                    job_matching_id=job_matching_id,
                )
                return final_docx, final_rewrites, compression_status, final_page_count
            # 仍 >1 页：保留 compressed 作为下一阶段输入
            final_docx = compressed
            compression_status = f"density_{density}"
            final_page_count = pages if pages != -1 else final_page_count
        except Exception:
            log.exception(
                "apply_density_failed",
                density=density,
                job_matching_id=job_matching_id,
            )

    # 阶段 D：内容精简（LLM compact_rewrites）
    if final_page_count > 1:
        await emit_progress("正在精简内容…")
        try:
            from app.llm.chains.compact_rewriter import astream_compact_rewrites

            compacted_rewrites = await astream_compact_rewrites(
                rewrites=final_rewrites,
                jd_content=jm.job_content or "",
                requirement_summary=jm.requirement_summary,
            )
            # 用精简后 rewrites 重新 build_full_docx + apply_density(ultra)
            rebuilt = await asyncio.to_thread(
                build_full_docx, docx_bytes, compacted_rewrites
            )
            rebuilt = await asyncio.to_thread(
                apply_density_to_docx, rebuilt, "ultra"
            )
            pages = await count_pdf_pages(rebuilt)
            if pages != -1 and pages <= 1:
                final_docx = rebuilt
                final_rewrites = compacted_rewrites
                compression_status = "content_compacted"
                final_page_count = pages
                log.info(
                    "matched_resume_compressed_by_content",
                    pages=pages,
                    job_matching_id=job_matching_id,
                )
                return final_docx, final_rewrites, compression_status, final_page_count
            # 仍 >1 页：保留 rebuilt 作为降级输入
            final_docx = rebuilt
            final_rewrites = compacted_rewrites
            compression_status = "content_compacted"
            final_page_count = pages if pages != -1 else final_page_count
        except Exception:
            log.exception(
                "compact_rewrites_failed",
                job_matching_id=job_matching_id,
            )

    # 阶段 E：降级到标准模板（build_docx_from_scratch）
    if final_page_count > 1:
        await emit_progress("压缩后仍超 1 页，正在切换标准模板重新排版…")
        try:
            sections_input = _convert_rewrites_to_sections(
                rewrites=final_rewrites,
                paragraphs=[],  # 暂不传原 paragraphs，用 rewrites 内容构造
                protected_indices=set(),  # 降级时无 protected 概念
            )
            basic, socials = await _fetch_user_basic_socials(
                db=db,
                user_id=jm.user_id,
                resume=jm.resume,
            )
            # build_docx_from_scratch 是 keyword-only 参数（* 强制），通过
            # lambda 包装成无参 callable 给 asyncio.to_thread 调用。
            def _build_downgraded() -> bytes:
                return build_docx_from_scratch(
                    basic=basic,
                    socials=socials,
                    career_intention="",
                    sections=sections_input,
                    density="ultra",
                )

            downgraded_docx = await asyncio.to_thread(_build_downgraded)
            pages = await count_pdf_pages(downgraded_docx)
            final_docx = downgraded_docx
            compression_status = "downgraded_to_standard_template"
            final_page_count = pages if pages != -1 else 2
            log.info(
                "matched_resume_downgraded_to_standard_template",
                pages=final_page_count,
                job_matching_id=job_matching_id,
            )
        except Exception:
            log.exception(
                "downgrade_failed",
                job_matching_id=job_matching_id,
            )
            # 保留 final_docx 不变；compression_status 仍为最后尝试的状态

    return final_docx, final_rewrites, compression_status, final_page_count


def _convert_rewrites_to_sections(
    *,
    rewrites: list[dict[str, Any]],
    paragraphs: list[dict[str, Any]],
    protected_indices: set[int],
) -> list[dict[str, Any]]:
    """把 rewrites 列表转换为 build_docx_from_scratch 所需的 sections 结构。

    降级阶段使用：当 build_full_docx + apply_density(ultra) + 内容精简后
    仍 >1 页时，把 rewrites 内容按 ResumeSection 分组重新构造 sections，
    交给 build_docx_from_scratch 用标准结构化模板重新排版（不受原 docx
    模板视觉约束，密度统一为 ultra）。

    简化策略：把所有 rewrite 段落按 category "experience" 归为一组，
    protected 段落（含 basic info）单独归入 "personal_info" 与 "education"。
    未分组 rewrite 段落归入 "other"。
    """
    sections: list[dict[str, Any]] = []
    experience_content_parts: list[str] = []
    other_content_parts: list[str] = []

    for r in rewrites:
        new_text = (r.get("new_text") or "").strip()
        if not new_text:
            continue
        # 简化：所有 rewrite 段落归入 experience section
        experience_content_parts.append(new_text)

    if experience_content_parts:
        sections.append({
            "category": "experience",
            "label": "工作与项目经历",
            "content": "\n".join(experience_content_parts),
            "focus_points": [],
        })

    if other_content_parts:
        sections.append({
            "category": "other",
            "label": "其他",
            "content": "\n".join(other_content_parts),
            "focus_points": [],
        })

    return sections


async def _fetch_user_basic_socials(
    db, *, user_id: str, resume
) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    """获取用户 basic 信息和 socials 列表，供 build_docx_from_scratch 使用。

    优先从 user_profile_source 读取；无则从 resume 的 protected 段落正则
    提取电话/邮箱，姓名用"简历"占位。
    """
    import re

    basic: dict[str, Any] = {
        "name": "简历",
        "phone": "",
        "email": "",
        "location": "",
    }
    socials: list[dict[str, Any]] = []

    # 尝试从 user_profile_source 读取
    if db is not None:
        try:
            from app.models import UserProfileSource
            from sqlalchemy import select

            profile = await db.scalar(
                select(UserProfileSource).where(
                    UserProfileSource.user_id == user_id
                )
            )
            if profile:
                # UserProfileSource 字段名以实际模型为准（暂用 parsed_json 兜底）
                parsed = profile.parsed_json or {}
                if parsed.get("name"):
                    basic["name"] = parsed["name"]
                if parsed.get("phone"):
                    basic["phone"] = parsed["phone"]
                if parsed.get("email"):
                    basic["email"] = parsed["email"]
                if parsed.get("location"):
                    basic["location"] = parsed["location"]
        except Exception:
            log.exception("fetch_user_basic_from_profile_failed", user_id=user_id)

    # 兜底：从 resume parsed_json 的段落正则提取电话/邮箱
    if not basic["phone"] or not basic["email"]:
        try:
            parsed = resume.parsed_json or {}
            paragraphs = parsed.get("paragraphs") or []
            all_text = " ".join(
                p.get("text", "") for p in paragraphs if isinstance(p, dict)
            )
            if not basic["phone"]:
                m = re.search(r"1[3-9]\d{9}", all_text)
                if m:
                    basic["phone"] = m.group(0)
            if not basic["email"]:
                m = re.search(
                    r"[a-zA-Z0-9._%+-]+@[a-zA-Z0-9.-]+\.[a-zA-Z]{2,}",
                    all_text,
                )
                if m:
                    basic["email"] = m.group(0)
            # 姓名兜底：取首段第一个非空白字符串（≤ 10 字）
            if basic["name"] == "简历" and paragraphs:
                first_text = paragraphs[0].get("text", "").strip()
                if first_text and len(first_text) <= 10:
                    basic["name"] = first_text
        except Exception:
            log.exception("fetch_user_basic_from_resume_failed", user_id=user_id)

    return basic, socials


async def _compute_protected_indices(
    db,
    *,
    resume: Resume,
    paragraphs: list[dict[str, Any]],
) -> set[int]:
    """计算头部+教育段落的索引集合（保持原样不重写）。

    走 ``ResumeSection.category``（固定枚举 personal_info/education，非
    section_type 自由标签）。用 fuzzy 文本匹配（containment / prefix，复用
    ``docx_service._normalize``）把 section.raw_text 按行映射到 docx 段落
    index。匹配到的 index 加入 protected_indices，LLM 不改写这些段落。
    """
    sections = await db.scalars(
        select(ResumeSection).where(ResumeSection.resume_id == resume.id)
    )
    protected: set[int] = set()
    protected_categories = {"personal_info", "education"}
    para_norm = [(p["index"], _normalize(p.get("text", ""))) for p in paragraphs]

    for sec in sections:
        if (sec.category or "") not in protected_categories:
            continue
        sec_text = sec.raw_text or ""
        # 按行匹配，提高命中率（section 可能含多段）
        for line in sec_text.split("\n"):
            line_norm = _normalize(line)
            if not line_norm or len(line_norm) < 4:
                continue
            for pidx, ptext in para_norm:
                if not ptext:
                    continue
                if line_norm in ptext or ptext in line_norm:
                    protected.add(pidx)
                    break
                if (
                    len(line_norm) >= 8
                    and len(ptext) >= 8
                    and line_norm[:8] == ptext[:8]
                ):
                    protected.add(pidx)
                    break

    # 兜底：正则匹配电话号码/邮箱，防止 fuzzy match 遗漏导致个人信息丢失。
    # 场景：简历中电话和邮箱在同一个段落、或排版格式与 raw_text 不一致时，
    # 行级 fuzzy match 可能漏掉，但电话号码/邮箱的模式是明确的，正则兜底。
    _PHONE_RE = re.compile(r"1[3-9]\d{9}")
    _EMAIL_RE = re.compile(r"[a-zA-Z0-9._%+\-]+@[a-zA-Z0-9.\-]+\.[a-zA-Z]{2,}")
    for p in paragraphs:
        text = p.get("text", "")
        if _PHONE_RE.search(text) or _EMAIL_RE.search(text):
            protected.add(p["index"])

    return protected


async def _build_section_comparisons(
    db,
    *,
    resume_id: str,
    paragraphs: list[dict[str, Any]],
    rewrites: list[dict[str, Any]],
    protected_indices: set[int],
) -> list[dict[str, Any]]:
    """把 rewrites 按 ResumeSection 分组，生成分部分对比数据（P2）。

    供前端 ResumeVersionCard 展示"原简历 vs 适配版本"对比：每个 section 一块，
    含若干 ``{paragraph_index, original_text, new_text, reason}``。

    段落归属 section 用 fuzzy 文本匹配（复用 ``_compute_protected_indices`` 的
    containment / prefix 规则，按 section.order 升序取首个匹配，避免重复归属）。
    未匹配上的 rewrite 归入"其他"分组；protected_indices 中的段落（头部+教育）
    以 ``reason="保留原样"`` 展示，让用户看到完整结构与保留范围。

    Returns:
        ``[{section_label, section_type, category, items: [...]}]``，按
        section.order 升序，"其他"分组最后。items 内按 paragraph_index 升序。
    """
    sections = await db.scalars(
        select(ResumeSection)
        .where(ResumeSection.resume_id == resume_id)
        .order_by(ResumeSection.order.asc())
    )
    sections_list = list(sections.all())

    # paragraph_index → 原文 text / 归一化文本
    para_text_by_idx: dict[int, str] = {
        p["index"]: p.get("text", "") for p in paragraphs
    }
    para_norm_by_idx: list[tuple[int, str]] = [
        (p["index"], _normalize(p.get("text", ""))) for p in paragraphs
    ]

    # paragraph_index → 归属 section（按 section.order 取首个匹配，避免重复）
    para_to_sec_idx: dict[int, int] = {}
    for sec_idx, sec in enumerate(sections_list):
        sec_text = sec.raw_text or ""
        for line in sec_text.split("\n"):
            line_norm = _normalize(line)
            if not line_norm or len(line_norm) < 4:
                continue
            for pidx, ptext in para_norm_by_idx:
                if pidx in para_to_sec_idx or not ptext:
                    continue
                if line_norm in ptext or ptext in line_norm:
                    para_to_sec_idx[pidx] = sec_idx
                    break
                if (
                    len(line_norm) >= 8
                    and len(ptext) >= 8
                    and line_norm[:8] == ptext[:8]
                ):
                    para_to_sec_idx[pidx] = sec_idx
                    break

    # rewrite 按 paragraph_index 索引（便于查询）
    rewrite_by_idx: dict[int, dict[str, Any]] = {
        r["paragraph_index"]: r for r in rewrites
    }

    def _make_item(pidx: int) -> dict[str, Any] | None:
        orig = para_text_by_idx.get(pidx, "")
        if pidx in rewrite_by_idx:
            rw = rewrite_by_idx[pidx]
            return {
                "paragraph_index": pidx,
                "original_text": orig,
                "new_text": rw.get("new_text", ""),
                "reason": rw.get("reason", ""),
                # 匹配模式三层溯源：透传 LLM 标注的 KB 引用索引（["KB-1"]）。
                # 其他重写路径不输出该字段，默认空列表。
                "knowledge_sources": rw.get("knowledge_sources", []) or [],
            }
        if pidx in protected_indices:
            # 头部+教育：保持原样，让用户看到完整保留范围
            return {
                "paragraph_index": pidx,
                "original_text": orig,
                "new_text": orig,
                "reason": "保留原样",
                "knowledge_sources": [],
            }
        return None  # 非保护且无 rewrite（LLM 遗漏），跳过

    # 按 section 归集 items
    section_items: dict[int, list[dict[str, Any]]] = {}
    other_items: list[dict[str, Any]] = []
    for pidx, sec_idx in para_to_sec_idx.items():
        item = _make_item(pidx)
        if item is not None:
            section_items.setdefault(sec_idx, []).append(item)
    # 未匹配 section 的 rewrite → "其他"
    for pidx in rewrite_by_idx:
        if pidx in para_to_sec_idx:
            continue
        item = _make_item(pidx)
        if item is not None:
            other_items.append(item)

    # 组装结果：按 section.order 升序，"其他"最后
    result: list[dict[str, Any]] = []
    for sec_idx, sec in enumerate(sections_list):
        items = section_items.get(sec_idx, [])
        if not items:
            continue
        items.sort(key=lambda it: it["paragraph_index"])
        result.append({
            "section_label": sec.section_type or sec.category or "未命名分组",
            "section_type": sec.section_type or "",
            "category": sec.category or "",
            "items": items,
        })
    if other_items:
        other_items.sort(key=lambda it: it["paragraph_index"])
        result.append({
            "section_label": "其他",
            "section_type": "其他",
            "category": "other",
            "items": other_items,
        })
    return result


def _markdown_to_docx(markdown: str) -> bytes:
    """简单的 markdown → docx 转换（供面试指南导出）。

    支持 #/##/### 标题、- / * 列表、普通段落。不处理表格/代码块等复杂语法
    （面试指南 markdown 不含这些）。用 python-docx 生成。
    """
    from docx import Document as DocxDocument  # type: ignore[import-untyped]
    from io import BytesIO

    doc = DocxDocument()
    for line in markdown.split("\n"):
        stripped = line.strip()
        if not stripped:
            continue
        if stripped.startswith("### "):
            doc.add_heading(stripped[4:], level=3)
        elif stripped.startswith("## "):
            doc.add_heading(stripped[3:], level=2)
        elif stripped.startswith("# "):
            doc.add_heading(stripped[2:], level=1)
        elif stripped.startswith("- ") or stripped.startswith("* "):
            doc.add_paragraph(stripped[2:], style="List Bullet")
        else:
            doc.add_paragraph(stripped)
    buf = BytesIO()
    doc.save(buf)
    return buf.getvalue()


# ============================================================
# 1. ANALYZE — 流式整体分析
# ============================================================


@router.post("/job-matchings/{job_matching_id}/analyze/stream")
async def stream_job_analysis(
    job_matching_id: str,
    user: CurrentUser,
    db: DbSession,
) -> StreamingResponse:
    """ANALYZE 阶段：基于已生成 match_details 流式输出整体分析 markdown。

    前置：jm.status=DONE（分析任务已完成）+ phase=ANALYZE。
    完成：持久化 ANALYSIS 消息 → advance_phase(RESUME_GENERATE) →
    emit_system_notice → yield done(含 phase)。
    """
    return StreamingResponse(
        _analyze_stream_gen(db, job_matching_id=job_matching_id, user=user),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


async def _analyze_stream_gen(db, *, job_matching_id: str, user):
    from app.core.concurrency import acquire_inflight_slot, release_inflight_slot
    from app.llm.chains.job_analyzer_stream import astream_job_analysis

    user_id = user.id

    jm = await _get_owned_job_matching(
        db, job_matching_id=job_matching_id, current_user_id=user_id
    )
    # 前置校验：分析任务必须已完成（有 match_details），且仍在 ANALYZE 阶段
    if jm.status != JobMatchingStatus.DONE.value:
        yield _sse("error", {"message": "岗位分析尚未完成，请稍后再试。"})
        return
    try:
        assert_phase(jm, JobMatchingPhase.ANALYZE.value)
    except ConflictError as e:
        yield _sse("error", {"message": e.message})
        return

    acquired = await acquire_inflight_slot(user_id)
    if not acquired:
        yield _sse("error", {"message": "您已有正在进行的 AI 任务，请等待完成后再试。"})
        return

    collected: list[str] = []
    normal_completion = False
    try:
        yield _sse("meta", {"phase": jm.phase})
        # P1：拉取完整简历段落注入 prompt，避免 parsed_json 不完整时
        # LLM 拿不到简历内容（出现"简历信息完全缺失"的错误分析）。
        paragraphs = await _get_resume_paragraphs(
            db, resume=jm.resume, user_id=user_id
        )
        async for delta in astream_job_analysis(
            parsed_json=jm.resume.parsed_json,
            match_score=jm.match_score or 0,
            requirement_summary=jm.requirement_summary,
            match_details=jm.match_details,
            risk_analysis=jm.risk_analysis,
            strategy=jm.strategy,
            resume_paragraphs=paragraphs,
        ):
            collected.append(delta)
            yield _sse("delta", {"content": delta})
        normal_completion = True
    except Exception as e:
        log.exception("analyze_stream_failed", job_matching_id=job_matching_id)
        yield _sse("error", {"message": str(e)[:200]})
    finally:
        await release_inflight_slot(user_id)
        if normal_completion and collected:
            analysis_text = "".join(collected)
            # 持久化 ANALYSIS 消息
            await persist_phase_message(
                db,
                job_matching_id=job_matching_id,
                kind=JobMatchingChatMessageKind.ANALYSIS.value,
                content=analysis_text,
            )
            # 推进 phase + 系统提示
            await advance_phase(
                db,
                job_matching_id=job_matching_id,
                current_user_id=user_id,
                target_phase=JobMatchingPhase.RESUME_GENERATE.value,
            )
            await emit_system_notice(
                db,
                job_matching_id=job_matching_id,
                content="接下来针对该 JD 为你重新生成简历（保留个人信息与教育背景），请选择并应用版本。",
            )
            yield _sse("done", {"phase": JobMatchingPhase.RESUME_GENERATE.value})


# ============================================================
# 2. RESUME_GENERATE — 流式生成简历版本
# ============================================================


@router.post("/job-matchings/{job_matching_id}/resume-variants/stream")
async def stream_resume_variant(
    job_matching_id: str,
    user: CurrentUser,
    db: DbSession,
) -> StreamingResponse:
    """RESUME_GENERATE 阶段：流式生成 1 个简历版本（首版，保留头部+教育）。

    前置：phase=RESUME_GENERATE。
    流式 yield 进度文本（delta）→ 最终解析 rewrites → 创建独立 Resume
    （未命名未确认，缓存 rewrites + protected_indices）→ 写 RESUME_CARD 消息 →
    yield done(含 vid)。**不推进 phase**（apply 时才推进到 GUIDE_GENERATE）。
    """
    return StreamingResponse(
        _resume_variant_stream_gen(db, job_matching_id=job_matching_id, user=user),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


async def _resume_variant_stream_gen(db, *, job_matching_id: str, user):
    from app.core.concurrency import acquire_inflight_slot, release_inflight_slot
    from app.llm.chains.full_resume_rewriter import astream_full_resume_rewrite

    user_id = user.id

    jm = await _get_owned_job_matching(
        db, job_matching_id=job_matching_id, current_user_id=user_id
    )
    try:
        assert_phase(jm, JobMatchingPhase.RESUME_GENERATE.value)
    except ConflictError as e:
        yield _sse("error", {"message": e.message})
        return

    acquired = await acquire_inflight_slot(user_id)
    if not acquired:
        yield _sse("error", {"message": "您已有正在进行的 AI 任务，请等待完成后再试。"})
        return

    resume = jm.resume
    rewrites: list[dict[str, Any]] = []
    summary: str = ""
    normal_completion = False
    # New: orchestration context
    prepared = None  # type: ignore[assignment]
    region_source: str = "legacy"  # "user_boxed" | "auto_synthesized" | "legacy"
    try:
        # 准备重写上下文
        paragraphs = await _get_resume_paragraphs(db, resume=resume, user_id=user_id)

        # 构建用户知识库根基信息（从所有简历提取 + 手动补充的优势/评价/技能/经历），
        # 注入 LLM prompt 作为"用户根基"，让匹配重写基于候选人真实全量经历而非仅当前简历。
        # 使用带 [KB-N] 索引版本：LLM 输出每段 rewrite 时返回 knowledge_sources
        # 标注引用，供前端三层溯源对比 modal 中栏展示「该段引用了哪些 KB 项」。
        from app.services.knowledge_node_service import (
            build_knowledge_context_with_indices,
        )
        knowledge_context, knowledge_items = await build_knowledge_context_with_indices(
            db, user_id=user_id
        )
        if knowledge_context:
            log.info(
                "knowledge_context_injected",
                job_matching_id=job_matching_id,
                context_len=len(knowledge_context),
                kb_items_count=len(knowledge_items),
            )

        # ------------------------------------------------------------------
        # NEW: Region-driven rewrite path (orchestrator)
        # ------------------------------------------------------------------
        use_region_flow = False
        if USE_REGION_DRIVEN_REWRITE:
            from app.services.jd_region_rewrite_orchestrator import (
                PreparedRegions,
                RegionRewriteOutcome,
                merge_region_rewrites,
                prepare_target_regions,
                run_parallel_region_rewrites,
            )

            prepared = await prepare_target_regions(
                db, resume=resume, user_id=user_id, paragraphs=paragraphs
            )
            region_source = prepared.source

            if prepared.source != "legacy_fallback" and prepared.target_regions:
                use_region_flow = True
            elif prepared.source == "legacy_fallback":
                log.info(
                    "resume_variant_fallback_legacy",
                    job_matching_id=job_matching_id,
                    reason="no regions data",
                )
            else:
                # Prepared but no target rewrite regions (only personal/education).
                # Produce empty rewrites immediately — don't need to call LLM,
                # the final docx will be identical to the original. Still route
                # through the rest of the pipeline so the generated Resume is created
                # and the UI flow stays consistent.
                log.info(
                    "resume_variant_no_target_regions",
                    job_matching_id=job_matching_id,
                )

        # protected_indices: NEW flow derives them from non-target regions
        # (personal / education / awards / other = untouched). OLD flow
        # computes them via fuzzy match (legacy behavior).
        if use_region_flow and prepared is not None:
            protected_indices: set[int] = set()
            for r in prepared.regions:
                if r.get("type") not in {"work", "project", "skills", "summary"}:
                    for i in r.get("paragraph_indices") or []:
                        if isinstance(i, int):
                            protected_indices.add(i)
            # Fallback: still run legacy regex-based phone/email guard so
            # we don't accidentally rewrite a contact paragraph that the
            # regions missed. Uses existing helper.
            _PHONE_RE = re.compile(r"1[3-9]\d{9}")
            _EMAIL_RE = re.compile(r"[a-zA-Z0-9._%+\-]+@[a-zA-Z0-9.\-]+\.[a-zA-Z]{2,}")
            for p in paragraphs:
                text = p.get("text", "")
                if _PHONE_RE.search(text) or _EMAIL_RE.search(text):
                    protected_indices.add(p["index"])
        else:
            protected_indices = await _compute_protected_indices(
                db, resume=resume, paragraphs=paragraphs
            )

        yield _sse("meta", {
            "phase": jm.phase,
            "region_source": region_source,
        })

        # Forward the orchestrator's frontend note FIRST so the user sees
        # what mode we're in. Even legacy_fallback emits a note.
        if prepared is not None and prepared.frontend_note:
            yield _sse("delta", {"content": prepared.frontend_note})

        if use_region_flow and prepared is not None:
            # ==============================================================
            # NEW: Run parallel region rewrites via orchestrator
            # ==============================================================
            outcomes: list[RegionRewriteOutcome] = []
            async for item in run_parallel_region_rewrites(
                prepared=prepared,
                jd_content=jm.job_content or "",
                match_score=jm.match_score or 0,
                requirement_summary=jm.requirement_summary,
                user_id=user_id,
                knowledge_context=knowledge_context,
            ):
                if isinstance(item, str):
                    yield _sse("delta", {"content": item})
                elif isinstance(item, RegionRewriteOutcome):
                    outcomes.append(item)
                elif isinstance(item, dict):
                    ty = item.get("type")
                    if ty == "paragraph":
                        # Real-time typewriter paragraph delta — forward
                        # exactly as the old flow does.
                        yield _sse("delta", {
                            "type": "paragraph",
                            "paragraph_index": item["paragraph_index"],
                            "new_text": item["new_text"],
                        })
                    elif "summary" in item and "rewrites" in item:
                        # Edge case: astream_jd_region_rewrite somehow
                        # yielded a terminal dict directly instead of
                        # wrapping in RegionRewriteOutcome. Shouldn't
                        # happen but handle defensively.
                        rewrites = item.get("rewrites") or []
                        summary = item.get("summary") or ""

            rewrites = merge_region_rewrites(outcomes)
            success_count = sum(1 for o in outcomes if o.success)
            failed_count = len(outcomes) - success_count
            # Build a composite summary: per-region successful summaries
            # joined by " | ".
            per_region = []
            for o in outcomes:
                if o.success and o.human_summary:
                    label = (
                        o.region.get("label")
                        or o.result.get("region_type_label")
                        or ""
                    )
                    per_region.append(f"[{label}] {o.human_summary}")
            if per_region:
                summary = " | ".join(per_region)
            else:
                summary = f"区域驱动改写（成功 {success_count} 个" + (
                    f"，跳过 {failed_count}" if failed_count else ""
                ) + "）"

            # ====== DIAGNOSTIC LOG: Top-level RESUME_VERSION change audit ======
            # Aggregates per-region _change_audit into one cross-region summary,
            # and re-scores the FINAL merged rewrites list against
            # paragraphs[] (so users of the legacy path can still be scored
            # later if desired). One single grep-able log per generated resume.
            try:
                from app.llm.chains.jd_region_rewriter import (
                    _char_change_ratio,
                    _change_bucket,
                )

                paragraphs_by_idx = {
                    p.get("index"): p for p in paragraphs
                    if isinstance(p.get("index"), int)
                }
                rewrites_by_idx = {r["paragraph_index"]: r for r in rewrites}

                # 1) Aggregate _change_audit from each successful region.
                per_region_audits: list[dict[str, Any]] = []
                total_pass = 0
                total_borderline = 0
                total_fail = 0
                weight_sum = 0.0
                weighted_avg = 0.0
                for o in outcomes:
                    if not o.success:
                        continue
                    ca = o.result.get("_change_audit") or {}
                    rtype = (
                        o.region.get("type")
                        or o.result.get("region_type")
                        or "unknown"
                    )
                    label = (
                        o.region.get("label")
                        or o.result.get("region_type_label")
                        or rtype
                    )
                    scored = ca.get("pass_count", 0) + ca.get("borderline_count", 0) + ca.get("fail_count", 0)
                    # Weight each region's avg_ratio by its scored paragraph
                    # count so multi-paragraph work/project dominate the avg.
                    if scored > 0 and isinstance(ca.get("avg_change_ratio"), (int, float)):
                        weight_sum += scored
                        weighted_avg += scored * float(ca["avg_change_ratio"])
                    total_pass += ca.get("pass_count", 0) or 0
                    total_borderline += ca.get("borderline_count", 0) or 0
                    total_fail += ca.get("fail_count", 0) or 0
                    per_region_audits.append({
                        "region_type": rtype,
                        "label": label,
                        "region_id": o.region.get("id"),
                        "rewrites_produced": len(o.result.get("rewrites") or []),
                        "audit": ca,
                    })

                total_scored = total_pass + total_borderline + total_fail
                if total_scored > 0 and weight_sum > 0:
                    overall_avg_ratio = round(weighted_avg / total_scored, 3)
                    overall_fail_pct = round(total_fail / total_scored * 100, 1)
                else:
                    overall_avg_ratio = 0.0
                    overall_fail_pct = 0.0
                overall_avg_bucket = _change_bucket(overall_avg_ratio) if total_scored > 0 else "NO_REWRITES"

                # 2) Cross-region before/after table for the merged rewrites.
                # Print only the rewritten indices (not all 50+ paragraphs).
                cross_paragraph: list[dict[str, Any]] = []
                for idx in sorted(rewrites_by_idx.keys()):
                    p = paragraphs_by_idx.get(idx, {})
                    original = (p.get("annotated_text") or p.get("text") or "").strip()
                    rw = rewrites_by_idx[idx]
                    new_text = (rw.get("new_text") or "").strip()
                    reason = (rw.get("reason") or "").strip()
                    ratio = 0.0
                    bucket = "NO_ORIGINAL_TEXT"
                    if original and new_text:
                        ratio = round(_char_change_ratio(original, new_text), 3)
                        bucket = _change_bucket(ratio)
                    cross_paragraph.append({
                        "paragraph_index": idx,
                        "change_ratio": ratio,
                        "change_bucket": bucket,
                        "original_chars": len(original),
                        "new_chars": len(new_text),
                        "reason": reason[:60],
                        "original": original[:240] + ("..." if len(original) > 240 else ""),
                        "rewritten": new_text[:240] + ("..." if len(new_text) > 240 else ""),
                    })

                if overall_fail_pct >= 50:
                    top_severity = "CRITICAL·FAIL≥50%"
                elif overall_fail_pct >= 25:
                    top_severity = "WARN·FAIL≥25%"
                elif overall_fail_pct > 0:
                    top_severity = "INFO·FAIL>0%"
                else:
                    top_severity = "GOOD·0_FAIL"

                log.info(
                    "resume_variant_region_driven_top_level_audit",
                    job_matching_id=job_matching_id,
                    resume_id=resume.id,
                    user_id=user_id,
                    region_source=region_source,
                    target_region_count=len(getattr(prepared, "target_regions", []) or []),
                    success_region_count=success_count,
                    failed_region_count=failed_count,
                    total_rewrites_count=len(rewrites),
                    total_scored_paragraphs=total_scored,
                    overall_avg_change_ratio=overall_avg_ratio,
                    overall_avg_bucket=overall_avg_bucket,
                    overall_severity=top_severity,
                    overall_fail_percentage=overall_fail_pct,
                    breakdown={
                        "pass_count": total_pass,
                        "borderline_count": total_borderline,
                        "fail_count": total_fail,
                    },
                    per_region_audits=per_region_audits,
                    # ★ Most valuable: per-paragraph before/after diff + score
                    cross_region_rewrites=cross_paragraph,
                )
            except Exception as _audit_err:
                # Never let audit logging crash the actual generate pipeline.
                log.warning(
                    "resume_variant_audit_skipped_due_to_error",
                    job_matching_id=job_matching_id,
                    error=str(_audit_err)[:200],
                )
            # ====== END TOP-LEVEL DIAGNOSTIC LOG ======

            if rewrites:
                normal_completion = True
            elif success_count == 0:
                # All regions failed — surface an explicit error rather
                # than silently returning empty. Let the caller know.
                yield _sse("error", {
                    "message": (
                        f"AI 改写失败（{len(outcomes)} 个区域全部失败），"
                        "请稍后重试。"
                    )
                })
                return
            else:
                # No rewrites but some regions succeeded (only possible if
                # each successful region produced rewrites=[]). In this
                # rare case treat as "nothing to change" — build a version
                # with the original docx content so the user flow doesn't
                # break.
                normal_completion = True

        else:
            # ==============================================================
            # LEGACY: Old monolithic astream_full_resume_rewrite path
            # (preserved for the legacy_fallback degraded case and for
            # the rollback option via USE_REGION_DRIVEN_REWRITE=False).
            # ==============================================================
            from app.llm.chains.full_resume_rewriter import astream_full_resume_rewrite
            from app.llm.chains.chat_advisor import _build_resume_summary

            resume_summary = _build_resume_summary(resume.parsed_json)
            # 增强：拼接完整简历段落文本，让 LLM 有全局上下文做跨段落重组。
            resume_summary += "\n\n【完整简历内容】\n" + "\n".join(
                p.get("text", "") for p in paragraphs if p.get("text", "").strip()
            )
            # 注入用户知识库根基信息（候选人全量真实经历，跨所有简历 + 手动补充）。
            # knowledge_context 带 [KB-N] 索引前缀，由 astream_full_resume_rewrite
            # 内部构造【候选人知识库根基信息】段并要求 LLM 输出 knowledge_sources
            # 标注引用（详见 _FULL_REWRITE_SYSTEM_TEMPLATE）。此处仅注入即可。
            # 注意：knowledge_context 也已注入 resume_summary 末尾作为冗余兜底，
            # 保证 LLM 即使忽略 prompt 模板的 knowledge_section 也能看到 KB 内容。
            if knowledge_context:
                resume_summary += "\n\n【候选人知识库根基信息】\n" + knowledge_context

            log.info(
                "resume_variant_context",
                job_matching_id=job_matching_id,
                match_score=jm.match_score,
                requirement_summary=(jm.requirement_summary or "")[:300],
                jd_content_len=len(jm.job_content or ""),
                jd_content_preview=(jm.job_content or "")[:500],
                resume_summary_len=len(resume_summary),
                paragraphs_count=len(paragraphs),
                protected_count=len(protected_indices),
            )

            async for item in astream_full_resume_rewrite(
                resume_summary=resume_summary,
                jd_content=jm.job_content or "",
                match_score=jm.match_score or 0,
                requirement_summary=jm.requirement_summary,
                paragraphs=paragraphs,
                protected_indices=protected_indices,
                knowledge_context=knowledge_context,
            ):
                if isinstance(item, str):
                    # 进度文本
                    yield _sse("delta", {"content": item})
                elif "new_text" in item:
                    # 段落：LLM 流式输出中已完成的段落，推给前端左侧预览区
                    # 实时渲染（打字机效果）
                    yield _sse("delta", {
                        "type": "paragraph",
                        "paragraph_index": item["paragraph_index"],
                        "new_text": item["new_text"],
                    })
                else:
                    # 结果 dict
                    rewrites = item.get("rewrites", [])
                    summary = item.get("summary", "")
            normal_completion = True
    except Exception as e:
        log.exception("resume_variant_stream_failed", job_matching_id=job_matching_id)
        yield _sse("error", {"message": str(e)[:200]})
    finally:
        await release_inflight_slot(user_id)

    # LLM 流式已完成（slot 已释放；build/render/upload 是 CPU/IO，不占 LLM
    # 并发额度）。仅在正常完成且有改写内容时执行落库，避免 finally 内 yield
    # 掩盖异常。仅在正常完成后落库。
    if not (normal_completion and rewrites):
        return

    try:
        yield _sse("delta", {"content": "正在构建简历预览…"})

        # P2：按 ResumeSection 分组生成分部分对比数据，缓存到 parsed_json
        # 供前端 ResumeVersionCard 展示"原简历 vs 适配版本"。apply 后保留，
        # 历史消息重渲染时从 preview 接口读出，避免重算。
        try:
            section_comparisons = await _build_section_comparisons(
                db,
                resume_id=resume.id,
                paragraphs=paragraphs,
                rewrites=rewrites,
                protected_indices=protected_indices,
            )
        except Exception:
            log.exception(
                "build_section_comparisons_failed",
                job_matching_id=job_matching_id,
            )
            section_comparisons = []

        # 下载原 docx → build_full_docx 选择性改写 → 上传 → 渲染 PNG 预览。
        # 生成时即渲染预览（而非延迟到 apply），使前端 done 事件后立即
        # fetchVersionPreview 可拿到 preview_urls，避免左侧预览白屏。
        # 与首版生成流程一致。
        original_url = resume.file_url or public_url(resume.file_key)
        docx_bytes = await download_bytes(original_url)
        new_vid = _generate_version_id()
        new_docx = await asyncio.to_thread(build_full_docx, docx_bytes, rewrites)

        # ============================================================
        # 匹配模式 1 页约束：自适应压缩管线
        # （详见 docs/superpowers/specs/2026-08-18-matched-resume-page-control-and-traceability-design.md §5）
        #
        # 用户在 MatchingUploadModal 选择 page_preference：
        # - one_page（默认）：1 页约束，build_full_docx 后走自适应压缩管线
        #   （排版压缩 compact/ultra → 内容精简 → 降级到标准模板）
        # - two_pages_ok：可接受 2 页，跳过压缩管线
        # 旧 jm 记录无 page_preference 字段时 DB 默认 one_page。
        # ============================================================
        compression_status = "none"
        final_page_count = -1
        if jm.page_preference == "one_page":
            # _apply_compression_pipeline 通过 emit_progress 回调收集进度文案，
            # 此处统一 yield 推给前端 SSE delta（不在压缩管线内直接 yield，
            # 避免 async generator 嵌套调用的复杂度）。
            progress_messages: list[str] = []

            async def _collect_progress(text: str) -> None:
                progress_messages.append(text)

            new_docx, rewrites, compression_status, final_page_count = (
                await _apply_compression_pipeline(
                    db=db,
                    new_docx=new_docx,
                    rewrites=rewrites,
                    docx_bytes=docx_bytes,
                    jm=jm,
                    job_matching_id=job_matching_id,
                    emit_progress=_collect_progress,
                )
            )
            # 把压缩管线收集的进度文案推给前端
            for msg in progress_messages:
                yield _sse("delta", {"content": msg})

        new_key = f"documents/versions/{new_vid}/resume.docx"
        new_url = await upload_bytes(new_key, new_docx, _DOCX_CONTENT_TYPE)
        preview = await render_version_preview(
            version_id=new_vid, docx_bytes=new_docx
        )

        # 生成结果直接落为独立 Resume + Document，不再创建中间版本记录。
        generated_resume = await create_matched_resume(
            db,
            resume_id=new_vid,
            user_id=user_id,
            job_matching_id=job_matching_id,
            source_resume_id=resume.id,
            file_key=new_key,
            file_url=new_url,
            parsed_json={
                "rewrites": rewrites,
                "protected_indices": sorted(protected_indices),
                "summary": summary,
                "section_comparisons": section_comparisons,
                "preview_urls": preview["preview_urls"],
                "page_count": preview["page_count"],
                "page_width": preview["page_width"],
                "page_height": preview["page_height"],
                "paragraphs": preview["paragraphs"],
                "region_source": region_source,  # "user_boxed" | "auto_synthesized" | "legacy"
                # text_blocks 供分析模式版本框选用（PyMuPDF 像素坐标）
                "text_blocks": preview.get("text_blocks", []),
                # —— 1 页约束压缩管线产物 ——
                # compression_status: "none" / "density_compact" / "density_ultra"
                #   / "content_compacted" / "downgraded_to_standard_template"
                # final_page_count: 压缩后最终页数（-1 表示探测失败）
                # knowledge_items: KB 索引表（[KB-N] → label/content/category），
                #   供前端 ParagraphCompareModal 中栏按段展示「该段引用了哪些 KB 项」。
                "compression_status": compression_status,
                "final_page_count": final_page_count,
                "knowledge_items": knowledge_items,
            },
            version_name="待命名",
        )

        # 写 RESUME_CARD 消息
        await persist_phase_message(
            db,
            job_matching_id=job_matching_id,
            kind=JobMatchingChatMessageKind.RESUME_CARD.value,
            content=summary or "已生成新简历版本",
            resume_version_id=generated_resume.id,
        )
        # done 事件透传 section_comparisons + 压缩状态 + KB 项，前端首屏即可
        # 渲染对比卡片与压缩徽标，无需二次请求 preview 接口
        yield _sse("done", {
            "version_id": generated_resume.id,
            "resume_id": generated_resume.id,
            "phase": jm.phase,
            "section_comparisons": section_comparisons,
            "region_source": region_source,
            "compression_status": compression_status,
            "final_page_count": final_page_count,
            "knowledge_items": knowledge_items,
        })
    except Exception as e:
        log.exception(
            "resume_variant_render_failed",
            job_matching_id=job_matching_id,
        )
        yield _sse("error", {"message": f"简历预览渲染失败：{str(e)[:150]}"})


# ============================================================
# 3. APPLY — 应用简历版本
# ============================================================


@router.post(
    "/job-matchings/{job_matching_id}/resume-variants/{version_id}/apply",
    response_model=ApplyVersionResponse,
)
async def apply_resume_version(
    job_matching_id: str,
    version_id: str,
    payload: ApplyVersionRequest,
    user: CurrentUser,
    db: DbSession,
) -> ApplyVersionResponse:
    """确认生成简历：完成命名并进入简历已就绪状态。

    前置：phase=RESUME_GENERATE。成功后自动流程停止，面试指南与网申包由
    用户在结果区分别主动生成。
    """
    resume = await confirm_matched_resume(
        db,
        job_matching_id=job_matching_id,
        resume_id=version_id,
        version_name=payload.version_name,
        current_user_id=user.id,
    )
    return ApplyVersionResponse(
        version=None,
        resume=ResumeRead.model_validate(resume),
        phase=JobMatchingPhase.GUIDE_GENERATE.value,
    )


# ============================================================
# 4. GUIDE_GENERATE — 流式生成面试指南
# ============================================================


@router.post("/job-matchings/{job_matching_id}/interview-guide/stream")
async def stream_interview_guide(
    job_matching_id: str,
    user: CurrentUser,
    db: DbSession,
) -> StreamingResponse:
    """用户主动触发面试指南生成。

    匹配简历应用完成后即可调用；指南生成只更新自身状态并写 GUIDE_CARD，
    不再自动推进网申包或改变匹配主流程阶段。
    """
    return StreamingResponse(
        _interview_guide_stream_gen(db, job_matching_id=job_matching_id, user=user),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


async def _interview_guide_stream_gen(db, *, job_matching_id: str, user):
    from app.core.concurrency import acquire_inflight_slot, release_inflight_slot
    from app.llm.chains.interview_guide_generator import (
        astream_interview_guide,
        _clean_markdown,
    )

    # 缓存 user_id，避免 finally 中 user.id 触发 SQLAlchemy 懒加载
    # （session 可能因 advance_phase 失败处于 rolled-back 状态）
    user_id = user.id

    jm = await _get_owned_job_matching(
        db, job_matching_id=job_matching_id, current_user_id=user_id
    )
    allowed_phases = {
        JobMatchingPhase.GUIDE_GENERATE.value,
        JobMatchingPhase.APPLICATION_PACK_GENERATE.value,
        JobMatchingPhase.CHAT_OPEN.value,
    }
    if jm.phase not in allowed_phases:
        yield _sse("error", {"message": "请先完成匹配简历生成"})
        return

    acquired = await acquire_inflight_slot(user_id)
    if not acquired:
        yield _sse("error", {"message": "您已有正在进行的 AI 任务，请等待完成后再试。"})
        return

    # 指南属于本次匹配生成的独立简历；JobMatching.resume_id 仍保留输入简历，
    # 不能为了产物归属而改写匹配历史的来源。
    generated_resume = await db.scalar(
        select(Resume)
        .where(
            Resume.source_matching_id == job_matching_id,
            Resume.user_id == user_id,
            Resume.source_kind == "match_generated",
            Resume.deleted_at.is_(None),
        )
        .order_by(Resume.created_at.desc())
        .limit(1)
    )

    # 先建 InterviewGuide(PENDING)
    guide = InterviewGuide(
        id=_generate_guide_id(),
        user_id=user_id,
        resume_id=generated_resume.id if generated_resume else jm.resume_id,
        job_matching_id=job_matching_id,
        company_name=jm.company_name,
        # P3：同步岗位名，供前端「公司 · 岗位 · 时间」命名
        position_title=jm.position_title,
        status=InterviewGuideStatus.PENDING.value,
    )
    db.add(guide)
    await db.commit()
    await db.refresh(guide)

    # 合并 match_details（interview_guide_generator._build_job_block 期望
    # requirement_summary/match_score/skills_match/risk_analysis 在同一 dict）
    merged_match_details = {
        **(jm.match_details or {}),
        "requirement_summary": jm.requirement_summary,
        "match_score": jm.match_score,
        "risk_analysis": jm.risk_analysis,
    }

    # 指南内容必须基于本次生成的适配简历，而不是输入简历。
    version_paragraphs = (
        (generated_resume.parsed_json or {}).get("paragraphs", [])
        if generated_resume else []
    )
    resume_summary_override = "\n".join(
        str(item.get("text") or "").strip()
        for item in version_paragraphs
        if isinstance(item, dict) and str(item.get("text") or "").strip()
    )

    collected: list[str] = []
    normal_completion = False
    try:
        yield _sse("meta", {"phase": jm.phase, "guide_id": guide.id})
        async for delta in astream_interview_guide(
            parsed_json=jm.resume.parsed_json,
            match_details=merged_match_details,
            company_name=jm.company_name,
            resume_summary_override=resume_summary_override or None,
        ):
            collected.append(delta)
            yield _sse("delta", {"content": delta})
        normal_completion = True
    except Exception as e:
        log.exception("interview_guide_stream_failed", job_matching_id=job_matching_id)
        yield _sse("error", {"message": str(e)[:200]})
    finally:
        try:
            if normal_completion and collected:
                content = _clean_markdown("".join(collected))
                # 更新 guide
                guide.content_markdown = content
                guide.status = InterviewGuideStatus.DONE.value
                await db.commit()
                await db.refresh(guide)

                # 写 GUIDE_CARD 消息
                await persist_phase_message(
                    db,
                    job_matching_id=job_matching_id,
                    kind=JobMatchingChatMessageKind.GUIDE_CARD.value,
                    content=f"面试指南已生成（{len(content)} 字）",
                    interview_guide_id=guide.id,
                )
                yield _sse("done", {
                    "guide_id": guide.id,
                    "phase": jm.phase,
                })
            else:
                # 异常或模型未返回有效内容：标记失败，允许用户从按钮重试。
                guide.status = InterviewGuideStatus.FAILED.value
                guide.error_message = "生成失败" if not normal_completion else "未生成有效内容"
                await db.commit()
                if normal_completion:
                    yield _sse("error", {"message": guide.error_message})
        finally:
            await release_inflight_slot(user_id)


# ============================================================
# 5. 版本切换器列表
# ============================================================


@router.get(
    "/resumes/{resume_id}/versions",
    response_model=ResumeVersionListResponse,
)
async def list_resume_versions(
    resume_id: str,
    user: CurrentUser,
    db: DbSession,
) -> ResumeVersionListResponse:
    """列出某简历的全部版本（原版 + 生成版），供左侧预览区切换器。

    2026-09-13 里程碑 3：MATCH_GENERATED 简历已改写为 resumes 表里
    source_kind='match_generated' 的独立记录。本端点改为查 resumes 表
    （按 source_upload_resume_id 过滤），不再读 resume_versions。

    display_name：match_generated 版本 = "公司 · 岗位"（取代千篇一律的
    "JD 适配版"，让用户能区分同一份简历生成的多个匹配版）；源上传简历
    = "原版"。
    """
    from app.models import JobMatching

    # 取源上传简历（用 exists 校验 ownership）
    source_resume = await db.get(Resume, resume_id)
    if source_resume is None or source_resume.user_id != user.id:
        return ResumeVersionListResponse(items=[], total=0)

    # 查所有 source_upload_resume_id == 当前简历的 match_generated 简历
    matched = await db.scalars(
        select(Resume).where(
            Resume.user_id == user.id,
            Resume.source_upload_resume_id == resume_id,
            Resume.source_kind == "match_generated",
            Resume.deleted_at.is_(None),
        ).order_by(Resume.created_at.asc())
    )
    items: list[ResumeVersionRead] = []
    for r in matched.all():
        # 取 job_matching 的公司 / 岗位
        jm = None
        if r.source_matching_id:
            jm = await db.get(JobMatching, r.source_matching_id)
        # 用 Resume 字段填充 ResumeVersionRead（前端过渡用 schema）
        vname = (r.parsed_json or {}).get("version_name") or "JD 适配版"
        display = "JD 适配版"
        if jm:
            company = (jm.company_name or "").strip()
            position = (jm.position_title or "").strip()
            if company and position:
                display = f"{company} · {position}"
            elif position:
                display = position
            elif company:
                display = company
        elif vname:
            display = vname
        items.append(
            ResumeVersionRead(
                id=r.id,
                resume_id=r.source_upload_resume_id or r.id,
                job_matching_id=r.source_matching_id,
                parent_version_id=None,
                version_name=vname,
                display_name=display,
                file_key=r.file_key,
                file_url=r.file_url,
                source_type="MATCH_GENERATED",
                created_at=r.created_at,
                updated_at=r.updated_at,
            )
        )
    return ResumeVersionListResponse(items=items, total=len(items))


# ============================================================
# 6. 版本预览 PNG
# ============================================================


@router.get(
    "/resume-versions/{version_id}/preview",
    response_model=VersionPreviewResponse,
)
async def get_version_preview_endpoint(
    version_id: str,
    user: CurrentUser,
    db: DbSession,
) -> VersionPreviewResponse:
    """获取版本预览信息（PNG urls + 段落 + text_blocks + regions）。

    2026-09-13 里程碑 3：version_id 现在就是 resume.id（沿用旧 version id 数值
    保证过渡期兼容性）。已 apply 的版本读 documents 表 + resumes.parsed_json；
    所有匹配生成结果均直接读取 resumes + documents。
    """
    from app.services import document_service

    resume_row = await db.get(Resume, version_id)
    if resume_row is not None and resume_row.user_id != user.id:
        raise NotFoundError("简历版本不存在")

    if resume_row is None:
        raise NotFoundError("匹配生成简历不存在")

    # ---- 已 apply 的版本：documents + resumes.parsed_json ----
    doc = await document_service.get_latest_for_resume(
        db, resume_id=version_id, user_id=user.id
    )
    if doc is None:
        raise NotFoundError("简历文档不存在", code="document_not_rendered")
    # to_response_data 返回 dict：preview_urls 已带 ?v= 缓存戳，直接用
    doc_data = document_service.to_response_data(doc)

    # text_blocks + paragraphs 从 resumes.parsed_json 取
    parsed = resume_row.parsed_json or {}

    return VersionPreviewResponse(
        version_id=resume_row.id,
        version_name=parsed.get("version_name") or "JD 适配版",
        source_type="MATCH_GENERATED",
        preview_urls=doc_data["preview_urls"],
        page_count=doc_data["page_count"],
        page_width=doc_data["page_width"],
        page_height=doc_data["page_height"],
        paragraphs=parsed.get("paragraphs") or doc_data["paragraphs"],
        text_blocks=parsed.get("text_blocks") or doc_data["text_blocks"],
        regions=doc_data["regions"],
        section_comparisons=parsed.get("section_comparisons") or [],
        compression_status=parsed.get("compression_status") or "none",
        final_page_count=int(
            parsed.get("final_page_count") or doc_data["page_count"] or 0
        ),
        knowledge_items=parsed.get("knowledge_items") or [],
    )


# ============================================================
# 7. 面试指南导出（docx / pdf）
# ============================================================


@router.get("/interview-guides/{guide_id}/export")
async def export_interview_guide(
    guide_id: str,
    user: CurrentUser,
    db: DbSession,
    format: str = Query("docx", pattern="^(docx|pdf)$"),
) -> dict:
    """导出面试指南为 docx 或 pdf，返回 OSS presigned URL。

    复用 ``documents.export_resume`` 的响应模式：返回
    ``{"url": "...", "filename": "..."}``，前端用 ``window.open(url)`` 下载。
    docx 从 content_markdown 用 python-docx 生成；pdf 先生成 docx 再走
    LibreOffice 转换（复用 ``docx_service.docx_to_pdf``）。
    """
    guide = await db.scalar(
        select(InterviewGuide).where(
            InterviewGuide.id == guide_id,
            InterviewGuide.user_id == user.id,
        )
    )
    if guide is None:
        raise NotFoundError("面试指南不存在")
    if guide.status != InterviewGuideStatus.DONE.value or not guide.content_markdown:
        raise ValidationError("面试指南尚未生成完成，无法导出", code="guide_not_ready")

    markdown = guide.content_markdown
    docx_bytes = _markdown_to_docx(markdown)

    # P3：导出文件名统一为「面试指南_公司_岗位」格式
    company = (guide.company_name or "").strip() or "目标公司"
    position = (guide.position_title or "").strip() or "目标岗位"
    base_name = f"面试指南_{_sanitize_filename_part(company)}_{_sanitize_filename_part(position)}"

    if format == "docx":
        key = f"documents/guides/{guide.id}/interview_guide.docx"
        await upload_bytes(key, docx_bytes, _DOCX_CONTENT_TYPE)
        url = signed_url(key, expires_in=3600)
        filename = f"{base_name}.docx"
    else:  # pdf
        pdf_bytes = await docx_to_pdf(docx_bytes)
        key = f"documents/guides/{guide.id}/interview_guide.pdf"
        await upload_bytes(key, pdf_bytes, _PDF_CONTENT_TYPE)
        url = signed_url(key, expires_in=3600)
        filename = f"{base_name}.pdf"

    return {"url": url, "filename": filename}


def _sanitize_filename_part(part: str) -> str:
    r"""去掉 Windows / OSS key 非法字符，保证下载文件名安全。

    用于导出文件名中的公司/岗位片段（用户输入，可能含 \ / : * ? " < > | 等）。
    """
    cleaned = re.sub(r'[\\/:*?"<>|]+', "_", part).strip()
    cleaned = re.sub(r"\s+", " ", cleaned)
    return cleaned[:80] if len(cleaned) > 80 else cleaned


# ============================================================
# 8. P6 岗位匹配简历库 —— 跨简历列 MATCH_GENERATED 版本 + 按版本下载
# ============================================================


@router.get(
    "/resume-versions/match-generated",
    response_model=MatchedResumeVersionListResponse,
)
async def list_matched_resume_versions(
    user: CurrentUser,
    db: DbSession,
) -> MatchedResumeVersionListResponse:
    """P6：列出当前用户所有 MATCH_GENERATED 简历版本（跨简历），供个人专区
    「匹配简历库」Tab。扁平返回，前端按 job_matching_id 分组展示。
    """
    items = await list_match_generated_versions(db, user_id=user.id)
    return MatchedResumeVersionListResponse(
        items=[MatchedResumeVersionItem(**item) for item in items],
        total=len(items),
    )


@router.get("/resume-versions/{version_id}/export")
async def export_resume_version(
    version_id: str,
    user: CurrentUser,
    db: DbSession,
    format: str = Query("docx", pattern="^(docx|pdf)$"),
) -> dict:
    """P6：按 version_id 导出简历版本（docx / pdf），返回 OSS presigned URL。

    复用 ``interview-guides/{id}/export`` 的响应模式：返回
    ``{"url": "...", "filename": "..."}``，前端用 ``<a download>`` 触发下载。

    - docx：直接对 version.file_key 生成 presigned URL（已持久化的原文件，
      无需重新生成）。
    - pdf：下载 docx 字节 → ``docx_to_pdf``（LibreOffice）→ 上传 OSS →
      presigned URL。

    文件名：「简历_公司_岗位_版本名.ext」（jm 已删除时回退通用文案）。
    """
    version = await db.scalar(
        select(Resume).where(
            Resume.id == version_id,
            Resume.user_id == user.id,
            Resume.source_kind == "match_generated",
        )
    )
    if version is None:
        raise NotFoundError("简历版本不存在")
    if not version.file_key:
        raise NotFoundError("版本文件缺失", code="version_no_file")

    # 关联 jm 取公司/岗位（jm 已删除时回退通用文案）
    jm = None
    if version.source_matching_id:
        jm = await db.scalar(
            select(JobMatching).where(JobMatching.id == version.source_matching_id)
        )
    company = ((jm.company_name if jm else None) or "").strip() or "目标公司"
    position = ((jm.position_title if jm else None) or "").strip() or "目标岗位"
    version_name = str((version.parsed_json or {}).get("version_name") or "").strip() or "未命名版本"
    base_name = (
        f"简历_{_sanitize_filename_part(company)}"
        f"_{_sanitize_filename_part(position)}"
        f"_{_sanitize_filename_part(version_name)}"
    )

    if format == "docx":
        url = signed_url(version.file_key, expires_in=3600)
        filename = f"{base_name}.docx"
    else:  # pdf
        docx_bytes = await download_bytes(
            signed_url(version.file_key, expires_in=120)
        )
        pdf_bytes = await docx_to_pdf(docx_bytes)
        key = f"documents/versions/{version.id}/resume.pdf"
        await upload_bytes(key, pdf_bytes, _PDF_CONTENT_TYPE)
        url = signed_url(key, expires_in=3600)
        filename = f"{base_name}.pdf"

    return {"url": url, "filename": filename}
