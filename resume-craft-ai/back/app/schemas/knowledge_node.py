"""Pydantic schemas for knowledge nodes."""
from __future__ import annotations

from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.schemas.resume_section import FocusPointRead


class KnowledgeNodeCreate(BaseModel):
    """手动补充知识库节点时的请求体。"""
    category: str = Field(..., description="大类：advantage|summary|skill|internship|project|award|education|other")
    label: str = Field(..., min_length=1, max_length=128)
    content: str = Field(..., min_length=1)


class KnowledgeNodeUpdate(BaseModel):
    """编辑手动节点（仅 source=manual 可改）。"""
    label: str | None = Field(default=None, min_length=1, max_length=128)
    content: str | None = Field(default=None, min_length=1)


class KnowledgeNodeRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    source: str
    source_resume_id: str | None = None
    source_section_id: str | None = None
    category: str
    label: str
    content: str
    created_at: datetime
    updated_at: datetime

    @field_validator("source", mode="before")
    @classmethod
    def _coerce_source(cls, v):
        # (str, Enum) 序列化时 __str__ 会返回 'KnowledgeNodeSource.RESUME'，
        # 这里统一取 .value 确保输出 'resume' / 'manual'。
        if hasattr(v, "value"):
            return v.value
        return v


class KnowledgeNodeDetail(KnowledgeNodeRead):
    """节点详情：resume 来源附带关联的 focus_points。"""
    focus_points: list[FocusPointRead] = []
    source_resume_name: str | None = None


class ResumeGroup(BaseModel):
    """按来源简历聚合的节点组。"""
    resume_id: str
    resume_name: str
    node_count: int
    nodes: list[KnowledgeNodeRead]


class KnowledgeNodesGrouped(BaseModel):
    """按 category 聚合 + 按 source_resume 聚合的双视图响应。"""
    by_category: dict[str, list[KnowledgeNodeRead]] = {}
    by_resume: list[ResumeGroup] = []


class KnowledgeSyncResult(BaseModel):
    """手动触发简历同步的返回。"""
    resume_id: str
    inserted: int
