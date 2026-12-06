"""Document preview rendering endpoints (v3 方案一).

Surface the LibreOffice + PyMuPDF rendering pipeline to the frontend. The
left panel calls these to get PNG preview URLs + text-block coordinates for
its hover/select overlay.

本次范围（预览 + 区域选中）只暴露 render / get 两个接口；段落替换、AI 改写、
导出等留到后续阶段（方案一 §8 第三/四步）。
"""
from __future__ import annotations

from typing import Any

from fastapi import APIRouter
from pydantic import BaseModel
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.deps import CurrentUser, DbSession
from app.core.exceptions import NotFoundError, ValidationError
from app.core.logging import get_logger
from app.llm.chains.region_rewriter import generate_region_rewrite, generate_single_variant
from app.models import DocumentStatus
from app.schemas.document import (
    DocumentDataResponse,
    GenerateRewriteRequest,
    GenerateVariantRequest,
    ResumeRegion,
    RewriteHistoryItem,
    RewriteHistoryResponse,
    RewriteItem,
    RewriteResponse,
    RewriteVariant,
    SaveRegionsRequest,
)
from app.services import chat_service, document_service, resume_service
from app.services.docx_service import parse_and_render

log = get_logger("documents")

router = APIRouter(tags=["documents"])


@router.post("/documents/{resume_id}/render", response_model=DocumentDataResponse)
async def render_document(
    resume_id: str, user: CurrentUser, db: DbSession
) -> DocumentDataResponse:
    """Trigger PNG rendering for a resume's .docx.

    Idempotent for the happy path: if a READY render already exists for this
    resume it is returned without re-running the pipeline. Calling render
    again otherwise starts a fresh render (deletes the previous row).

    The pipeline takes ~3-5s (LibreOffice conversion is the bottleneck), so
    the frontend should show a loading state while awaiting this endpoint.
    """
    resume = await resume_service.get_resume(db, resume_id=resume_id, user_id=user.id)
    if not resume.file_url:
        resume = resume_service.backfill_file_url(resume)

    # 2026-08-31 PDF 上传链路：渲染源必须是「重建后的 docx」，原 PDF 不能喂给 python-docx。
    # PDF 上传 (source='pdf_upload') 且 converted_url 已生成 → 用 converted_url；
    # 否则（docx 上传）继续用原 file_url。
    is_pdf_resume = (
        (resume.source == "pdf_upload")
        and bool(resume.converted_url)
    )
    render_url = resume.converted_url if is_pdf_resume else resume.file_url
    render_key = resume.converted_key if is_pdf_resume else resume.file_key

    if not render_url:
        if is_pdf_resume:
            raise ValidationError(
                "PDF 简历尚未完成模板重建，无法生成预览，请稍后再试或重试解析",
                code="resume_pdf_not_rebuilt",
            )
        raise ValidationError("简历文件地址缺失，无法生成预览", code="resume_file_url_missing")

    # Idempotent: serve cached READY render.
    existing = await document_service.get_latest_for_resume(
        db, resume_id=resume_id, user_id=user.id
    )
    if existing and existing.status == DocumentStatus.READY:
        return DocumentDataResponse(**document_service.to_response_data(existing))

    # Start a fresh render (overwrites any previous row for this resume).
    doc = await document_service.replace_for_resume(
        db, resume_id=resume_id, user_id=user.id, original_key=render_key
    )
    await db.commit()

    try:
        data = await parse_and_render(
            resume_id=resume_id,
            file_url=render_url,
            user_id=user.id,
            original_key=render_key,
        )
        doc.preview_keys = data["preview_keys"]
        doc.metadata_key = data["metadata_key"]
        doc.status = DocumentStatus.READY
        doc.page_count = data["page_count"]
        doc.page_width = data["page_width"]
        doc.page_height = data["page_height"]
        doc.paragraphs_json = {"items": data["paragraphs"]}
        doc.text_blocks_json = {"items": data["text_blocks"]}
        doc.error_message = None
        await db.commit()
        await db.refresh(doc)
        return DocumentDataResponse(**document_service.to_response_data(doc))
    except Exception as e:
        # Mark the row FAILED so the frontend can show a retry button, then
        # re-raise so the global handler returns a proper error to the client.
        doc.status = DocumentStatus.FAILED
        doc.error_message = str(e)[:500]
        await db.commit()
        log.exception("render_failed", resume_id=resume_id)
        raise


