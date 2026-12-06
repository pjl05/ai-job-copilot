"""Chat service — manages chat sessions, messages, and LLM interactions."""
from __future__ import annotations

import asyncio
import json
import secrets
import string
from collections.abc import AsyncGenerator
from datetime import datetime, timezone
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.core.concurrency import acquire_inflight_slot, release_inflight_slot
from app.core.exceptions import ConflictError, InflightLimitError, NotFoundError
from app.core.logging import get_logger
from app.db.redis import get_redis
from app.llm.chains.chat_advisor import (
    astream_chat_response,
    get_chat_response,
    suggest_follow_ups,
)
from app.llm.chains.region_advisor import (
    astream_region_chat_response,
    suggest_preset_questions,
    suggest_region_follow_ups,
)
from app.models import Chat, ChatMessage, Document, ResumeSection, SectionFocusPoint
from app.schemas.document import ResumeRegion

log = get_logger("chat_service")

_ALPHABET = string.ascii_lowercase + string.digits

CATEGORY_LABELS = {
    "education": "教育背景",
    "internship": "实习经历",
    "project": "项目经历",
    "skill": "技能栈",
    "award": "荣誉奖项",
    "summary": "个人总结",
    "personal_info": "个人信息",
    "other": "其他",
}


def _new_id(prefix: str) -> str:
    return f"{prefix}_" + "".join(secrets.choice(_ALPHABET) for _ in range(20))


def _utcnow() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


# ============================================================
# Section-based chat (既有)
# ============================================================


async def create_chat(
    db: AsyncSession,
    *,
    user_id: str,
    section_id: str,
) -> tuple[Chat, bool]:
    """Idempotent chat creation for a (user, section) pair.

    Returns ``(chat, created)``:
      - ``created=True``  when a new chat row was inserted
      - ``created=False`` when a chat for this (user, section) already
        existed and is being returned untouched

    V2 module 4 task 4-2: every section may have at most one chat per
    user, so re-opening the same panel never creates a second record.
    Enforcement lives in the service layer only — the DB has no
    UNIQUE(user_id, section_id) constraint — so future relaxations
    (e.g. multi-session per section) need only remove this check.
    """
    section = await db.get(ResumeSection, section_id)
    if not section:
        raise ValueError(f"Section {section_id} not found")

    existing = await db.scalar(
        select(Chat).where(
            Chat.user_id == user_id,
            Chat.section_id == section_id,
        )
    )
    if existing is not None:
        return existing, False

    cat_label = CATEGORY_LABELS.get(section.category or "other", "其他")
    title = f"{cat_label} · {section.section_type}"

    chat = Chat(
        id=_new_id("cht"),
        user_id=user_id,
        section_id=section_id,
        title=title,
    )
    db.add(chat)
    await db.commit()
    await db.refresh(chat)
    return chat, True


async def get_chat(db: AsyncSession, *, chat_id: str) -> Chat | None:
    return await db.get(Chat, chat_id)


async def get_chat_by_section(
    db: AsyncSession, *, section_id: str, current_user_id: str
) -> Chat | None:
    """Find an existing chat for (user, section). Returns None if not found.

    Read-only lookup — does NOT create a chat. Used by the frontend
    SectionChatPanel to discover an existing chat (so demo accounts
    can display their previously-recorded history without needing the
    POST /chats write endpoint).
    """
    return await db.scalar(
        select(Chat).where(
            Chat.user_id == current_user_id,
            Chat.section_id == section_id,
        )
    )


async def _get_owned_chat(
    db: AsyncSession, *, chat_id: str, current_user_id: str
) -> Chat:
    """Fetch a chat and enforce ownership.

    Returns the Chat if it exists and belongs to current_user_id.
    Raises NotFoundError (404) otherwise — never 403, to avoid leaking the
    existence of other users' chat IDs.
    """
    chat = await db.get(Chat, chat_id)
    if not chat or chat.user_id != current_user_id:
        raise NotFoundError(f"Chat {chat_id} not found")
    return chat


