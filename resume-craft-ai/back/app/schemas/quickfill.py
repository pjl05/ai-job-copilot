"""Pydantic schemas for QuickFill (legacy).

2026-08-04 重构后：QuickFillProfile 实体下线，本文件仅保留
``ExperienceItem`` 的定义供 application_pack 复用。

经历字段在 application_pack.pack_json.experience 中仍使用此类型（区分
work / project / internship）。
"""
from __future__ import annotations

from pydantic import BaseModel


class ExperienceItem(BaseModel):
    """匹配生成后从适配简历 LLM 抽取的经历条目。"""
    company: str = ""
    title: str = ""
    start: str = ""
    end: str = ""
    desc: str = ""
    # 信息墙卡片类型区分：work(工作) / project(项目) / internship(实习)
    type: str = "work"