"""Chat advisor chain — generates AI responses for section-specific chats."""
from __future__ import annotations

import hashlib
import json
from typing import Any

from langchain_core.messages import AIMessage, HumanMessage, SystemMessage
from langchain_core.prompts import ChatPromptTemplate, MessagesPlaceholder

from app.db.redis import get_redis
from app.llm.circuit_breaker import llm_call_guard
from app.llm.providers import get_llm

_SYSTEM_PROMPT_CACHE_TTL = 3600

CATEGORY_LABELS = {
    "education": "教育背景",
    "internship": "实习经历",
    "project": "项目经历",
    "skill": "技能栈",
    "award": "荣誉奖项",
    "summary": "个人总结",
    "personal_info": "个人信息",
    "other": "其他",
}

POINT_TYPE_LABELS = {
    "skill": "技能",
    "achievement": "成就",
    "metric": "数据指标",
    "fact": "事实",
    "responsibility": "职责",
    "award": "荣誉",
    "other": "其他",
}

SYSTEM_TEMPLATE = """你是 FRESUME 简历分析助手，正在与用户深入讨论其简历中的一个特定模块。

【模块信息】
- 类型：{category_label} — {section_type}
- 原始内容：
{raw_text}

- AI 分析：
{analysis_text}

【核心关注点】
{focus_points_str}

你的职责：
1. 回答用户关于该模块的技术深度问题
2. 模拟面试官提问，给出结构化的参考回答
3. 指出亮点和可优化之处
4. 当用户聚焦某个具体关注点时，围绕该点展开详细分析

要求：
- 回答专业、具体、有深度，不少于 200 字
- 使用中文回答
- 保持对话聚焦在该模块范围内
- 适当使用 Markdown 格式（加粗、列表、代码块等）使回答更清晰"""


def _build_focus_points_str(focus_points: list[dict]) -> str:
    lines = []
    for fp in focus_points:
        label = POINT_TYPE_LABELS.get(fp.get("point_type", "other"), "其他")
        line = f"- 【{label}】{fp['point_text']}"
        if fp.get("source_quote"):
            line += f"\n  原文：「{fp['source_quote']}」"
        lines.append(line)
    return "\n".join(lines) if lines else "（暂无）"


def _system_prompt_key(
    *,
    category: str | None,
    section_type: str,
    raw_text: str,
    analysis_text: str,
    focus_points: list[dict],
) -> str:
    data = json.dumps(
        {
            "category": category,
            "section_type": section_type,
            "raw_text": raw_text[:3000],
            "analysis_text": analysis_text[:3000],
            "focus_points": focus_points,
        },
        sort_keys=True,
        ensure_ascii=False,
    )
    hash_ = hashlib.md5(data.encode()).hexdigest()
    return f"sys_prompt:{hash_}"


async def _build_system_message(
    *,
    category: str | None,
    section_type: str,
    raw_text: str,
    analysis_text: str,
    focus_points: list[dict],
) -> str:
    key = _system_prompt_key(
        category=category,
        section_type=section_type,
        raw_text=raw_text,
        analysis_text=analysis_text,
        focus_points=focus_points,
    )

    redis = get_redis()
    try:
        cached = await redis.get(key)
        if cached:
            return cached
    except Exception:
        pass

    cat_label = CATEGORY_LABELS.get(category or "other", "其他")
    system_text = SYSTEM_TEMPLATE.format(
        category_label=cat_label,
        section_type=section_type,
        raw_text=raw_text[:3000],
        analysis_text=analysis_text[:3000],
        focus_points_str=_build_focus_points_str(focus_points),
    )

    try:
        await redis.setex(key, _SYSTEM_PROMPT_CACHE_TTL, system_text)
    except Exception:
        pass

    return system_text


def _build_focused_point_message(point: dict) -> str:
    label = POINT_TYPE_LABELS.get(point.get("point_type", "other"), "其他")
    msg = f"请针对以下分析点进行深度分析：\n\n**{label}**：{point['point_text']}"
    if point.get("source_quote"):
        msg += f'\n\n原文引用：「{point["source_quote"]}」'
    msg += "\n\n请从以下维度展开：\n"
    msg += "1. **技术深度** — 涉及的核心技术原理\n"
    msg += "2. **面试视角** — 面试官可能的提问及参考回答\n"
    msg += "3. **亮点分析** — 这个点的竞争力在哪\n"
    msg += "4. **优化建议** — 如何表述更有说服力"
    return msg


_MAX_HISTORY_TURNS = 8


