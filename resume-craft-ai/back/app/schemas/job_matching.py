"""Pydantic schemas for job matching endpoints."""
from __future__ import annotations

from datetime import datetime
from typing import Any

from pydantic import BaseModel, ConfigDict, Field


class CreateJobMatchingRequest(BaseModel):
    resume_id: str = Field(description="关联的简历ID")
    # 旧客户端兼容字段名；值为独立 Resume.id。
    # 从简历库选择 match_generated 独立简历时无需传入，直接使用 resume_id。
    resume_version_id: str | None = Field(
        default=None,
        description="兼容用简历版本ID；为空则直接基于 resume_id 对应的独立简历",
    )
    # Phase C（区域编辑与匹配模式）：图片与文本二选一。
    # - 图片模式：job_image_key / job_image_keys 提供，走 OCR 抽取 job_content。
    # - 文本模式：jd_text 提供，直接写入 job_content，跳过 OCR。
    # 二者至少一项；API 层做校验。job_image_key 放宽为可选以兼容纯文本 JD。
    job_image_key: str | None = Field(
        default=None,
        description="岗位图片在OSS上的key（主图，兼容字段）；纯文本JD时可为空",
    )
    # V2 module 6 / task 6-7: multi-image support + human-readable
    # identifiers. `job_image_keys` is the ordered list of all images
    # (first item MUST equal `job_image_key`); `company_name` and
    # `position_title` are shown in the history list.
    job_image_keys: list[str] | None = Field(
        default=None,
        description="同一公司/岗位的全部截图 key 列表，按上传顺序",
    )
    jd_text: str | None = Field(
        default=None,
        description="纯文本岗位 JD；提供时跳过 OCR 直接作为 job_content",
    )
    company_name: str | None = Field(default=None, max_length=255)
    position_title: str | None = Field(default=None, max_length=255)
    # 简历页数偏好（默认 one_page）：
    # - one_page：1 页约束，RESUME_GENERATE 后走自适应压缩管线
    # - two_pages_ok：可接受 2 页，保留原模板与完整内容
    page_preference: str = Field(
        default="one_page",
        description="简历页数偏好: one_page | two_pages_ok",
    )


class JobMatchingRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    resume_id: str
    resume_version_id: str | None = None
    user_id: str
    resume_image_key: str | None = None
    resume_image_url: str | None = None
    job_image_key: str | None = None
    job_image_url: str | None = None
    job_image_keys: list[str] | None = None
    company_name: str | None = None
    position_title: str | None = None
    job_content: str | None = None
    requirement_summary: str | None = None
    match_score: int = 0
    match_details: dict[str, Any] | None = None
    risk_analysis: str | None = None
    strategy: str | None = None
    status: str
    # 岗位匹配流程阶段（含 APPLICATION_PACK_GENERATE 与只读完成态 CHAT_OPEN），
    # 与 status（分析任务执行态）正交。前端按 phase 自动衔接各生成阶段。
    phase: str = "ANALYZE"
    # 简历页数偏好（与 jm.page_preference 对齐）。
    page_preference: str = "one_page"
    error_message: str | None = None
    created_at: datetime
    updated_at: datetime


class JobMatchingListResponse(BaseModel):
    items: list[JobMatchingRead]
    total: int


# 岗位匹配流水线消息读取 schema。数据库保留旧 CHAT/SUPPLEMENT_* 消息，
# 以便历史匹配仍可只读展示；新流程不再创建这些对话消息。


class JobMatchingChatMessageRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    job_matching_id: str
    role: str
    content: str
    # 岗位匹配新流程：消息渲染类型
    # （CHAT/ANALYSIS/RESUME_CARD/GUIDE_CARD/APP_PACK_CARD/SYSTEM_NOTICE）。
    # 旧消息默认 CHAT；前端按 kind 分发到不同渲染组件。
    kind: str = "CHAT"
    # RESUME_CARD 关联的简历版本；其他 kind 为 None。
    resume_version_id: str | None = None
    # GUIDE_CARD 关联的面试指南；其他 kind 为 None。
    interview_guide_id: str | None = None
    # APP_PACK_CARD 关联的岗位网申包；其他 kind 为 None。
    application_pack_id: str | None = None
    created_at: datetime
