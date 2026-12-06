"""Resume section + focus point service.

The LLM now drives the analysis:

1. `decompose_resume(raw_text)` splits the full resume into a free-form
   list of parts (per-internship, per-project, per education entry,
   per skill cluster, etc.) using the section_decomposer chain.
2. For each part, `extract_points(...)` pulls every sentence / skill /
   metric into a `FocusPoint` (full text + point_type + original
   quote) using the point_extractor chain.

Both parts and points are persisted into `resume_sections` /
`section_focus_points`. Sections are written first so the relationship
key (`section_id`) exists for the child rows.

The service is idempotent: prior sections for the resume are deleted
before new ones are inserted.
"""
from __future__ import annotations

import secrets
import string
from typing import Iterable

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.core.logging import get_logger
from app.llm.chains.section_decomposer import (
    FocusPoint,
    ResumePart,
    SectionDecomposition,
    decompose_resume,
    extract_points,
)
from app.models import Resume, ResumeSection, SectionFocusPoint

log = get_logger("resume_section")

_ALPHABET = string.ascii_lowercase + string.digits


def _new_id(prefix: str) -> str:
    return f"{prefix}_" + "".join(secrets.choice(_ALPHABET) for _ in range(20))


def _resume_text(resume: Resume) -> str:
    """Return the raw text we should feed the decomposer.

    Prefers `raw_text` (already extracted by docx parser). Falls
    back to `parsed_json` rendered as a flat string when raw_text
    is missing.
    """
    if resume.raw_text and resume.raw_text.strip():
        return resume.raw_text
    parsed = resume.parsed_json
    if isinstance(parsed, dict):
        return parsed.get("summary") or str(parsed)
    return ""


def _render_mock_parts(raw_text: str) -> SectionDecomposition:
    """Fallback used when LLM calls are disabled (`use_mock=True`)."""
    if not raw_text.strip():
        return SectionDecomposition(parts=[])

    # Split the raw text into rough paragraphs and treat each one as
    # a part. This gives the dashboard something to render without
    # hitting the LLM.
    paragraphs = [p.strip() for p in raw_text.split("\n\n") if p.strip()]
    if not paragraphs:
        paragraphs = [raw_text.strip()]

    parts: list[ResumePart] = []
    for idx, para in enumerate(paragraphs[:15], start=1):
        first_line = para.splitlines()[0][:32]
        parts.append(
            ResumePart(
                category="other",
                label=f"[Mock] 段落 {idx} · {first_line}",
                content=para,
            )
        )
    return SectionDecomposition(parts=parts)


def _mock_focus_points(parts: Iterable[ResumePart]) -> list[FocusPoint]:
    return [
        FocusPoint(
            point_text=part.content,
            point_type="other",
            source_quote=part.content,
        )
        for part in parts
    ]


async def analyze_and_store_sections(
    db: AsyncSession, *, resume: Resume, use_mock: bool = False
) -> list[ResumeSection]:
    """Run the two-stage analysis and persist sections + focus points."""
    raw_text = _resume_text(resume)

    # Wipe old sections (cascade removes their focus points).
    existing = await db.scalars(
        select(ResumeSection).where(ResumeSection.resume_id == resume.id)
    )
    for old in existing:
        await db.delete(old)
    await db.flush()

    if use_mock:
        decomposition = _render_mock_parts(raw_text)
    else:
        try:
            decomposition = await decompose_resume(raw_text)
        except Exception as e:  # noqa: BLE001
            log.exception("section_decomposer_failed", resume_id=resume.id, error=str(e))
            decomposition = SectionDecomposition(parts=[])

    sections: list[ResumeSection] = []
    for order, part in enumerate(decomposition.parts):
        section = ResumeSection(
            id=_new_id("sec"),
            resume_id=resume.id,
            section_type=part.label,
            category=part.category,
            raw_text=part.content,
            analysis_text=part.content,
            focus_count=0,
            order=order,
        )
        db.add(section)
        await db.flush()

        if use_mock:
            points = _mock_focus_points([part])
        else:
            try:
                extraction = await extract_points(
                    category=part.category, label=part.label, content=part.content
                )
                points = extraction.points
            except Exception as e:  # noqa: BLE001
                log.exception(
                    "point_extractor_failed",
                    section_id=section.id,
                    error=str(e),
                )
                points = [
                    FocusPoint(
                        point_text=part.content,
                        point_type="other",
                        source_quote=part.content,
                    )
                ]

        for idx, point in enumerate(points):
            db.add(
                SectionFocusPoint(
                    id=_new_id("fp"),
                    section_id=section.id,
                    point_text=point.point_text,
                    point_type=point.point_type or "fact",
                    source_quote=point.source_quote,
                    order=idx,
                )
            )

        section.focus_count = len(points)
        sections.append(section)

    if not sections and raw_text.strip():
        # LLM returned no parts (e.g. the response was malformed).
        # Persist a single fallback part so the user still sees
        # something in the UI rather than an empty dashboard.
        section = ResumeSection(
            id=_new_id("sec"),
            resume_id=resume.id,
            section_type="全文",
            category="summary",
            raw_text=raw_text[:4000],
            analysis_text=raw_text[:4000],
            focus_count=1,
            order=0,
        )
        db.add(section)
        await db.flush()
        db.add(
            SectionFocusPoint(
                id=_new_id("fp"),
                section_id=section.id,
                point_text=raw_text[:4000],
                point_type="other",
                source_quote=raw_text[:4000],
                order=0,
            )
        )
        sections.append(section)

    await db.commit()
    return sections


async def list_sections_for_resume(
    db: AsyncSession, *, resume_id: str
) -> list[ResumeSection]:
    rows = await db.scalars(
        select(ResumeSection)
        .where(ResumeSection.resume_id == resume_id)
        .options(selectinload(ResumeSection.focus_points))
        .order_by(ResumeSection.order.asc(), ResumeSection.created_at.asc())
    )
    return list(rows)
