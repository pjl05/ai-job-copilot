"""Canonical knowledge-base ingestion, duplicate review, and matching context."""
from __future__ import annotations

import re
import secrets
import string
from collections import defaultdict
from datetime import datetime
from difflib import SequenceMatcher

from sqlalchemy import delete, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import NotFoundError
from app.models import (
    KnowledgeConflict,
    KnowledgeEntry,
    KnowledgeEntrySource,
    KnowledgeNode,
    Resume,
    ResumeSection,
)

_ALPHABET = string.ascii_lowercase + string.digits
ALLOWED_CATEGORIES = ("internship", "work", "project", "campus", "practice", "skill")
EXPERIENCE_CATEGORIES = set(ALLOWED_CATEGORIES) - {"skill"}
CATEGORY_LABELS = {
    "internship": "实习经历",
    "work": "工作经历",
    "project": "项目经历",
    "campus": "校园经历",
    "practice": "实践经历",
    "skill": "个人技术 / 技能",
}
CATEGORY_ALIASES = {
    "experience": "practice",
    "experiences": "practice",
    "employment": "work",
    "job": "work",
    "school": "campus",
    "activity": "campus",
    "social_practice": "practice",
    "skills": "skill",
    "tech": "skill",
    "technology": "skill",
}
_DUPLICATE_THRESHOLD = 0.52


def _new_id(prefix: str) -> str:
    return f"{prefix}_" + "".join(secrets.choice(_ALPHABET) for _ in range(20))


def normalize_category(value: str | None) -> str | None:
    raw = (value or "").strip().lower()
    raw = CATEGORY_ALIASES.get(raw, raw)
    return raw if raw in ALLOWED_CATEGORIES else None


def _compact(text: str) -> str:
    return re.sub(r"[^0-9a-z\u4e00-\u9fff]", "", (text or "").lower())


def _bigrams(text: str) -> set[str]:
    compact = _compact(text)
    if len(compact) < 2:
        return {compact} if compact else set()
    return {compact[i : i + 2] for i in range(len(compact) - 1)}


def _similarity(label_a: str, content_a: str, label_b: str, content_b: str) -> float:
    a, b = _compact(content_a), _compact(content_b)
    if not a or not b:
        return 0.0
    if a == b:
        return 1.0
    seq = SequenceMatcher(None, a, b).ratio()
    aa, bb = _bigrams(content_a), _bigrams(content_b)
    jac = len(aa & bb) / max(1, len(aa | bb))
    label = SequenceMatcher(None, _compact(label_a), _compact(label_b)).ratio()
    dates_a = set(re.findall(r"(?:19|20)\d{2}(?:[./年-]\d{1,2})?", content_a + label_a))
    dates_b = set(re.findall(r"(?:19|20)\d{2}(?:[./年-]\d{1,2})?", content_b + label_b))
    date_bonus = 0.12 if dates_a and dates_b and dates_a & dates_b else 0.0
    return min(1.0, seq * 0.5 + jac * 0.3 + label * 0.2 + date_bonus)


def _label(category: str, label: str, content: str) -> str:
    supplied = (label or "").strip()
    if supplied:
        return supplied[:128]
    first = next((line.strip() for line in content.splitlines() if line.strip()), "")
    return (first[:42] or CATEGORY_LABELS[category])[:128]


async def _add_source(
    db: AsyncSession,
    *,
    entry_id: str,
    user_id: str,
    source_type: str,
    content: str,
    source_resume_id: str | None,
    source_section_id: str | None,
) -> None:
    if source_section_id:
        exists = await db.scalar(
            select(KnowledgeEntrySource.id).where(
                KnowledgeEntrySource.user_id == user_id,
                KnowledgeEntrySource.source_section_id == source_section_id,
            )
        )
        if exists:
            return
    db.add(
        KnowledgeEntrySource(
            id=_new_id("kes"),
            entry_id=entry_id,
            user_id=user_id,
            source_type=source_type,
            source_resume_id=source_resume_id,
            source_section_id=source_section_id,
            original_content=content,
        )
    )


