"""CRUD for the ``documents`` table (v3 方案一).

Keeps DB persistence out of ``docx_service`` so the rendering pipeline stays
side-effect-free and unit-testable. The route layer calls these helpers +
``docx_service.parse_and_render``.
"""
from __future__ import annotations

import secrets
import string
import time
from typing import Any

from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import NotFoundError, ValidationError
from app.models import Document, DocumentStatus
from app.services.docx_editor import PythonDocxEditor
from app.services.docx_service import apply_region_edit, parse_and_render
from app.storage.oss import download_bytes, public_url, upload_bytes

# Singleton editor used by ``apply_edit_and_rerender`` when ``format_mode="preserve"``.
# A single instance is safe because ``apply_rewrite`` is stateless (no mutable
# fields; all state lives in the docx Document object created per call).
# Swap to ``SpireDocEditor()`` here in Phase 4 if/when upgrading (one line).
_preserve_editor = PythonDocxEditor()

_ALPHABET = string.ascii_lowercase + string.digits


def new_document_id() -> str:
    return "d_" + "".join(secrets.choice(_ALPHABET) for _ in range(20))


async def get_latest_for_resume(
    db: AsyncSession, *, resume_id: str, user_id: str
) -> Document | None:
    """Return the most recent Document row for a resume (or None)."""
    return await db.scalar(
        select(Document)
        .where(Document.resume_id == resume_id, Document.user_id == user_id)
        .order_by(Document.created_at.desc())
        .limit(1)
    )


async def replace_for_resume(
    db: AsyncSession, *, resume_id: str, user_id: str, original_key: str
) -> Document:
    """Delete any existing rows for this resume and insert a fresh RENDERING row.

    We keep one current render per resume; re-rendering overwrites. The row
    starts in RENDERING and is updated to READY/FAILED by the caller once the
    pipeline finishes.
    """
    await db.execute(
        delete(Document).where(
            Document.resume_id == resume_id, Document.user_id == user_id
        )
    )
    doc = Document(
        id=new_document_id(),
        user_id=user_id,
        resume_id=resume_id,
        original_key=original_key,
        status=DocumentStatus.RENDERING,
        preview_keys=[],
    )
    db.add(doc)
    await db.flush()
    return doc


def to_response_data(doc: Document) -> dict[str, Any]:
    """Build the response dict from a Document row.

    ``paragraphs_json`` / ``text_blocks_json`` are stored as ``{"items": [...]}``
    so the JSON column always has a stable shape even when empty.

    Preview URLs carry a ``?v=<updated_at>`` cache-buster: edit-backfill uploads
    fresh PNG bytes to the SAME OSS key (stable path), so the bare URL would be
    served from browser HTTP cache and the user wouldn't see the new render.
    Appending the row's updated_at forces a re-download whenever the row changes
    (initial render, region edits, etc.) while keeping OSS paths stable.
    """
    # Use int epoch (seconds) — seconds precision is fine since renders take
    # 3-5s, and it keeps the URL short. Fall back to 0 if timestamp is missing.
    try:
        version = int(doc.updated_at.timestamp())
    except (AttributeError, ValueError, OSError):
        version = 0
    preview_urls = [f"{public_url(k)}?v={version}" for k in (doc.preview_keys or [])]
    paragraphs: list[dict] = []
    text_blocks: list[dict] = []
    if doc.paragraphs_json:
        paragraphs = list(doc.paragraphs_json.get("items", []))
    if doc.text_blocks_json:
        text_blocks = list(doc.text_blocks_json.get("items", []))
    # regions_json is stored as a bare JSON array (user-submitted); NULL when
    # the user hasn't boxed any region yet.
    regions = list(doc.regions_json) if doc.regions_json else None
    return {
        "id": doc.id,
        "resume_id": doc.resume_id,
        "status": doc.status.value if hasattr(doc.status, "value") else str(doc.status),
        "page_count": doc.page_count,
        "page_width": doc.page_width,
        "page_height": doc.page_height,
        "preview_urls": preview_urls,
        "paragraphs": paragraphs,
        "text_blocks": text_blocks,
        "regions": regions,
        "error_message": doc.error_message,
        "created_at": doc.created_at,
        "updated_at": doc.updated_at,
    }


