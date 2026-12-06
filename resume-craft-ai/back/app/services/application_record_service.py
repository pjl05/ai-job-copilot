"""独立投递记录册与纯文本个人记录服务。

职责：
  - 用户在独立记录册中手动创建投递记录
  - 列表 / 详情 / 更新 / 删除记录
  - 纯文本个人记录的读取 / 创建 / 编辑

所有写操作都强制 user_id ownership 校验（missing / not yours -> 404，
不泄露存在性，与 application_pack_service 同风格）。

详见 docs/superpowers/specs/2026-08-18-delivery-records-and-review-notes-design.md
"""
from __future__ import annotations

import secrets
from sqlalchemy import desc, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.core.exceptions import NotFoundError, ValidationError
from app.models import (
    ApplicationRecord,
    Resume,
    RecordResult,
    RecordStatus,
    ReviewNote,
)
from app.schemas.application_record import (
    ApplicationRecordCreate,
    ApplicationRecordListItem,
    ApplicationRecordRead,
    ApplicationRecordUpdate,
    ReviewNoteCreate,
    ReviewNoteRead,
    ReviewNoteUpdate,
)

_ALPHABET = "0123456789abcdefghijklmnopqrstuvwxyz"

def _new_record_id() -> str:
    return "ar_" + "".join(secrets.choice(_ALPHABET) for _ in range(20))


def _new_note_id() -> str:
    return "rn_" + "".join(secrets.choice(_ALPHABET) for _ in range(20))


# ====== 校验枚举值 ======

_VALID_STATUS = {s.value for s in RecordStatus}
_VALID_RESULT = {r.value for r in RecordResult}


def _validate_status(value: str) -> None:
    if value not in _VALID_STATUS:
        raise ValidationError(
            f"非法状态值: {value}", code="invalid_status"
        )


def _validate_result(value: str) -> None:
    if value not in _VALID_RESULT:
        raise ValidationError(
            f"非法结果值: {value}", code="invalid_result"
        )


# ====== 投递记录 ======


def _clean_required(value: str, field_label: str) -> str:
    cleaned = value.strip() if value else ""
    if not cleaned:
        raise ValidationError(f"{field_label}不能为空", code="field_required")
    return cleaned


async def _owned_resume(db: AsyncSession, *, resume_id: str, user_id: str) -> Resume:
    resume = await db.get(Resume, resume_id)
    if resume is None or resume.user_id != user_id or resume.deleted_at is not None:
        raise ValidationError("请选择一份有效的个人简历", code="invalid_resume")
    return resume


async def create_record(
    db: AsyncSession,
    *,
    user_id: str,
    payload: ApplicationRecordCreate,
) -> ApplicationRecord:
    """创建与网申包、浏览器插件无关的手动投递记录。"""
    company_name = _clean_required(payload.company_name, "公司名称")
    position_title = _clean_required(payload.position_title, "岗位名称")
    url = _clean_required(payload.url, "官网链接")
    if not url.lower().startswith(("http://", "https://")):
        raise ValidationError("官网链接需以 http:// 或 https:// 开头", code="invalid_url")
    await _owned_resume(db, resume_id=payload.resume_id, user_id=user_id)
    _validate_status(payload.status)

    record = ApplicationRecord(
        id=_new_record_id(),
        user_id=user_id,
        application_pack_id=None,
        resume_id=payload.resume_id,
        company_name=company_name,
        position_title=position_title,
        url=url,
        status=payload.status,
        result=RecordResult.IN_PROGRESS.value,
    )
    if payload.applied_at is not None:
        record.created_at = payload.applied_at
    db.add(record)
    await db.flush()
    return record


async def get_record(
    db: AsyncSession, *, record_id: str, user_id: str
) -> ApplicationRecord:
    """获取记录详情（含 notes）。missing / not yours -> 404。"""
    record = await db.scalar(
        select(ApplicationRecord)
        .options(selectinload(ApplicationRecord.notes))
        .where(ApplicationRecord.id == record_id)
    )
    if record is None or record.user_id != user_id:
        raise NotFoundError("投递记录不存在", code="record_not_found")
    return record


async def list_records(
    db: AsyncSession,
    *,
    user_id: str,
    status: str | None = None,
    result: str | None = None,
    pack_id: str | None = None,
) -> list[ApplicationRecord]:
    """列出当前用户所有投递记录，按 created_at DESC。可选筛选。"""
    stmt = select(ApplicationRecord).where(ApplicationRecord.user_id == user_id)
    if status:
        _validate_status(status)
        stmt = stmt.where(ApplicationRecord.status == status)
    if result:
        _validate_result(result)
        stmt = stmt.where(ApplicationRecord.result == result)
    if pack_id:
        stmt = stmt.where(ApplicationRecord.application_pack_id == pack_id)
    stmt = stmt.order_by(desc(ApplicationRecord.created_at))
    rows = await db.scalars(stmt)
    return list(rows.all())