async def _pending_candidate_exists(
    db: AsyncSession, *, user_id: str, source_section_id: str | None, content: str
) -> bool:
    stmt = select(KnowledgeConflict.id).where(
        KnowledgeConflict.user_id == user_id,
        KnowledgeConflict.status == "pending",
    )
    if source_section_id:
        stmt = stmt.where(KnowledgeConflict.source_section_id == source_section_id)
        return await db.scalar(stmt) is not None
    rows = await db.scalars(stmt)
    target = _compact(content)
    return any(_compact(row.candidate_content) == target for row in rows)


async def ingest_candidate(
    db: AsyncSession,
    *,
    user_id: str,
    category: str,
    label: str,
    content: str,
    source_type: str,
    source_resume_id: str | None = None,
    source_section_id: str | None = None,
) -> tuple[str, KnowledgeEntry | KnowledgeConflict]:
    """Ingest one candidate without committing the surrounding transaction."""
    category = normalize_category(category) or "practice"
    content = content.strip()
    display_label = _label(category, label, content)

    # Re-running a parse/import is idempotent at source-section level.
    if source_section_id:
        linked = await db.scalar(
            select(KnowledgeEntrySource).where(
                KnowledgeEntrySource.user_id == user_id,
                KnowledgeEntrySource.source_section_id == source_section_id,
            )
        )
        if linked:
            entry = await db.get(KnowledgeEntry, linked.entry_id)
            if entry:
                return "created", entry
        if await _pending_candidate_exists(
            db, user_id=user_id, source_section_id=source_section_id, content=content
        ):
            conflict = await db.scalar(
                select(KnowledgeConflict).where(
                    KnowledgeConflict.user_id == user_id,
                    KnowledgeConflict.status == "pending",
                    KnowledgeConflict.source_section_id == source_section_id,
                )
            )
            return "conflict", conflict

    entries = list(
        await db.scalars(select(KnowledgeEntry).where(KnowledgeEntry.user_id == user_id))
    )

    # Skills intentionally form one editable canonical card.
    if category == "skill":
        skill = next((entry for entry in entries if entry.category == "skill"), None)
        if skill is None:
            skill = KnowledgeEntry(
                id=_new_id("ke"), user_id=user_id, category="skill",
                label=CATEGORY_LABELS["skill"], content=content,
            )
            db.add(skill)
            await db.flush()
            status = "created"
        else:
            status = "merged_skill"
            if _compact(content) not in _compact(skill.content):
                skill.content = f"{skill.content.rstrip()}\n\n—— 补充技能 ——\n\n{content}"
        await _add_source(
            db, entry_id=skill.id, user_id=user_id, source_type=source_type,
            content=content, source_resume_id=source_resume_id,
            source_section_id=source_section_id,
        )
        return status, skill

    comparable = [entry for entry in entries if entry.category in EXPERIENCE_CATEGORIES]
    best: KnowledgeEntry | None = None
    best_score = 0.0
    for entry in comparable:
        score = _similarity(entry.label, entry.content, display_label, content)
        if score > best_score:
            best, best_score = entry, score

    if best and _compact(best.content) == _compact(content):
        await _add_source(
            db, entry_id=best.id, user_id=user_id, source_type=source_type,
            content=content, source_resume_id=source_resume_id,
            source_section_id=source_section_id,
        )
        return "created", best

    if best and best_score >= _DUPLICATE_THRESHOLD:
        conflict = KnowledgeConflict(
            id=_new_id("kc"), user_id=user_id, existing_entry_id=best.id,
            candidate_category=category, candidate_label=display_label,
            candidate_content=content, candidate_source_type=source_type,
            source_resume_id=source_resume_id, source_section_id=source_section_id,
            similarity_score=round(best_score, 4), status="pending",
        )
        db.add(conflict)
        await db.flush()
        return "conflict", conflict

    entry = KnowledgeEntry(
        id=_new_id("ke"), user_id=user_id, category=category,
        label=display_label, content=content,
    )
    db.add(entry)
    await db.flush()
    await _add_source(
        db, entry_id=entry.id, user_id=user_id, source_type=source_type,
        content=content, source_resume_id=source_resume_id,
        source_section_id=source_section_id,
    )
    return "created", entry