@router.get("/documents/{resume_id}", response_model=DocumentDataResponse)
async def get_document(
    resume_id: str, user: CurrentUser, db: DbSession
) -> DocumentDataResponse:
    """Fetch the current render for a resume.

    Returns the row regardless of status — the frontend inspects ``status``
    to decide between showing the preview (READY), a loading state
    (RENDERING), or an error/retry (FAILED). Returns 404 when no render has
    been started yet.
    """
    doc = await document_service.get_latest_for_resume(
        db, resume_id=resume_id, user_id=user.id
    )
    if doc is None:
        raise NotFoundError("尚未生成预览，请先调用渲染接口", code="document_not_rendered")
    return DocumentDataResponse(**document_service.to_response_data(doc))


@router.put("/documents/{resume_id}/regions", response_model=DocumentDataResponse)
async def save_regions(
    resume_id: str, user: CurrentUser, db: DbSession, payload: SaveRegionsRequest
) -> DocumentDataResponse:
    """Persist the user's boxed selection regions for the current render.

    Overwrites any previously saved regions (覆盖式). The frontend calls this
    on "完成"/"保存" after boxing. Region coordinates + paragraph_indices are
    computed client-side; the backend only validates ownership and stores.
    """
    doc = await document_service.get_latest_for_resume(
        db, resume_id=resume_id, user_id=user.id
    )
    if doc is None:
        raise NotFoundError("尚未生成预览，无法保存区域", code="document_not_rendered")
    doc.regions_json = [r.model_dump() for r in payload.regions]
    # Keep existing region chats' LLM context in sync with the new rectangles
    # (区域快照同步 — 第2点补强). Non-committing; flushed with the commit below.
    await chat_service.refresh_region_chat_snapshots(
        db, user_id=user.id, doc=doc, regions=payload.regions
    )
    await db.commit()
    await db.refresh(doc)
    return DocumentDataResponse(**document_service.to_response_data(doc))


@router.delete("/documents/{resume_id}/regions", response_model=DocumentDataResponse)
async def clear_regions(
    resume_id: str, user: CurrentUser, db: DbSession
) -> DocumentDataResponse:
    """Clear all boxed regions (重新框选). Sets regions_json back to NULL."""
    doc = await document_service.get_latest_for_resume(
        db, resume_id=resume_id, user_id=user.id
    )
    if doc is None:
        raise NotFoundError("尚未生成预览，无法清除区域", code="document_not_rendered")
    doc.regions_json = None
    await db.commit()
    await db.refresh(doc)
    return DocumentDataResponse(**document_service.to_response_data(doc))


class RegionEditRequest(BaseModel):
    """Body for POST /documents/{resume_id}/regions/{region_id}/edit.

    Rewrites the region's docx content and re-renders the PNG preview. Two
    modes (selected by ``format_mode``):

      - ``"legacy"`` (default): ``new_text`` is split by newlines and written
        one line per paragraph, keeping the FIRST run's format. Used by the
        inline "编辑区域内容" manual-edit textarea. Backward-compatible with
        pre-AI-rewrite clients.
      - ``"preserve"``: ``rewrites`` (list of
        ``{paragraph_index, new_text, reason}``) is applied via
        ``PythonDocxEditor.apply_rewrite`` which preserves each paragraph's
        DOMINANT format (character-weighted voting). Used when the user
        clicks "应用到简历" on a generated rewrite card.

    ``source`` is for observability only ("ai" = applied from an AI rewrite,
    "manual" = typed by user).
    """

    new_text: str | None = None
    rewrites: list[dict[str, Any]] | None = None
    format_mode: str = "legacy"
    source: str = "manual"


