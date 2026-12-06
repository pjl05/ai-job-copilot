"""Structured output schemas for LLM chains."""
from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field


class BasicInfo(BaseModel):
    name: str | None = None
    email: str | None = None
    phone: str | None = None
    location: str | None = None
    years_experience: int | None = None


class Education(BaseModel):
    school: str
    degree: str | None = None
    major: str | None = None
    start_year: int | None = None
    end_year: int | None = None


class Experience(BaseModel):
    company: str
    role: str | None = None
    start: str | None = None
    end: str | None = None
    description: str | None = None


class Project(BaseModel):
    name: str
    role: str | None = None
    tech_stack: list[str] = Field(default_factory=list)
    description: str | None = None
    highlights: list[str] = Field(default_factory=list)


class Skill(BaseModel):
    name: str
    level: Literal["beginner", "intermediate", "advanced", "expert"] | None = None
    years: int | None = None


class ResumeStructured(BaseModel):
    basic_info: BasicInfo
    education: list[Education] = Field(default_factory=list)
    experiences: list[Experience] = Field(default_factory=list)
    projects: list[Project] = Field(default_factory=list)
    skills: list[Skill] = Field(default_factory=list)
    summary: str | None = None


class SectionFocusPoint(BaseModel):
    text: str = Field(description="约 20 字中文短句，作为该关注点的标题")
