"""Pydantic schemas for 引导式「从0生成简历」端点.

端点（挂 /api/v1 前缀）：
  GET   /resumes/guided/session            取/建会话（断点续作 + 锁定判定）
  PATCH /resumes/guided/session            更新 current_node / state（暂存落库）
  POST  /resumes/guided/directions         Step2 画像+方向（LLM）
  POST  /resumes/guided/experiences/analyze Step3 兜底①包装校园经历（LLM）
  POST  /resumes/guided/experiences/generate Step3 兜底②生成经历（LLM）
  POST  /resumes/guided/star               Step4 STAR 结构化（LLM）
  POST  /resumes/guided/self-eval          Step5 自我评价生成（LLM）
  POST  /resumes/guided/generate           Step8 整合+渲染+入库+锁定（LLM）
"""
from __future__ import annotations

from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field


class SessionRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    user_id: str
    current_node: str
    state_json: dict[str, Any] = Field(default_factory=dict)
    active_resume_id: str | None = None
    is_locked: bool = False
    created_at: datetime
    updated_at: datetime


class SessionPatchRequest(BaseModel):
    """PATCH /session 请求体。

    current_node：可选，更新当前步骤节点。
    state_patch：可选，顶层浅合并进 state_json（前端传整个子对象，如
      {"experiences": [...]} / {"soft": {...}} / {"directions": {...}}）。
    """
    current_node: str | None = None
    state_patch: dict[str, Any] | None = None


class AnalyzeExperienceRequest(BaseModel):
    raw_text: str = ""


class DirectionsResponse(BaseModel):
    portrait: str = ""
    options: list[dict[str, Any]] = Field(default_factory=list)


class DirectionsMatchRequest(BaseModel):
    """POST /resumes/guided/directions/match 请求体。

    wishes：用户在 Step2A 勾选/输入的意愿（标签 + 自填），可空。
    courses_text：用户在 Step2B(b) 额外填的课程；空时后端回退到 profile 主修课。
    """

    wishes: list[str] = Field(default_factory=list)
    courses_text: str = ""


class DirectionsMatchResponse(BaseModel):
    portrait: str = ""
    options: list[dict[str, Any]] = Field(default_factory=list)
    wishes: list[str] = Field(default_factory=list)
    wish_courses_text: str = ""
    wish_empty_explained: bool = False


class ExperiencesResponse(BaseModel):
    experiences: list[dict[str, Any]] = Field(default_factory=list)


class SelfEvalResponse(BaseModel):
    self_eval: str = ""


class GenerateRequest(BaseModel):
    """POST /generate 请求体。

    page_preference：页数偏好。
      - "one_page"：用户要求 1 页。生成后若超页，依次尝试 compact/ultra
        排版压缩 → LLM 内容精简 → 仍超页则降级为 2 页（最紧凑排版）。
      - "two_pages_ok"：可接受 2 页，正常生成不做压缩。默认值。
    所有字段均有默认值，前端传空 body {} 也能兼容（按 two_pages_ok 处理）。
    """

    page_preference: Literal["one_page", "two_pages_ok"] = "two_pages_ok"
    # 为空时使用后台配置的默认模板，兼容旧客户端。
    template_id: str | None = None


class GenerateResponse(BaseModel):
    resume_id: str
    preview_urls: list[str] = Field(default_factory=list)
    download_urls: dict[str, str] = Field(default_factory=dict)
    locked: bool = True
    # 1页约束相关（前端用于展示压缩/降级提示）
    page_count: int = 0
    page_preference: str = "two_pages_ok"
    compact_applied: bool = False  # 是否启用了紧凑/超紧凑排版
    content_compacted: bool = False  # 是否用了 LLM 内容精简
    downgraded: bool = False  # 是否最终降级为 2 页（所有压缩仍超页）
    template_id: str
    template_name: str
    template_version: int