async def get_chat_with_section(
    db: AsyncSession, *, chat_id: str, current_user_id: str
) -> dict[str, Any]:
    """Return chat + section info + focus_points for the frontend.

    Raises NotFoundError if the chat doesn't exist or doesn't belong to
    current_user_id. Only meaningful for section chats — region chats
    return without section info.
    """
    chat = await _get_owned_chat(db, chat_id=chat_id, current_user_id=current_user_id)

    if not chat.section_id:
        # region-only chat — no ResumeSection to attach
        return {
            "id": chat.id,
            "section_id": chat.section_id,
            "title": chat.title,
            "created_at": chat.created_at,
            "updated_at": chat.updated_at,
            "section_type": "",
            "category": None,
            "raw_text": "",
            "analysis_text": "",
            "focus_points": [],
        }

    section = await db.scalar(
        select(ResumeSection)
        .where(ResumeSection.id == chat.section_id)
        .options(selectinload(ResumeSection.focus_points))
    )
    if not section:
        raise NotFoundError(f"Chat {chat_id} not found")

    return {
        "id": chat.id,
        "section_id": chat.section_id,
        "title": chat.title,
        "created_at": chat.created_at,
        "updated_at": chat.updated_at,
        "section_type": section.section_type,
        "category": section.category,
        "raw_text": section.raw_text,
        "analysis_text": section.analysis_text,
        "focus_points": [
            {
                "id": fp.id,
                "point_text": fp.point_text,
                "point_type": fp.point_type,
                "source_quote": fp.source_quote,
                "order": fp.order,
            }
            for fp in sorted(section.focus_points, key=lambda f: f.order)
        ],
    }


async def get_messages(
    db: AsyncSession, *, chat_id: str, current_user_id: str
) -> list[ChatMessage]:
    # Enforce ownership before returning any messages.
    await _get_owned_chat(db, chat_id=chat_id, current_user_id=current_user_id)
    rows = await db.scalars(
        select(ChatMessage)
        .where(ChatMessage.chat_id == chat_id)
        .order_by(ChatMessage.created_at.asc())
    )
    return list(rows)


async def send_message(
    db: AsyncSession,
    *,
    chat_id: str,
    current_user_id: str,
    content: str,
    focused_point_id: str | None = None,
) -> dict[str, ChatMessage]:
    """Store user message, call LLM, store AI response.

    Returns dict with user_message and ai_message.

    Raises NotFoundError if the chat doesn't exist or doesn't belong to
    current_user_id.
    """
    chat = await _get_owned_chat(db, chat_id=chat_id, current_user_id=current_user_id)

    # 2026-08-24: 体验模式用户简历分析对话最多 5 条用户消息。
    from app.core.trial_quota import raise_if_trial_exceeded
    from app.core.feature_quota import check_and_incr_feature_quota
    from app.core.exceptions import FeatureQuotaExceededError

    await raise_if_trial_exceeded(db, user_id=current_user_id, kind="analysis_message")
    # 2026-09-03：付费档每日 analysis_message 25 次上限
    feature_result = await check_and_incr_feature_quota(
        db, user_id=current_user_id, kind="analysis_message"
    )
    if feature_result is not None:
        _, msg = feature_result
        raise FeatureQuotaExceededError(msg)

    # region chat → archived: reject early (mirror stream_message behavior)
    if chat.region_id and chat.region_archived_at is not None:
        raise ConflictError("该区域已归档，不能继续对话")

    user_msg = ChatMessage(
        id=_new_id("msg"),
        chat_id=chat_id,
        role="user",
        content=content,
        focused_point_id=focused_point_id,
    )
    db.add(user_msg)
    await db.commit()
    await db.refresh(user_msg)

    # P3-2: parallel preloading — load section + focus_points and history
    # concurrently to reduce latency (two independent DB queries).
    async def _load_section():
        if not chat.section_id:
            # region chat — fabricate a section-shaped dict for the LLM.
            # We don't have raw_text here; chat_region_messaging uses
            # region_snapshot directly in the stream path. For non-stream
            # send_message this path is rarely exercised; return empty
            # placeholder so LLM call doesn't crash.
            return {
                "category": "region",
                "section_type": chat.region_type or "",
                "raw_text": "",
                "analysis_text": "",
            }, [], {}
        section = await db.scalar(
            select(ResumeSection)
            .where(ResumeSection.id == chat.section_id)
            .options(selectinload(ResumeSection.focus_points))
        )
        section_dict = {
            "category": section.category if section else None,
            "section_type": section.section_type if section else "",
            "raw_text": section.raw_text if section else "",
            "analysis_text": section.analysis_text if section else "",
        }
        focus_points_list = []
        fp_map = {}
        if section:
            for fp in sorted(section.focus_points, key=lambda f: f.order):
                fp_dict = {
                    "id": fp.id,
                    "point_text": fp.point_text,
                    "point_type": fp.point_type,
                    "source_quote": fp.source_quote,
                }
                focus_points_list.append(fp_dict)
                fp_map[fp.id] = fp_dict
        return section_dict, focus_points_list, fp_map

    async def _load_history():
        all_messages = await get_messages(db, chat_id=chat_id, current_user_id=current_user_id)
        return [{"role": m.role, "content": m.content} for m in all_messages]

    (section_dict, focus_points_list, fp_map), history = await asyncio.gather(
        _load_section(),
        _load_history(),
    )

    # Find focused point if specified
    focused_point = fp_map.get(focused_point_id) if focused_point_id else None

    acquired = await acquire_inflight_slot(current_user_id)
    if not acquired:
        raise InflightLimitError(
            "您已有正在进行的 AI 对话，请等待当前回复完成后再试。",
        )
    try:
        if chat.region_id:
            # Region chat — use region advisor; non-stream fall back to
            # empty collected list (region_advisor stream-only).
            region_dict = _region_chat_to_dict(chat)
            ai_text = await _arun_region_chat_collect(
                region=region_dict, history=history, user_message=content
            ) or ""
            if not ai_text:
                ai_text = "抱歉，AI 服务暂时不可用。"
        else:
            ai_text = await get_chat_response(
                section=section_dict,
                focus_points=focus_points_list,
                history=history,
                user_message=content,
                focused_point=focused_point,
            )
    except Exception as e:
        log.exception("chat_llm_failed", chat_id=chat_id, error=str(e))
        ai_text = f"抱歉，AI 服务暂时不可用。错误信息：{str(e)[:200]}"
    finally:
        await release_inflight_slot(current_user_id)

    ai_msg = ChatMessage(
        id=_new_id("msg"),
        chat_id=chat_id,
        role="assistant",
        content=ai_text,
    )
    db.add(ai_msg)
    await db.commit()
    await db.refresh(user_msg)
    await db.refresh(ai_msg)

    async def _generate_and_store_follow_ups() -> None:
        try:
            if chat.region_id:
                ups = await suggest_region_follow_ups(
                    region=_region_chat_to_dict(chat),
                    history_tail=history[-6:],
                    last_ai_message=ai_text,
                    user_message=content,
                )
            else:
                ups = await suggest_follow_ups(
                    section_type=section_dict.get("section_type", ""),
                    focus_points=focus_points_list,
                    history_tail=history[-6:],
                    last_ai_message=ai_text,
                    user_message=content,
                )
            if ups:
                redis = get_redis()
                await redis.setex(
                    f"chat:followups:{ai_msg.id}",
                    300,
                    json.dumps(ups),
                )
        except Exception as e:
            log.warning("followup_suggestion_failed", chat_id=chat_id, error=str(e))

    asyncio.create_task(_generate_and_store_follow_ups())

    return {
        "user_message": user_msg,
        "ai_message": ai_msg,
        "follow_ups": [],
    }


