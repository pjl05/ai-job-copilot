"""Region rewriter chain — output structured rewrite JSON for one-click apply.

Complements `region_advisor.astream_region_chat_response`:
- region_advisor: streaming plain-text conversation; prompt explicitly forbids
  producing replacement text (preserves user control over their resume)
- region_rewriter (this module): one-shot JSON output, called only when the
  user clicks "让 AI 改写并应用" — produces a structured rewrite proposal
  the user reviews and applies via the existing `/edit` endpoint

Why structured JSON (not free text):
- The legacy "fill AI reply into textarea" approach caused bugs #2 and #3:
  markdown syntax (`**bold**`, `# heading`, `- list`) was treated as literal
  text and written into the docx, and `\n\n` was split into multiple
  paragraphs, shifting paragraph indices.
- Structured JSON with explicit `paragraph_index` lets the backend write back
  to the exact paragraph the LLM intended, preserving paragraph structure and
  the user's region rectangle.

Reuses:
- `region_advisor._truncate_and_summarize_history` pattern for context size
- `region_advisor.suggest_region_follow_ups` regex-JSON extraction pattern
  (L273-289) — robust to ```json``` wrapping, single quotes, trailing commas
- `llm_call_guard` circuit breaker via `get_llm().bind(temperature=0.4)`
"""
from __future__ import annotations

import asyncio
import json
import re
from typing import Any

from langchain_core.messages import HumanMessage, SystemMessage
from pydantic import BaseModel, Field, ValidationError

from app.core.logging import get_logger
from app.llm.circuit_breaker import llm_call_guard
from app.llm.providers import get_llm

log = get_logger("region_rewriter")


# ============================================================
# Bold-marker helpers
# ============================================================
#
# LLM 用 `**text**` 表达加粗。这些 `**` 是排版标记，不是正文——它们
# 既不应该占用字数预算，也不应该在截断时被从中间切开（否则会把
# `**求职意向**` 截成 `**求职意` 这种残缺内容写进简历）。
# 所有按字数测量/截断的地方都应先用 `strip_bold_markers` 去掉标记。

_BOLD_MARKER_RE = re.compile(r"\*\*(.+?)\*\*")


def strip_bold_markers(text: str) -> str:
    """Remove ``**bold**`` markers, returning only the visible text."""
    return _BOLD_MARKER_RE.sub(r"\1", text) if text else text


def visible_len(text: str) -> int:
    """Character length of text with ``**bold**`` markers removed."""
    return len(strip_bold_markers(text))



# ============================================================
# Output schema (pydantic) — also returned to frontend
# ============================================================


class RewriteItem(BaseModel):
    """Single paragraph rewrite proposal from the LLM."""

    paragraph_index: int  # must be in the region's valid indices
    new_text: str  # rewritten text; empty string = "merge this paragraph elsewhere"
    reason: str = ""  # short explanation for the change
    # 匹配模式三层溯源：LLM 输出该段引用了哪些 KB 项（["KB-1", "KB-3"]）。
    # 局部改写路径不输出该字段，默认空列表兜底。
    # 详见 build_knowledge_context_with_indices / ParagraphCompareModal.vue。
    knowledge_sources: list[str] = Field(default_factory=list)


class RewriteResult(BaseModel):
    """Structured LLM output for region rewrite."""

    summary: str  # one-line summary of what changed
    rewrites: list[RewriteItem]


# ============================================================
# Prompt
# ============================================================


