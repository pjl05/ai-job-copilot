"""Pydantic schemas for resume endpoints.

2026-09-13：里程碑 2 — 从 app/api/v1/resumes.py 抽出 ResumeRead，
供 schemas/resume_version.py（ApplyVersionResponse.resume 字段）复用，
避免跨包 import。
"""
from __future__ import annotations

from datetime import datetime
from typing import Any

from pydantic import BaseModel, ConfigDict, Field


class ResumeRead(BaseModel):
    """简历读取 schema —— 镜像 Resume ORM 模型字段。

    完整字段含 days_until_purge / deleted_at / PDF 拓展字段等。
    客户端反序列化时按需使用，前端只会用到 id / source_kind / file_url / 等。
    """

    model_config = ConfigDict(from_attributes=True)

    id: str
    status: str
    file_key: str
    file_url: str | None = None
    file_type: str
    file_size: int
    page_count: int
    source: str = "upload"
    # 2026-09-13：统一简历模型字段
    source_kind: str = "upload"
    source_matching_id: str | None = None
    source_upload_resume_id: str | None = None
    raw_text: str | None = None
    parsed_json: dict[str, Any] | None = None
    error_message: str | None = None
    processed_at: datetime | None = None
    created_at: datetime
    updated_at: datetime
    deleted_at: datetime | None = None
    days_until_purge: int | None = None
    converted_key: str | None = None
    converted_url: str | None = None
    photo_key: str | None = None
    photo_url: str | None = None