"""Chat API routes."""
from __future__ import annotations

from fastapi import APIRouter, HTTPException, Request, Response, status
from fastapi.responses import StreamingResponse

from app.core.deps import CurrentUser, DbSession
from app.core.exceptions import NotFoundError
from app.core.http import request_meta
from app.db.session import AsyncSessionLocal
from app.models import Chat, OperationType
from app.schemas.chat import (
    ChatCreate,
    ChatDetailRead,
    ChatMessageCreate,
    ChatMessageRead,
    ChatRead,
    FollowUpsResponse,
    RegionChatCreate,
    SendMessageResponse,
)
from app.services import chat_service
from app.services.operation_log_service import log_operation_independent

router = APIRouter(tags=["chats"])


@router.post("/chats", response_model=ChatRead)
async def create_chat(
    payload: ChatCreate,
    response: Response,
    user: CurrentUser,
    db: DbSession,
) -> ChatRead:
    """Idempotent chat creation (V2 module 4 / task 4-2).

    Returns 201 Created when a new chat is inserted, 200 OK when an
    existing chat for this (user, section) is reused. The response body
    is identical in both cases — only the status code signals the
    distinction, which is useful for observability without breaking
    clients that only read the body.
    """
    try:
        chat, created = await chat_service.create_chat(
            db, user_id=user.id, section_id=payload.section_id
        )
    except ValueError as e:
        raise HTTPException(status_code=404, detail=str(e))
    response.status_code = (
        status.HTTP_201_CREATED if created else status.HTTP_200_OK
    )
    return ChatRead.model_validate(chat)


# ============================================================
# Region-based chat (区域列表与AI对话 §4)
# ============================================================


@router.post("/chats/by-region", response_model=ChatRead)
async def create_region_chat(
    payload: RegionChatCreate,
    response: Response,
    user: CurrentUser,
    db: DbSession,
) -> ChatRead:
    """Idempotent region-chat creation.

    201 when new, 200 when (user, region_id) already has a chat — matches
    the POST /chats shape so the frontend can use a single response
    handling strategy.

    ``payload.resume_id``（可选）写入 Chat.resume_id，用于后续 GET
    /region-chats?resume_id= 按简历过滤，避免跨简历历史串台。

    ``payload.resume_version_id`` 仅为旧客户端兼容字段名，值为独立 Resume.id。
    """
    chat, created = await chat_service.create_region_chat(
        db,
        user_id=user.id,
        region_id=payload.region_id,
        region_type=payload.region_type,
        region_type_label=payload.region_type_label,
        region_snapshot=payload.region_snapshot,
        resume_id=payload.resume_id,
        resume_version_id=payload.resume_version_id,
    )
    response.status_code = (
        status.HTTP_201_CREATED if created else status.HTTP_200_OK
    )
    return ChatRead.model_validate(chat)


@router.get("/chats/by-region/{region_id}", response_model=ChatRead | None)
async def get_region_chat(
    region_id: str,
    user: CurrentUser,
    db: DbSession,
) -> ChatRead | None:
    """Read-only lookup for an existing (user, region_id) chat.

    Returns archived chats too — RegionListPanel needs them to render
    the "历史对话" group even when the matching region was hard-deleted.
    """
    chat = await chat_service.get_region_chat_by_region(
        db, user_id=user.id, region_id=region_id
    )
    if chat is None:
        return None
    return ChatRead.model_validate(chat)


@router.get("/chats/region-chats", response_model=list[ChatRead])
async def list_region_chats(
    user: CurrentUser,
    db: DbSession,
    resume_id: str | None = None,
    resume_version_id: str | None = None,
) -> list[ChatRead]:
    """All region chats belonging to the current user (incl. archived).

    Query params (优先级：resume_version_id > resume_id > 无)：
      - ``resume_version_id``（可选）：旧客户端兼容字段名，按独立 Resume.id 过滤。
      - ``resume_id``（可选）：只返回属于该简历的 chats。新数据通过
        Chat.resume_id 直接匹配；旧数据（resume_id NULL）通过
        Document.regions_json 反查 region_id 是否在目标 resume
        的区域中，兼容命中。不传则返回用户所有 region chats（旧行为）。

    Used by RegionListPanel to surface the "历史对话" subgroup — chats
    whose region_id is no longer in any active document's regions_json.
    """
    rows = await chat_service.list_region_chats_for_user(
        db,
        user_id=user.id,
        resume_id=resume_id,
        resume_version_id=resume_version_id,
    )
    return [ChatRead.model_validate(c) for c in rows]


@router.post(
    "/chats/by-region/{region_id}/archive",
    response_model=ChatRead,
)
async def archive_region_chat(
    region_id: str,
    user: CurrentUser,
    db: DbSession,
) -> ChatRead:
    """Soft-delete a region chat: sets ``region_archived_at``.

    Idempotent — archiving an already-archived chat returns the existing
    row unchanged. After archive, further POST /chats/{id}/messages/stream
    attempts yield an SSE error event ("该区域已归档，不能继续对话")
    without persisting the user message.
    """
    try:
        chat = await chat_service.archive_region_chat(
            db, user_id=user.id, region_id=region_id
        )
    except NotFoundError as e:
        raise HTTPException(status_code=404, detail=str(e))
    return ChatRead.model_validate(chat)


