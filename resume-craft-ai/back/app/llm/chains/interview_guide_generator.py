"""Interview guide generator chain — V2 module 8 / task 8-2.

Produces a company-specific interview preparation markdown document
from three inputs:
  - the user's parsed resume (always present)
  - an optional job-matching analysis (richer prompt when present)
  - a user-supplied company name (optional — falls back to generic)

Output is a single markdown string stored verbatim in
InterviewGuide.content_markdown. We deliberately avoid JSON here:
15-20 free-form Q&A entries don't compress well into a structured
schema and Pydantic-parsing them would be more failure-prone than
the value it adds.

The chain follows the same pattern as job_recommender:
  - `settings.mock_mode or not settings.llm_api_key` -> stub markdown
  - `get_llm(temperature=...)` -> real call
  - `await llm.ainvoke(prompt)` -> markdown text
  - `_clean_markdown` -> strip ```markdown fences and surrounding
    whitespace so the front-end renders cleanly
"""
from __future__ import annotations

import re
from typing import Any

from langchain_core.language_models.chat_models import BaseChatModel

from app.core.config import settings
from app.core.logging import get_logger
from app.llm.circuit_breaker import llm_call_guard
from app.llm.providers import get_llm, is_llm_configured

log = get_logger("interview_guide_generator")


# --------------------------------------------------------------------
# Mock-mode placeholder (V2 plan: no LLM call when key missing / mock)
# --------------------------------------------------------------------

_MOCK_MARKDOWN = """\
# 面试指南（占位）

> 本指南由 mock 模式生成，仅用于开发联调。当 `MOCK_MODE=false` 且配置
> 正确的 `LLM_API_KEY` 后会替换为真实 LLM 输出。

## 1. 公司/岗位简介
（占位：实际生成时会基于简历 + 岗位匹配结果分析目标岗位的核心要求。）

## 2. 简历亮点复盘
（占位：实际生成时会从简历中提取 3-5 个最有竞争力的亮点，并给出复盘建议。）

## 3. 预计考察方向
（占位：实际生成时按"项目经验 / 技术深度 / 业务理解 / 软技能"四象限列出考察方向。）

## 4. 面试题与参考答案

### Q1. 请做一个自我介绍？
（占位答案：约 200 字，建议结构 [基本信息 + 核心能力 + 投递动机]）

### Q2. 你最有成就感的一个项目是？
（占位答案：约 300 字，建议用 STAR 法则）
"""


# --------------------------------------------------------------------
# Prompt
# --------------------------------------------------------------------

_SYSTEM_PROMPT = """你是一名资深互联网公司技术面试官，同时具备 HR 视角，擅长针对候选人的具体背景出具面试准备指南。

【候选人简历摘要】
{resume_summary}

{job_block}

【目标公司】
{company_name}

请输出一份**针对这个候选人 + 这个岗位 + 这家公司**的面试准备指南，要求：

1. **结构清晰**：使用以下 Markdown 章节
   - `## 1. 公司/岗位简介`：说明目标公司的业务特点（如果知道公司名）或目标岗位的核心要求（如果只有岗位信息），3-5 句话
   - `## 2. 简历亮点复盘`：从简历里挑 3-5 个最强亮点，每个 100-150 字，告诉候选人"面试时怎么把这个亮点讲出来"
   - `## 3. 预计考察方向`：分四类列出（项目深挖 / 技术原理 / 业务理解 / 软技能），每类至少 2 条具体方向
   - `## 4. 面试题与参考答案`：**15-20 道题**，每道题结构：
     - `### Q{{n}}. <题目>`
     - 紧跟一段 `<参考答案>`，200-400 字
     - 题目分布建议：自我介绍 1 + 项目深挖 4-5 + 技术原理 3-4 + 业务理解 2-3 + 软技能/反问 2-3
     - `{{n}}` 是 1 到 20 的序号占位，输出时替换为具体数字

2. **高度个性化**：每道题和答案都必须**引用简历里的具体内容**（项目名、技能、实习经历等），不要泛泛而谈
3. **难度适中**：题目是该岗位真实面试中**会被问到**的，不要出过于偏门或过于简单的问题
4. **答案要能背**：参考答案要具体、口语化，候选人能直接拿去复述；可以包含项目细节、技术选型理由、业务数据等
5. **如果公司名未知**：在"公司/岗位简介"里改为"通用岗位方向"，但其他章节仍然要个性化
6. **如果岗位匹配信息未知**：题目以候选人简历里的项目为主，技术题围绕候选人真实掌握的技能，不要凭空捏造岗位要求

约束：
- 全程中文
- 总长度 2000-3500 字（不要过短）
- 不要使用 ```markdown 围栏，直接输出 Markdown 内容
- 不要重复要求或解释你的角色
"""