async def get_follow_ups(
    db: AsyncSession,
    *,
    chat_id: str,
    message_id: str,
    current_user_id: str,
) -> dict[str, Any]:
    """Retrieve async-generated follow-up suggestions from Redis.

    Handles two stored formats:
      - New format (region chat): dict with {questions, offer_modification, modification_summary}
      - Old format (section chat or pre-upgrade): list[str] of questions

    Always returns a unified dict with:
      - status: "ready" | "pending"
      - follow_ups: list[str]  (extracted from questions for backward compat)
      - offer_modification: bool
      - modification_summary: str
    """
    await _get_owned_chat(db, chat_id=chat_id, current_user_id=current_user_id)

    redis = get_redis()
    raw = await redis.get(f"chat:followups:{message_id}")
    if raw:
        try:
            ups = json.loads(raw)
            if isinstance(ups, list):
                # Old format (section chat or pre-upgrade region chat)
                return {
                    "status": "ready",
                    "follow_ups": ups,
                    "offer_modification": False,
                    "modification_summary": "",
                }
            if isinstance(ups, dict):
                # New format (region chat with offer_modification)
                return {
                    "status": "ready",
                    "follow_ups": ups.get("questions") or [],
                    "offer_modification": bool(ups.get("offer_modification", False)),
                    "modification_summary": str(ups.get("modification_summary") or ""),
                }
        except Exception:
            pass
    return {
        "status": "pending",
        "follow_ups": [],
        "offer_modification": False,
        "modification_summary": "",
    }


# ============================================================
# Preset questions — 个性化预设问题（基于历史对话）
# ============================================================

# Redis TTL for cached preset questions. Users switching back to a chat
# within 10 minutes get the cached questions; after that we regenerate.
_PRESET_CACHE_TTL = 600


