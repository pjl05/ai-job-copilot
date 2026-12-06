"""独立投递记录册与纯文本个人记录路由。

详见 docs/superpowers/specs/2026-08-18-delivery-records-and-review-notes-design.md

接口清单：

  投递记录：
    POST   /application-records                            手动创建记录
    GET    /application-records                            列表（含筛选）
    GET    /application-records/{id}                       详情（含 notes）
    PATCH  /application-records/{id}                       更新记录字段与阶段
    DELETE /application-records/{id}                       删除记录（级联删个人记录）

  个人记录：
    GET    /application-records/{id}/notes                 读取个人记录
    POST   /application-records/{id}/notes                 创建个人记录
    PATCH  /application-notes/{note_id}                   编辑个人记录

所有接口都不计 AI 配额（纯数据库操作）；走全局 user 级 rate_limit。
ownership 在 service 层强制（missing / not yours -> 404，不泄露存在性）。
"""
from __future__ import annotations

from fastapi import APIRouter, Query, status
from sqlalchemy import select
from sqlalchemy.orm import selectinload

from app.core.deps import CurrentUser, DbSession
from app.models import ApplicationRecord
from app.schemas.application_record import (
    ApplicationRecordCreate,
    ApplicationRecordListItem,
    ApplicationRecordRead,
    ApplicationRecordUpdate,
    ReviewNoteCreate,
    ReviewNoteRead,
    ReviewNoteUpdate,
)
from app.services import application_record_service as svc

router = APIRouter(tags=["application-records"])


# ============================================================
# 投递记录
# ============================================================

@router.post(
    "/application-records",
    response_model=ApplicationRecordRead,
    status_code=status.HTTP_201_CREATED,
)
async def create_record(
    payload: ApplicationRecordCreate,
    user: CurrentUser,
    db: DbSession,
) -> ApplicationRecordRead:
    """由用户在投递记录册中手动创建记录。"""
    record = await svc.create_record(db, user_id=user.id, payload=payload)
    await db.commit()
    # commit+refresh 不会重载 relationship；用 selectinload 显式预加载 notes
    # 避免 serialize_read 访问 record.notes 时触发 lazy load → MissingGreenlet
    fresh = await db.scalar(
        select(ApplicationRecord)
        .options(selectinload(ApplicationRecord.notes))
        .where(ApplicationRecord.id == record.id)
    )
    return svc.serialize_read(fresh)


# 注意：/application-records（list）必须声明在 /application-records/{record_id} 之前，
# 否则 FastAPI 会把 "application-records" 后的空段当作 record_id。
@router.get(
    "/application-records",
    response_model=list[ApplicationRecordListItem],
)
async def list_records(
    user: CurrentUser,
    db: DbSession,
    status: str | None = Query(None, description="按阶段筛选：已投递/待笔试/待面试"),
    result: str | None = Query(None, description="按结果筛选：进行中/通过/未通过"),
    pack_id: str | None = Query(None, description="按网申包筛选"),
) -> list[ApplicationRecordListItem]:
    """列出当前用户所有投递记录，按 created_at DESC。可选筛选。"""
    records = await svc.list_records(
        db, user_id=user.id, status=status, result=result, pack_id=pack_id
    )
    # notes_count 批量查询：避免 N+1
    from sqlalchemy import func, select

    from app.models import ReviewNote

    counts: dict[str, int] = {}
    if records:
        ids = [r.id for r in records]
        rows = await db.execute(
            select(
                ReviewNote.application_record_id,
                func.count(ReviewNote.id),
            )
            .where(ReviewNote.application_record_id.in_(ids))
            .group_by(ReviewNote.application_record_id)
        )
        counts = {rid: cnt for rid, cnt in rows.all()}
    return [
        svc.serialize_list_item(r, notes_count=counts.get(r.id, 0))
        for r in records
    ]


@router.get(
    "/application-records/{record_id}",
    response_model=ApplicationRecordRead,
)
async def get_record(
    record_id: str, user: CurrentUser, db: DbSession
) -> ApplicationRecordRead:
    """记录详情（含 notes 列表）。missing / not yours -> 404。"""
    record = await svc.get_record(db, record_id=record_id, user_id=user.id)
    return svc.serialize_read(record)


@router.patch(
    "/application-records/{record_id}",
    response_model=ApplicationRecordRead,
)
async def update_record(
    record_id: str,
    payload: ApplicationRecordUpdate,
    user: CurrentUser,
    db: DbSession,
) -> ApplicationRecordRead:
    """更新公司、岗位、简历、官网、投递时间或阶段。"""
    record = await svc.update_record(
        db, record_id=record_id, user_id=user.id, payload=payload
    )
    await db.commit()
    # 同 create：用 selectinload 预加载 notes 避免 lazy load 触发 MissingGreenlet
    fresh = await db.scalar(
        select(ApplicationRecord)
        .options(selectinload(ApplicationRecord.notes))
        .where(ApplicationRecord.id == record.id)
    )
    return svc.serialize_read(fresh)


@router.delete(
    "/application-records/{record_id}",
    status_code=status.HTTP_204_NO_CONTENT,
)
async def delete_record(record_id: str, user: CurrentUser, db: DbSession) -> None:
    """删除记录（级联删除个人记录）。"""
    await svc.delete_record(db, record_id=record_id, user_id=user.id)
    await db.commit()


# ============================================================
# 个人记录
# ============================================================

@router.get(
    "/application-records/{record_id}/notes",
    response_model=list[ReviewNoteRead],
)
async def list_notes(
    record_id: str, user: CurrentUser, db: DbSession
) -> list[ReviewNoteRead]:
    """读取个人记录，兼容历史多条数据时按时间倒序。"""
    notes = await svc.list_notes(db, record_id=record_id, user_id=user.id)
    return [svc.serialize_note(n) for n in notes]


@router.post(
    "/application-records/{record_id}/notes",
    response_model=ReviewNoteRead,
    status_code=status.HTTP_201_CREATED,
)
async def create_note(
    record_id: str,
    payload: ReviewNoteCreate,
    user: CurrentUser,
    db: DbSession,
) -> ReviewNoteRead:
    """创建一条纯文本个人记录。"""
    note = await svc.create_note(
        db, record_id=record_id, user_id=user.id, payload=payload
    )
    await db.commit()
    await db.refresh(note)
    return svc.serialize_note(note)


@router.patch(
    "/application-notes/{note_id}",
    response_model=ReviewNoteRead,
)
async def update_note(
    note_id: str,
    payload: ReviewNoteUpdate,
    user: CurrentUser,
    db: DbSession,
) -> ReviewNoteRead:
    """编辑个人记录内容。"""
    note = await svc.update_note(
        db, note_id=note_id, user_id=user.id, payload=payload
    )
    await db.commit()
    await db.refresh(note)
    return svc.serialize_note(note)
