"""Pydantic schemas for the document preview API (v3 方案一)."""
from __future__ import annotations

from datetime import datetime
from enum import Enum
from typing import Any

from pydantic import BaseModel, ConfigDict, Field


class ParagraphItem(BaseModel):
    """One python-docx paragraph — the frontend groups these into sections."""

    index: int
    text: str
    # Light structural hint from the paragraph style: "" / "# " / "## " / "### "
    style_hint: str = ""
    bold: bool = False
    # Font size in points (pt); null when the run doesn't specify one.
    font_size: float | None = None


class TextBlockItem(BaseModel):
    """One PyMuPDF text block with pixel coordinates for the overlay layer.

    Coordinates are already scaled to the PNG's pixel space (PDF points ×
    DPI/72). The frontend only needs to apply its own CSS-display scale.
    """

    index: int
    page: int
    x0: float
    y0: float
    x1: float
    y1: float
    text: str
    # Paragraph this block was fuzzy-matched to; null when no match found.
    paragraph_index: int | None = None


class RegionType(str, Enum):
    """User-selectable region categories (区域框选方案 §三.3).

    Standardized so the later edit-backfill phase can pick a rewrite prompt
    per type (project vs work vs skills …).
    """

    PERSONAL = "personal"
    EDUCATION = "education"
    WORK = "work"
    PROJECT = "project"
    SKILLS = "skills"
    AWARDS = "awards"
    SUMMARY = "summary"
    OTHER = "other"


class ResumeRegion(BaseModel):
    """One user-drawn selection rectangle on a preview page (区域框选方案 §5.2).

    Coordinates are stored in PNG pixel space (same as TextBlockItem), so the
    frontend re-renders the rectangle correctly across window resizes by
    applying its CSS-display scale. ``paragraph_indices`` is computed client-
    side from the blocks the rectangle covers and is the binding the
    edit-backfill phase will use.
    """

    id: str
    type: str
    type_label: str
    page: int
    x0: float
    y0: float
    x1: float
    y1: float
    paragraph_indices: list[int] = Field(default_factory=list)


class SaveRegionsRequest(BaseModel):
    """Body for PUT /documents/{resume_id}/regions
    (区域框选方案 §6). 同时也是 PUT /resume-versions/{vid}/regions 的请求体
    （匹配简历版本上区域持久化复用同一 schema）。"""

    regions: list[ResumeRegion]


class DocumentDataResponse(BaseModel):
    """Full render result returned by POST /documents/{resume_id}/render and
    GET /documents/{resume_id}."""

    model_config = ConfigDict(from_attributes=True)

    id: str
    resume_id: str
    status: str
    page_count: int
    page_width: int
    page_height: int
    # Public OSS URLs of each PNG page, in page order.
    preview_urls: list[str] = Field(default_factory=list)
    paragraphs: list[ParagraphItem] = Field(default_factory=list)
    text_blocks: list[TextBlockItem] = Field(default_factory=list)
    # User-drawn selection regions; null when the user hasn't boxed any yet.
    regions: list[ResumeRegion] | None = None
    error_message: str | None = None
    created_at: datetime
    updated_at: datetime


# ============================================================
# AI region rewrite (region_rewriter chain + apply-rewrite via /edit)
# ============================================================


class RewriteItem(BaseModel):
    """One paragraph rewrite proposal from the LLM.

    Mirrors `app.llm.chains.region_rewriter.RewriteItem` — duplicated here
    so the API layer doesn't import from chains (schemas is the canonical
    contract between API and frontend).
    """

    paragraph_index: int
    new_text: str
    reason: str = ""


class RewriteVariant(BaseModel):
    """One full alternative rewrite of the region's paragraphs.

    A variant represents a complete rewrites[] set under a named strategy
    (e.g. "量化强化版", "冲击力版"). The frontend lets users switch between
    variants and pick the one they like best — each variant has its own
    rewrites[] that can be submitted to /edit as-is.

    Backward compat: the top-level ``rewrites`` field of RewriteResponse
    mirrors ``variants[0].rewrites`` (the "推荐版") so old frontends that
    only read ``rewrites`` still work.
    """

    key: str  # 稳定标识，前端用它记选中态，如 "quantified"
    label: str  # 中文短标签，如 "量化强化版"
    description: str  # 一句话说明该版本侧重，如 "突出数据成果与业务价值"
    rewrites: list[RewriteItem]


class RewriteResponse(BaseModel):
    """Response of POST /documents/{id}/regions/{rid}/generate-rewrite.

    多版本设计：``variants`` 提供 2-3 个不同侧重的改写版本供用户对比选择，
    ``rewrites`` 是默认推荐版本（= variants[0].rewrites）保持向后兼容。
    前端新流程应优先读 ``variants``；老前端读 ``rewrites`` 仍可用。
    """

    summary: str
    rewrites: list[RewriteItem]  # 默认推荐版（= variants[0].rewrites），向后兼容
    variants: list[RewriteVariant] = []  # noqa: RUF012 — 多版本，可能为空（LLM 失败回退）


class GenerateRewriteRequest(BaseModel):
    """Request body for POST /documents/{id}/regions/{rid}/generate-rewrite.

    The backend uses `chat_id` to look up conversation history itself (via
    `chat_service.get_messages`) — the frontend doesn't need to pass the
    conversation context, ensuring the LLM sees the same context the
    streaming chat path does.
    """

    chat_id: str


class GenerateVariantRequest(BaseModel):
    """Request body for POST /documents/{id}/regions/{rid}/generate-variant.

    按需生成单个指定策略的改写版本（用户在对比模态点「换个版本」时调用）。
    避免首次生成 3 版本的等待 —— 首次只生成默认版本，其他按需生成。
    """

    chat_id: str
    variant_key: str  # "quantified" | "impact" | "concise"


class RewriteHistoryItem(BaseModel):
    """一条历史改写记录（用于「历史版本」面板展示）。"""

    id: str  # 唯一标识，前端用它选中
    created_at: str  # ISO 时间字符串
    summary: str  # 改写概要
    variant_key: str  # 版本策略 key
    variant_label: str  # 版本中文标签
    rewrites: list[RewriteItem]  # 完整改写列表（用户选中后可直接应用）


class RewriteHistoryResponse(BaseModel):
    """GET /rewrite-history 响应体。"""

    items: list[RewriteHistoryItem]
