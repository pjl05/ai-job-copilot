"""引导式「从0生成简历」各步 LLM chain。

统一调用模式：``_invoke_json`` 构建 ChatPromptTemplate → ainvoke →
取 content → 空内容重试 1 次 → 抽取 JSON → 解析。失败抛 ValueError，
由 service/endpoint 转为用户可见错误（避免静默劣化导致后续步骤拿到脏数据）。
"""
from __future__ import annotations

import json
import re
from typing import Any

from langchain_core.prompts import ChatPromptTemplate

from app.core.logging import get_logger
from app.llm.prompts import guided_steps as p
from app.llm.providers import get_llm

log = get_logger("guided_steps")

# 空内容最多重试次数（含首次共 2 次调用）
_MAX_ATTEMPTS = 2


def _extract_json(text: str) -> dict | None:
    """从 LLM 响应中抽取第一个 JSON 对象（兼容 ```json 围栏与闲聊前缀）。"""
    if not text:
        return None
    fenced = re.search(r"```(?:json)?\s*(\{.*?\})\s*```", text, re.DOTALL)
    if fenced:
        candidate = fenced.group(1)
    else:
        first = text.find("{")
        last = text.rfind("}")
        if first == -1 or last == -1 or last <= first:
            return None
        candidate = text[first : last + 1]
    try:
        return json.loads(candidate)
    except json.JSONDecodeError:
        return None


async def _invoke_json(
    system: str,
    user_template: str,
    variables: dict[str, str],
    *,
    temperature: float = 0.4,
) -> dict[str, Any]:
    """调用 LLM 并返回解析后的 JSON dict。

    空内容（thinking 残留/上游异常）时重试 1 次；JSON 解析失败抛 ValueError。
    """
    llm = get_llm().bind(temperature=temperature)
    prompt = ChatPromptTemplate.from_messages([("system", system), ("user", user_template)])
    chain = prompt | llm

    last_text: str = ""
    for attempt in range(1, _MAX_ATTEMPTS + 1):
        resp = await chain.ainvoke(variables)
        text = getattr(resp, "content", None) or str(resp)
        text = text.strip()
        if text:
            last_text = text
            break
        log.warning("guided_llm_empty_content", attempt=attempt)
    if not last_text:
        raise ValueError("LLM 返回为空，请稍后重试")

    data = _extract_json(last_text)
    if data is None:
        log.error("guided_llm_json_parse_failed", raw=last_text[:500])
        raise ValueError("LLM 返回解析失败，请稍后重试")
    return data


# ============================================================
# Step2 — 个人画像 & 投递方向
# ============================================================


async def suggest_directions(
    *,
    name: str,
    gender: str,
    education_text: str,
    major_courses: str,
) -> dict[str, Any]:
    return await _invoke_json(
        p.DIRECTIONS_SYSTEM,
        p.DIRECTIONS_USER,
        {
            "name": name or "候选人",
            "gender": gender or "未提供",
            "education_text": education_text or "无",
            "major_courses": major_courses or "无",
        },
        temperature=0.5,
    )


# ============================================================
# Step2 v2 — 意愿优先 + AI 匹配
# ============================================================


async def match_directions(
    *,
    user_wishes: str,
    wishes_empty: bool,
    education_text: str,
    major_courses: str,
) -> dict[str, Any]:
    """Step2B：根据「用户意愿 + 课程」给出匹配方向（带 match_score）。

    user_wishes: 拼接后的意愿字符串（空时给提示词由 LLM 反推）。
    wishes_empty: 标记用户是否完全无意愿（用于 prompt 强调反推）。
    """
    return await _invoke_json(
        p.DIRECTIONS_MATCH_SYSTEM,
        p.DIRECTIONS_MATCH_USER,
        {
            "user_wishes": user_wishes or "（用户暂无明确意愿，请基于主修课程反推方向）",
            "wishes_empty": "是" if wishes_empty else "否",
            "education_text": education_text or "无",
            "major_courses": major_courses or "无",
        },
        temperature=0.5,
    )


