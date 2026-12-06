"""Pydantic schemas for the interview-guide endpoints (V2 module 8)."""
from __future__ import annotations

from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field


class CreateInterviewGuideRequest(BaseModel):
    job_matching_id: str | None = Field(
        default=None,
        description="可选：关联的岗位匹配ID；提供时 guide 会参考该匹配结果",
    )
    company_name: str | None = Field(
        default=None,
        max_length=255,
        description="可选：目标公司名称；提供时 guide 会按该公司业务特点出题",
    )


class InterviewGuideCreateResponse(BaseModel):
    """Lightweight response for the async create call."""
    id: str
    status: str


class InterviewGuideRead(BaseModel):
    """Full read shape used by GET /interview-guides/{id}."""
    model_config = ConfigDict(from_attributes=True)

    id: str
    user_id: str
    resume_id: str
    job_matching_id: str | None = None
    company_name: str | None = None
    # P3：目标岗位名，供前端「公司 · 岗位 · 时间」命名使用
    position_title: str | None = None
    status: str
    content_markdown: str | None = None
    error_message: str | None = None
    created_at: datetime
    updated_at: datetime


class InterviewGuideSummary(BaseModel):
    """Lightweight list-row shape: no content_markdown / error_message.

    Used by GET /interview-guides (history list) so we don't ship
    7K-character markdown bodies for every row in the user's history.
    The frontend fetches the full body via GET /{id} when it needs
    to render a specific guide.
    """
    model_config = ConfigDict(from_attributes=True)

    id: str
    job_matching_id: str | None = None
    company_name: str | None = None
    # P3：目标岗位名，列表/卡片展示「公司 · 岗位 · 时间」需要
    position_title: str | None = None
    status: str
    error_message: str | None = None
    created_at: datetime
    updated_at: datetime


class InterviewGuideListResponse(BaseModel):
    items: list[InterviewGuideSummary]
    total: int