def _build_resume_summary(parsed_json: dict[str, Any] | None) -> str:
    """Same shape chat_advisor uses for the job-matching chat system
    prompt — keep the format consistent so we can debug across chains.
    """
    if not parsed_json:
        return "（简历结构化数据不可用）"
    parts: list[str] = []

    basic = parsed_json.get("basic_info") or {}
    name = basic.get("name")
    if name:
        parts.append(f"姓名：{name}")

    education = parsed_json.get("education")
    if isinstance(education, list) and education:
        latest = education[0]
        if isinstance(latest, dict):
            school = latest.get("school")
            degree = latest.get("degree")
            major = latest.get("major")
            bits = [b for b in [school, major, degree] if b]
            if bits:
                parts.append("学历：" + " / ".join(bits))

    skills = parsed_json.get("skills")
    if isinstance(skills, list) and skills:
        skill_strs = [
            s.get("name", "") for s in skills
            if isinstance(s, dict) and s.get("name")
        ]
        if skill_strs:
            parts.append("技能：" + "、".join(skill_strs[:15]))

    projects = parsed_json.get("projects")
    if isinstance(projects, list) and projects:
        for i, proj in enumerate(projects[:3], start=1):
            if not isinstance(proj, dict):
                continue
            name = proj.get("name")
            role = proj.get("role")
            desc = proj.get("description") or (
                proj.get("highlights", [None])[0]
                if isinstance(proj.get("highlights"), list) and proj.get("highlights")
                else None
            )
            if not name:
                continue
            header = f"项目{i}：{name}" + (f"（{role}）" if role else "")
            parts.append(header + (f" — {desc[:200]}" if desc else ""))

    experiences = parsed_json.get("experiences")
    if isinstance(experiences, list) and experiences:
        for i, exp in enumerate(experiences[:3], start=1):
            if not isinstance(exp, dict):
                continue
            title = exp.get("title") or exp.get("role") or exp.get("company")
            if title:
                parts.append(f"经历{i}：{title}")

    return "\n".join(parts) if parts else "（简历摘要不可用）"


def _build_job_block(match_details: dict[str, Any] | None) -> str:
    """Optional section. Empty string when the user didn't link a
    job_matching, otherwise a digest of the matching analysis so the
    LLM can tailor questions.
    """
    if not isinstance(match_details, dict) or not match_details:
        return "【目标岗位】\n（用户未指定具体岗位，请基于候选人的项目和技术栈推断方向。）"

    lines = ["【目标岗位匹配分析】"]
    req = match_details.get("requirement_summary")
    if isinstance(req, str) and req.strip():
        lines.append(f"- 岗位核心要求：{req.strip()}")
    score = match_details.get("match_score")
    if isinstance(score, (int, float)):
        lines.append(f"- 匹配分数：{score}")
    skills_match = match_details.get("skills_match")
    if isinstance(skills_match, list) and skills_match:
        matched = [s.get("skill") for s in skills_match if isinstance(s, dict) and s.get("match") and s.get("skill")]
        if matched:
            lines.append(f"- 已匹配的技能：{'、'.join(matched[:10])}")
    risk = match_details.get("risk_analysis")
    if isinstance(risk, str) and risk.strip():
        lines.append(f"- 风险分析：{risk.strip()[:400]}")
    return "\n".join(lines)


def _build_prompt(
    *,
    resume_summary: str,
    job_block: str,
    company_name: str | None,
) -> str:
    company_section = (
        f"目标公司：**{company_name}**\n请基于该公司的业务特点、技术栈偏好、面试风格来定制题目。"
        if company_name
        else "目标公司：（用户未指定）\n请按通用方向出题，但题目内容必须个性化。"
    )
    return _SYSTEM_PROMPT.format(
        resume_summary=resume_summary,
        job_block=job_block,
        company_name=company_section,
    )


# --------------------------------------------------------------------
# Public entry
# --------------------------------------------------------------------