# ============================================================
# Step3 兜底① — 包装校园经历
# ============================================================


async def analyze_experience(
    *,
    direction: str,
    raw_text: str,
) -> dict[str, Any]:
    return await _invoke_json(
        p.ANALYZE_SYSTEM,
        p.ANALYZE_USER,
        {"direction": direction or "未指定", "raw_text": raw_text or "无"},
        temperature=0.4,
    )


# ============================================================
# Step3 兜底② — 生成经历
# ============================================================


async def generate_experience(
    *,
    direction: str,
    gender: str,
    edu_period: str,
    major_courses: str,
) -> dict[str, Any]:
    return await _invoke_json(
        p.GENERATE_SYSTEM,
        p.GENERATE_USER,
        {
            "direction": direction or "未指定",
            "gender": gender or "未提供",
            "edu_period": edu_period or "未提供",
            "major_courses": major_courses or "无",
        },
        temperature=0.5,
    )


# ============================================================
# Step4 — STAR 结构化
# ============================================================


async def starize_experience(
    *,
    direction: str,
    experience: dict[str, Any],
) -> dict[str, Any]:
    return await _invoke_json(
        p.STAR_SYSTEM,
        p.STAR_USER,
        {
            "direction": direction or "未指定",
            "exp_type": experience.get("type", ""),
            "time": experience.get("time", ""),
            "org": experience.get("org", ""),
            "role": experience.get("role", ""),
            "duty": experience.get("duty", ""),
            "result": experience.get("result", ""),
        },
        temperature=0.4,
    )


# ============================================================
# Step5 — 自我评价生成
# ============================================================


async def generate_self_eval(
    *,
    direction: str,
    personality: str,
    vision: str,
    skills: str,
    education_text: str,
    experiences_text: str,
) -> dict[str, Any]:
    return await _invoke_json(
        p.SELF_EVAL_SYSTEM,
        p.SELF_EVAL_USER,
        {
            "direction": direction or "未指定",
            "personality": personality or "未提供",
            "vision": vision or "未提供",
            "skills": skills or "无",
            "education_text": education_text or "无",
            "experiences_text": experiences_text or "无",
        },
        temperature=0.5,
    )


# ============================================================
# Step8 — 最终整合润色
# ============================================================


async def assemble_resume(
    *,
    basic_text: str,
    socials_text: str,
    direction: str,
    education_text: str,
    experiences_text: str,
    awards: str,
    skills: str,
    personality: str,
    vision: str,
    self_eval: str,
    module_order: str,
) -> dict[str, Any]:
    return await _invoke_json(
        p.ASSEMBLE_SYSTEM,
        p.ASSEMBLE_USER,
        {
            "basic_text": basic_text or "无",
            "socials_text": socials_text or "无",
            "direction": direction or "未指定",
            "education_text": education_text or "无",
            "experiences_text": experiences_text or "无",
            "awards": awards or "无",
            "skills": skills or "无",
            "personality": personality or "未提供",
            "vision": vision or "未提供",
            "self_eval": self_eval or "无",
            "module_order": module_order or "默认顺序",
        },
        temperature=0.4,
    )


# ============================================================
# Step8 兜底 — 内容精简（1页约束：排版压缩仍超页时调用）
# ============================================================


async def compact_sections(
    *,
    career_intention: str,
    sections: list[dict[str, Any]],
) -> dict[str, Any]:
    """用 LLM 精简 sections 内容以压到 1 页。

    输入为 assemble_resume 的输出（career_intention + sections）。LLM 按
    COMPACT prompt 规则精简冗长措辞、合并重复、必要时删减次要经历，输出
    同结构的精简 JSON。失败时抛 ValueError（调用方降级为原文 + ultra 排版）。
    """
    import json as _json

    sections_json = _json.dumps(
        {"career_intention": career_intention, "sections": sections},
        ensure_ascii=False,
        indent=2,
    )
    return await _invoke_json(
        p.COMPACT_SYSTEM,
        p.COMPACT_USER,
        {"sections_json": sections_json},
        temperature=0.3,
    )
