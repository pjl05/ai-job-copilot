"""Pydantic schemas for the UserProfileSource endpoints.

替代旧 ``app.schemas.quickfill`` 中保留为「个人源信息」的 4 类字段。
匹配输入源（experience / skills / 自我评价）不再由本表承载，而由
每次 JD 匹配独立生成（见 application_pack_extractor）。

英文版字段保留占位：本次不实现翻译 chain，UI 不暴露入口。
"""
from __future__ import annotations

from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field


# —— 单条 entry ——

class EducationItem(BaseModel):
    school: str = ""
    degree: str = ""
    major: str = ""
    major_courses: str = ""
    start: str = ""   # YYYY-MM
    end: str = ""     # YYYY-MM
    gpa: str = ""


class SocialItem(BaseModel):
    """社交账号（网申包必填，仅手动新增）。"""
    platform: str = ""
    account: str = ""
    url: str = ""


# —— 基本信息块 ——

class BasicBlock(BaseModel):
    name: str = ""
    gender: str = ""
    birth: str = ""
    phone: str = ""
    email: str = ""
    location: str = ""
    hukou: str = ""
    politics: str = ""
    nationality: str = ""
    hometown: str = ""


# —— 读：返回完整结构 ——

class UserProfileSourceRead(BaseModel):
    """Read shape for GET /profile-source.

    所有字段默认空值，确保新用户首次拉取返回可用的空对象而不是 404。
    en_* 字段保留为 LLM 翻译缓存（前端只读；本次不实现翻译 chain）。
    """
    model_config = ConfigDict(from_attributes=True)

    id: str
    user_id: str
    basic: BasicBlock = Field(default_factory=BasicBlock)
    education: list[EducationItem] = Field(default_factory=list)
    awards_text: str = ""
    socials: list[SocialItem] = Field(default_factory=list)

    # 英文版（占位；前端不展示入口）
    basic_en: BasicBlock | None = None
    education_en: list[EducationItem] | None = None
    awards_en: str | None = None
    socials_en: list[SocialItem] | None = None

    # 信息墙卡片位置 { cardId: {"x":int,"y":int} }
    card_positions: dict = Field(default_factory=dict)

    # 简历画板位置 { "resumes": {id:{x,y}}, "stacks": {jobMatchingId:{x,y}} }
    resume_canvas_positions: dict = Field(default_factory=dict)

    # 个人头像（base64 data URL 或 OSS URL，wall 中心展示）
    avatar_url: str | None = None

    # 4 类核心字段是否全填（service 维护）。前端据此决定是否进入「强制补充」。
    is_complete: bool = False
    # 未补齐的类名列表（按 basic → education → awards → socials 顺序）。
    # 仅当 is_complete=False 时非空；前端强制补充按此顺序遍历。
    incomplete_sections: list[str] = Field(default_factory=list)

    source: str = "manual"
    backfilled_field_count: int = 0
    created_at: datetime
    updated_at: datetime


# —— 写：增量 PATCH ——

class UserProfileSourcePatch(BaseModel):
    """Partial update shape for PATCH /profile-source.

    所有字段可选；仅当提供时才写入。
    字符串字段传 "" 表示清空；列表字段传 [] 表示清空；None 表示不修改。
    """
    basic: BasicBlock | None = None
    education: list[EducationItem] | None = None
    awards_text: str | None = None
    socials: list[SocialItem] | None = None
    card_positions: dict | None = None
    resume_canvas_positions: dict | None = None
    avatar_url: str | None = None