async def apply_edit_and_rerender(
    db: AsyncSession,
    *,
    resume_id: str,
    user_id: str,
    region_id: str,
    new_text: str | None = None,
    rewrites: list[dict[str, Any]] | None = None,
    format_mode: str = "legacy",
) -> tuple[Document, list[dict[str, Any]]]:
    """Rewrite a region's content, re-render the .docx, and update the
    ``Document`` row in place. Returns ``(doc, updated_regions)``.

    Pipeline (方案一 §10 第二阶段):
      1. download the current .docx (``modified_key`` if a prior edit exists,
         else ``original_key``)
      2. apply edits → modified .docx bytes. Two modes:
           - ``format_mode="legacy"`` (default): ``apply_region_edit`` splits
             ``new_text`` by newlines and writes one line per paragraph,
             keeping the FIRST run's format. Used by the inline "编辑区域内容"
             manual-edit flow. Backward-compatible.
           - ``format_mode="preserve"``: ``PythonDocxEditor.apply_rewrite``
             walks LLM-produced ``rewrites`` (list of
             ``{paragraph_index, new_text, reason}``) and writes each new
             text with the paragraph's DOMINANT format (character-weighted
             voting). Used by the AI-rewrite flow when the user clicks
             "应用到简历" on a generated rewrite card.
         BOTH modes PRESERVE paragraph structure — no paragraphs added or
         removed — so ``paragraph_indices`` stay valid across re-renders.
      3. upload the modified .docx to OSS under a new ``modified_key``
      4. ``parse_and_render`` on the modified .docx → fresh preview/paragraphs/
         text_blocks
      5. update the SAME doc row in place (preserve ``regions_json``; do NOT
         use ``replace_for_resume`` which would wipe regions)

    REGIONS ARE PRESERVED AS-IS — we do NOT re-bind ``paragraph_indices`` or
    recompute the rectangle geometry. Both editing modes keep the docx
    paragraph structure stable (no deletions), so the existing
    ``paragraph_indices`` still point to the correct paragraphs after
    re-render. The rectangle (x0/y0/x1/y1) is the user's original visual
    selection — keeping it unchanged means the region stays exactly where
    the user drew it, with only the inner content updated. This is the
    user-expected behavior: edit content → region position unchanged.

    Does NOT commit and does NOT refresh region-chat snapshots — the route
    layer owns both (it holds the ``chat_service`` dependency).
    """
    doc = await get_latest_for_resume(db, resume_id=resume_id, user_id=user_id)
    if doc is None:
        raise NotFoundError("尚未生成预览，无法编辑区域", code="document_not_rendered")
    if doc.status != DocumentStatus.READY:
        raise ValidationError("预览未就绪，无法编辑区域", code="document_not_ready")

    regions: list[dict[str, Any]] = list(doc.regions_json or [])
    target = next((r for r in regions if r.get("id") == region_id), None)
    if target is None:
        raise NotFoundError(f"区域 {region_id} 不存在", code="region_not_found")
    target_indices = list(target.get("paragraph_indices") or [])
    if not target_indices:
        raise ValidationError("该区域未绑定段落，无法编辑", code="region_no_paragraphs")

    # Validate mode-specific inputs before downloading (fail fast).
    if format_mode == "legacy":
        if not new_text or not new_text.strip():
            raise ValidationError("新内容不能为空", code="empty_edit")
    elif format_mode == "preserve":
        if not rewrites:
            raise ValidationError("改写建议列表不能为空", code="empty_rewrites")
        # Filter to rewrites whose paragraph_index is in this region's
        # valid indices. If none survive, surface a clear error instead of
        # silently no-op'ing (helps debug LLM hallucination).
        valid_set = set(target_indices)
        scoped = [r for r in rewrites if r.get("paragraph_index") in valid_set]
        if not scoped:
            raise ValidationError(
                "改写建议未覆盖该区域的任何段落（可能 LLM 输出了错误的 paragraph_index）",
                code="rewrite_index_mismatch",
            )
        rewrites = scoped
    else:
        raise ValidationError(
            f"不支持的 format_mode: {format_mode}", code="invalid_format_mode"
        )

    # 1. download current docx (prefer the last modified version)
    source_key = doc.modified_key or doc.original_key
    docx_bytes = await download_bytes(public_url(source_key))

    # 2. apply edit (preserves paragraph structure — see mode docstrings above)
    if format_mode == "legacy":
        modified_bytes = apply_region_edit(
            docx_bytes=docx_bytes,
            paragraph_indices=target_indices,
            new_text=new_text,  # type: ignore[arg-type]
        )
    else:  # format_mode == "preserve"
        modified_bytes = _preserve_editor.apply_rewrite(
            docx_bytes=docx_bytes,
            paragraph_indices=target_indices,
            rewrites=rewrites or [],
        )

    # 3. upload modified docx
    modified_key = f"documents/{resume_id}/modified_{int(time.time())}.docx"
    await upload_bytes(
        modified_key,
        modified_bytes,
        "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    )

    # 4. re-render the modified docx
    data = await parse_and_render(
        resume_id=resume_id,
        file_url=public_url(modified_key),
        user_id=user_id,
        original_key=doc.original_key,
    )

    # 5. update the doc row in place
    doc.modified_key = modified_key
    doc.preview_keys = data["preview_keys"]
    doc.metadata_key = data["metadata_key"]
    doc.page_count = data["page_count"]
    doc.page_width = data["page_width"]
    doc.page_height = data["page_height"]
    doc.paragraphs_json = {"items": data["paragraphs"]}
    doc.text_blocks_json = {"items": data["text_blocks"]}
    doc.status = DocumentStatus.READY
    doc.error_message = None

    # 6. REGIONS PRESERVED AS-IS — paragraph_indices stay valid because
    #    both editing modes preserved the paragraph structure, and the
    #    rectangle (x0/y0/x1/y1) is the user's original visual selection.
    #    No rebind / recompute — region stays exactly where the user drew it.
    doc.regions_json = regions
    await db.flush()
    return doc, regions
