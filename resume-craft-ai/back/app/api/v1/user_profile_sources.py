"""UserProfileSource routes — 个人源信息（信息墙 + 网申包共享）.

两个端点（按当前 user 自动定位 1:1 行）：

  GET  /api/v1/profile-source
    -> 200 UserProfileSourceRead
    自动懒创建空行，前端无需 404 分支。

  PATCH /api/v1/profile-source
    body: UserProfileSourcePatch（任意子集）
    -> 200 UserProfileSourceRead
    仅当 payload 字段非 None 时写入；列表/字典整体覆盖。

配额：GET/PATCH 均不计入 AI 配额（纯 DB 操作）。
"""
from __future__ import annotations

from fastapi import APIRouter

from app.core.deps import CurrentUser, DbSession
from app.schemas.user_profile_source import (
    UserProfileSourcePatch,
    UserProfileSourceRead,
)
from app.services import user_profile_source_service as ups_service

router = APIRouter(tags=["user-profile-source"])


@router.get(
    "/profile-source",
    response_model=UserProfileSourceRead,
)
async def get_profile_source(
    user: CurrentUser,
    db: DbSession,
) -> UserProfileSourceRead:
    """拉取当前用户的个人源信息。无行则自动创建空行（保证前端不需 404 分支）。"""
    return await ups_service.serialize_for_user(db, user_id=user.id)


@router.patch(
    "/profile-source",
    response_model=UserProfileSourceRead,
)
async def patch_profile_source(
    payload: UserProfileSourcePatch,
    user: CurrentUser,
    db: DbSession,
) -> UserProfileSourceRead:
    """部分更新个人源信息。仅当 payload 字段非 None 时写入。"""
    return await ups_service.patch(db, user_id=user.id, payload=payload)