async def migrate_legacy_nodes(db: AsyncSession, *, user_id: str) -> None:
    """Lazily import legacy ``knowledge_nodes`` once per source node."""
    legacy = list(
        await db.scalars(
            select(KnowledgeNode).where(KnowledgeNode.user_id == user_id)
            .order_by(KnowledgeNode.created_at.asc())
        )
    )
    changed = False
    for node in legacy:
        category = normalize_category(node.category)
        if not category or not (node.content or "").strip():
            continue
        migration_key = node.source_section_id or node.id
        already_source = await db.scalar(
            select(KnowledgeEntrySource.id).where(
                KnowledgeEntrySource.user_id == user_id,
                KnowledgeEntrySource.source_section_id == migration_key,
            )
        )
        already_conflict = await db.scalar(
            select(KnowledgeConflict.id).where(
                KnowledgeConflict.user_id == user_id,
                KnowledgeConflict.source_section_id == migration_key,
            )
        )
        if already_source or already_conflict:
            continue
        await ingest_candidate(
            db, user_id=user_id, category=category, label=node.label,
            content=node.content,
            source_type="legacy_resume" if node.source_resume_id else "legacy_manual",
            source_resume_id=node.source_resume_id, source_section_id=migration_key,
        )
        changed = True
    if changed:
        await db.commit()


async def sync_resume(db: AsyncSession, *, resume_id: str) -> int:
    resume = await db.get(Resume, resume_id)
    if resume is None:
        return 0
    # A re-parse creates new section ids. Drop only the previous live-parser
    # evidence/candidates for this resume; canonical entries remain intact.
    await db.execute(
        delete(KnowledgeEntrySource).where(
            KnowledgeEntrySource.source_resume_id == resume_id,
            KnowledgeEntrySource.source_type == "resume",
        )
    )
    await db.execute(
        delete(KnowledgeConflict).where(
            KnowledgeConflict.source_resume_id == resume_id,
            KnowledgeConflict.candidate_source_type == "resume",
            KnowledgeConflict.status == "pending",
        )
    )
    await db.flush()
    sections = list(
        await db.scalars(
            select(ResumeSection).where(ResumeSection.resume_id == resume_id)
            .order_by(ResumeSection.order.asc())
        )
    )
    inserted = 0
    for section in sections:
        category = normalize_category(section.category)
        if not category or not (section.raw_text or "").strip():
            continue
        await ingest_candidate(
            db, user_id=resume.user_id, category=category,
            label=section.section_type, content=section.raw_text,
            source_type="resume", source_resume_id=resume_id,
            source_section_id=section.id,
        )
        inserted += 1
    await db.commit()
    return inserted


async def _entry_source_counts(db: AsyncSession, entry_ids: list[str]) -> dict[str, int]:
    if not entry_ids:
        return {}
    rows = await db.execute(
        select(KnowledgeEntrySource.entry_id, func.count(KnowledgeEntrySource.id))
        .where(KnowledgeEntrySource.entry_id.in_(entry_ids))
        .group_by(KnowledgeEntrySource.entry_id)
    )
    return {entry_id: int(count) for entry_id, count in rows.all()}


