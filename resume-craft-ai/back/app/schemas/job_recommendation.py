"""Pydantic schemas for job recommendation endpoints."""
from __future__ import annotations

from typing import Any

from pydantic import BaseModel, Field


class PersonalInfo(BaseModel):
    """Personal information extracted from resume sections."""
    name: str | None = Field(default=None, description="姓名")
    school: str | None = Field(default=None, description="学校")
    major: str | None = Field(default=None, description="专业")
    grade: str | None = Field(default=None, description="年级")
    email: str | None = Field(default=None, description="邮箱")
    phone: str | None = Field(default=None, description="电话")


class EducationInfo(BaseModel):
    """Education information extracted from resume sections."""
    school: str | None = Field(default=None, description="学校")
    major: str | None = Field(default=None, description="专业")
    degree: str | None = Field(default=None, description="学位")
    gpa: str | None = Field(default=None, description="GPA")
    period: str | None = Field(default=None, description="时间段")


class JobRecommendationRequest(BaseModel):
    """Request body for job recommendation analysis."""
    resume_id: str = Field(description="关联的简历ID")
    personal_info: PersonalInfo = Field(description="个人信息")
    education: EducationInfo = Field(description="教育信息")
    courses: list[str] = Field(default_factory=list, description="主修课程列表")
    skills: list[str] = Field(default_factory=list, description="个人技能列表")
    experiences: list[str] = Field(default_factory=list, description="关键经历列表")


class ReasoningNode(BaseModel):
    """Node in the reasoning visualization path."""
    label: str = Field(description="步骤标签，如 STEP 01")
    text: str = Field(description="步骤标题")
    sub: str = Field(description="步骤描述")
    isAccent: bool = Field(default=False, description="是否高亮")


class JobRecommendation(BaseModel):
    """A single job recommendation with detailed information."""
    name: str = Field(description="岗位名称")
    stars: int = Field(ge=1, le=5, description="适配度评分 1-5")
    evidence: str = Field(description="推导依据")
    tip: str = Field(description="投递建议")
    shortRole: str = Field(description="一句话概述")
    responsibilities: list[str] = Field(description="日常工作职责")
    pros: list[str] = Field(description="优点")
    cons: list[str] = Field(description="缺点")
    forWho: str = Field(description="适合人群")
    workNature: str = Field(description="工作性质")
    entryLevel: str = Field(description="入行难度")
    salary: str = Field(description="薪资范围")
    companies: str = Field(description="代表公司")


class JobRecommendationResponse(BaseModel):
    """Response body for job recommendation analysis."""
    jobs: list[JobRecommendation] = Field(description="推荐岗位列表")
    reasoning_path: list[ReasoningNode] = Field(description="推导路径节点")
    summary: str | None = Field(default=None, description="推荐摘要")
