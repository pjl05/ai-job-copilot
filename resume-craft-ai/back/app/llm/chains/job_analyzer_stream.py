"""Job analyzer streaming chain — 岗位匹配新流程 §ANALYZE 阶段.

基于已生成的 match_details（requirement_summary / match_score /
match_details / risk_analysis / strategy），LLM 流式输出整体分析 markdown。

复用 ``chat_advisor._build_resume_summary`` + ``_build_skills_match_str`` +
``_truncate``，镜像 ``region_advisor.astream_region_chat_response`` 的流式模式
（get_llm().bind() + llm_call_guard + llm.astream + yield delta）。
"""
from __future__ import annotations

from typing import Any

from langchain_core.messages import HumanMessage, SystemMessage

from app.llm.chains.chat_advisor import (
    _build_resume_summary,
    _build_skills_match_str,
    _truncate,
)
from app.llm.circuit_breaker import llm_call_guard
from app.llm.providers import get_llm

_ANALYZE_SYSTEM_TEMPLATE = """你是 FRESUME 岗位匹配分析师。基于以下匹配分析结果，向用户输出一份整体分析报告。

【候选人简历摘要】
{resume_summary}

【候选人简历正文】（按段落列出，是简历的完整内容）
{resume_paragraphs}

【目标岗位核心要求】
{requirement_summary}

【匹配分数】{match_score}/100

【技能匹配明细】
{skills_match_str}

【风险分析】
{risk_analysis}

【求职策略建议】
{strategy}

请输出一份结构化的整体分析报告，要求：
1. 使用 Markdown 格式，包含以下章节：
   - `## 整体匹配度评估`：一句话总评 + 匹配分数解读（这个分数意味着什么）
   - `## 核心优势`：列出 3-5 个候选人最突出的匹配点，每点 1-2 句
   - `## 主要差距`：列出 2-4 个需要补强的方面，每点说明缺什么、影响多大
   - `## 投递策略`：针对该岗位的具体建议（简历侧重点、面试准备方向）
2. 每个要点都要引用简历或岗位的具体内容，不要泛泛而谈
3. 语气专业、客观、有建设性，不要过度夸奖也不要过度贬低
4. 全程中文，总长度 800-1500 字
5. 不要使用 ```markdown 围栏，直接输出 Markdown 内容
"""

# 段落正文截断阈值：单段最长 800 字、最多 60 段，避免 prompt 爆炸
_MAX_PARAGRAPH_CHARS = 800
_MAX_PARAGRAPHS = 60


def _build_resume_paragraphs_str(paragraphs: list[dict[str, Any]] | None) -> str:
    """把 paragraphs 列表拼成 `[段落 N] text` 格式的字符串，供 prompt 注入。

    每段截断到 _MAX_PARAGRAPH_CHARS 字，总数上限 _MAX_PARAGRAPHS。空段落跳过。
    """
    if not paragraphs:
        return "（简历正文不可用）"
    lines: list[str] = []
    for p in paragraphs[:_MAX_PARAGRAPHS]:
        idx = p.get("index")
        text = (p.get("text") or "").strip()
        if not text:
            continue
        if len(text) > _MAX_PARAGRAPH_CHARS:
            text = text[:_MAX_PARAGRAPH_CHARS] + "…"
        lines.append(f"[段落 {idx}] {text}")
    return "\n".join(lines) if lines else "（简历正文为空）"


async def astream_job_analysis(
    *,
    parsed_json: dict[str, Any] | None,
    match_score: int,
    requirement_summary: str | None,
    match_details: dict[str, Any] | None,
    risk_analysis: str | None,
    strategy: str | None,
    resume_paragraphs: list[dict[str, Any]] | None = None,
):
    """流式输出岗位匹配整体分析 markdown。

    yield 文本 delta，调用方（analyze/stream SSE 接口）逐 delta 转成 SSE event。
    镜像 ``astream_region_chat_response`` 的契约：只 yield 非空 delta。

    Args:
        parsed_json: 简历结构化数据，用于生成摘要头（姓名/学历/技能数）。
        resume_paragraphs: 简历完整段落列表（含 index/text），作为正文注入 prompt。
            即使 parsed_json 不完整（OCR 后 projects/experiences 为空），LLM
            也能从段落正文拿到完整简历内容，避免"简历信息完全缺失"。
    """
    resume_summary = _build_resume_summary(parsed_json)
    resume_paragraphs_str = _build_resume_paragraphs_str(resume_paragraphs)
    system_text = _ANALYZE_SYSTEM_TEMPLATE.format(
        resume_summary=resume_summary,
        resume_paragraphs=resume_paragraphs_str,
        requirement_summary=_truncate(requirement_summary, 800),
        match_score=match_score,
        skills_match_str=_build_skills_match_str(match_details),
        risk_analysis=_truncate(risk_analysis, 1000),
        strategy=_truncate(strategy, 1000),
    )
    messages = [
        SystemMessage(content=system_text),
        HumanMessage(content="请基于上述匹配分析，给我一份整体分析报告。"),
    ]
    llm = get_llm().bind(temperature=0.5, max_tokens=2048)
    async with llm_call_guard():
        async for chunk in llm.astream(messages):
            delta = getattr(chunk, "content", None)
            if delta:
                yield delta
