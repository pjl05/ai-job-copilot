"""Feedback endpoints — 2026-09-08 用户反馈 / 反馈圈。

路由：
  用户端（需登录）：
    POST /feedbacks                       提交反馈
    GET  /feedbacks/mine                  「我的反馈」
    GET  /feedbacks/feed                  反馈圈（公开，对邮箱做 * 加密）
    POST /feedbacks/upload-image          上传一张图片，返回 OSS URL

  管理端（需管理员）：
    GET    /admin/feedbacks                          列表
    GET    /admin/feedbacks/{id}                     详情
    PUT    /admin/feedbacks/{id}/reply               填写回复 / 奖励
    DELETE /admin/feedbacks/{id}                     删除
"""
from __future__ import annotations

from fastapi import APIRouter, File, Query, UploadFile

from app.core.deps import CurrentAdmin, CurrentUser, DbSession
from app.core.exceptions import ValidationError
from app.models import OperationType
from app.schemas.feedback import (
    AdminFeedbackItem,
    AdminFeedbackListResponse,
    AdminFeedbackReplyRequest,
    AdminFeedbackReplyResponse,
    FeedbackCreateRequest,
    FeedbackFeedItem,
    FeedbackFeedResponse,
    FeedbackImageUploadResponse,
    FeedbackRead,
    MyFeedbackItem,
    MyFeedbacksResponse,
)
from app.services import feedback_service
from app.services.feedback_service import _parse_images

router = APIRouter(prefix="/feedbacks", tags=["feedbacks"])


# ===========================================================================
# 用户端
# ===========================================================================


@router.post("", response_model=FeedbackRead, status_code=201)
async def submit_feedback(
    payload: FeedbackCreateRequest,
    current_user: CurrentUser,
    db: DbSession,
) -> FeedbackRead:
    result = await feedback_service.submit_feedback(
        db,
        user=current_user,
        content=payload.content,
        images=payload.images,
    )
    fb = await feedback_service.get_feedback(db, feedback_id=result.feedback_id)
    return FeedbackRead(
        id=fb.id,
        user_email=fb.user_email,
        content=fb.content,
        images=_parse_images(fb.images),
        status=fb.status,
        reply=fb.reply,
        reward=fb.reward,
        created_at=fb.created_at,
        replied_at=fb.replied_at,
    )


@router.post("/upload-image", response_model=FeedbackImageUploadResponse)
async def upload_image(
    current_user: CurrentUser,
    file: UploadFile = File(..., description="单张图片，限 jpg/png/webp/gif，≤5MB"),
) -> FeedbackImageUploadResponse:
    content = await file.read()
    if not content:
        raise ValidationError("图片内容为空")
    result = await feedback_service.upload_feedback_image(
        content=content,
        content_type=(file.content_type or "").lower(),
        user_id=current_user.id,
    )
    return FeedbackImageUploadResponse(url=result.url, key=result.key)


@router.get("/mine", response_model=MyFeedbacksResponse)
async def list_my_feedbacks(
    current_user: CurrentUser,
    db: DbSession,
) -> MyFeedbacksResponse:
    rows = await feedback_service.list_my_feedbacks(db, user_id=current_user.id)
    items = [
        MyFeedbackItem(
            id=fb.id,
            content=fb.content,
            images=_parse_images(fb.images),
            status=fb.status,
            reply=fb.reply,
            reward=fb.reward,
            created_at=fb.created_at,
            replied_at=fb.replied_at,
        )
        for fb in rows
    ]
    return MyFeedbacksResponse(items=items, total=len(items))


@router.get("/feed", response_model=FeedbackFeedResponse)
async def list_feed(
    db: DbSession,
    limit: int = Query(100, ge=1, le=500),
) -> FeedbackFeedResponse:
    """公开反馈圈：仅展示已回复的反馈，邮箱做 * 加密。"""

    rows = await feedback_service.list_feed(db, limit=limit)
    items = [
        FeedbackFeedItem(
            id=fb.id,
            masked_email=feedback_service.mask_email(fb.user_email),
            content=fb.content,
            images=_parse_images(fb.images),
            reply=fb.reply,
            reward=fb.reward,
            created_at=fb.created_at,
            replied_at=fb.replied_at,
        )
        for fb in rows
    ]
    return FeedbackFeedResponse(items=items, total=len(items))


# ===========================================================================
# 管理端（复用本 router 的子路由）
# ===========================================================================


admin_router = APIRouter(prefix="/admin/feedbacks", tags=["admin-feedbacks"])


@admin_router.get("", response_model=AdminFeedbackListResponse)
async def admin_list_feedbacks(
    current_admin: CurrentAdmin,
    db: DbSession,
    status_filter: str | None = Query(None, description="PENDING 或 REPLIED"),
    limit: int = Query(200, ge=1, le=1000),
) -> AdminFeedbackListResponse:
    rows = await feedback_service.list_all_for_admin(
        db, status_filter=status_filter, limit=limit
    )
    items = [
        AdminFeedbackItem(
            id=fb.id,
            user_id=fb.user_id,
            user_email=fb.user_email,
            content=fb.content,
            images=_parse_images(fb.images),
            status=fb.status,
            reply=fb.reply,
            reward=fb.reward,
            created_at=fb.created_at,
            replied_at=fb.replied_at,
        )
        for fb in rows
    ]
    return AdminFeedbackListResponse(items=items, total=len(items))


@admin_router.get("/{feedback_id}", response_model=AdminFeedbackItem)
async def admin_get_feedback(
    feedback_id: str,
    current_admin: CurrentAdmin,
    db: DbSession,
) -> AdminFeedbackItem:
    fb = await feedback_service.get_feedback(db, feedback_id=feedback_id)
    return AdminFeedbackItem(
        id=fb.id,
        user_id=fb.user_id,
        user_email=fb.user_email,
        content=fb.content,
        images=_parse_images(fb.images),
        status=fb.status,
        reply=fb.reply,
        reward=fb.reward,
        created_at=fb.created_at,
        replied_at=fb.replied_at,
    )


@admin_router.put("/{feedback_id}/reply", response_model=AdminFeedbackReplyResponse)
async def admin_reply_feedback(
    feedback_id: str,
    payload: AdminFeedbackReplyRequest,
    current_admin: CurrentAdmin,
    db: DbSession,
) -> AdminFeedbackReplyResponse:
    fb = await feedback_service.reply_feedback(
        db,
        feedback_id=feedback_id,
        admin_id=current_admin.id,
        reply=payload.reply,
        reward=payload.reward,
    )
    return AdminFeedbackReplyResponse(
        id=fb.id,
        status=fb.status,
        reply=fb.reply,
        reward=fb.reward,
        replied_at=fb.replied_at,
    )


@admin_router.delete("/{feedback_id}")
async def admin_delete_feedback(
    feedback_id: str,
    current_admin: CurrentAdmin,
    db: DbSession,
) -> dict:
    await feedback_service.delete_feedback(db, feedback_id=feedback_id)
    return {"message": "deleted"}
