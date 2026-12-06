"""Compact rewriter chain — 匹配模式 1 页约束压缩管线的内容精简阶段.

在 apply_density_to_docx(compact/ultra) 排版压缩后仍超过 1 页时调用，
对已有 rewrites 做内容精简：每段 new_text 缩减 20-30%，保留量化数据与
JD 关键词。精简后由调用方重新 build_full_docx + apply_density(ultra)
+ count_pdf_pages 探测页数。

本模块在已有 rewrites 基础上做内容精简（叙事结构不变，仅缩短），
用于 1 页约束的压缩管线。

复用 region_rewriter._parse_rewrite_json / _apply_space_truncation。
"""
from __future__ import annotations

import math
from typing import Any

from langchain_core.messages import HumanMessage, SystemMessage

from app.core.logging import get_logger
from app.llm.chains.region_rewriter import (
    _apply_space_truncation,
    _parse_rewrite_json,
)
from app.llm.circuit_breaker import llm_call_guard
from app.llm.providers import get_llm

log = get_logger("compact_rewriter")


_COMPACT_SYSTEM_TEMPLATE = """你是 FRESUME 简历压缩专家。当前简历超过 1 页，需要在不丢失核心信息的前提下精简内容。

【目标岗位 JD】
{jd_content}

【岗位核心要求】
{requirement_summary}

【当前 rewrites 段落】（需要精简的段落，已含 paragraph_index 和 new_text）
{rewrites_list}

【精简原则 —— 严格执行】
1. **每段 new_text 缩减 20-30%**——保留核心信息但去除冗余表述。
2. **必须保留**：
   - 所有量化数据（数字、百分比、年限、次数、规模）
   - JD 中出现的关键技术名词与岗位术语
   - 主谓宾核心结构（不能让句子读不通）
3. **可以删减**：
   - 重复修饰词（"主导负责" → "负责"）
   - 不必要的副词与形容词
   - 同义并列项（保留最强的，删次要的）
   - 过度展开的细节描述
4. **不要改变叙事结构**——精简≠重写，保留原 new_text 的语序与重点，只做"瘦身"。
5. **不要合并段落**——每个 paragraph_index 输出独立 new_text，不要把多段合并。
6. **不要新增信息**——精简只能删减，不能添加原文没有的内容。
7. reason 字段保留原值不变（透传）。

输出格式（严格遵守 JSON）：
{{
  "summary": "一句话说明本次精简策略（不超过 30 字）",
  "rewrites": [
    {{
      "paragraph_index": 0,
      "new_text": "精简后的段落文本（字数比原文少 20-30%）",
      "reason": "原 reason 透传"
    }}
  ]
}}

只输出 JSON 对象，不要任何前后缀文字、不要 markdown 代码块。
"""


async def astream_compact_rewrites(
    *,
    rewrites: list[dict[str, Any]],
    jd_content: str,
    requirement_summary: str | None,
) -> list[dict[str, Any]]:
    """对已有 rewrites 做内容精简，缩减每段 new_text 20-30%。

    供匹配模式 1 页约束压缩管线使用：apply_density_to_docx 排版压缩后仍 >1 页
    时调用本函数精简内容，再 build_full_docx + apply_density(ultra) 重新探测。

    Args:
        rewrites: 当前 rewrites 列表（含 paragraph_index/new_text/reason）
        jd_content: 目标岗位 JD 原文（用于识别需保留的关键词）
        requirement_summary: 岗位核心要求摘要

    Returns:
        精简后的 rewrites 列表（同 schema，new_text 缩短，reason 透传）。
        失败时返回原 rewrites（不阻断主流程，由调用方降级）。
    """
    if not rewrites:
        return rewrites

    # 构造 rewrites_list 输入文本
    rewrites_lines: list[str] = []
    original_char_counts: dict[int, int] = {}
    for r in rewrites:
        idx = r.get("paragraph_index")
        if idx is None:
            continue
        text = r.get("new_text", "")
        orig_len = len(text)
        # 精简后预算 = 原文 × 0.8（强制 20% 缩减下限）
        budget = max(1, math.ceil(orig_len * 0.8))
        original_char_counts[idx] = orig_len
        rewrites_lines.append(
            f"paragraph_index={idx} 原文 {orig_len} 字，精简后须 ≤ {budget} 字：\n{text}"
        )
    rewrites_list = "\n\n".join(rewrites_lines)

    system_text = _COMPACT_SYSTEM_TEMPLATE.format(
        jd_content=(jd_content or "")[:5000],
        requirement_summary=(requirement_summary or "（无）")[:1000],
        rewrites_list=rewrites_list,
    )
    messages = [
        SystemMessage(content=system_text),
        HumanMessage(content="请开始精简，保留量化数据与 JD 关键词。"),
    ]

    llm = get_llm().bind(temperature=0.3, max_tokens=8192)
    # providers.py 已全局 disable thinking，但 deepseek-v4-flash 服务端仍偶发
    # 返回空 content（已知 bug），故加一次重试兜底。
    raw = ""
    for attempt in range(2):
        async with llm_call_guard():
            response = await llm.ainvoke(messages)
        raw = getattr(response, "content", None) or ""
        if raw.strip():
            break
        meta = getattr(response, "response_metadata", {}) or {}
        usage = meta.get("token_usage") or {}
        details = usage.get("completion_tokens_details") or {}
        log.warning(
            "compact_rewriter_empty_content_retry",
            attempt=attempt + 1,
            reasoning_tokens=details.get("reasoning_tokens"),
            completion_tokens=usage.get("completion_tokens"),
        )

    parsed = _parse_rewrite_json(raw)
    if parsed is None:
        log.error("compact_rewriter_parse_failed", raw_preview=raw[:300])
        # 解析失败：返回原 rewrites（调用方降级）
        return rewrites

    new_rewrites = [r.model_dump() for r in parsed.rewrites]

    # 过滤非法 index（LLM 幻觉）：只保留输入中存在的 paragraph_index
    valid_indices = {r.get("paragraph_index") for r in rewrites}
    new_rewrites = [r for r in new_rewrites if r["paragraph_index"] in valid_indices]

    # 字数截断（_apply_space_truncation 会按 budget 截断超长 new_text）
    _apply_space_truncation(new_rewrites, original_char_counts)

    # 透传原 reason（prompt 要求保留原值，但 LLM 可能改写，这里强制还原）
    orig_reasons = {r.get("paragraph_index"): r.get("reason", "") for r in rewrites}
    for r in new_rewrites:
        idx = r.get("paragraph_index")
        if idx in orig_reasons:
            r["reason"] = orig_reasons[idx]

    # 透传 knowledge_sources（精简不改 KB 引用关系）
    orig_kb = {r.get("paragraph_index"): r.get("knowledge_sources", []) for r in rewrites}
    for r in new_rewrites:
        idx = r.get("paragraph_index")
        if idx in orig_kb:
            r["knowledge_sources"] = orig_kb[idx]

    if not new_rewrites:
        log.warning("compact_rewriter_no_valid_output")
        return rewrites

    log.info(
        "compact_rewriter_done",
        input_count=len(rewrites),
        output_count=len(new_rewrites),
        original_total_chars=sum(len(r.get("new_text", "")) for r in rewrites),
        compacted_total_chars=sum(len(r.get("new_text", "")) for r in new_rewrites),
    )

    return new_rewrites