@router.post(
    "/documents/{resume_id}/regions/{region_id}/edit",
    response_model=DocumentDataResponse,
)
async def edit_region(
    resume_id: str,
    region_id: str,
    user: CurrentUser,
    db: DbSession,
    payload: RegionEditRequest,
) -> DocumentDataResponse:
    """Rewrite a region's content in the .docx and re-render the preview.

    The pipeline (download → docx edit → upload → LibreOffice+PyMuPDF
    re-render) takes ~3-5s, so the frontend shows a loading state. On success
    the Document row is updated in place (regions preserved + re-bound), the
    PNG preview refreshes, and every region chat's snapshot is rebuilt so the
    LLM context reflects the new content.

    Backward-compatible: if ``format_mode`` is omitted or "legacy", behaves
    exactly as before (requires ``new_text``). When ``format_mode="preserve"``
    it requires ``rewrites`` instead.
    """
    # Pre-validate per mode so we surface clean 400s (the service also
    # double-checks, but failing before any DB/OSS work is cheaper).
    if payload.format_mode == "legacy":
        if not payload.new_text or not payload.new_text.strip():
            raise ValidationError("新内容不能为空", code="empty_edit")
        new_text: str | None = payload.new_text.strip()
        rewrites: list[dict[str, Any]] | None = None
    elif payload.format_mode == "preserve":
        if not payload.rewrites:
            raise ValidationError("改写建议列表不能为空", code="empty_rewrites")
        new_text = None
        rewrites = payload.rewrites
    else:
        raise ValidationError(
            f"不支持的 format_mode: {payload.format_mode}", code="invalid_format_mode"
        )

    doc, regions_dicts = await document_service.apply_edit_and_rerender(
        db,
        resume_id=resume_id,
        user_id=user.id,
        region_id=region_id,
        new_text=new_text,
        rewrites=rewrites,
        format_mode=payload.format_mode,
    )
    regions = [ResumeRegion(**r) for r in regions_dicts]
    await chat_service.refresh_region_chat_snapshots(
        db, user_id=user.id, doc=doc, regions=regions
    )
    await db.commit()
    await db.refresh(doc)
    log.info(
        "region_edited",
        resume_id=resume_id,
        region_id=region_id,
        source=payload.source,
        format_mode=payload.format_mode,
        rewrite_count=len(rewrites) if rewrites else 0,
    )
    return DocumentDataResponse(**document_service.to_response_data(doc))


# ============================================================
# AI region rewrite generation (region_rewriter chain)
# ============================================================


# ============================================================
# Shared helpers for rewrite endpoints
# ============================================================


async def _build_region_context(
    db: AsyncSession,
    *,
    chat_id: str,
    user_id: str,
    region_id: str,
) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    """Build the region dict + history for the rewriter chain.

    Shared by generate-rewrite, generate-variant, and rewrite-history.
    Verifies chat ownership + region match + builds region dict from
    chat.region_snapshot_json + fetches conversation history.
    """
    chat = await chat_service._get_owned_chat(  # noqa: SLF001
        db, chat_id=chat_id, current_user_id=user_id
    )
    if not chat.region_id or chat.region_id != region_id:
        raise ValidationError(
            "对话与所选区域不匹配，请重新选择区域后再试",
            code="chat_region_mismatch",
        )

    snap = chat.region_snapshot_json or {}
    region: dict[str, Any] = {
        "region_id": chat.region_id,
        "region_type": chat.region_type,
        "region_type_label": chat.region_type_label or "区域",
        "paragraph_indices": list(snap.get("paragraph_indices") or []),
        "context_paragraph_text": snap.get("context_paragraph_text") or "",
    }
    if not region["paragraph_indices"]:
        raise ValidationError(
            "区域未绑定段落，无法生成改写建议",
            code="region_no_paragraphs",
        )

    msg_rows = await chat_service.get_messages(
        db, chat_id=chat_id, current_user_id=user_id
    )
    history: list[dict[str, Any]] = [
        {"role": "user" if m.role == "user" else "assistant", "content": m.content}
        for m in msg_rows
        if m.content
    ]
    return region, history