REWRITE_SYSTEM_TEMPLATE = """你是 FRESUME 简历改写助手，擅长把平淡的简历经历改写成有冲击力、能打动面试官的版本。用户希望你直接改写其简历中一个区域的段落。

【区域类型】{region_type_label}

【区域原始段落】（按 paragraph_index 列出，原样展示）
{paragraph_list}

【用户最近请求】
{user_message}

【近期对话要点】（最多 8 轮）
{conversation_summary}

【本次改写策略】
{variant_strategy}

【任务】
基于对话上下文和上述策略，直接改写该区域的所有段落。你**必须**输出 JSON，不要任何解释或 markdown 代码块。

输出格式（严格遵守）：
{{
  "summary": "一句话总结这版改了什么（不超过 30 字）",
  "rewrites": [
    {{
      "paragraph_index": 0,
      "new_text": "改写后的段落文本",
      "reason": "为什么这样改（不超过 20 字）"
    }},
    {{
      "paragraph_index": 1,
      "new_text": "...",
      "reason": "..."
    }}
  ]
}}

【改写原则 —— 必须有实质改动，不要做表面微调】
1. **必须做出用户能明显感知的改动**：不要只改一两个虚词或换个同义词（如"主要负责人"→"项目负责人"这种几乎无感的改动是不合格的）。每个段落至少要从结构、措辞、量化、动词力度、信息密度中的 2-3 个维度做出实质提升。
2. **用强动词替代弱动词**：把"负责/参与/完成/实现"换成"主导/架构/落地/重构/驱动"等能体现主动性与贡献度的动词。
3. **补量化**：把"提升效率"改成"效率提升 90%"、"处理大量数据"改成"日均处理 10w+ 请求"——即使用户没给数字，也要按合理推断给出区间值（并在 reason 里标注"建议核实"）。
4. **重组信息密度**：把松散的长句改成"成果 + 手段 + 影响"的三段式，让面试官 3 秒抓到亮点。
5. **删冗余**：去掉"主要/相关/等/方面"等稀释信息密度的词。

【输出规则】
1. paragraph_index 必须是上方列出的索引之一：{valid_indices}
2. **new_text 只能是段落的纯文本内容，绝对不要包含任何前缀标记**：
   - 不要写 "段落 0"、"段落 1" 这种文字
   - 不要写 "[段落 0]"、"【段落 0】"、"[p 0]" 等任何形式的索引标记
   - 不要写 "段落 0:" 这种"索引:内容"格式
   - 索引通过 paragraph_index 字段表达，不要写进 new_text
3. 不要输出 markdown 语法（如 **bold**、# heading、- list），直接输出纯文本
4. 如果某段需要拆分为多行，让 new_text 含换行符 \\n
5. 如果某段应被合并到相邻段落，让该段 new_text 为空字符串 ""
6. 必须覆盖所有原段落索引，不要遗漏（不修改的段落也要原样输出）
7. 只输出 JSON 对象，不要任何前后缀文字、不要 markdown 代码块
8. 【空间约束 —— 硬限制】用户框选的每个区域在简历上是固定大小的矩形，
   段落数量和每段长度都被矩形空间限制。上方每个段落标注了"原文 N 字，改写后须 ≤ M 字"
   —— 你输出的 new_text 字数【必须】≤ 该段标注的字数上限 M。如果原意需要更多字
   才能表达清楚，优先用更精炼的措辞（换强动词、删冗余词、合并近义表述），
   绝不能为了让表达更完整就超出字数上限——超出的文字在预览中会被矩形裁掉，
   用户看不到。宁可少一两字，不要超一字。
   注意：空间约束不是让你少改——你可以通过删掉原文里的废话腾出字数空间，
   用来补更有价值的信息（量化数据、强动词、业务影响）。"""


# ============================================================
# JSON parsing (robust — handles common LLM quirks)
# ============================================================


