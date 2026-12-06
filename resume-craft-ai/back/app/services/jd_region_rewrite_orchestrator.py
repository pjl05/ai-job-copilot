"""JD-aware region rewrite orchestrator.

This module sits **between** the matching SSE pipeline
(``job_matching_pipeline._resume_variant_stream_gen``) and the per-region
LLM chain (``jd_region_rewriter.astream_jd_region_rewrite``).

Responsibilities:
  1. ``prepare_target_regions`` — load user-boxed regions from
     ``Document.regions_json``; fall back to auto-synthesis from
     ``ResumeSection`` when user never boxed. Returns meta note so the
     frontend can advise the user to manually box for better accuracy.
  2. ``run_parallel_region_rewrites`` — fan out: 1 LLM call per target
     region (work/project/skills/summary) in true parallel, bounded by
     batch size so we never exceed the user's inflight slot. Collects
     both the streaming deltas (to forward to SSE) and the final
     terminal rewrites.
  3. ``merge_region_rewrites`` — merge N per-region rewrite lists into
     one flat list suitable for ``build_full_docx`` /
     ``_build_section_comparisons``. Detects paragraph_index conflicts
     (should be 0 since regions are non-overlapping; logs if any).

This module deliberately owns **no DB writes or document editing** —
it's a pure orchestration layer the call route can compose with the
existing docx builder / version creator. This keeps the module
unit-testable without standing up the full application stack.

Degradation path (all non-fatal, fall back gracefully):
  - User has regions → user_boxed (best case)
  - No regions but has ResumeSections → auto_synthesized (good case)
  - Neither → legacy_fallback → caller should use old full_resume_rewriter
  - A single region's LLM fails during parallel run → skip, log, keep
    the other regions' rewrites (degraded quality but doesn't fail the
    whole RESUME_GENERATE phase).
"""
from __future__ import annotations

import asyncio
import math
import re
import secrets
import string
from dataclasses import dataclass, field
from typing import Any, AsyncGenerator

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.concurrency import (
    MAX_CONCURRENT_LLM_PER_USER,
    acquire_inflight_slot,
    release_inflight_slot,
)
from app.core.logging import get_logger
from app.llm.chains.jd_region_rewriter import (
    REGION_TYPE_LABELS,
    TARGET_REWRITE_TYPES,
    astream_jd_region_rewrite,
)
from app.models import Document, Resume, ResumeSection
from app.services.docx_service import _normalize  # fuzzy matching helper

log = get_logger("jd_region_orchestrator")

_ALPHABET = string.ascii_lowercase + string.digits

# ============================================================
# Region source switch
# ============================================================
# 2026-08-10：用户暂不使用「分析」阶段手动框选区域，生成简历时
# 固定走「解析结构自动识别」（ResumeSection → 自动合成区域）。
# 之后想恢复用户框选，把本常量改为 True 即可。
USE_USER_BOXED_REGIONS = False


# ============================================================
# Data classes
# ============================================================


@dataclass
class PreparedRegions:
    """Result of ``prepare_target_regions``.

    ``source`` tells the frontend which notice to show and guides the
    SSE route's decision-making:

      * ``"user_boxed"`` — Document.regions_json is present and has
        content matching this resume. Rewrites target exactly the
        regions the user drew. Highest accuracy.
      * ``"auto_synthesized"`` — No user regions, but ResumeSections
        exist for the resume so we synthesized virtual regions. Works
        well, but we should prompt the user to manually box for better
        accuracy on ambiguous layouts.
      * ``"legacy_fallback"`` — Neither source available. Caller MUST
        NOT use the orchestrator flow; fall back to the old monolithic
        ``full_resume_rewriter``. ``regions`` is an empty list.
    """

    source: str  # "user_boxed" | "auto_synthesized" | "legacy_fallback"
    regions: list[dict[str, Any]]  # each shaped as ResumeRegion dict
    paragraphs: list[dict[str, Any]]  # forwarded directly from input

    # Short note surfaced to the frontend (translated, human-readable).
    frontend_note: str = ""

    # The regions we actually plan to rewrite (subset of `regions` whose
    # `type` is in TARGET_REWRITE_TYPES). personal / education / awards
    # are kept as-is (equivalent to old protected_indices concept).
    target_regions: list[dict[str, Any]] = field(default_factory=list)