async def _save_rewrite_history(
    *,
    user_id: str,
    region_id: str,
    variant_key: str,
    variant_label: str,
    summary: str,
    rewrites: list[dict[str, Any]],
) -> None:
    """把一条 rewrite 记录存到 Redis，供「历史版本」面板读取。

    存最近 10 条（按 region 维度），LRU 淘汰。每条带 created_at 时间戳。
    """
    import json as _json
    import secrets

    from app.db.redis import get_redis

    redis = get_redis()
    key = f"rewrites:history:{user_id}:{region_id}"
    item = {
        "id": secrets.token_hex(8),
        "created_at": _utcnow_iso(),
        "summary": summary,
        "variant_key": variant_key,
        "variant_label": variant_label,
        "rewrites": rewrites,
    }
    # LPUSH + LTRIM 保持最多 10 条（最新的在列表头）
    try:
        await redis.lpush(key, _json.dumps(item, ensure_ascii=False))
        await redis.ltrim(key, 0, 9)  # 保留索引 0-9 共 10 条
        # 7 天后自动过期，避免无限堆积
        await redis.expire(key, 86400 * 7)
    except Exception as e:
        log.warning("save_rewrite_history_failed", error=str(e)[:200])


def _utcnow_iso() -> str:
    from datetime import datetime, timezone
    return datetime.now(timezone.utc).isoformat()


@router.post(
    "/documents/{resume_id}/regions/{region_id}/generate-rewrite",
    response_model=RewriteResponse,
)
async def generate_rewrite(
    resume_id: str,
    region_id: str,
    user: CurrentUser,
    db: DbSession,
    payload: GenerateRewriteRequest,
) -> RewriteResponse:
    """Ask the LLM to produce a structured rewrite proposal for the region.

    首次只生成 1 个版本（量化强化版）—— 响应快（~15s）。其他版本由用户
    在对比模态里点「换个版本」按需生成（调 generate-variant 端点）。

    成功后把这次 rewrite 存到 Redis 历史记录，供「历史版本」面板读取。
    """
    region, history = await _build_region_context(
        db, chat_id=payload.chat_id, user_id=user.id, region_id=region_id
    )

    try:
        result = await generate_region_rewrite(region=region, history=history)
    except RuntimeError as e:
        log.warning(
            "generate_rewrite_failed",
            resume_id=resume_id,
            region_id=region_id,
            chat_id=payload.chat_id,
            error=str(e),
        )
        raise ValidationError(
            "AI 生成改写建议失败，请稍后重试或换个问法",
            code="rewrite_generation_failed",
        ) from e

    log.info(
        "generate_rewrite_ok",
        resume_id=resume_id,
        region_id=region_id,
        chat_id=payload.chat_id,
        rewrite_count=len(result["rewrites"]),
        variant_count=len(result.get("variants", [])),
        summary=result["summary"],
    )

    variants = []
    for v in result.get("variants", []):
        variants.append(RewriteVariant(
            key=v["key"],
            label=v["label"],
            description=v["description"],
            rewrites=[RewriteItem(**r) for r in v["rewrites"]],
        ))

    # 存历史记录 —— 这次并行生成的所有版本都存入，让用户在「历史版本」
    # 入口能看到本次生成的全部版本（不只首个）。LRU 保留最近 10 条。
    for v in variants:
        await _save_rewrite_history(
            user_id=user.id,
            region_id=region_id,
            variant_key=v.key,
            variant_label=v.label,
            summary=v.description or result["summary"],
            rewrites=[r.model_dump() for r in v.rewrites],
        )

    return RewriteResponse(
        summary=result["summary"],
        rewrites=[RewriteItem(**r) for r in result["rewrites"]],
        variants=variants,
    )


