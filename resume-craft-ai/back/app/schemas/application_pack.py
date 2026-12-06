"""Pydantic schemas for ApplicationPack (岗位网申包).

8 类信息源的结构化形状：4 类个人源信息快照（basic/education/awards/socials）
+ 4 类从新生成适配简历 LLM 抽取（experience/self_evaluation）。
方式A（截图识别）额外有 extra_fields 扩展字段，保存截图里识别到但
无法映射到 8 类的字段（如期望薪资、可入职时间等）。

2026-08-04 重构：4 类源信息从 QuickFillProfile 改读 UserProfileSource。
2026-08-17 迭代：新增方式A（截图识别）路径，扩展 extra_fields、
generation_method、screenshot_keys 字段，新增 ApplicationPackSupplementRequest。
ExperienceItem 类型定义仍在 ``app.schemas.quickfill`` 中复用（保留向
后兼容；后续若 quickfill 整体下线，可考虑迁到本文件）。
"""
from __future__ import annotations

from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field

from app.schemas.user_profile_source import (
    BasicBlock,
    EducationItem,
    SocialItem,
)
from app.schemas.quickfill import ExperienceItem  # noqa: F401 - 复用旧定义


class ExtraField(BaseModel):
    """截图识别到但无法映射到 8 类信息源的字段。

    方式A独有；方式B 的 pack_json.extra_fields 恒为空数组。
    """

    label: str
    value: str = ""


class ApplicationPackData(BaseModel):
    """pack_json 的结构化形状（8 类信息源 + extra_fields 扩展）。

    basic / education / awards / socials：从 UserProfileSource 快照复制。
    experience / self_evaluation：
      - 方式B：从新生成适配简历 LLM 抽取
      - 方式A：从截图 OCR + LLM 映射，或从主库快照合并
    extra_fields：方式A 独有，截图识别到但无法映射到 8 类的字段。
    """

    basic: BasicBlock = Field(default_factory=BasicBlock)
    education: list[EducationItem] = Field(default_factory=list)
    awards: str = ""
    socials: list[SocialItem] = Field(default_factory=list)
    experience: list[ExperienceItem] = Field(default_factory=list)
    self_evaluation: str = ""
    extra_fields: list[ExtraField] = Field(default_factory=list)


class ApplicationPackRead(BaseModel):
    """完整读取结构（详情接口）。"""

    model_config = ConfigDict(from_attributes=True)

    id: str
    job_matching_id: str
    user_id: str
    resume_id: str
    # 追溯锚：生成时快照所依据的 UserProfileSource（nullable：旧包此列为 NULL）。
    user_profile_source_id: str | None = None
    resume_version_id: str | None = None
    # 生成方式：'auto'（方式B） | 'screenshots'（方式A）。旧包默认 'auto'。
    generation_method: str = "auto"
    # 方式A上传的截图 OSS keys（按上传顺序）；方式B 为 None。
    screenshot_keys: list[str] | None = None
    pack: ApplicationPackData = Field(default_factory=ApplicationPackData)
    version_label: str = "首版"
    status: str = "PENDING"
    error_message: str | None = None
    created_at: datetime
    updated_at: datetime
    # 冗余字段（从 job_matchings 同步，避免前端二次查询）
    company_name: str | None = None
    position_title: str | None = None


class ApplicationPackListItem(BaseModel):
    """列表项（投递专区 / 匹配专区列表用）。"""

    model_config = ConfigDict(from_attributes=True)

    id: str
    job_matching_id: str
    version_label: str
    status: str
    created_at: datetime
    updated_at: datetime
    # 生成方式冗余字段（列表页区分"自动生成" / "截图识别" tag）
    generation_method: str = "auto"
    # 冗余字段
    company_name: str | None = None
    position_title: str | None = None


class ApplicationPackRegenerateRequest(BaseModel):
    """重新生成请求体。

    resume_version_id：旧客户端兼容字段名，值为独立 Resume.id；None 表示
    取该匹配下最新的匹配生成简历。

    screenshot_keys：方式A失败重试时，可携带新截图 keys 重新走方式A流程。
    若不传，则按原包的 generation_method 重试（方式A会沿用原包 screenshot_keys）。
    """

    resume_version_id: str | None = None
    screenshot_keys: list[str] | None = None


class ApplicationPackSupplementRequest(BaseModel):
    """方式A 补充表单 PATCH 入参。

    用户在 PACK_SUPPLEMENT_CARD 卡片填写缺失字段后确认生成时调用。
    payload.pack_json 必须是完整的（含 OCR 识别值 + 主库填充值 + 用户补充值），
    后端直接覆盖 pack.pack_json，不做字段级合并（前端已合并完成）。
    """

    pack_json: ApplicationPackData


class FromScreenshotsRequest(BaseModel):
    """方式A 上传截图生成请求体。

    screenshot_keys：前端直传 OSS 后传回的 keys，按上传顺序排列。
    顺序影响 OCR 文本拼接（带 "--- 图 N ---" 分隔标记）。
    """

    screenshot_keys: list[str]
