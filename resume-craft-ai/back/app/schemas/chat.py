"""Pydantic schemas for chat sessions and messages."""
from __future__ import annotations

from datetime import datetime
from typing import Any

from pydantic import BaseModel, ConfigDict, Field


class FocusPointBrief(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    point_text: str
    point_type: str
    source_quote: str | None = None
    order: int


class ChatCreate(BaseModel):
    """Create payload for existing /chats endpoint (section-based).
    region-based chats use POST /chats/by-region instead.
    """

    section_id: str


# ============================================================
# Region chat schemas (区域列表与AI对话 §3.2 + §4)
# ============================================================


class RegionChatCreate(BaseModel):
    """Body for POST /chats/by-region — idempotent region-chat creation."""

    region_id: str = Field(min_length=1, max_length=64)
    region_type: str = Field(min_length=1, max_length=32)
    region_type_label: str = Field(min_length=1, max_length=64)
    # 区域完整快照，用于 LLM 上下文（paragraph_indices）+ 列表展示（rect/page）
    region_snapshot: dict[str, Any] = Field(default_factory=dict)
    # 可选：该 region chat 关联的 resume_id。旧前端/未传时后端为 NULL，
    # 后续通过 Document 反查方式仍可在 ?resume_id= 查询中兼容命中。
    resume_id: str | None = Field(default=None, max_length=32)
    # 分析模式切换简历：版本维度对话过滤。在匹配简历版本上创建的 region
    # chat 绑定 resume_version_id，GET /region-chats?resume_version_id= 按版本
    # 过滤。原版对话此字段为 NULL。与 resume_id 不冲突：版本对话同时带两者。
    resume_version_id: str | None = Field(default=None, max_length=32)


class ChatRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    # 互斥字段：section_id 非空 ↔ region_id 非空（应用层保证）
    section_id: str | None = None
    region_id: str | None = None
    region_type: str | None = None
    region_type_label: str | None = None
    region_archived_at: datetime | None = None
    # region chat 关联的 resume_id（新数据非空；旧数据可能 NULL）。用于前端
    # 过滤 orphaned chats，避免切换简历时误显示其他简历的历史对话。
    resume_id: str | None = None
    # 版本关联：匹配简历版本上的 region chat 绑定的 version_id。用于按版本
    # 过滤对话，切换版本时各自独立。原版对话为 NULL。
    resume_version_id: str | None = None
    title: str
    created_at: datetime
    updated_at: datetime


class ChatDetailRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    section_id: str | None = None
    title: str
    created_at: datetime
    updated_at: datetime
    section_type: str = ""
    category: str | None = None
    raw_text: str = ""
    analysis_text: str = ""
    focus_points: list[FocusPointBrief] = []


class ChatMessageCreate(BaseModel):
    content: str
    focused_point_id: str | None = None


class ChatMessageRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    chat_id: str
    role: str
    content: str
    focused_point_id: str | None = None
    created_at: datetime


class SendMessageResponse(BaseModel):
    user_message: ChatMessageRead
    ai_message: ChatMessageRead
    # AI-suggested follow-up questions (best-effort). Empty when the LLM
    # call to generate them failed or the chat advisor is unavailable —
    # the frontend has its own template fallback in that case.
    # P0-1: follow-ups are now generated asynchronously — this field is
    # always empty here; the frontend polls GET /chats/{id}/messages/{msg_id}/follow-ups
    # to retrieve the result.
    follow_ups: list[str] = []  # noqa: RUF012


class FollowUpsResponse(BaseModel):
    """Polling response for async-generated follow-up suggestions.

    For region chats, also carries the ``offer_modification`` flag — when true,
    the frontend shows a "帮你自动修改" button alongside the follow-up questions.
    For section chats, ``offer_modification`` is always false (no auto-modify flow).

    ``follow_ups`` is always the questions list (backward-compatible with
    existing frontend code that reads it as ``string[]``).
    """
    status: str  # "ready" | "pending"
    follow_ups: list[str] = []  # noqa: RUF012
    # New fields (region chat only):
    offer_modification: bool = False
    modification_summary: str = ""
