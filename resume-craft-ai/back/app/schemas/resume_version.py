"""Pydantic schemas for resume version endpoints — 岗位匹配新流程 §子任务2.

供左侧预览区版本切换器（list/preview）与匹配流水线（apply）使用。
"""
from __future__ import annotations

from datetime import datetime
from typing import Any

from pydantic import BaseModel, ConfigDict, Field

# 2026-09-13：里程碑 2 — ApplyVersionResponse.resume 字段复用 schemas.resume.ResumeRead
from app.schemas.resume import ResumeRead


class ResumeVersionRead(BaseModel):
    """简历版本读取 schema。"""

    model_config = ConfigDict(from_attributes=True)

    id: str
    resume_id: str
    job_matching_id: str | None = None
    # Phase 1.1：简历库多级枝状隶属。NULL = 基于源上传简历生成（第一级）；
    # 非 NULL = 基于另一 MATCH_GENERATED 版本派生。前端画板据此渲染枝状连线
    # （upload resume → v1 → v2 → ...）。写值由 Phase 2 的
    # resume-variants/stream 接受 parent_version_id 时落地。
    parent_version_id: str | None = None
    version_name: str
    # 用户可读的展示名：MATCH_GENERATED 版本 = "公司 · 岗位"（让用户在切换器
    # 下拉里能区分多个匹配版，而非千篇一律的"JD 适配版"）；ORIGINAL = "原版"。
    # 由 API 层根据 job_matching.company_name + position_title 构造后注入。
    display_name: str = ""
    file_key: str
    file_url: str | None = None
    source_type: str
    created_at: datetime
    updated_at: datetime


class ResumeVersionListResponse(BaseModel):
    """版本切换器下拉列表响应。"""

    items: list[ResumeVersionRead]
    total: int


class ApplyVersionRequest(BaseModel):
    """应用生成版简历的请求体。"""

    version_name: str = Field(
        ..., min_length=1, max_length=255, description="用户命名的版本名"
    )


class ApplyVersionResponse(BaseModel):
    """确认匹配生成简历并返回独立 Resume 与推进后的 phase。

    ``version`` 仅保留响应结构兼容，服务端不再创建版本模型。
    """

    version: ResumeVersionRead | None = None
    resume: ResumeRead | None = None
    phase: str


class VersionPreviewResponse(BaseModel):
    """版本预览信息（PNG urls + 段落 + text_blocks + regions）。"""

    version_id: str
    version_name: str
    source_type: str
    preview_urls: list[str]
    page_count: int
    page_width: int
    page_height: int
    paragraphs: list[dict[str, Any]]
    # 分析模式切换简历：text_blocks（PyMuPDF 像素坐标）供前端 CoordinateOverlay
    # 在匹配简历版本上做区域框选；regions 是该版本已框选的区域列表（NULL
    # 表示未框选）。原版预览走 documents 端点，此处仅版本预览用。
    text_blocks: list[dict[str, Any]] = Field(default_factory=list)
    regions: list[dict[str, Any]] | None = None
    # P2：分部分对比数据，供历史消息重渲染回填 ResumeVersionCard。
    # 结构：[{section_label, section_type, category, items: [{paragraph_index,
    # original_text, new_text, reason, knowledge_sources}]}]
    section_comparisons: list[dict[str, Any]] = Field(default_factory=list)
    # 匹配模式 1 页约束压缩管线产物：
    # - "none"：未压缩（normal docx 即 ≤1 页 或 2 页容忍模式）
    # - "density_compact" / "density_ultra"：排版压缩命中
    # - "content_compacted"：内容精简命中
    # - "downgraded_to_standard_template"：降级到标准模板（仍 >1 页）
    # 历史记录无此字段时按 "none" 兜底。
    compression_status: str = "none"
    # 压缩后最终页数（-1 表示探测失败）；旧版本无此字段时按 page_count 兜底。
    final_page_count: int = 0
    # 三层溯源对比 modal 中栏所需的 KB 索引表（[KB-N] → label/content/category）。
    # 历史记录无此字段时按空数组兜底，modal 中栏显示「无 KB 引用数据」。
    knowledge_items: list[dict[str, Any]] = Field(default_factory=list)


# ============================================================
# P6：岗位匹配简历库 —— 跨简历列出 MATCH_GENERATED 版本
# ============================================================


class MatchedResumeVersionItem(BaseModel):
    """P6：匹配简历库列表项。

    跨简历列出当前用户的 MATCH_GENERATED 版本，带关联 job_matchings 的
    company_name / position_title / match_score（jm 已删除时为 NULL，归入
    「未分组」）。前端按 job_matching_id 分组展示。

    注：Resume 模型无 name 字段，前端用 resume_id 后 6 位拼成「简历 #xxxxxx」
    作为关联原简历的弱标识，无需后端额外查询。
    """

    version_id: str
    version_name: str
    resume_id: str
    job_matching_id: str | None = None
    # Phase 1.1：跨简历列表也要带 parent_version_id，简历库画板按这个字段
    # 展平渲染枝状隶属关系。
    parent_version_id: str | None = None
    company_name: str | None = None
    position_title: str | None = None
    match_score: float | None = None
    # P7：关联的面试指南 id（jm 已生成指南时非空），供卡片「查看面试指南」跳转
    interview_guide_id: str | None = None
    # P8：关联的网申包 id（优先按 resume_version_id 精确匹配；否则取 jm 下最新 DONE
    # 包）。未生成时为 None，前端按钮显示「未生成」且禁用。
    application_pack_id: str | None = None
    created_at: datetime


class MatchedResumeVersionListResponse(BaseModel):
    """P6：匹配简历库列表响应。"""

    items: list[MatchedResumeVersionItem]
    total: int