async def get_preset_questions(
    db: AsyncSession,
    *,
    chat_id: str,
    current_user_id: str,
) -> list[str]:
    """Return personalized preset questions for a region chat.

    Flow:
      1. Verify chat ownership + that it's a region chat
      2. Try Redis cache (``chat:presets:{chat_id}``) — hit → return cached
      3. Miss → load history + region context, call ``suggest_preset_questions``
      4. Cache the result in Redis and return it

    On any failure (LLM error, missing region snapshot, etc.) returns a
    region-agnostic 3-question default list so the frontend always has
    something to show.

    Note: we DON'T cache when history is empty (first entry) — the LLM
    chain returns defaults instantly without an LLM call, so caching is
    pointless and would just hold stale defaults for the first real turn.
    """
    chat = await _get_owned_chat(db, chat_id=chat_id, current_user_id=current_user_id)

    # Section chats (no region_id) don't use preset questions — return empty.
    if not chat.region_id:
        return []

    redis = get_redis()
    cache_key = f"chat:presets:{chat_id}"
    try:
        cached = await redis.get(cache_key)
        if cached:
            parsed = json.loads(cached)
            if isinstance(parsed, list) and parsed:
                return [str(q) for q in parsed]
    except Exception:
        pass

    # Load history (oldest→newest) for personalization
    msg_rows = await get_messages(
        db, chat_id=chat_id, current_user_id=current_user_id
    )
    history: list[dict[str, Any]] = [
        {"role": "user" if m.role == "user" else "assistant", "content": m.content}
        for m in msg_rows
        if m.content
    ]

    # Build region dict (reuse the streaming-path helper)
    region = _region_chat_to_dict(chat)

    try:
        questions = await suggest_preset_questions(
            region=region,
            history=history,
        )
    except Exception as e:
        log.warning(
            "preset_questions_failed",
            chat_id=chat_id,
            error=str(e),
        )
        # Return defaults without caching so a retry can regenerate
        from app.llm.chains.region_advisor import _empty_presets
        return _empty_presets()

    # Only cache if we have non-empty personalized questions
    if questions:
        try:
            await redis.setex(
                cache_key,
                _PRESET_CACHE_TTL,
                json.dumps(questions, ensure_ascii=False),
            )
        except Exception:
            pass

    return questions


# ============================================================
# P1-1: SSE streaming — yields text/event-stream formatted chunks
# ============================================================


def _sse(event: str, data: dict | list) -> str:
    """Format a single SSE event string."""
    return f"event: {event}\ndata: {json.dumps(data, ensure_ascii=False)}\n\n"


def _region_chat_to_dict(chat: Chat) -> dict:
    """Build the region payload dict expected by region_advisor from a Chat row.

    The frontend POSTs paragraph_text/global_regions via POST /chats/by-region
    and the same fields are stored in region_snapshot_json. For non-stream
    sends/follow-ups the params are read back from DB.
    """
    snap = chat.region_snapshot_json or {}
    return {
        "region_id": chat.region_id,
        "region_type": chat.region_type,
        "region_type_label": chat.region_type_label,
        "page": snap.get("page"),
        "x0": snap.get("x0"),
        "y0": snap.get("y0"),
        "x1": snap.get("x1"),
        "y1": snap.get("y1"),
        "paragraph_text": snap.get("context_paragraph_text", ""),
        "global_regions": snap.get("global_regions", []),
    }


async def _arun_region_chat_collect(
    *,
    region: dict,
    history: list[dict],
    user_message: str,
) -> str | None:
    """Collector helper around the streaming region advisor (for non-stream flow)."""
    parts: list[str] = []
    async for delta in astream_region_chat_response(
        region=region, history=history, user_message=user_message
    ):
        if delta:
            parts.append(delta)
    return "".join(parts) if parts else None


async def _build_full_resume_text(
    db: AsyncSession, *, user_id: str, region_id: str,
    resume_version_id: str | None = None,
) -> str:
    """Look up the Document or independent Resume containing this region_id
    and build full resume text.

    For original-resume region chats: scans the user's recent READY
    documents (typically 1-2) to find the one whose ``regions_json``
    contains ``region_id``, then stitches all paragraphs into
    ``"[段落 N] xxx\\n[段落 N+1] yyy..."`` format — matching
    what ``context_paragraph_text`` uses, so the advisor sees consistent formatting.

    For compatibility chats with ``resume_version_id``: the value is an
    independent ``Resume.id`` and its text comes from ``parsed_json.paragraphs``.

    Returns empty string on any failure (not found, no paragraphs).
    The advisor gracefully handles empty ``full_resume_text`` (falls back to
    region-only context), so this is a non-fatal degradation.
    """
    from app.models import Document, DocumentStatus, Resume

    try:
        # 兼容字段名 resume_version_id，实际指向独立 Resume。
        if resume_version_id is not None:
            resume = await db.get(Resume, resume_version_id)
            if resume is None or resume.user_id != user_id:
                return ""
            paragraphs = (resume.parsed_json or {}).get("paragraphs", []) or []
            if not paragraphs:
                return ""
            lines: list[str] = []
            for p in paragraphs:
                idx = p.get("index")
                text = (p.get("text") or "").strip()
                if text:
                    lines.append(f"[段落 {idx}] {text}")
            return "\n".join(lines)

        # —— 原版维度：region 在 Document.regions_json 中 ——
        docs = await db.scalars(
            select(Document)
            .where(
                Document.user_id == user_id,
                Document.status == DocumentStatus.READY,
            )
            .order_by(Document.updated_at.desc())
            .limit(5)
        )
        target_doc = None
        for doc in docs:
            regions = doc.regions_json or []
            if any(r.get("id") == region_id for r in regions):
                target_doc = doc
                break
        if target_doc is None:
            # Fallback: if no doc contains this region_id (rare — region was
            # hard-deleted but chat persists), use the most recent doc as
            # best-effort context. Better than empty for cross-region analysis.
            docs_list = list(docs)
            if docs_list:
                target_doc = docs_list[0]
            else:
                return ""

        paragraphs = (target_doc.paragraphs_json or {}).get("items", []) or []
        if not paragraphs:
            return ""
        # Mirror buildContextParagraphText format: "[段落 N] xxx" per line
        lines: list[str] = []
        for p in paragraphs:
            idx = p.get("index")
            text = (p.get("text") or "").strip()
            if text:
                lines.append(f"[段落 {idx}] {text}")
        return "\n".join(lines)
    except Exception as e:
        log.warning(
            "build_full_resume_text_failed",
            region_id=region_id,
            resume_version_id=resume_version_id,
            error=str(e),
        )
        return ""