@dataclass
class RegionRewriteOutcome:
    """Result for one region after the streaming LLM completes."""

    region: dict[str, Any]
    success: bool

    # Always present: terminal RewriteResult dict from astream_* final yield
    result: dict[str, Any]

    # Summary for progress panel / log (e.g. "按 JD 重组为测试维度结构")
    human_summary: str = ""


# ============================================================
# ResumeSection.category → RegionType mapping
# ============================================================
#
# ResumeSection.category is emitted by `section_decomposer` chain.
# We map each category to a RegionType so the orchestrator knows which
# sections should trigger a rewrite and which should be protected.
# Categories not listed here default to "other" → skipped by
# TARGET_REWRITE_TYPES filter (protected).

_CATEGORY_TO_REGION_TYPE: dict[str, str] = {
    # Personal / Education — PROTECTED (not rewritten)
    "personal_info": "personal",
    "basic_info": "personal",
    "basic": "personal",
    "education": "education",
    "education_experience": "education",
    "educational_background": "education",
    # Target rewrite types
    "work": "work",
    "work_experience": "work",
    "internship": "work",
    "internship_experience": "work",
    "professional_experience": "work",
    "employment": "work",
    "project": "project",
    "project_experience": "project",
    "internship_project": "project",
    "school_project": "project",
    "personal_project": "project",
    "research_project": "project",
    # Skills
    "skills": "skills",
    "technical_skills": "skills",
    "skill": "skills",
    "core_skills": "skills",
    "professional_skills": "skills",
    # Self-evaluation / summary
    "self_evaluation": "summary",
    "self_assessment": "summary",
    "summary": "summary",
    "personal_summary": "summary",
    "personal_advantages": "summary",
    "personal_strengths": "summary",
    "advantage": "summary",
    "highlights": "summary",
    # Awards — PROTECTED (usually kept intact)
    "awards": "awards",
    "honors": "awards",
    "honors_awards": "awards",
    "scholarships": "awards",
    # Others — PROTECTED (leave alone)
    "social": "other",
    "social_account": "other",
    "campus": "other",
    "campus_activities": "other",
    "student_league": "other",
    "hobbies": "other",
    "interest": "other",
    "other": "other",
}


def _map_category_to_region_type(category: str | None) -> str:
    if not category:
        return "other"
    key = category.strip().lower()
    return _CATEGORY_TO_REGION_TYPE.get(key, "other")


# ============================================================
# Synthesis: ResumeSection → paragraph_indices binding (fuzzy)
# ============================================================


def _new_syn_region_id() -> str:
    return "syn_" + "".join(secrets.choice(_ALPHABET) for _ in range(16))


def _bind_section_to_paragraphs(
    *,
    section_raw_text: str,
    paragraphs: list[dict[str, Any]],
    already_bound: set[int],
) -> list[int]:
    """Bind a ResumeSection.raw_text to paragraph indices via fuzzy match.

    Algorithm matches ``_compute_protected_indices`` (job_matching_pipeline.py)
    so the semantics are consistent:

      * Each line in the section's raw_text is normalized
        (whitespace collapsed + lowercase) and matched against every
        paragraph's normalized text:
          - mutual containment (A in B or B in A) → bind
          - prefix match (first 8 chars equal, both ≥8 chars) → bind
      * Any paragraph index already bound to an EARLIER section (via
        ``already_bound``) is skipped to prevent duplicate bindings —
        sections that share lines (e.g. overlapping section.raw_text)
        only bind to the first claimant. This mirrors how
        ``_build_section_comparisons`` "按 section.order 升序取首个匹配".

    Returns:
        List of paragraph indices this section maps to. May be empty
        (section text couldn't be located in the docx; caller handles).
    """
    if not section_raw_text:
        return []

    # Pre-compute normalized forms once.
    para_norm: list[tuple[int, str]] = [
        (p["index"], _normalize(p.get("text", "") or p.get("annotated_text", "")))
        for p in paragraphs
        if isinstance(p.get("index"), int)
    ]

    bound: list[int] = []
    for raw_line in section_raw_text.splitlines():
        line = raw_line.strip()
        if not line:
            continue
        line_norm = _normalize(line)
        if not line_norm:
            continue

        for pidx, ptext in para_norm:
            if pidx in already_bound or pidx in bound:
                continue
            if not ptext:
                continue
            # Rule 1: mutual containment (same as _compute_protected_indices)
            if line_norm in ptext or ptext in line_norm:
                bound.append(pidx)
                break
            # Rule 2: prefix match for longer lines
            if len(line_norm) >= 8 and len(ptext) >= 8 and line_norm[:8] == ptext[:8]:
                bound.append(pidx)
                break

    return bound


