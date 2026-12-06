"""独立投递记录册与纯文本个人记录 schemas。

详见 docs/superpowers/specs/2026-08-18-delivery-records-and-review-notes-design.md
"""
from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

RecordStatusLiteral = Literal["已投递", "待笔试", "待面试"]
RecordResultLiteral = Literal["进行中", "通过", "未通过"]


# ====== ApplicationRecord ======


class ApplicationRecordCreate(BaseModel):
    """POST /application-records：用户手动创建一条独立投递记录。"""

    company_name: str
    position_title: str
    url: str
    resume_id: str
    applied_at: datetime | None = None
    status: RecordStatusLiteral = "已投递"


class ApplicationRecordUpdate(BaseModel):
    """PATCH /application-records/{id} 入参。所有可编辑字段均可选。"""

    company_name: str | None = None
    position_title: str | None = None
    url: str | None = None
    resume_id: str | None = None
    applied_at: datetime | None = None
    status: RecordStatusLiteral | None = None
    result: RecordResultLiteral | None = None


class ReviewNoteRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    application_record_id: str
    content: str
    created_at: datetime
    updated_at: datetime


class ApplicationRecordRead(BaseModel):
    """详情读取结构（含 notes 列表）。"""

    model_config = ConfigDict(from_attributes=True)

    id: str
    application_pack_id: str | None = None
    resume_id: str | None = None
    company_name: str
    position_title: str
    url: str
    status: str
    result: str
    created_at: datetime
    updated_at: datetime
    notes: list[ReviewNoteRead] = Field(default_factory=list)


class ApplicationRecordListItem(BaseModel):
    """列表项（不含 notes，用 notes_count 代替）。"""

    model_config = ConfigDict(from_attributes=True)

    id: str
    application_pack_id: str | None = None
    resume_id: str | None = None
    company_name: str
    position_title: str
    url: str
    status: str
    result: str
    created_at: datetime
    updated_at: datetime
    notes_count: int = 0


# ====== ReviewNote ======


class ReviewNoteCreate(BaseModel):
    """POST /application-records/{id}/notes：创建个人记录。"""

    content: str


class ReviewNoteUpdate(BaseModel):
    """PATCH /application-notes/{id}：编辑个人记录。"""

    content: str | None = None