async def list_overview(db: AsyncSession, *, user_id: str) -> dict:
    await migrate_legacy_nodes(db, user_id=user_id)
    entries = list(
        await db.scalars(
            select(KnowledgeEntry).where(KnowledgeEntry.user_id == user_id)
            .order_by(KnowledgeEntry.created_at.asc())
        )
    )
    conflicts = list(
        await db.scalars(
            select(KnowledgeConflict).where(
                KnowledgeConflict.user_id == user_id,
                KnowledgeConflict.status == "pending",
            ).order_by(KnowledgeConflict.created_at.asc())
        )
    )
    counts = await _entry_source_counts(db, [entry.id for entry in entries])
    entry_map = {entry.id: entry for entry in entries}
    resume_ids = {c.source_resume_id for c in conflicts if c.source_resume_id}
    resume_names: dict[str, str] = {}
    for resume_id in resume_ids:
        resume = await db.get(Resume, resume_id)
        if resume:
            name = (resume.file_key or "").rsplit("/", 1)[-1].rsplit(".", 1)[0]
            resume_names[resume_id] = name or "上传简历"
    entry_items = []
    for entry in entries:
        entry.source_count = counts.get(entry.id, 0)
        entry_items.append(entry)
    conflict_items = []
    for conflict in conflicts:
        existing = entry_map.get(conflict.existing_entry_id)
        conflict_items.append({
            "id": conflict.id,
            "existing_entry_id": conflict.existing_entry_id,
            "existing_category": existing.category if existing else "",
            "existing_label": existing.label if existing else "",
            "existing_content": existing.content if existing else "",
            "candidate_category": conflict.candidate_category,
            "candidate_label": conflict.candidate_label,
            "candidate_content": conflict.candidate_content,
            "candidate_source_type": conflict.candidate_source_type,
            "source_resume_id": conflict.source_resume_id,
            "source_resume_name": resume_names.get(conflict.source_resume_id or ""),
            "similarity_score": conflict.similarity_score,
            "status": conflict.status,
            "created_at": conflict.created_at,
        })
    return {"entries": entry_items, "conflicts": conflict_items,
            "pending_conflict_count": len(conflict_items)}


async def update_entry(db: AsyncSession, *, user_id: str, entry_id: str, content: str):
    entry = await db.scalar(select(KnowledgeEntry).where(
        KnowledgeEntry.id == entry_id, KnowledgeEntry.user_id == user_id
    ))
    if entry is None:
        raise NotFoundError("knowledge entry not found")
    entry.content = content.strip()
    entry.label = _label(entry.category, "", entry.content)
    await db.commit()
    await db.refresh(entry)
    return entry


async def delete_entry(db: AsyncSession, *, user_id: str, entry_id: str) -> None:
    """Delete one canonical entry and its owned supporting records.

    Legacy knowledge nodes linked to this entry are removed as well; otherwise
    the lazy legacy migration would recreate the entry on the next overview
    request immediately after the user deleted it.
    """
    entry = await db.scalar(select(KnowledgeEntry).where(
        KnowledgeEntry.id == entry_id,
        KnowledgeEntry.user_id == user_id,
    ))
    if entry is None:
        raise NotFoundError("knowledge entry not found")

    source_rows = await db.scalars(
        select(KnowledgeEntrySource.source_section_id).where(
            KnowledgeEntrySource.entry_id == entry_id,
            KnowledgeEntrySource.user_id == user_id,
            KnowledgeEntrySource.source_section_id.is_not(None),
        )
    )
    source_keys = [key for key in source_rows if key]
    if source_keys:
        await db.execute(delete(KnowledgeNode).where(
            KnowledgeNode.user_id == user_id,
            KnowledgeNode.id.in_(source_keys),
        ))
        await db.execute(delete(KnowledgeNode).where(
            KnowledgeNode.user_id == user_id,
            KnowledgeNode.source_section_id.in_(source_keys),
        ))

    await db.execute(delete(KnowledgeConflict).where(
        KnowledgeConflict.user_id == user_id,
        KnowledgeConflict.existing_entry_id == entry_id,
    ))
    await db.execute(delete(KnowledgeEntrySource).where(
        KnowledgeEntrySource.user_id == user_id,
        KnowledgeEntrySource.entry_id == entry_id,
    ))
    await db.delete(entry)
    await db.commit()