def _parse_rewrite_json(raw: str) -> RewriteResult | None:
    """Parse the LLM's raw output into a validated ``RewriteResult``.

    Tolerates common LLM quirks:
    - ```json ... ``` code-block wrapping
    - Free text before/after the JSON object
    - Single quotes instead of double quotes
    - Trailing commas in arrays/objects
    - Missing/extra fields (pydantic will reject; we return None)

    Returns None if parsing fails — caller should treat as "AI output
    malformed, ask user to retry".
    """
    if not raw or not raw.strip():
        return None

    # 1. Extract the outermost {...} block (regex is non-greedy enough here
    # because our schema has no nested objects — only arrays of flat dicts)
    match = re.search(r"\{[\s\S]*\}", raw)
    if not match:
        return None
    candidate = match.group(0)

    # 2. Try strict JSON parse + pydantic validation
    try:
        obj = json.loads(candidate)
        return RewriteResult.model_validate(obj)
    except (json.JSONDecodeError, ValidationError):
        pass

    # 3. Fallback: replace single quotes with double, strip trailing commas
    cleaned = candidate.replace("'", '"')
    cleaned = re.sub(r",\s*([}\]])", r"\1", cleaned)
    try:
        obj = json.loads(cleaned)
        return RewriteResult.model_validate(obj)
    except (json.JSONDecodeError, ValidationError) as e:
        log.warning("rewrite_json_parse_failed", error=str(e)[:200], raw_preview=raw[:200])
        return None


# ============================================================
# Context builders
# ============================================================


def _build_paragraph_list(context_paragraph_text: str) -> tuple[str, dict[int, int]]:
    """Format the region's paragraphs for the prompt.

    `context_paragraph_text` from `region_snapshot_json` is shaped as
    "[段落 0] xxx\n[段落 1] yyy" by `chat_service.refresh_region_chat_snapshots`
    (see chat_service.py L799-803). We re-format it to a more structured
    "paragraph_index=N" header per paragraph because:

      - The natural-language "[段落 0]" prefix is what the LLM tends to
        copy verbatim into ``new_text`` (user-reported bug — the prefix
        leaked into the rewritten docx).
      - "paragraph_index=0" reads as a structured field label, not as
        paragraph content, so the LLM is much less likely to copy it.

    A defense-in-depth regex strip in ``docx_editor.apply_rewrite`` also
    removes any residual prefix variants ([段落 0] / 段落 0: / 【段落 0】 /
    [p 0]) from ``new_text`` before writing to the docx.

    Returns:
        (formatted_prompt_block, char_counts) where char_counts maps
        paragraph_index → original character count. Used downstream to
        enforce the spatial constraint (rewrites must not exceed the
        region's visual space — see REWRITE_SYSTEM_TEMPLATE rule 9).
    """
    if not context_paragraph_text or not context_paragraph_text.strip():
        return ("(区域原文为空或未提供)", {})

    # First pass: collect each paragraph's full text (may span multiple
    # lines if the frontend wrapped it) so we can compute its char count.
    para_idx_re = re.compile(r"^\[段落\s*(\d+)\]\s*(.*)$")
    para_texts: dict[int, list[str]] = {}
    order: list[int] = []
    current_idx: int | None = None
    for line in context_paragraph_text.split("\n"):
        m = para_idx_re.match(line)
        if m:
            idx_str, text = m.group(1), m.group(2)
            current_idx = int(idx_str)
            if current_idx not in para_texts:
                para_texts[current_idx] = []
                order.append(current_idx)
            para_texts[current_idx].append(text if text else "")
        elif current_idx is not None:
            # Continuation of the previous paragraph's text — keep as-is
            para_texts[current_idx].append(line)

    # Second pass: build the prompt block with per-paragraph char budget.
    # Budget = ceil(original_chars * 1.15) — allows ~15% expansion for
    # better wording (synonyms, slight reordering) but prevents the
    # bloat that would push text outside the region's fixed rectangle.
    import math
    out_lines: list[str] = []
    char_counts: dict[int, int] = {}
    for idx in order:
        full_text = "\n".join(para_texts[idx]).strip()
        char_count = len(full_text)
        char_counts[idx] = char_count
        budget = max(1, math.ceil(char_count * 1.15))
        out_lines.append(
            f"paragraph_index={idx}  （原文 {char_count} 字，改写后须 ≤ {budget} 字）"
        )
        out_lines.append(full_text if full_text else "(空段落)")
        out_lines.append("")  # blank separator between paragraphs
    return ("\n".join(out_lines).rstrip(), char_counts)