async def stream_message(
    db: AsyncSession,
    *,
    chat_id: str,
    current_user_id: str,
    content: str,
    focused_point_id: str | None = None,
) -> AsyncGenerator[str, None]:
    """Stream AI response as SSE events.

    Event protocol:
      - ``meta``    : ``{"user_message_id": "..."}``
      - ``delta``   : ``{"content": "..."}`` — one per LLM token chunk.
      - ``done``    : ``{"ai_message_id": "...", "content": "..."}``
      - ``error``   : ``{"message": "..."}`` — LLM failure.

    Follow-ups are fired as a background task; the frontend polls
    GET /chats/{chat_id}/messages/{ai_msg_id}/follow-ups to retrieve.

    Region-chat support (区域列表与AI对话):
      - chat.region_id non-null + chat.region_archived_at set → emit
        ``error`` with "该区域已归档" and return (no DB writes).
      - chat.region_id non-null + not archived → use
        ``region_advisor.astream_region_chat_response`` instead of the
        section-based ``astream_chat_response``. The advisor receives the
        FULL resume text as background context (not just the region), so
        the AI can reference other areas of the resume in its analysis.
    """
    chat = await _get_owned_chat(db, chat_id=chat_id, current_user_id=current_user_id)

    # 2026-08-24: 体验模式用户简历分析对话最多 5 条用户消息。
    # StreamingResponse 在迭代生成器前就已发送响应头，此处若直接抛异常会被
    # FastAPI 处理器再抛 "Caught handled exception, but response already started"
    # 导致流中断、前端收不到任何提示。改为捕获后发送 SSE error 事件。
    # 2026-09-03：付费档用户每日 analysis_message 25 次上限同样捕获后发送 SSE error。
    from app.core.exceptions import TrialQuotaExceededError, FeatureQuotaExceededError
    from app.core.trial_quota import raise_if_trial_exceeded
    from app.core.feature_quota import check_and_incr_feature_quota

    try:
        await raise_if_trial_exceeded(
            db, user_id=current_user_id, kind="analysis_message"
        )
        feature_result = await check_and_incr_feature_quota(
            db, user_id=current_user_id, kind="analysis_message"
        )
        if feature_result is not None:
            _, msg = feature_result
            raise FeatureQuotaExceededError(msg)
    except TrialQuotaExceededError as exc:
        yield _sse("error", {"code": exc.code, "message": str(exc)})
        return
    except FeatureQuotaExceededError as exc:
        yield _sse("error", {"code": exc.code, "message": str(exc)})
        return

    # Region chat archived — reject early without writing user_msg.
    if chat.region_id and chat.region_archived_at is not None:
        yield _sse(
            "error",
            {"message": "该区域已归档，不能继续对话"},
        )
        return

    acquired = await acquire_inflight_slot(current_user_id)
    if not acquired:
        yield _sse("error", {"message": "您已有正在进行的 AI 对话，请等待当前回复完成后再试。"})
        return

    is_region_chat = bool(chat.region_id) and chat.region_archived_at is None

    try:
        # 1) Persist user message + commit immediately
        user_msg = ChatMessage(
            id=_new_id("msg"),
            chat_id=chat_id,
            role="user",
            content=content,
            focused_point_id=focused_point_id,
        )
        db.add(user_msg)
        await db.commit()
        await db.refresh(user_msg)

        yield _sse("meta", {"user_message_id": user_msg.id})

        # 2) Build LLM context
        async def _load_section():
            if not chat.section_id:
                return {
                    "category": "region",
                    "section_type": chat.region_type or "",
                    "raw_text": "",
                    "analysis_text": "",
                }, [], {}
            section = await db.scalar(
                select(ResumeSection)
                .where(ResumeSection.id == chat.section_id)
                .options(selectinload(ResumeSection.focus_points))
            )
            section_dict = {
                "category": section.category if section else None,
                "section_type": section.section_type if section else "",
                "raw_text": section.raw_text if section else "",
                "analysis_text": section.analysis_text if section else "",
            }
            focus_points_list = []
            fp_map = {}
            if section:
                for fp in sorted(section.focus_points, key=lambda f: f.order):
                    fp_dict = {
                        "id": fp.id,
                        "point_text": fp.point_text,
                        "point_type": fp.point_type,
                        "source_quote": fp.source_quote,
                    }
                    focus_points_list.append(fp_dict)
                    fp_map[fp.id] = fp_dict
            return section_dict, focus_points_list, fp_map

        async def _load_history():
            all_messages = await get_messages(db, chat_id=chat_id, current_user_id=current_user_id)
            return [{"role": m.role, "content": m.content} for m in all_messages]

        (section_dict, focus_points_list, fp_map), history = await asyncio.gather(
            _load_section(),
            _load_history(),
        )

        focused_point = fp_map.get(focused_point_id) if focused_point_id else None

        # 3) Stream LLM response
        collected: list[str] = []
        normal_completion = False
        try:
            if is_region_chat:
                region_dict = _region_chat_to_dict(chat)
                # Inject full resume text as background context so the advisor
                # can reference other areas of the resume (spec §3.3).
                # Failures are non-fatal — empty string → region-only context.
                region_dict["full_resume_text"] = await _build_full_resume_text(
                    db, user_id=current_user_id, region_id=chat.region_id or "",
                    resume_version_id=chat.resume_version_id,
                )
                async for delta in astream_region_chat_response(
                    region=region_dict,
                    history=history,
                    user_message=content,
                ):
                    collected.append(delta)
                    yield _sse("delta", {"content": delta})
            else:
                async for delta in astream_chat_response(
                    section=section_dict,
                    focus_points=focus_points_list,
                    history=history,
                    user_message=content,
                    focused_point=focused_point,
                ):
                    collected.append(delta)
                    yield _sse("delta", {"content": delta})
            normal_completion = True
        except Exception as e:
            log.exception("chat_stream_failed", chat_id=chat_id, error=str(e))
            yield _sse("error", {"message": str(e)[:200]})
            if not collected:
                collected.append(f"抱歉，AI 服务暂时不可用。错误信息：{str(e)[:200]}")
        finally:
            ai_text = "".join(collected)
            ai_msg = ChatMessage(
                id=_new_id("msg"),
                chat_id=chat_id,
                role="assistant",
                content=ai_text,
            )
            db.add(ai_msg)
            try:
                await db.commit()
                await db.refresh(ai_msg)
            except Exception:
                pass

            if normal_completion:
                yield _sse("done", {"ai_message_id": ai_msg.id, "content": ai_text})

                async def _generate_and_store_follow_ups() -> None:
                    try:
                        if is_region_chat:
                            # Reuse the same full_resume_text injected above
                            # so follow-up intent classification sees the
                            # same context as the main advisor.
                            fu_region = _region_chat_to_dict(chat)
                            fu_region["full_resume_text"] = await _build_full_resume_text(
                                db, user_id=current_user_id,
                                region_id=chat.region_id or "",
                                resume_version_id=chat.resume_version_id,
                            )
                            ups = await suggest_region_follow_ups(
                                region=fu_region,
                                history_tail=history[-6:],
                                last_ai_message=ai_text,
                                user_message=content,
                            )
                        else:
                            ups = await suggest_follow_ups(
                                section_type=section_dict.get("section_type", ""),
                                focus_points=focus_points_list,
                                history_tail=history[-6:],
                                last_ai_message=ai_text,
                                user_message=content,
                            )
                        if ups:
                            redis = get_redis()
                            await redis.setex(
                                f"chat:followups:{ai_msg.id}",
                                300,
                                json.dumps(ups),
                            )
                            # Invalidate preset-questions cache so the next
                            # GET /preset-questions regenerates based on this
                            # new turn (otherwise users switching back get
                            # stale questions that don't reflect the latest
                            # discussion).
                            try:
                                await redis.delete(f"chat:presets:{chat_id}")
                            except Exception:
                                pass
                    except Exception as e:
                        log.warning("followup_suggestion_failed", chat_id=chat_id, error=str(e))

                asyncio.create_task(_generate_and_store_follow_ups())
    finally:
        await release_inflight_slot(current_user_id)