def _truncate_and_summarize_history(history: list[dict]) -> list[dict]:
    """Apply sliding window + lightweight summarization to chat history.

    Keeps the last ``_MAX_HISTORY_TURNS`` (16 messages) as-is. Older
    messages are condensed into a single AI summary message inserted at
    the beginning. The summary is built from key content snippets rather
    than calling the LLM, keeping this operation fast.

    Returns the modified history list.
    """
    if len(history) <= _MAX_HISTORY_TURNS * 2:
        return history

    recent = history[-_MAX_HISTORY_TURNS * 2 :]
    older = history[: -_MAX_HISTORY_TURNS * 2]

    user_points = []
    ai_points = []
    for msg in older:
        content = (msg.get("content") or "").strip()
        if not content:
            continue
        if msg.get("role") == "user":
            user_points.append(content[:80])
        else:
            ai_points.append(content[:120])

    summary_parts = []
    if user_points:
        summary_parts.append(
            "用户此前提问：" + "；".join(user_points[:5]) + "。"
        )
    if ai_points:
        summary_parts.append(
            "AI 此前回复要点：" + "；".join(ai_points[:3]) + "。"
        )
    summary_text = (
        "【历史对话摘要】\n"
        + "\n".join(summary_parts)
        + "\n\n以上是本次对话之前的交流要点，供你参考上下文。"
    )

    return [{"role": "assistant", "content": summary_text}] + recent


async def build_chat_messages(
    *,
    section: dict,
    focus_points: list[dict],
    history: list[dict],
    user_message: str,
    focused_point: dict | None = None,
) -> list:
    """Build the LangChain message list for a section chat response.

    Shared by ``get_chat_response`` (non-streaming) and
    ``astream_chat_response`` (streaming) so the prompt logic stays
    in one place.
    """
    system_text = await _build_system_message(
        category=section.get("category"),
        section_type=section.get("section_type", ""),
        raw_text=section.get("raw_text", ""),
        analysis_text=section.get("analysis_text", ""),
        focus_points=focus_points,
    )

    messages = [SystemMessage(content=system_text)]

    history = _truncate_and_summarize_history(history)
    for msg in history:
        if msg["role"] == "user":
            messages.append(HumanMessage(content=msg["content"]))
        elif msg["role"] == "assistant":
            messages.append(AIMessage(content=msg["content"]))

    if focused_point:
        actual_msg = _build_focused_point_message(focused_point)
    else:
        actual_msg = user_message

    messages.append(HumanMessage(content=actual_msg))
    return messages


async def get_chat_response(
    *,
    section: dict,
    focus_points: list[dict],
    history: list[dict],
    user_message: str,
    focused_point: dict | None = None,
) -> str:
    """Call the LLM to generate a chat response (non-streaming).

    Args:
        section: dict with keys category, section_type, raw_text, analysis_text
        focus_points: list of dicts with keys id, point_text, point_type, source_quote
        history: list of dicts with keys role, content
        user_message: the user's message text
        focused_point: if the user clicked a specific focus point

    Returns:
        The AI response text.
    """
    llm = get_llm().bind(temperature=0.5, max_tokens=2048)
    messages = await build_chat_messages(
        section=section,
        focus_points=focus_points,
        history=history,
        user_message=user_message,
        focused_point=focused_point,
    )
    async with llm_call_guard():
        response = await llm.ainvoke(messages)
    return getattr(response, "content", None) or str(response)


async def astream_chat_response(
    *,
    section: dict,
    focus_points: list[dict],
    history: list[dict],
    user_message: str,
    focused_point: dict | None = None,
):
    """Stream the LLM response as text deltas (async generator).

    Yields ``str`` fragments — the caller is responsible for
    formatting them into SSE events or any other transport.
    """
    llm = get_llm().bind(temperature=0.5, max_tokens=2048)
    messages = await build_chat_messages(
        section=section,
        focus_points=focus_points,
        history=history,
        user_message=user_message,
        focused_point=focused_point,
    )
    async with llm_call_guard():
        async for chunk in llm.astream(messages):
            delta = getattr(chunk, "content", None)
            if delta:
                yield delta


# ============================================================
# 2026-07-12: Suggest 3 concise follow-up questions after each
# assistant reply. Kept separate from `get_chat_response` so:
#   1. The prompt stays focused (one task per call).
#   2. Failure here must NEVER break the main reply — it is best-effort.
# ============================================================