async def update_layout(db: AsyncSession, *, user_id: str, items: list) -> None:
    ids = [item.id for item in items]
    entries = list(await db.scalars(select(KnowledgeEntry).where(
        KnowledgeEntry.user_id == user_id, KnowledgeEntry.id.in_(ids)
    ))) if ids else []
    positions = {item.id: item for item in items}
    for entry in entries:
        item = positions[entry.id]
        entry.position_x = max(0, min(10000, item.x))
        entry.position_y = max(0, min(10000, item.y))
    await db.commit()


async def resolve_conflict(db: AsyncSession, *, user_id: str, conflict_id: str, action: str):
    conflict = await db.scalar(select(KnowledgeConflict).where(
        KnowledgeConflict.id == conflict_id,
        KnowledgeConflict.user_id == user_id,
        KnowledgeConflict.status == "pending",
    ))
    if conflict is None:
        raise NotFoundError("knowledge conflict not found")
    existing = await db.scalar(select(KnowledgeEntry).where(
        KnowledgeEntry.id == conflict.existing_entry_id,
        KnowledgeEntry.user_id == user_id,
    ))
    if existing is None:
        raise NotFoundError("knowledge entry not found")

    target = existing
    if action == "merge":
        if _compact(conflict.candidate_content) not in _compact(existing.content):
            existing.content = (
                f"{existing.content.rstrip()}\n\n"
                "—— 来自另一份简历的表述 ——\n\n"
                f"{conflict.candidate_content.strip()}"
            )
    elif action == "keep_candidate":
        existing.category = conflict.candidate_category
        existing.label = conflict.candidate_label
        existing.content = conflict.candidate_content
    elif action == "not_duplicate":
        target = KnowledgeEntry(
            id=_new_id("ke"), user_id=user_id,
            category=conflict.candidate_category,
            label=conflict.candidate_label,
            content=conflict.candidate_content,
        )
        db.add(target)
        await db.flush()
    elif action != "keep_existing":
        raise ValueError("unsupported conflict action")

    await _add_source(
        db, entry_id=target.id, user_id=user_id,
        source_type=conflict.candidate_source_type,
        content=conflict.candidate_content,
        source_resume_id=conflict.source_resume_id,
        source_section_id=conflict.source_section_id,
    )
    conflict.status = "resolved"
    conflict.resolution = action
    conflict.resolved_at = datetime.utcnow()
    await db.commit()
    await db.refresh(target)
    return target


async def build_matching_context(db: AsyncSession, *, user_id: str) -> tuple[str, list[dict[str, str]]]:
    await migrate_legacy_nodes(db, user_id=user_id)
    entries = list(await db.scalars(
        select(KnowledgeEntry).where(KnowledgeEntry.user_id == user_id)
        .order_by(KnowledgeEntry.category.asc(), KnowledgeEntry.created_at.asc())
    ))
    grouped: dict[str, list[KnowledgeEntry]] = defaultdict(list)
    for entry in entries:
        if entry.content.strip():
            grouped[entry.category].append(entry)
    parts: list[str] = []
    items: list[dict[str, str]] = []
    counter = 0
    for category in ALLOWED_CATEGORIES:
        nodes = grouped.get(category, [])
        if not nodes:
            continue
        lines = []
        for entry in nodes:
            counter += 1
            kb_id = f"KB-{counter}"
            lines.append(f"- [{kb_id}] {entry.label}：{entry.content.strip()}")
            items.append({"kb_id": kb_id, "label": entry.label,
                          "content": entry.content.strip(), "category": category})
        parts.append(f"【{CATEGORY_LABELS[category]}】\n" + "\n".join(lines))
    return "\n\n".join(parts), items