# ============================================================
# Section-based chat (既有) — below
# ============================================================


@router.get("/chats/by-section/{section_id}", response_model=ChatRead | None)
async def get_chat_by_section(
    section_id: str,
    user: CurrentUser,
    db: DbSession,
) -> ChatRead | None:
    """Read-only lookup of an existing chat for (user, section)."""
    chat = await chat_service.get_chat_by_section(
        db, section_id=section_id, current_user_id=user.id
    )
    if chat is None:
        return None
    return ChatRead.model_validate(chat)


@router.get("/chats/{chat_id}", response_model=ChatDetailRead)
async def get_chat_detail(
    chat_id: str,
    user: CurrentUser,
    db: DbSession,
) -> ChatDetailRead:
    data = await chat_service.get_chat_with_section(
        db, chat_id=chat_id, current_user_id=user.id
    )
    return ChatDetailRead(**data)


@router.get("/chats/{chat_id}/messages", response_model=list[ChatMessageRead])
async def list_messages(
    chat_id: str,
    user: CurrentUser,
    db: DbSession,
) -> list[ChatMessageRead]:
    rows = await chat_service.get_messages(
        db, chat_id=chat_id, current_user_id=user.id
    )
    return [ChatMessageRead.model_validate(m) for m in rows]


@router.post("/chats/{chat_id}/messages", response_model=SendMessageResponse)
async def send_message(
    chat_id: str,
    payload: ChatMessageCreate,
    user: CurrentUser,
    db: DbSession,
    request: Request,
) -> SendMessageResponse:
    result = await chat_service.send_message(
        db,
        chat_id=chat_id,
        current_user_id=user.id,
        content=payload.content,
        focused_point_id=payload.focused_point_id,
    )
    ip, ua, path = request_meta(request)
    await log_operation_independent(
        AsyncSessionLocal,
        user_id=user.id,
        operation_type=OperationType.CHAT,
        detail=f"chat_id={chat_id}",
        ip_address=ip,
        user_agent=ua,
        path=path,
    )
    return SendMessageResponse(
        user_message=ChatMessageRead.model_validate(result["user_message"]),
        ai_message=ChatMessageRead.model_validate(result["ai_message"]),
    )


@router.get(
    "/chats/{chat_id}/messages/{message_id}/follow-ups",
    response_model=FollowUpsResponse,
)
async def get_follow_ups(
    chat_id: str,
    message_id: str,
    user: CurrentUser,
    db: DbSession,
) -> FollowUpsResponse:
    result = await chat_service.get_follow_ups(
        db,
        chat_id=chat_id,
        message_id=message_id,
        current_user_id=user.id,
    )
    return FollowUpsResponse(**result)


@router.get("/chats/{chat_id}/preset-questions")
async def get_preset_questions(
    chat_id: str,
    user: CurrentUser,
    db: DbSession,
) -> dict:
    """Return personalized preset questions for a region chat.

    Questions are generated based on the chat history (especially the last
    AI response) so they stay relevant as the conversation evolves. Cached
    in Redis for 10 minutes; invalidated whenever a new AI message is
    generated.

    Returns: ``{"questions": ["q1", "q2", "q3"]}``. Always returns 3
    questions (with region-agnostic fallbacks on LLM failure) so the
    frontend always has something to render.
    """
    questions = await chat_service.get_preset_questions(
        db,
        chat_id=chat_id,
        current_user_id=user.id,
    )
    return {"questions": questions}


@router.post("/chats/{chat_id}/messages/stream")
async def stream_message(
    chat_id: str,
    payload: ChatMessageCreate,
    request: Request,
    user: CurrentUser,
    db: DbSession,
) -> StreamingResponse:
    """Send a message and stream the AI response via SSE.

    Returns ``text/event-stream`` with the following events:
      - ``meta``    : user message persisted (replaces optimistic bubble)
      - ``delta``   : incremental text fragment
      - ``done``    : full AI response persisted (final alignment)
      - ``error``   : LLM failure (partial content still persisted)

    Follow-ups are generated asynchronously — poll
    ``GET /chats/{chat_id}/messages/{ai_msg_id}/follow-ups`` to retrieve.

    Region-chat branch (区域列表与AI对话 §4):
      - chat.region_id 非空且 region_archived_at 非空 → 立即 emit ``error``
        （message=该区域已归档）后 return，不持久化 user_message
      - chat.region_id 非空且未 archive → 走 region_advisor（与 section
        chat 共用 meta/delta/done/error 协议）
    """
    return StreamingResponse(
        chat_service.stream_message(
            db,
            chat_id=chat_id,
            current_user_id=user.id,
            content=payload.content,
            focused_point_id=payload.focused_point_id,
        ),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "X-Accel-Buffering": "no",  # disable Nginx buffering
        },
    )