# ============================================================
# Region-based chat (区域列表与AI对话 §3.2 + §4)
# ============================================================


async def create_region_chat(
    db: AsyncSession,
    *,
    user_id: str,
    region_id: str,
    region_type: str,
    region_type_label: str,
    region_snapshot: dict[str, Any],
    resume_id: str | None = None,
    resume_version_id: str | None = None,
) -> tuple[Chat, bool]:
    """Idempotent region-chat creation for (user, region_id) pair.

    Mirrors ``create_chat`` semantics for the section-based flow:
    returns ``(chat, created)`` and never creates a duplicate. The DB
    has no UNIQUE constraint (relax-friendly).

    ``resume_id``：新前端会带上该 region 所属简历 id，写入 chat.resume_id
    供列表查询按简历过滤；旧前端不传时写 NULL，后续 ?resume_id= 查询通过
    Document 反查兼容。

    ``resume_version_id``：旧客户端兼容字段名，若提供则值为独立 Resume.id。
    """
    existing = await db.scalar(
        select(Chat).where(
            Chat.user_id == user_id,
            Chat.region_id == region_id,
        )
    )
    if existing is not None:
        # 回填已有 chat 的 resume_id / resume_version_id（旧前端创建的为 NULL，
        # 新前端下次 ensure 时会传入，此时补写，减少后续查询的反查开销）
        touched = False
        if existing.resume_id is None and resume_id is not None:
            existing.resume_id = resume_id
            touched = True
        if existing.resume_version_id is None and resume_version_id is not None:
            existing.resume_version_id = resume_version_id
            touched = True
        if touched:
            await db.commit()
            await db.refresh(existing)
        return existing, False

    title = f"{region_type_label} · P{(region_snapshot.get('page') or 0) + 1}"
    snapshot_json = {
        "page": region_snapshot.get("page"),
        "x0": region_snapshot.get("x0"),
        "y0": region_snapshot.get("y0"),
        "x1": region_snapshot.get("x1"),
        "y1": region_snapshot.get("y1"),
        "paragraph_indices": region_snapshot.get("paragraph_indices") or [],
        # 前端 POST 时附带的两个大字段供 LLM 用
        "context_paragraph_text": region_snapshot.get("context_paragraph_text") or "",
        "global_regions": region_snapshot.get("global_regions") or [],
    }
    chat = Chat(
        id=_new_id("rch"),
        user_id=user_id,
        section_id=None,
        region_id=region_id,
        region_type=region_type,
        region_type_label=region_type_label,
        region_snapshot_json=snapshot_json,
        resume_id=resume_id,
        resume_version_id=resume_version_id,
    )
    chat.title = title
    db.add(chat)
    await db.commit()
    await db.refresh(chat)
    return chat, True