async def generate_interview_guide(
    *,
    parsed_json: dict[str, Any] | None,
    match_details: dict[str, Any] | None = None,
    company_name: str | None = None,
    llm: BaseChatModel | None = None,
) -> str:
    """Generate the markdown interview guide.

    Returns a cleaned markdown string ready to be persisted to
    InterviewGuide.content_markdown.

    Falls back to the mock placeholder when:
      - settings.mock_mode is True, OR
      - settings.llm_api_key is empty/unset
    """
    if settings.mock_mode or not is_llm_configured():
        log.info("interview_guide_mock_mode", company=company_name)
        return _clean_markdown(_MOCK_MARKDOWN)

    if llm is None:
        llm = get_llm().bind(temperature=0.7, max_tokens=4000)

    resume_summary = _build_resume_summary(parsed_json)
    job_block = _build_job_block(match_details)
    prompt = _build_prompt(
        resume_summary=resume_summary,
        job_block=job_block,
        company_name=company_name,
    )

    log.info("interview_guide_calling_llm", company=company_name)
    response = await llm.ainvoke(prompt)
    content = getattr(response, "content", None) or str(response)
    cleaned = _clean_markdown(content)

    if not cleaned or len(cleaned) < 200:
        # LLM returned something unusable — log and return mock so the
        # user still gets a usable document instead of a half-baked one.
        log.warning(
            "interview_guide_short_response: length=%d preview=%r",
            len(cleaned),
            cleaned[:200],
        )
        return _clean_markdown(_MOCK_MARKDOWN)

    log.info(
        "interview_guide_success: company=%s length=%d",
        company_name,
        len(cleaned),
    )
    return cleaned


def _clean_markdown(text: str) -> str:
    """Strip ```markdown / ``` fences some models add, plus surrounding
    whitespace. We intentionally do NOT reformat the content — the LLM
    already wrote valid markdown and any further reformatting risks
    breaking code fences or list structures.
    """
    if not text:
        return ""
    cleaned = text.strip()

    # Strip a leading ```markdown ... ``` fence if present.
    if cleaned.startswith("```"):
        cleaned = re.sub(
            r"^```(?:markdown|md)?\s*\n?(.*?)\n?```\s*$",
            r"\1",
            cleaned,
            flags=re.DOTALL,
        ).strip()

    # Also strip a trailing ``` if the model added one without a leading fence.
    if cleaned.endswith("```"):
        cleaned = cleaned.rstrip("`").rstrip()

    return cleaned.strip()


# --------------------------------------------------------------------
# Streaming variant — 岗位匹配新流程 §GUIDE_GENERATE 阶段
# --------------------------------------------------------------------


async def astream_interview_guide(
    *,
    parsed_json: dict[str, Any] | None,
    match_details: dict[str, Any] | None = None,
    company_name: str | None = None,
    resume_summary_override: str | None = None,
):
    """流式生成面试指南 markdown，yield 文本 delta。

    复用 ``_build_resume_summary`` / ``_build_job_block`` / ``_build_prompt``，
    与同步版 ``generate_interview_guide`` 共享 prompt 构造逻辑，仅输出方式
    不同（astream vs ainvoke）。调用方（interview-guide/stream SSE 接口）
    逐 delta 转成 SSE event，finally 拼接全文落库到 InterviewGuide。

    mock 模式（settings.mock_mode 或无 LLM_API_KEY）一次性 yield 占位内容，
    保持与同步版一致的降级语义。

    ``resume_summary_override`` 用于「重新生成指南」场景：用户修改简历后，
    最新版本的内容是一组段落（非结构化 parsed_json），调用方把当前版本的
    段落文本拼成 summary 传入，覆盖 ``_build_resume_summary(parsed_json)``
    （后者读的是原简历结构化数据，未反映迭代修改）。不传则回退原逻辑。
    """
    if settings.mock_mode or not is_llm_configured():
        log.info("interview_guide_stream_mock_mode", company=company_name)
        yield _clean_markdown(_MOCK_MARKDOWN)
        return

    if resume_summary_override and resume_summary_override.strip():
        resume_summary = resume_summary_override
    else:
        resume_summary = _build_resume_summary(parsed_json)
    job_block = _build_job_block(match_details)
    prompt = _build_prompt(
        resume_summary=resume_summary,
        job_block=job_block,
        company_name=company_name,
    )
    llm = get_llm().bind(temperature=0.7, max_tokens=4096)
    async with llm_call_guard():
        async for chunk in llm.astream(prompt):
            delta = getattr(chunk, "content", None)
            if delta:
                yield delta