async def update_record(
    db: AsyncSession,
    *,
    record_id: str,
    user_id: str,
    payload: ApplicationRecordUpdate,
) -> ApplicationRecord:
    """更新记录册中的可编辑字段。"""
    record = await get_record(db, record_id=record_id, user_id=user_id)

    data = payload.model_dump(exclude_unset=True)
    if "company_name" in data:
        record.company_name = _clean_required(data["company_name"], "公司名称")
    if "position_title" in data:
        record.position_title = _clean_required(data["position_title"], "岗位名称")
    if "url" in data:
        url = _clean_required(data["url"], "官网链接")
        if not url.lower().startswith(("http://", "https://")):
            raise ValidationError("官网链接需以 http:// 或 https:// 开头", code="invalid_url")
        record.url = url
    if "resume_id" in data:
        if not data["resume_id"]:
            raise ValidationError("请选择一份个人简历", code="invalid_resume")
        await _owned_resume(db, resume_id=data["resume_id"], user_id=user_id)
        record.resume_id = data["resume_id"]
    if "applied_at" in data:
        if data["applied_at"] is None:
            raise ValidationError("投递时间不能为空", code="invalid_applied_at")
        record.created_at = data["applied_at"]
    if "status" in data and data["status"] is not None:
        _validate_status(data["status"])
        record.status = data["status"]
    if "result" in data and data["result"] is not None:
        _validate_result(data["result"])
        record.result = data["result"]

    await db.flush()
    return record


async def delete_record(
    db: AsyncSession, *, record_id: str, user_id: str
) -> None:
    """删除记录（个人记录由 ORM cascade=all, delete-orphan 级联删除）。"""
    record = await get_record(db, record_id=record_id, user_id=user_id)
    await db.delete(record)
    await db.flush()


# ====== 个人记录 ======


async def list_notes(
    db: AsyncSession, *, record_id: str, user_id: str
) -> list[ReviewNote]:
    """读取个人记录。兼容旧数据时仍按记录时间倒序。"""
    # 先校验记录归属
    await get_record(db, record_id=record_id, user_id=user_id)
    rows = await db.scalars(
        select(ReviewNote)
        .where(ReviewNote.application_record_id == record_id)
        .order_by(desc(ReviewNote.note_time))
    )
    return list(rows.all())


async def create_note(
    db: AsyncSession,
    *,
    record_id: str,
    user_id: str,
    payload: ReviewNoteCreate,
) -> ReviewNote:
    """创建纯文本个人记录。"""
    await get_record(db, record_id=record_id, user_id=user_id)
    if not payload.content or not payload.content.strip():
        raise ValidationError("个人记录内容不能为空", code="content_required")

    note = ReviewNote(
        id=_new_note_id(),
        application_record_id=record_id,
        user_id=user_id,
        category="其他",
        content=payload.content.strip(),
    )

    db.add(note)
    await db.flush()

    return note


async def get_note(
    db: AsyncSession, *, note_id: str, user_id: str
) -> ReviewNote:
    """获取个人记录。missing / not yours -> 404。"""
    note = await db.get(ReviewNote, note_id)
    if note is None or note.user_id != user_id:
        raise NotFoundError("个人记录不存在", code="note_not_found")
    return note


async def update_note(
    db: AsyncSession,
    *,
    note_id: str,
    user_id: str,
    payload: ReviewNoteUpdate,
) -> ReviewNote:
    """更新个人记录内容。"""
    note = await get_note(db, note_id=note_id, user_id=user_id)

    data = payload.model_dump(exclude_unset=True)
    if "content" in data:
        if not data["content"] or not str(data["content"]).strip():
            raise ValidationError("个人记录内容不能为空", code="content_required")
        note.content = data["content"].strip()

    await db.flush()
    return note


# ====== 序列化 ======


def _to_read(record: ApplicationRecord) -> ApplicationRecordRead:
    notes = sorted(
        (record.notes or []),
        key=lambda n: n.note_time,
        reverse=True,
    )
    return ApplicationRecordRead(
        id=record.id,
        application_pack_id=record.application_pack_id,
        resume_id=record.resume_id,
        company_name=record.company_name,
        position_title=record.position_title,
        url=record.url,
        status=record.status,
        result=record.result,
        created_at=record.created_at,
        updated_at=record.updated_at,
        notes=[serialize_note(n) for n in notes],
    )


def _to_list_item(
    record: ApplicationRecord, notes_count: int
) -> ApplicationRecordListItem:
    return ApplicationRecordListItem(
        id=record.id,
        application_pack_id=record.application_pack_id,
        resume_id=record.resume_id,
        company_name=record.company_name,
        position_title=record.position_title,
        url=record.url,
        status=record.status,
        result=record.result,
        created_at=record.created_at,
        updated_at=record.updated_at,
        notes_count=notes_count,
    )


def serialize_read(record: ApplicationRecord) -> ApplicationRecordRead:
    return _to_read(record)


def serialize_list_item(
    record: ApplicationRecord, notes_count: int = 0
) -> ApplicationRecordListItem:
    return _to_list_item(record, notes_count)


def serialize_note(note: ReviewNote) -> ReviewNoteRead:
    """ORM → 精简后的纯文本个人记录结构。"""
    return ReviewNoteRead.model_validate(note)
