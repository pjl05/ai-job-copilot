"""Pydantic schemas for the browser extension LLM-match endpoint.

Phase 2 of the FRESUME 投递助手 plugin: when the content-script's
heuristic matcher returns low-confidence fields (0 < score < 0.70),
those fields' metadata are sent here. The backend LLM maps each
form field to a QuickFill schema path.

Privacy: only form-field *metadata* (label/name/placeholder/surrounding
text) is sent — never the user's QuickFill data itself. The LLM only
decides "which QuickFill field does this form control correspond to";
the actual value is filled client-side by the content script.
"""
from __future__ import annotations

from pydantic import BaseModel, Field


class FieldMeta(BaseModel):
    """单个表单字段的元数据（由 content script 采集）。"""
    selector: str = Field("", description="稳定的 CSS selector，用于回填映射")
    type: str = Field("", description="控件类型：text/tel/email/select/textarea/...")
    label: str = Field("", description="关联的 label 文本")
    placeholder: str = Field("")
    name: str = Field("", description="input[name] 属性")
    id: str = Field("", description="input[id] 属性")
    options: list[str] = Field(default_factory=list, description="select 的选项文本（最多 20 个）")
    surrounding_text: str = Field("", description="兄弟/父级容器的文本")


class ExtensionMatchRequest(BaseModel):
    """插件 LLM 兜底请求体。"""
    url: str = Field("", description="当前页面 URL（仅用于日志/上下文，不发给 LLM 明文域名外的信息）")
    fields: list[FieldMeta] = Field(default_factory=list, description="待识别的表单字段元数据")


class FieldMatch(BaseModel):
    """单个字段的映射结果。"""
    selector: str
    field: str | None = Field(None, description="QuickFill schema 路径，如 'basic.name'；无法映射时为 null")
    confidence: float = Field(0.0, ge=0.0, le=1.0)
    reason: str = Field("", description="LLM 给出的判断理由（用于调试）")


class ExtensionMatchResponse(BaseModel):
    """插件 LLM 兜底响应体。"""
    matches: list[FieldMatch] = Field(default_factory=list)