def _build_conversation_summary(history: list[dict], max_turns: int = 8) -> str:
    """Build a compact summary of recent conversation turns.

    Mirrors `region_advisor._truncate_and_summarize_history` philosophy but
    simpler: just take the last N turns verbatim (truncated per message).
    """
    if not history:
        return "(无历史对话)"
    recent = history[-max_turns:] if len(history) > max_turns else history
    lines: list[str] = []
    for m in recent:
        role = "用户" if m.get("role") == "user" else "AI"
        content = (m.get("content") or "").strip()
        if not content:
            continue
        # Truncate long messages to keep prompt size bounded
        if len(content) > 200:
            content = content[:200] + "..."
        lines.append(f"{role}: {content}")
    return "\n".join(lines) if lines else "(无历史对话)"


def _extract_last_user_message(history: list[dict]) -> str:
    """Find the most recent user message in history.

    Falls back to a generic prompt if none found (shouldn't happen in normal
    flow — the user must have asked something to trigger a rewrite request).
    """
    for m in reversed(history):
        if m.get("role") == "user":
            content = (m.get("content") or "").strip()
            if content:
                return content
    return "请改写该区域的段落以提升专业度。"


def _extract_valid_indices(paragraph_indices: list[int]) -> str:
    """Format the valid paragraph_index list for the prompt.

    LLM must use one of these indices in its rewrites. Helps prevent
    hallucinated indices.
    """
    if not paragraph_indices:
        return "(无可用索引)"
    return ", ".join(str(i) for i in paragraph_indices)


# ============================================================
# Variant strategies — 3 个不同侧重的改写版本供用户对比选择
# ============================================================

# 每个 variant 是一个完整的改写策略，LLM 按此策略生成一版完整 rewrites[]
# 用户在对比模态里切换版本，选中后整组提交到 /edit
VARIANT_STRATEGIES: list[dict[str, str]] = [
    {
        "key": "quantified",
        "label": "量化强化版",
        "description": "突出数据成果与业务价值，补量化指标",
        "strategy": """侧重【量化与业务价值】：
- 把模糊描述改成带数字的成果："提升效率"→"效率提升 90%（从 3 天压缩到 30 分钟）"
- 补业务影响：技术服务于什么业务目标？带来什么收益？
- 推断合理区间值并标注"建议核实"（用户没给数字时）
- 优先呈现"成果 → 手段 → 影响"结构""",
    },
    {
        "key": "impact",
        "label": "冲击力版",
        "description": "强化动词力度与成果呈现，让面试官眼前一亮",
        "strategy": """侧重【动词力度与冲击力】：
- 把弱动词换成强动词："负责"→"主导"、"参与"→"架构"、"完成"→"落地"
- 用"主导/重构/驱动/攻坚"等体现主动性与技术深度的词
- 开头用一句话点明你的核心贡献（"作为 XX，主导 YY，实现 ZZ"）
- 突出技术决策的判断力（为什么选这个方案、对比了什么）""",
    },
    {
        "key": "concise",
        "label": "精简高密度版",
        "description": "删冗余、提信息密度，用更少字表达更多价值",
        "strategy": """侧重【信息密度与精简】：
- 删掉所有稀释信息密度的词："主要/相关/等/方面/通过/进行"
- 把长句改成短句群，每句一个信息点
- 合并近义表述，去掉重复信息
- 用行业术语替代通用描述（如"分布式任务"→"异构任务编排"）""",
    },
]