@router.post(
    "/documents/{resume_id}/regions/{region_id}/generate-variant",
    response_model=RewriteVariant,
)
async def generate_variant(
    resume_id: str,
    region_id: str,
    user: CurrentUser,
    db: DbSession,
    payload: GenerateVariantRequest,
) -> RewriteVariant:
    """按需生成单个指定策略的改写版本。

    用户在对比模态里点「换个版本」时调用。避免首次生成 3 版本的等待 ——
    首次只生成默认版本（generate-rewrite），其他按需生成。

    成功后同样存入历史记录。
    """
    region, history = await _build_region_context(
        db, chat_id=payload.chat_id, user_id=user.id, region_id=region_id
    )

    try:
        result = await generate_single_variant(
            region=region,
            history=history,
            variant_key=payload.variant_key,
        )
    except (RuntimeError, ValueError) as e:
        log.warning(
            "generate_variant_failed",
            resume_id=resume_id,
            region_id=region_id,
            chat_id=payload.chat_id,
            variant_key=payload.variant_key,
            error=str(e),
        )
        raise ValidationError(
            f"生成该版本失败：{e}",
            code="variant_generation_failed",
        ) from e

    log.info(
        "generate_variant_ok",
        resume_id=resume_id,
        region_id=region_id,
        chat_id=payload.chat_id,
        variant_key=payload.variant_key,
        summary=result["summary"],
    )

    # 存历史
    await _save_rewrite_history(
        user_id=user.id,
        region_id=region_id,
        variant_key=result["key"],
        variant_label=result["label"],
        summary=result["summary"],
        rewrites=result["rewrites"],
    )

    return RewriteVariant(
        key=result["key"],
        label=result["label"],
        description=result["description"],
        rewrites=[RewriteItem(**r) for r in result["rewrites"]],
    )


@router.get(
    "/documents/{resume_id}/regions/{region_id}/rewrite-history",
    response_model=RewriteHistoryResponse,
)
async def get_rewrite_history(
    resume_id: str,
    region_id: str,
    user: CurrentUser,
) -> RewriteHistoryResponse:
    """读取该区域的历史改写记录（最近 10 条）。

    供对比模态的「历史版本」面板展示 —— 用户可以回看之前生成过的版本，
    直接选中一条历史版本采纳，不必重新生成。
    """
    import json as _json

    from app.db.redis import get_redis

    redis = get_redis()
    key = f"rewrites:history:{user.id}:{region_id}"
    try:
        raw_items = await redis.lrange(key, 0, 9)
    except Exception as e:
        log.warning("get_rewrite_history_failed", error=str(e)[:200])
        raw_items = []

    items: list[RewriteHistoryItem] = []
    for raw in raw_items:
        try:
            data = _json.loads(raw)
            items.append(RewriteHistoryItem(
                id=data["id"],
                created_at=data["created_at"],
                summary=data.get("summary", ""),
                variant_key=data.get("variant_key", ""),
                variant_label=data.get("variant_label", ""),
                rewrites=[RewriteItem(**r) for r in data.get("rewrites", [])],
            ))
        except Exception as e:
            log.warning("parse_history_item_failed", error=str(e)[:100])
            continue

    return RewriteHistoryResponse(items=items)


# ============================================================
# Export resume — download the (possibly edited) .docx
# ============================================================

@router.get("/documents/{resume_id}/export")
async def export_resume(
    resume_id: str,
    user: CurrentUser,
    db: DbSession,
):
    """Return a presigned OSS URL to download the resume's .docx.

    Prefers the modified docx (``modified_key``) when the user has applied
    any region edits; falls back to the original upload (``original_key``)
    when no edits have been made.

    The presigned URL is valid for 1 hour (OSS limit). The frontend
    receives ``{"url": "...", "filename": "xxx.docx"}`` and triggers a
    browser download via ``window.open(url)`` or an ``<a download>`` click.

    Returns 404 when no Document row exists for ``resume_id`` (i.e. the
    user hasn't rendered a preview yet, so there's nothing to export).
    """
    from sqlalchemy import select

    from app.models import Document
    from app.storage.oss import signed_url

    doc = await db.scalar(
        select(Document).where(
            Document.resume_id == resume_id,
            Document.user_id == user.id,
        )
    )
    if doc is None:
        raise NotFoundError("尚未生成预览，无法导出", code="document_not_found")

    # Prefer modified docx (reflects region edits); fall back to original
    key = doc.modified_key or doc.original_key
    if not key:
        raise NotFoundError("未找到可导出的文件", code="export_no_key")

    url = signed_url(key, expires_in=3600)
    # Derive a friendly filename from the OSS key's last segment
    filename = key.rsplit("/", 1)[-1] if "/" in key else key
    # If it's a generic modified_{ts}.docx, give it a more useful name
    if filename.startswith("modified_"):
        filename = f"resume_{resume_id}_edited.docx"

    return {"url": url, "filename": filename}