_FOLLOWUP_SYSTEM_TEMPLATE = """你是 FRESUME 简历助手。用户刚收到一段针对简历某模块的 AI 回答。

【任务】
请你基于这段回答与上下文，**只输出 JSON 数组**，3-4 个用户接下来可能想问的中文短问题，每个不超过 25 字。

要求：
- 问题要紧扣上一轮回答的具体细节（不是泛泛而谈的"还有吗"）
- 问题要像真人会问的话，给出方向但不剧透答案
- 严格输出形如：["问题1","问题2","问题3"]
- 不要任何解释、不要 markdown 代码块以外的文字"""


async def suggest_follow_ups(
    *,
    section_type: str,
    focus_points: list[dict],
    history_tail: list[dict],
    last_ai_message: str,
    user_message: str,
) -> list[str]:
    """Best-effort follow-up suggestion generator.

    Returns an empty list (never raises) if the LLM is unavailable or
    parsing fails — the frontend has its own template fallbacks, so an
    empty result is gracefully degraded.
    """
    import json
    import re

    try:
        llm = get_llm().bind(temperature=0.7, max_tokens=300)
    except Exception:
        return []

    context_parts = [
        f"[模块类型] {section_type}",
        f"[用户上一轮提问] {user_message[:300]}",
        f"[AI 上一轮回答截选] {last_ai_message[:800]}",
    ]
    if focus_points:
        fps = "；".join(
            (fp.get("point_text", "")[:60] for fp in focus_points[:5])
        )
        context_parts.append(f"[相关关注点] {fps}")
    if history_tail:
        turns = []
        for m in history_tail[-4:]:
            role = "用户" if m.get("role") == "user" else "AI"
            content = (m.get("content") or "")[:150]
            turns.append(f"{role}: {content}")
        context_parts.append("[近期对话]\n" + "\n".join(turns))

    user_prompt = "\n\n".join(context_parts)
    messages = [
        SystemMessage(content=_FOLLOWUP_SYSTEM_TEMPLATE),
        HumanMessage(content=user_prompt),
    ]

    try:
        async with llm_call_guard():
            response = await llm.ainvoke(messages)
        raw = getattr(response, "content", None) or str(response)
    except Exception:
        return []

    # Extract the first JSON array, defensively.
    match = re.search(r"\[[\s\S]*?\]", raw)
    if not match:
        return []
    try:
        parsed = json.loads(match.group(0))
    except Exception:
        return []
    if not isinstance(parsed, list):
        return []
    out: list[str] = []
    for item in parsed:
        if isinstance(item, str):
            text = item.strip().strip('"').strip("'")
            if 4 <= len(text) <= 60:
                out.append(text)
            if len(out) >= 4:
                break
    return out


def _build_resume_summary(parsed_json: dict[str, Any] | None) -> str:
    """Build a compact candidate summary for matching-analysis prompts."""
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
            school = latest.get("school") or latest.get("学校")
            degree = latest.get("degree") or latest.get("学历")
            major = latest.get("major") or latest.get("专业")
            if school or degree or major:
                parts.append("学历：" + " / ".join(filter(None, [school, major, degree])))

    skills = parsed_json.get("skills")
    if isinstance(skills, list) and skills:
        skill_strs = [s for s in skills if isinstance(s, str)]
        if skill_strs:
            parts.append("技能：" + "、".join(skill_strs[:12]))

    experiences = parsed_json.get("experiences")
    if isinstance(experiences, list) and experiences:
        exp_count = len(experiences)
        parts.append(f"经历：{exp_count} 段")

    return "\n".join(parts) if parts else "（简历摘要不可用）"


def _build_skills_match_str(match_details: dict[str, Any] | None) -> str:
    if not isinstance(match_details, dict):
        return "（无技能匹配明细）"
    skills_match = match_details.get("skills_match")
    if not isinstance(skills_match, list) or not skills_match:
        return "（无技能匹配明细）"
    lines: list[str] = []
    for i, item in enumerate(skills_match, start=1):
        if not isinstance(item, dict):
            continue
        mark = "✓" if item.get("match") else "×"
        skill = item.get("skill", "?")
        comment = item.get("comment", "")
        line = f"{i}. [{mark}] **{skill}**"
        if comment:
            line += f" — {comment}"
        lines.append(line)
    return "\n".join(lines) if lines else "（无技能匹配明细）"


def _truncate(text: str | None, limit: int = 1500) -> str:
    """Bound a matching-analysis text block to keep prompts predictable."""
    if not text:
        return "（暂无）"
    return text if len(text) <= limit else text[:limit] + "…（已截断）"