def _apply_space_truncation(
    rewrites: list[dict[str, Any]],
    original_char_counts: dict[int, int],
    *,
    budget_multiplier: float = 1.15,
) -> int:
    """硬截断超长段落到字数预算。返回被截断的段落数。

    Args:
        budget_multiplier: 每段预算 = 原文字数 × budget_multiplier。
            以前此值在函数内部硬编码为 1.15，导致 JD region rewriter
            调高 _CHAR_BUDGET_MULTIPLIER 后，LLM 输出仍被 1.15 截断
            （project 9/15 段被截断的根本原因之一）。
            现在支持外部传入；默认值 1.15 保持向后兼容（分析模式
            region_rewriter 调用方无感知）。
    """
    import math
    truncated_count = 0
    for rw in rewrites:
        idx = rw.get("paragraph_index")
        new_text = rw.get("new_text") or ""
        # empty string = merge elsewhere, skip length check
        if not new_text:
            continue
        orig_count = original_char_counts.get(idx, 0)
        if orig_count == 0:
            continue
        budget = max(1, math.ceil(orig_count * budget_multiplier))
        # Measure the VISIBLE length (strip **bold** markers): markers are
        # formatting, not content. Counting them inflates the length and
        # slicing through them corrupts text (e.g. **求职意向** → **求职意).
        actual = visible_len(new_text)
        if actual > budget:
            truncated_text = strip_bold_markers(new_text)[:budget]
            rw["new_text"] = truncated_text
            existing_reason = rw.get("reason") or ""
            suffix = "（已按区域空间截断）"
            if suffix not in existing_reason:
                rw["reason"] = f"{existing_reason} {suffix}".strip()
            truncated_count += 1
            log.info(
                "rewrite_truncated_for_space",
                paragraph_index=idx,
                original=orig_count,
                budget=budget,
                budget_multiplier=round(budget_multiplier, 3),
                actual=actual,
                truncated_to=budget,
            )
    return truncated_count


def _filter_valid_indices(
    rewrites: list[dict[str, Any]],
    valid_indices: list[int],
) -> list[dict[str, Any]]:
    """过滤掉 LLM 幻觉出的非法 paragraph_index。"""
    valid_set = set(valid_indices)
    return [rw for rw in rewrites if rw.get("paragraph_index") in valid_set]


# ============================================================
# Main entry point
# ============================================================


async def generate_region_rewrite(
    *,
    region: dict[str, Any],
    history: list[dict[str, Any]],
    user_message: str | None = None,
) -> dict[str, Any]:
    """Generate a structured rewrite proposal for the region.

    并行生成全部 3 个版本（量化强化 / 冲击力 / 精简高密度）—— 用
    ``asyncio.gather`` 真并行（circuit_breaker 是无锁 async ctx，不阻塞
    其他协程），耗时与单版本相近（~15-20s，瓶颈是最慢的那个），而非串行
    累加的 ~45-60s。

    错误隔离：单个版本失败（LLM 报错 / JSON 解析失败）不影响其他版本，
    只要 1 个成功就能返回。全部失败时抛 RuntimeError 让上层返回 400。

    Args:
        region: region dict from `chat_service._region_chat_to_dict(chat)`.
        history: list of ``{role, content}`` dicts — full conversation
            history. Will be truncated to last 8 turns for the prompt.
        user_message: optional override for the user's "request". If None,
            extracted from history (last user message).

    Returns:
        Dict with shape:
        ``{
            summary: str,            # = variants[0].summary（首个成功版本）
            rewrites: [...],         # = variants[0].rewrites（默认推荐）
            variants: [{key, label, description, rewrites: [...]}]  # 1-3 个
        }}``

    Raises:
        RuntimeError: if all 3 variants fail.
    """
    tasks = [
        _generate_one_variant(
            region=region,
            history=history,
            user_message=user_message,
            strategy=s,
        )
        for s in VARIANT_STRATEGIES
    ]
    results = await asyncio.gather(*tasks, return_exceptions=True)

    variants: list[dict[str, Any]] = []
    for i, r in enumerate(results):
        strategy = VARIANT_STRATEGIES[i]
        if isinstance(r, Exception):
            log.warning(
                "variant_failed",
                variant_key=strategy["key"],
                error=str(r)[:200],
            )
            continue
        if r is not None:
            variants.append(r)

    if not variants:
        log.error(
            "rewrite_all_variants_failed",
            region_type=region.get("region_type"),
        )
        raise RuntimeError("AI 未能生成任何改写版本，请稍后重试或换个问法")

    log.info(
        "rewrite_generated_multi_variant",
        region_type=region.get("region_type"),
        success_count=len(variants),
        total_count=len(VARIANT_STRATEGIES),
        variant_keys=[v["key"] for v in variants],
        summaries=[v["summary"] for v in variants],
    )

    # 默认推荐首个成功版本（按 VARIANT_STRATEGIES 顺序，quantified 优先）
    first = variants[0]
    return {
        "summary": first["summary"],
        "rewrites": first["rewrites"],
        "variants": variants,
    }


