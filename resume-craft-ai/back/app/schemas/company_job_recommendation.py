"""Pydantic schemas for the 大厂推荐投递 endpoints."""
from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field


class CompanyJobProfileSummary(BaseModel):
    """Snapshot of the user-side info that fed into the LLM."""
    education: str = ""
    major: str = ""
    degree: str = ""
    top_skills: list[str] = Field(default_factory=list)
    project_hints: list[str] = Field(default_factory=list)
    recommended_roles: list[str] = Field(default_factory=list)


class MatchedCompany(BaseModel):
    name: str = Field(description="公司展示名")
    url: str = Field(description="招聘官网 URL")
    category_key: str = Field(description="所属分类 key")
    category_title: str = Field(description="所属分类中文名")
    category_icon: str = Field(description="分类 emoji")
    score: int = Field(ge=0, le=100, description="LLM 给出的 0~100 匹配分")
    reason: str = Field(description="给用户的 1~2 句推荐理由")
    positions: list[str] = Field(default_factory=list, description="可投递的具体岗位")


class CompanyJobRecommendationResponse(BaseModel):
    fingerprint: str = Field(description="缓存指纹：resumeVersion + recVersion")
    generated_at: str = Field(description="生成时间（ISO 字符串）")
    profile_summary: CompanyJobProfileSummary
    algorithm_steps: list[str] = Field(default_factory=list)
    companies: list[MatchedCompany] = Field(default_factory=list)
    scanned_count: int = Field(default=0, description="扫描的大厂总数")


class CompanyJobRecommendationRequest(BaseModel):
    """Request body.

    Frontend passes the fingerprint it has (possibly empty) and we
    decide whether to short-circuit with a cached response or invoke
    the LLM.
    """
    resume_id: str = Field(description="关联的简历ID")
    fingerprint: str = Field(default="", description="前端缓存的指纹，空表示强制重算")
    mode: Literal["auto", "force"] = Field(
        default="auto",
        description="auto=指纹一致则返回缓存，force=忽略指纹强制重算",
    )