def _synthesize_rect_coords(
    *,
    paragraph_indices: list[int],
    paragraphs: list[dict[str, Any]],
) -> dict[str, Any]:
    """Compute a synthesized visual rectangle for an auto-synthesized region.

    When the user hasn't manually boxed, we don't have (x0,y0,x1,y1,page)
    from the frontend. We try to infer a bounding box from the paragraphs'
    text_blocks:

      * Take the min/max of x0/y0/x1/y1 across any text_blocks in any
        of the region's paragraphs.
      * page = page of the first paragraph (if paragraphs span pages we
        still just pick the first — it's a synthesized approximation;
        the user can always re-box manually later).
      * If no paragraph has text_blocks, return sensible defaults
        (page=0, rectangle covering a plausible resume column).

    The returned geometry is ONLY used for frontend-display purposes in
    the analysis-mode "region list"; rewrite routing and docx writing
    are driven purely by paragraph_indices, so a synthesized rectangle
    being slightly off is completely harmless.
    """
    paragraphs_by_idx = {p.get("index"): p for p in paragraphs if isinstance(p.get("index"), int)}

    min_x0 = 1.0e9
    min_y0 = 1.0e9
    max_x1 = 0.0
    max_y1 = 0.0
    page = 0

    any_block = False
    for idx in paragraph_indices:
        p = paragraphs_by_idx.get(idx)
        if not p:
            continue
        # paragraph might have a `blocks` list or `text_blocks` key
        # depending on which version of the renderer produced it — try
        # both for robustness.
        blocks = p.get("blocks") or p.get("text_blocks") or []
        for b in blocks:
            # Typical block shape: {page, x0, y0, x1, y1} floats in px.
            try:
                bx0 = float(b.get("x0", 0.0))
                by0 = float(b.get("y0", 0.0))
                bx1 = float(b.get("x1", 0.0))
                by1 = float(b.get("y1", 0.0))
                bpage = int(b.get("page", 0))
            except (TypeError, ValueError):
                continue
            if bx1 <= bx0 or by1 <= by0:
                continue
            if not any_block:
                page = bpage
            any_block = True
            min_x0 = min(min_x0, bx0)
            min_y0 = min(min_y0, by0)
            max_x1 = max(max_x1, bx1)
            max_y1 = max(max_y1, by1)

    if not any_block:
        # Reasonable defaults for A4-ish resume column at DPI 200.
        # These are a total guess but still OK — the synthesized regions
        # are primarily used for routing the rewrite, not for drawing
        # interactive rectangles on the preview.
        return {
            "page": 0,
            "x0": 80.0,
            "y0": 400.0,
            "x1": 1000.0,
            "y1": 700.0,
            "_synthesized_geometry": True,
        }

    # Add 4px padding so the rect looks nicer than "tightly cropped".
    pad = 4.0
    return {
        "page": int(page),
        "x0": max(0.0, min_x0 - pad),
        "y0": max(0.0, min_y0 - pad),
        "x1": max_x1 + pad,
        "y1": max_y1 + pad,
        "_synthesized_geometry": True,
    }