async def generate_single_variant(
    *,
    region: dict[str, Any],
    history: list[dict[str, Any]],
    variant_key: str,
    user_message: str | None = None,
) -> dict[str, Any]:
    """按需生成单个指定策略的改写版本。

    用户在对比模态里点「换个版本」时调用，避免首次生成 3 版本的等待。
    """
    strategy = next(
        (s for s in VARIANT_STRATEGIES if s["key"] == variant_key),
        None,
    )
    if strategy is None:
        raise ValueError(f"Unknown variant_key: {variant_key}")

    variant = await _generate_one_variant(
        region=region,
        history=history,
        user_message=user_message,
        strategy=strategy,
    )
    if variant is None:
        raise RuntimeError(f"AI 未能生成 {strategy['label']}，请稍后重试")

    log.info(
        "single_variant_generated",
        region_type=region.get("region_type"),
        variant_key=variant_key,
        summary=variant["summary"],
    )
    return variant


async def _generate_one_variant(
    *,
    region: dict[str, Any],
    history: list[dict[str, Any]],
    strategy: dict[str, str],
    user_message: str | None = None,
) -> dict[str, Any] | None:
    """生成单个 variant。解析失败返回 None。"""
    llm = get_llm().bind(temperature=0.7, max_tokens=4096)

    paragraph_indices: list[int] = list(region.get("paragraph_indices") or [])
    context_text: str = region.get("context_paragraph_text") or ""

    paragraph_list, original_char_counts = _build_paragraph_list(context_text)
    conversation_summary = _build_conversation_summary(history)
    if user_message is None:
        user_message = _extract_last_user_message(history)
    valid_indices_str = _extract_valid_indices(paragraph_indices)

    sys_text = REWRITE_SYSTEM_TEMPLATE.format(
        region_type_label=region.get("region_type_label", "区域"),
        paragraph_list=paragraph_list,
        user_message=user_message[:500],
        conversation_summary=conversation_summary,
        valid_indices=valid_indices_str,
        variant_strategy=strategy["strategy"],
    )
    messages = [
        SystemMessage(content=sys_text),
        HumanMessage(content="请按上述格式输出改写 JSON。"),
    ]
    try:
        async with llm_call_guard():
            response = await llm.ainvoke(messages)
        raw = getattr(response, "content", None) or str(response)
    except Exception as e:
        log.warning(
            "variant_llm_failed",
            variant_key=strategy.get("key"),
            error=str(e)[:200],
        )
        return None

    parsed = _parse_rewrite_json(raw)
    if parsed is None:
        log.warning(
            "variant_parse_failed",
            variant_key=strategy.get("key"),
            raw_preview=raw[:200],
        )
        return None

    rewrites = [r.model_dump() for r in parsed.rewrites]
    rewrites = _filter_valid_indices(rewrites, paragraph_indices)
    if not rewrites:
        log.warning(
            "variant_no_valid_indices",
            variant_key=strategy.get("key"),
        )
        return None

    truncated = _apply_space_truncation(rewrites, original_char_counts)
    if truncated > 0:
        log.info(
            "variant_truncated",
            variant_key=strategy.get("key"),
            truncated=truncated,
            total=len(rewrites),
        )

    return {
        "key": strategy["key"],
        "label": strategy["label"],
        "description": strategy["description"],
        "summary": parsed.summary,
        "rewrites": rewrites,
        "truncated_count": truncated,
    }