async def get_region_chat_by_region(
    db: AsyncSession, *, user_id: str, region_id: str
) -> Chat | None:
    """Read-only lookup for an existing (user, region_id) chat.

    Returns the chat even when ``region_archived_at`` is set — RegionListPanel
    uses this to surface archived entries whose region was hard-deleted but
    history must remain visible.
    """
    return await db.scalar(
        select(Chat).where(
            Chat.user_id == user_id,
            Chat.region_id == region_id,
        )
    )


async def list_region_chats_for_user(
    db: AsyncSession,
    *,
    user_id: str,
    resume_id: str | None = None,
    resume_version_id: str | None = None,
) -> list[Chat]:
    """All region chats belonging to ``user_id`` (incl. archived).

    Filter precedence (只取其一，优先兼容字段)：
      - ``resume_version_id`` 非空：按其承载的独立 Resume.id 返回 chats。
      - ``resume_id`` 非空：返回属于该简历的 chats。新数据通过
        ``Chat.resume_id`` 直接匹配；旧数据（resume_id NULL）通过
        Document.regions_json 反查 region_id 是否在目标 resume
        的区域中，兼容命中。
      - 均不传：返回用户所有 region chats（旧行为）。

    Used by RegionListPanel to render the "历史对话 (orphaned)" group
    without leaking cross-resume history when the user switches resumes.
    """
    stmt = select(Chat).where(
        Chat.user_id == user_id,
        Chat.region_id.is_not(None),
    )
    rows = await db.scalars(stmt.order_by(Chat.updated_at.desc()))
    all_chats: list[Chat] = list(rows)

    # —— 版本维度过滤（优先）——
    # 分析模式切换简历时，GET /region-chats?resume_version_id= 按版本过滤。
    # 只返回明确绑定到该版本的 chats（resume_version_id == resume_version_id）。
    # resume_version_id 为 NULL 的原版对话不在此范围内。
    if resume_version_id is not None:
        return [c for c in all_chats if c.resume_version_id == resume_version_id]

    if resume_id is None:
        return all_chats

    # —— 按 resume_id 过滤 ——
    # 先快路径：匹配 resume_id 非空的行
    matched_ids: set[str] = set()
    candidate_null: list[Chat] = []
    for c in all_chats:
        if c.resume_id == resume_id:
            matched_ids.add(c.id)
        elif c.resume_id is None:
            candidate_null.append(c)
        # c.resume_id != resume_id → 明确属于其他简历，跳过

    if candidate_null:
        # 慢路径：反查 NULL resume_id 的旧 chat 是否属于目标 resume
        # 扫描用户最近的 READY 文档（通常 1-5 份），找到对应 resume_id == resume_id
        # 的 Document，再看 regions_json 中是否包含该 region_id
        from app.models import Document, DocumentStatus

        doc_stmt = (
            select(Document)
            .where(
                Document.user_id == user_id,
                Document.status == DocumentStatus.READY,
                Document.resume_id == resume_id,
            )
            .order_by(Document.updated_at.desc())
            .limit(10)
        )
        target_docs = (await db.scalars(doc_stmt)).all()
        target_region_ids: set[str] = set()
        for doc in target_docs:
            for r in doc.regions_json or []:
                rid = r.get("id")
                if rid:
                    target_region_ids.add(rid)
        for c in candidate_null:
            if c.region_id and c.region_id in target_region_ids:
                matched_ids.add(c.id)

    return [c for c in all_chats if c.id in matched_ids]