async def _synthesize_regions_from_sections(
    db: AsyncSession,
    *,
    resume: Resume,
    paragraphs: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    """Fallback region synthesis from ResumeSection rows.

    Called when ``Document.regions_json`` is None (user never manually
    boxed regions in analysis mode). Produces virtual regions that are
    semantically equivalent: each ResumeSection → one ResumeRegion dict
    with paragraph_indices bound via the same fuzzy-match rule used by
    ``_compute_protected_indices``.

    Synthesized regions are fully compatible with the rewrite pipeline
    because paragraph_indices are computed from the exact same
    ``paragraphs[]`` list that feeds ``build_full_docx`` downstream.

    The only cosmetic difference: rectangle geometry is inferred from
    paragraph text_blocks instead of drawn by the user. Since the
    rewrite pipeline never reads rect coordinates for writing back,
    this doesn't affect correctness.

    Returns:
        List of region dicts. Empty list if no ResumeSections or if
        every section failed to bind paragraphs (degraded case → caller
        should use legacy_fallback).
    """
    sections = await db.scalars(
        select(ResumeSection)
        .where(ResumeSection.resume_id == resume.id)
        .order_by(ResumeSection.order.asc())
    )
    sections_list = list(sections.all())
    if not sections_list:
        log.warning(
            "synthesize_regions_no_sections",
            resume_id=resume.id,
        )
        return []

    already_bound: set[int] = set()
    regions: list[dict[str, Any]] = []

    for sec in sections_list:
        region_type = _map_category_to_region_type(sec.category)
        paragraph_indices = _bind_section_to_paragraphs(
            section_raw_text=sec.raw_text or "",
            paragraphs=paragraphs,
            already_bound=already_bound,
        )
        if not paragraph_indices:
            # Section text didn't fuzzy-match to any paragraph. Skip
            # creating a region for it — the underlying text in the docx
            # might not exist in the raw_text representation. Leaving
            # it out is safe (paragraph stays unchanged = protected).
            log.info(
                "synthesize_regions_section_unbound",
                resume_id=resume.id,
                section_id=sec.id,
                section_category=sec.category,
                section_type=sec.section_type,
            )
            continue

        for i in paragraph_indices:
            already_bound.add(i)

        geom = _synthesize_rect_coords(
            paragraph_indices=paragraph_indices,
            paragraphs=paragraphs,
        )

        regions.append(
            {
                "id": _new_syn_region_id(),
                "type": region_type,
                "label": sec.section_type or REGION_TYPE_LABELS.get(region_type, region_type),
                "page": geom["page"],
                "x0": geom["x0"],
                "y0": geom["y0"],
                "x1": geom["x1"],
                "y1": geom["y1"],
                "paragraph_indices": sorted(paragraph_indices),
                "_synthesized": True,
                "_section_id": sec.id,
                "_section_category": sec.category,
            }
        )

    log.info(
        "synthesize_regions_done",
        resume_id=resume.id,
        section_count=len(sections_list),
        region_count=len(regions),
        types=sorted(set(r["type"] for r in regions)),
    )
    return regions


# ============================================================
# Step 1: prepare_target_regions (public entry point)
# ============================================================


async def prepare_target_regions(
    db: AsyncSession,
    *,
    resume: Resume,
    user_id: str,
    paragraphs: list[dict[str, Any]],
    document_lookup_fn=None,  # optional DI hook for testing
) -> PreparedRegions:
    """Resolve the regions the orchestrator should work with.

    Priority order (best → worst):
      1. User-boxed regions from ``Document.regions_json`` for the resume
         (same Document row the analysis mode writes to).
      2. Auto-synthesized regions from ``ResumeSection`` + fuzzy match.
      3. Fallback: ``PreparedRegions(source="legacy_fallback", regions=[])``
         → caller MUST skip orchestrator flow and use old
         full_resume_rewriter.

    Args:
        db: AsyncSession
        resume: Resume model row (we need ``resume.id`` for DB lookups)
        user_id: owning user (ownership-checked via document lookup)
        paragraphs: full paragraphs[] from _extract_paragraphs (needed
            for paragraph_indices binding in synthesis path)
        document_lookup_fn: optional override for
            ``document_service.get_latest_for_resume``. Used in unit
            tests so we don't need the Document table; production passes
            ``None`` and the default import is used lazily.

    Returns:
        ``PreparedRegions`` dataclass (see docstring above for semantics).
    """
    # --- Step A: Try user-boxed path ----------------------------------
    if document_lookup_fn is None:
        # Lazy import to avoid circular import during module load.
        from app.services.document_service import get_latest_for_resume

        document_lookup_fn = get_latest_for_resume

    doc = await document_lookup_fn(db, resume_id=resume.id, user_id=user_id)
    user_regions = None
    if not USE_USER_BOXED_REGIONS:
        # 用户框选区域功能已临时关闭（见模块顶部 USE_USER_BOXED_REGIONS），
        # 直接忽略 Document.regions_json，走 Step B 解析结构自动识别。
        log.info(
            "prepare_target_regions_user_boxed_skipped",
            resume_id=resume.id,
            doc_regions_present=bool(doc is not None and doc.regions_json),
        )
    elif doc is not None and doc.regions_json:
        user_regions = list(doc.regions_json)

    if user_regions:
        # Validate shape — filter out regions with no paragraph_indices
        # (shouldn't happen in normal flow, defensive).
        cleaned: list[dict[str, Any]] = []
        for r in user_regions:
            if not isinstance(r, dict):
                continue
            indices = r.get("paragraph_indices") or []
            if not isinstance(indices, list) or not indices:
                continue
            # Coerce types just in case frontend sent strings.
            try:
                int_indices = [int(i) for i in indices]
            except (TypeError, ValueError):
                continue
            # Ensure a `type` field exists; default to "other" so
            # downstream code never has to handle None.
            rtype = str(r.get("type") or "other").strip().lower() or "other"
            label = (
                str(r.get("label") or "").strip()
                or REGION_TYPE_LABELS.get(rtype, rtype)
            )
            cleaned.append(
                {
                    "id": str(r.get("id") or "usr_" + "".join(secrets.choice(_ALPHABET) for _ in range(10))),
                    "type": rtype,
                    "label": label,
                    "page": r.get("page", 0),
                    "x0": r.get("x0", 0.0),
                    "y0": r.get("y0", 0.0),
                    "x1": r.get("x1", 0.0),
                    "y1": r.get("y1", 0.0),
                    "paragraph_indices": int_indices,
                }
            )

        if cleaned:
            target = [r for r in cleaned if r["type"] in TARGET_REWRITE_TYPES]
            note = (
                f"✅ 检测到您在「分析」阶段框选的 {len(cleaned)} 个区域，"
                f"将对其中的 {len(target)} 个目标区域"
                f"（{'/'.join(REGION_TYPE_LABELS.get(r['type'], r['type']) for r in target) or '无'}）"
                f"按 JD 适配改写。"
            )
            # ====== DIAGNOSTIC LOG: user-boxed regions snapshot ======
            paragraphs_by_idx = {p.get("index"): p for p in paragraphs if isinstance(p.get("index"), int)}
            region_diag: list[dict[str, Any]] = []
            for r in cleaned:
                par_summaries: list[dict[str, Any]] = []
                total_chars = 0
                for idx in r["paragraph_indices"]:
                    p = paragraphs_by_idx.get(idx, {})
                    text = (p.get("annotated_text") or p.get("text") or "").strip()
                    total_chars += len(text)
                    par_summaries.append({
                        "index": idx,
                        "chars": len(text),
                        "text_preview": text[:80] + ("..." if len(text) > 80 else ""),
                    })
                region_diag.append({
                    "id": r["id"],
                    "type": r["type"],
                    "label": r["label"],
                    "paragraph_count": len(r["paragraph_indices"]),
                    "paragraph_indices": list(r["paragraph_indices"]),
                    "total_chars": total_chars,
                    "is_target": r["type"] in TARGET_REWRITE_TYPES,
                    "paragraphs": par_summaries,
                })
            log.info(
                "prepare_target_regions_user_boxed",
                resume_id=resume.id,
                total_regions=len(cleaned),
                target_count=len(target),
                regions=region_diag,
            )
            # ====== END DIAGNOSTIC LOG ======
            return PreparedRegions(
                source="user_boxed",
                regions=cleaned,
                paragraphs=paragraphs,
                frontend_note=note,
                target_regions=target,
            )
        # else: user had regions row but every item was malformed → fall through

    # --- Step B: Try synthesized path ---------------------------------
    synthesized = await _synthesize_regions_from_sections(
        db, resume=resume, paragraphs=paragraphs
    )
    if synthesized:
        target = [r for r in synthesized if r["type"] in TARGET_REWRITE_TYPES]
        note = (
            f"💡 当前默认基于简历解析结构自动识别 {len(synthesized)} 个区域，"
            f"将对其中 {len(target)} 个目标区域"
            f"（{'/'.join(REGION_TYPE_LABELS.get(r['type'], r['type']) for r in target) or '无'}）"
            f"按 JD 适配改写。"
        )
        # ====== DIAGNOSTIC LOG: auto-synthesized regions snapshot ======
        paragraphs_by_idx = {p.get("index"): p for p in paragraphs if isinstance(p.get("index"), int)}
        region_diag: list[dict[str, Any]] = []
        for r in synthesized:
            par_summaries: list[dict[str, Any]] = []
            total_chars = 0
            for idx in r["paragraph_indices"]:
                p = paragraphs_by_idx.get(idx, {})
                text = (p.get("annotated_text") or p.get("text") or "").strip()
                total_chars += len(text)
                par_summaries.append({
                    "index": idx,
                    "chars": len(text),
                    "text_preview": text[:80] + ("..." if len(text) > 80 else ""),
                })
            region_diag.append({
                "id": r["id"],
                "type": r["type"],
                "label": r["label"],
                "section_category": r.get("_section_category"),
                "paragraph_count": len(r["paragraph_indices"]),
                "paragraph_indices": list(r["paragraph_indices"]),
                "total_chars": total_chars,
                "is_target": r["type"] in TARGET_REWRITE_TYPES,
                "synthesized": r.get("_synthesized", False),
                "paragraphs": par_summaries,
            })
        log.info(
            "prepare_target_regions_auto_synthesized",
            resume_id=resume.id,
            total_regions=len(synthesized),
            target_count=len(target),
            regions=region_diag,
        )
        # ====== END DIAGNOSTIC LOG ======
        return PreparedRegions(
            source="auto_synthesized",
            regions=synthesized,
            paragraphs=paragraphs,
            frontend_note=note,
            target_regions=target,
        )

    # --- Step C: Fallback — no regions data at all --------------------
    log.warning(
        "prepare_target_regions_fallback_legacy",
        resume_id=resume.id,
    )
    return PreparedRegions(
        source="legacy_fallback",
        regions=[],
        paragraphs=paragraphs,
        frontend_note=(
            "⚠️ 缺少区域解析数据，回退至旧版生成流程（建议先在「分析」阶段预览简历，"
            "或重新解析简历以启用更精准的区域驱动改写）。"
        ),
        target_regions=[],
    )


# ============================================================
# Step 2: other_regions_summary builder (cross-region context)
# ============================================================


def _build_other_regions_summary(
    *,
    all_regions: list[dict[str, Any]],
    current_region_id: str,
    paragraphs: list[dict[str, Any]],
    max_chars_per_region: int = 200,
) -> str:
    """Build a short summary of every region EXCEPT the current one.

    Injected into each region's prompt so the LLM:
      * doesn't repeat the same JD keyword in work/project/summary
      * knows what skills are already listed in the skills region when
        rewriting the experience regions
      * understands the overall narrative arc of the candidate

    Implementation: for each region other than `current_region_id`,
    take the first paragraph's annotated_text (usually the most
    information-dense: heading / role line) and truncate to
    `max_chars_per_region`. Join with "||" separators for readability.
    """
    paragraphs_by_idx = {p.get("index"): p for p in paragraphs if isinstance(p.get("index"), int)}
    chunks: list[str] = []
    for r in all_regions:
        if r.get("id") == current_region_id:
            continue
        label = r.get("label") or REGION_TYPE_LABELS.get(r.get("type", "other"), r.get("type", "other"))
        indices = r.get("paragraph_indices") or []
        sample_text = ""
        if indices:
            first_p = paragraphs_by_idx.get(indices[0])
            if first_p:
                sample_text = (first_p.get("annotated_text") or first_p.get("text") or "").strip()
            if not sample_text and len(indices) > 1:
                second_p = paragraphs_by_idx.get(indices[1])
                if second_p:
                    sample_text = (second_p.get("annotated_text") or second_p.get("text") or "").strip()
        if len(sample_text) > max_chars_per_region:
            sample_text = sample_text[:max_chars_per_region] + "..."
        chunks.append(f"[{label}]{sample_text}")

    if not chunks:
        return "(无其他区域内容)"
    summary = "  ||  ".join(chunks)
    # Hard total cap so the prompt never balloons.
    if len(summary) > 2400:
        summary = summary[:2400] + "..."
    return summary


# ============================================================
# Step 3: Parallel region rewrites (batch-aware fan-out)
# ============================================================


async def run_parallel_region_rewrites(
    *,
    prepared: PreparedRegions,
    jd_content: str,
    match_score: int,
    requirement_summary: str | None,
    user_id: str,
    variant_strategy: str | None = None,
    supplement_context: str | None = None,
    knowledge_context: str | None = None,
    # MAX_CONCURRENT_LLM_PER_USER = 3. We reserve 1 slot for the outer
    # SSE connection (already acquired by the route handler). So we run
    # at most (3 - 1) = 2 regions truly in parallel. If there are more
    # than 2 target regions we chunk them: first 2 in parallel, then
    # next 1 after (serial). This still keeps the total wall-clock
    # comparable to the fastest-single-region scenario.
    max_parallel_regions: int = max(1, MAX_CONCURRENT_LLM_PER_USER - 1),
) -> AsyncGenerator[
    str | dict[str, Any] | RegionRewriteOutcome,
    None,
]:
    """Fan out parallel streaming JD rewrites, bounded by concurrency.

    Yields three types of items:

      * ``str`` — human-readable progress notes (forwarded verbatim to
        SSE content deltas by the caller).
      * ``dict`` (with ``type="paragraph"``) — mid-stream completed
        paragraph deltas (forwarded directly to SSE delta → frontend
        typewriter effect).
      * ``RegionRewriteOutcome`` — a terminal outcome per region. The
        caller collects ALL of these and passes them to
        ``merge_region_rewrites``.

    Concurrency model:
      * Caller already holds 1 inflight slot (acquired at route entry
        for the entire SSE flow). We don't acquire additional slots per
        region — instead we respect ``max_parallel_regions`` (default:
        MAX_CONCURRENT_LLM_PER_USER - 1 = 2) so we never exceed the
        user's total budget across all pages they may have open.
      * Each region's streaming call is an independent asyncio task.
      * Failure of one region does NOT cancel other regions. We log
        and continue — degraded output is better than failing the
        entire rewrite (user only sees a warning for the skipped region
        and its text stays as original).
    """
    target_regions = list(prepared.target_regions)
    if not target_regions:
        yield "⚠️ 没有可改写的目标区域（工作/项目/技能/评价均为空），已跳过 JD 改写"
        return

    all_regions = list(prepared.regions)

    yield (
        f"🎯 共 {len(target_regions)} 个目标区域需要按 JD 适配改写："
        + "、".join(r.get("label") or REGION_TYPE_LABELS.get(r["type"], "区域") for r in target_regions)
        + f"（最多 {max_parallel_regions} 个并行运行）"
    )

    # ---- Build chunks -----------------------------------------------------
    num_chunks = max(1, math.ceil(len(target_regions) / max_parallel_regions))
    chunks: list[list[dict[str, Any]]] = []
    for ci in range(num_chunks):
        start = ci * max_parallel_regions
        chunks.append(target_regions[start : start + max_parallel_regions])

    all_outcomes: list[RegionRewriteOutcome] = []

    for chunk_idx, chunk in enumerate(chunks, start=1):
        if len(chunks) > 1:
            yield f"▶️ 批次 {chunk_idx}/{num_chunks}：并行改写 {len(chunk)} 个区域…"

        # ---- Run one chunk (parallel) ------------------------------------
        #
        # We wrap each region's streaming generator into a task. The
        # task consumes items from its region's generator, and yields
        # (region_id, item) pairs back to the caller via a shared
        # asyncio.Queue. This fan-in pattern lets us forward progress
        # notes and paragraph deltas to SSE as soon as they occur,
        # instead of waiting for the whole chunk to finish.
        queue: asyncio.Queue[tuple[str, str | dict[str, Any] | None]] = asyncio.Queue()

        async def _run_one_region(region: dict[str, Any]) -> None:
            rid = region["id"]
            label = region.get("label") or REGION_TYPE_LABELS.get(region.get("type", "other"), "区域")
            try:
                other_summary = _build_other_regions_summary(
                    all_regions=all_regions,
                    current_region_id=rid,
                    paragraphs=prepared.paragraphs,
                )
                terminal_result: dict[str, Any] | None = None
                async for item in astream_jd_region_rewrite(
                    region=region,
                    paragraphs=prepared.paragraphs,
                    jd_content=jd_content,
                    match_score=match_score,
                    requirement_summary=requirement_summary,
                    other_regions_summary=other_summary,
                    variant_strategy=variant_strategy,
                    supplement_context=supplement_context,
                    knowledge_context=knowledge_context,
                ):
                    if isinstance(item, dict) and "summary" in item and item.get("_success") or (
                        isinstance(item, dict) and "rewrites" in item and "type" not in item
                    ):
                        # Terminal result dict (no "type" field, or has _success)
                        terminal_result = item
                    else:
                        # Progress str OR {type:"paragraph"} delta — forward now
                        await queue.put((rid, item))

                if terminal_result is None:
                    await queue.put(
                        (
                            rid,
                            None,  # sentinel: task finished, no terminal
                        )
                    )
                else:
                    # Store outcome via queue with special key
                    outcome = RegionRewriteOutcome(
                        region=region,
                        success=bool(terminal_result.get("_success")),
                        result=terminal_result,
                        human_summary=terminal_result.get("summary") or f"{label} 完成",
                    )
                    all_outcomes.append(outcome)
                    await queue.put((rid, "__TERM__"))  # sentinel in-band
            except Exception as e:
                log.error(
                    "parallel_region_rewrite_unhandled_error",
                    region_id=rid,
                    region_type=region.get("type"),
                    error=str(e)[:300],
                )
                # Record failure outcome but still proceed with other regions.
                failure_result = {
                    "summary": f"{label}：内部异常，保留原文",
                    "rewrites": [],
                    "_failed": True,
                    "_error": str(e)[:200],
                }
                all_outcomes.append(
                    RegionRewriteOutcome(
                        region=region,
                        success=False,
                        result=failure_result,
                        human_summary=failure_result["summary"],
                    )
                )
                await queue.put((rid, "__TERM__"))

        tasks = [asyncio.create_task(_run_one_region(r)) for r in chunk]
        remaining_tasks = len(tasks)

        try:
            while remaining_tasks > 0:
                rid, item = await queue.get()
                if item is None:
                    remaining_tasks -= 1
                    continue
                if item == "__TERM__":
                    remaining_tasks -= 1
                    continue
                if isinstance(item, str):
                    yield item
                elif isinstance(item, dict):
                    yield item
        finally:
            # Ensure all tasks are awaited (prevent "Task was destroyed but it is pending!").
            for t in tasks:
                if not t.done():
                    t.cancel()
                try:
                    await t
                except (asyncio.CancelledError, Exception):
                    pass

    # ---- Done all chunks: yield a summary string + outcomes ---------------
    success_count = sum(1 for o in all_outcomes if o.success)
    failed_count = len(all_outcomes) - success_count
    yield (
        f"✅ 区域改写全部完成：成功 {success_count} 个"
        + (f"，失败跳过 {failed_count} 个（保留原文）" if failed_count > 0 else "")
    )
    for outcome in all_outcomes:
        yield outcome


# ============================================================
# Step 4: Merge region rewrites → flat list
# ============================================================


def merge_region_rewrites(
    outcomes: list[RegionRewriteOutcome],
) -> list[dict[str, Any]]:
    """Merge per-region rewrite lists into one flat rewrites[] list.

    Input: list of ``RegionRewriteOutcome`` (each has region metadata +
    its own ``outcome.result["rewrites"]`` per-paragraph list).

    Output: flat ``[{paragraph_index, new_text, reason}]`` suitable for
    ``docx_editor.apply_rewrite`` and ``_build_section_comparisons``.

    Conflict handling:
      - Two regions' rewrites reference the same paragraph_index:
        use the first occurrence (deterministic: outcome order = chunk
        completion order, which for single-chunk parallel tasks is
        non-deterministic; but conflicts should be 0 because
        paragraph_indices are per-region and _bind_section_to_paragraphs
        uses `already_bound` to prevent overlap at synthesis time).
        Log a WARNING if any conflict is detected so we can investigate
        (it indicates a synthesis / region definition bug upstream).
      - Empty rewrites[] on a failed region → nothing to merge, skip.
      - rewrites items with missing paragraph_index → drop (defensive).
    """
    merged: list[dict[str, Any]] = []
    seen_idx: set[int] = set()
    conflicts: list[int] = []

    for outcome in outcomes:
        if not outcome.success:
            continue
        rewrites = outcome.result.get("rewrites") or []
        for rw in rewrites:
            if not isinstance(rw, dict):
                continue
            idx = rw.get("paragraph_index")
            if not isinstance(idx, int):
                continue
            if idx in seen_idx:
                conflicts.append(idx)
                continue
            seen_idx.add(idx)
            # Shallow-copy to avoid mutating the original outcome.result
            # if the caller re-uses it later (defensive, shouldn't
            # happen in current code, but cheap insurance).
            merged.append(dict(rw))

    if conflicts:
        log.warning(
            "merge_region_rewrites_conflict",
            conflicting_indices=sorted(set(conflicts)),
            total_conflicts=len(conflicts),
        )

    # Sort by paragraph_index for deterministic output and easier
    # human inspection in logs / SSE payloads.
    merged.sort(key=lambda r: r.get("paragraph_index", 0))
    return merged