async def archive_region_chat(
    db: AsyncSession, *, user_id: str, region_id: str
) -> Chat:
    """Soft-delete a region chat: set ``region_archived_at = utcnow()``.

    Idempotent: archiving an already-archived chat is a no-op (returns
    current row). The chat row + messages remain — only further writes
    are blocked by stream_message / send_message.
    """
    chat = await db.scalar(
        select(Chat).where(
            Chat.user_id == user_id,
            Chat.region_id == region_id,
        )
    )
    if chat is None:
        raise NotFoundError(f"区域 {region_id} 的对话不存在")
    if chat.region_archived_at is not None:
        return chat  # already archived — no-op
    chat.region_archived_at = _utcnow()
    await db.commit()
    await db.refresh(chat)
    return chat


async def refresh_region_chat_snapshots(
    db: AsyncSession,
    *,
    user_id: str,
    doc: Document,
    regions: list[ResumeRegion],
) -> int:
    """Rebuild ``region_snapshot_json`` for active region chats after the
    regions change (re-box / content edit + re-render).

    ``create_region_chat`` is idempotent and never updates the snapshot on
    reuse, and the frontend only POSTs creation when no chat exists yet — so
    without this hook an existing chat's LLM context (``context_paragraph_text``,
    ``global_regions``, page, coords, ``paragraph_indices``) drifts out of sync
    whenever the user re-boxes a region or edits its content. This rebuilds the
    snapshot from the current ``Document`` row + the freshly saved regions.

    Archived chats (``region_archived_at`` set) are left frozen — they are
    read-only history. Does NOT commit; the caller commits once.

    Returns the number of chats refreshed.
    """
    if not regions:
        return 0

    # index → text map from the current render (mirrors frontend
    # buildContextParagraphText).
    paragraphs = list((doc.paragraphs_json or {}).get("items", []))
    by_idx = {p.get("index"): (p.get("text") or "").strip() for p in paragraphs}

    global_regions = [
        {
            "type": r.type,
            "type_label": r.type_label,
            "page": r.page,
            "paragraph_indices": list(r.paragraph_indices or []),
        }
        for r in regions
    ]

    region_ids = [r.id for r in regions]
    rows = await db.scalars(
        select(Chat).where(
            Chat.user_id == user_id,
            Chat.region_id.in_(region_ids),
        )
    )
    chats_by_region = {c.region_id: c for c in rows}

    refreshed = 0
    for r in regions:
        chat = chats_by_region.get(r.id)
        if chat is None or chat.region_archived_at is not None:
            continue
        lines = [
            f"[段落 {idx}] {by_idx[idx]}"
            for idx in (r.paragraph_indices or [])
            if by_idx.get(idx)
        ]
        chat.region_snapshot_json = {
            "page": r.page,
            "x0": r.x0,
            "y0": r.y0,
            "x1": r.x1,
            "y1": r.y1,
            "paragraph_indices": list(r.paragraph_indices or []),
            "context_paragraph_text": "\n".join(lines),
            "global_regions": global_regions,
        }
        chat.region_type = r.type
        chat.region_type_label = r.type_label
        refreshed += 1
    return refreshed
