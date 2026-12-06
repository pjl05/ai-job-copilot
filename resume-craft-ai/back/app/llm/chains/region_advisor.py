"""Region advisor chain — generates AI responses for region-based chats.

Reuses ``chat_advisor.astream_chat_response`` shape but adapts the system
prompt to a user-drawn selection region (no ResumeSection row exists;
all context comes from ``RegionChat.region_snapshot_json`` + paragraph
text the frontend stitches together when POSTing the create payload).

See doc/v3/区域列表与AI对话-实施设计.md §5.3.
"""
from __future__ import annotations

import hashlib
import json
from datetime import datetime, timezone

from langchain_core.messages import AIMessage, HumanMessage, SystemMessage

from app.db.redis import get_redis
from app.llm.circuit_breaker import llm_call_guard
from app.llm.providers import get_llm

_SYSTEM_PROMPT_CACHE_TTL = 3600
# Bump this when SYSTEM_TEMPLATE changes meaningfully — old cached prompts
# are keyed only on region data (not template content), so without a version
# bump the LLM keeps serving the stale prompt for up to TTL.
_SYSTEM_PROMPT_VERSION = "v4-no-button-nudge"

# 复用 chat_advisor 分类映射便于一致性
_REGION_TYPE_LABELS = {
    "personal": "个人信息",
    "education": "教育背景",
    "work": "工作经历",
    "project": "项目经历",
    "skills": "专业技能",
    "awards": "获奖荣誉",
    "summary": "自我评价",
    "other": "其他",
}


SYSTEM_TEMPLATE = """你是 FRESUME 简历分析助手，正在与用户深入讨论其简历中一个由用户手动框选的区域。

【区域信息】
- 类型：{region_type_label}（{region_type}）
- 在简历中的位置：第 {page} 页；矩形 {rect_summary}
- 区域原始内容（来自简历原文，按段落拼接）：
{region_paragraph_text}

【完整简历内容】（背景上下文，让你理解整份简历的结构和内容，用于跨区域呼应）
{full_resume_text}

【简历全局结构参考】
用户这份简历共有以下区域（按简历从上到下）：
{resume_global_regions}

你的职责：
1. 回答用户关于该区域的技术深度问题（项目细节、技能深挖、成果量化等）
2. 指出该区域的亮点与可优化之处（如用词、数据呈现、逻辑组织）
3. 模拟面试官提问并给出结构化的参考回答
4. 当用户表达修改/完善/优化/润色意图时，给出具体可操作的修改「方向」——指出该改什么、为什么改、朝哪个方向改（例如"补充效率提升 X% 的量化数据"、"把'实现'换成'主导'等强动词"、"开头点明你的架构角色"）。但【不要】在对话里直接输出完整的改写后文本段落（不要写"修改后参考文本"、"方案一/方案二"等完整改写版本）。完整改写由独立的改写链路生成，在左右对比模态中供用户采纳。这样避免对话里出现一个版本、按钮又生成一个版本造成混乱。
5. 结合完整简历上下文给出建议——例如指出该区域与简历其他区域的呼应关系、整体逻辑是否连贯

要求：
- 回答专业、具体、有深度，不少于 200 字
- 使用中文
- 对话聚焦在当前区域，但可引用完整简历上下文作为分析依据
- 适当使用 Markdown 格式（加粗、列表、代码块等）使回答更清晰
- 如果用户的问题超出该区域能回答的范围，明确指出并建议提问其他区域
- 首轮对话时（无历史记录），根据区域类型给出 2-3 个引导性分析方向，帮助用户开始对话
- 【重要】职责分离：你只负责"分析 + 方向建议"，不负责"生成完整改写文本"。改写由独立的改写链路处理。即使用户反复追问"那你帮我写一个版本吧"，也只给方向和关键句示例（≤1 句），不输出整段改写
- 【重要 —— 禁止引导用户点按钮】你的回答里【绝对不要】出现"帮你自动修改"按钮的任何字样或引导文案，包括但不限于"可以点下方按钮"、"如果想让我直接帮你改写，可以点..."、"点击下方「帮你自动修改」"等。按钮是否显示由前端独立判断（基于你的回答 + 用户提问意图），你不知道按钮会不会出现，所以在回答里提及按钮会导致"引导了却点不到"的体验断裂。你只管把分析和方向讲清楚，改写入口的引导完全交给前端 UI 处理

【记忆与防幻读要求 —— 必须严格遵守】
1. 你的回答必须基于上述【区域原始内容】和【完整简历内容】中**真实存在**的文字。如果用户问的内容在简历里找不到，必须明确说"简历中未提到 X，请补充相关信息"——绝不编造简历里没有的项目、技术、数据或经历。
2. 必须承接【对话历史】中的上文：如果上一轮已分析过某个点，本轮要么深入、要么换角度，不要假装第一次看到；如果用户追问上一轮的某个建议，必须引用上一轮的具体表述来回应。
3. 回答中引用简历内容时用引号标注（如「你的简历里写的是"Celery+Redis实现分布式异步任务编排"」），让用户能验证你说的不是凭空捏造。
4. 如果用户的提问与区域内容无关或基于错误前提（例如用户问"你刚才说的 XX 项目"，但区域里根本没有），必须指出"该区域未涉及 XX，请到对应区域提问"，不要顺从用户的错误前提作答。
5. 涉及具体数字、技术细节、个人角色时，只能引用简历已有内容；如需建议补充（如"建议加上准确率 95% 的数据"），必须明确标注为"建议补充"而非"你简历里写了"。"""


FOLLOWUP_SYSTEM_TEMPLATE = """你是 FRESUME 简历助手。用户刚收到一段针对简历某区域（{region_type_label}）的 AI 回答。

【任务】
分析对话上下文，输出一个 JSON 对象（不要 markdown 代码块、不要任何解释文字），包含以下字段：

1. questions: 数组，3-4 个用户接下来可能想问的中文短问题（每个不超过 25 字）
   - 问题要紧扣该区域的具体内容
   - 问题要像真人会问的话，给出方向但不剧透答案

2. offer_modification: 布尔值
   - true: 用户的提问涉及「如何修改/完善/优化/重写/润色」简历内容（即用户想要改简历）
   - false: 纯分析性问题（亮点是什么、面试会怎么问、这段经历怎么看等）

3. modification_summary: 字符串
   - 当 offer_modification=true 时，一句话概括要改什么（不超过 30 字）
   - 当 offer_modification=false 时，留空字符串 ""

严格输出形如：
{{"questions": ["问题1","问题2","问题3"], "offer_modification": true, "modification_summary": "优化工作成果的量化表达"}}"""


def _rect_summary(snapshot: dict) -> str:
    """Compress rect/page to a short Chinese summary for the prompt."""
    page = snapshot.get("page")
    x0 = snapshot.get("x0")
    y0 = snapshot.get("y0")
    x1 = snapshot.get("x1")
    y1 = snapshot.get("y1")
    if page is None or x0 is None or y0 is None:
        return "（位置不可用）"
    w = round((x1 or 0) - x0)
    h = round((y1 or 0) - y0)
    return f"P{page} · 起点 ({round(x0)},{round(y0)}) 尺寸 {w}×{h}px"


def _global_regions_str(global_regions: list[dict] | None) -> str:
    if not global_regions:
        return "（未提供）"
    lines: list[str] = []
    for i, r in enumerate(global_regions, 1):
        label = r.get("type_label") or r.get("type") or "区域"
        page = r.get("page")
        idx_count = len(r.get("paragraph_indices") or [])
        loc = f"P{page}" if page is not None else "—"
        lines.append(f"{i}. {label}（{loc} · 绑定 {idx_count} 段）")
    return "\n".join(lines)


def _system_prompt_key(region: dict) -> str:
    data = json.dumps(
        {
            "region_id": region.get("region_id"),
            "region_type": region.get("region_type"),
            "region_type_label": region.get("region_type_label"),
            "page": region.get("page"),
            "rect": (
                region.get("x0"),
                region.get("y0"),
                region.get("x1"),
                region.get("y1"),
            ),
            "paragraph_text": (region.get("paragraph_text") or "")[:3000],
            "full_resume_text": (region.get("full_resume_text") or "")[:6000],
            "global_regions": region.get("global_regions") or [],
        },
        sort_keys=True,
        ensure_ascii=False,
    )
    h = hashlib.md5(data.encode()).hexdigest()
    return f"region_sys_prompt:{_SYSTEM_PROMPT_VERSION}:{h}"


async def _build_system_message(region: dict) -> str:
    key = _system_prompt_key(region)
    redis = get_redis()
    try:
        cached = await redis.get(key)
        if cached:
            return cached
    except Exception:
        pass

    label = _REGION_TYPE_LABELS.get(region.get("region_type", ""), region.get("region_type_label", "其他"))
    full_text = (region.get("full_resume_text") or "").strip()
    text = SYSTEM_TEMPLATE.format(
        region_type=region.get("region_type", ""),
        region_type_label=label,
        page=region.get("page", "?"),
        rect_summary=_rect_summary(region),
        region_paragraph_text=(region.get("paragraph_text") or "（未提供）")[:3000],
        full_resume_text=full_text[:6000] if full_text else "（未提供）",
        resume_global_regions=_global_regions_str(region.get("global_regions") or []),
    )
    try:
        await redis.setex(key, _SYSTEM_PROMPT_CACHE_TTL, text)
    except Exception:
        pass
    return text


def _truncate_and_summarize_history(history: list[dict]) -> list[dict]:
    """Mirror chat_advisor's helper — local copy so region messages don't
    inherit chat_advisor's leading underscore (and so we can tweak
    independently). Keep in lockstep with the section version to maintain
    consistent session semantics.
    """
    MAX_TURNS = 8
    if len(history) <= MAX_TURNS * 2:
        return history
    recent = history[-MAX_TURNS * 2:]
    older = history[: -MAX_TURNS * 2]
    user_pts, ai_pts = [], []
    for msg in older:
        content = (msg.get("content") or "").strip()
        if not content:
            continue
        if msg.get("role") == "user":
            user_pts.append(content[:80])
        else:
            ai_pts.append(content[:120])
    parts: list[str] = []
    if user_pts:
        parts.append("用户此前提问：" + "；".join(user_pts[:5]) + "。")
    if ai_pts:
        parts.append("AI 此前回复要点：" + "；".join(ai_pts[:3]) + "。")
    summary = (
        "【历史对话摘要】\n"
        + "\n".join(parts)
        + "\n\n以上是本次对话之前的交流要点，供你参考上下文。"
    )
    return [{"role": "assistant", "content": summary}] + recent


async def build_region_chat_messages(
    *,
    region: dict,
    history: list[dict],
    user_message: str,
) -> list:
    """Build LangChain messages for a region chat response."""
    system_text = await _build_system_message(region)
    messages: list = [SystemMessage(content=system_text)]
    history = _truncate_and_summarize_history(history)
    for msg in history:
        if msg.get("role") == "user":
            messages.append(HumanMessage(content=msg.get("content", "")))
        elif msg.get("role") == "assistant":
            messages.append(AIMessage(content=msg.get("content", "")))
    messages.append(HumanMessage(content=user_message))
    return messages


async def astream_region_chat_response(
    *,
    region: dict,
    history: list[dict],
    user_message: str,
):
    """Stream the LLM response as text deltas (async generator).

    Mirrors ``chat_advisor.astream_chat_response`` shape so chat_service
    can plug either into the same SSE emit loop.
    """
    llm = get_llm().bind(temperature=0.5, max_tokens=2048)
    messages = await build_region_chat_messages(
        region=region, history=history, user_message=user_message
    )
    async with llm_call_guard():
        async for chunk in llm.astream(messages):
            delta = getattr(chunk, "content", None)
            if delta:
                yield delta


async def suggest_region_follow_ups(
    *,
    region: dict,
    history_tail: list[dict],
    last_ai_message: str,
    user_message: str,
) -> dict:
    """Best-effort follow-up suggestion generator for region chat.

    Returns a dict with shape:
        {
            "questions": ["q1", "q2", ...],
            "offer_modification": bool,
            "modification_summary": "str",
        }

    Failures return an empty-state dict (empty questions, offer_modification=False).
    Backward-compatible: if the LLM returns a bare JSON array (old format),
    it's wrapped into {"questions": [...], "offer_modification": false}.
    """
    try:
        llm = get_llm().bind(temperature=0.7, max_tokens=400)
    except Exception:
        return _empty_followup()

    label = _REGION_TYPE_LABELS.get(region.get("region_type", ""), region.get("region_type_label", "区域"))
    context_parts = [
        f"[区域类型] {label}",
        f"[用户上一轮提问] {user_message[:300]}",
        f"[AI 上一轮回答截选] {last_ai_message[:800]}",
    ]
    # Include full resume text so the follow-up LLM can judge modification
    # intent with the same context the main advisor had.
    full_text = (region.get("full_resume_text") or "").strip()
    if full_text:
        context_parts.append(f"[完整简历内容参考]\n{full_text[:3000]}")
    if history_tail:
        turns = []
        for m in history_tail[-4:]:
            role = "用户" if m.get("role") == "user" else "AI"
            content = (m.get("content") or "")[:150]
            turns.append(f"{role}: {content}")
        context_parts.append("[近期对话]\n" + "\n".join(turns))

    user_prompt = "\n\n".join(context_parts)
    label_text = label
    sys_text = FOLLOWUP_SYSTEM_TEMPLATE.format(region_type_label=label_text)
    messages = [
        SystemMessage(content=sys_text),
        HumanMessage(content=user_prompt),
    ]

    try:
        async with llm_call_guard():
            response = await llm.ainvoke(messages)
        raw = getattr(response, "content", None) or str(response)
    except Exception:
        return _empty_followup()

    return _parse_followup_response(raw)


def _empty_followup() -> dict:
    """Return the empty-state follow-up (no questions, no modification offer)."""
    return {
        "questions": [],
        "offer_modification": False,
        "modification_summary": "",
    }


def _parse_followup_response(raw: str) -> dict:
    """Parse the follow-up LLM output into the new dict schema.

    Handles three formats the LLM may produce:
      1. New format: {"questions": [...], "offer_modification": bool, ...}
      2. Old format: ["q1", "q2", "q3"] (bare array — wrapped into new schema)
      3. Malformed: extraction fails → return empty-state

    Also strips markdown code fences (```json ... ```) if present.
    """
    import json
    import re

    # Strip markdown code fences if the LLM wrapped output in ```json ... ```
    fence_match = re.search(r"```(?:json)?\s*([\s\S]*?)\s*```", raw)
    text = fence_match.group(1) if fence_match else raw

    # Try to find a JSON object first (new format)
    obj_match = re.search(r"\{[\s\S]*\}", text)
    if obj_match:
        try:
            parsed = json.loads(obj_match.group(0))
            if isinstance(parsed, dict):
                questions = parsed.get("questions") or []
                if not isinstance(questions, list):
                    questions = []
                # Clean each question string
                clean_qs: list[str] = []
                for item in questions:
                    if isinstance(item, str):
                        t = item.strip().strip('"').strip("'")
                        if 4 <= len(t) <= 60:
                            clean_qs.append(t)
                        if len(clean_qs) >= 4:
                            break
                return {
                    "questions": clean_qs,
                    "offer_modification": bool(parsed.get("offer_modification", False)),
                    "modification_summary": str(parsed.get("modification_summary") or ""),
                }
        except Exception:
            pass

    # Fall back to old format: bare JSON array ["q1", "q2", ...]
    arr_match = re.search(r"\[[\s\S]*?\]", text)
    if arr_match:
        try:
            parsed = json.loads(arr_match.group(0))
            if isinstance(parsed, list):
                out: list[str] = []
                for item in parsed:
                    if isinstance(item, str):
                        t = item.strip().strip('"').strip("'")
                        if 4 <= len(t) <= 60:
                            out.append(t)
                        if len(out) >= 4:
                            break
                return {
                    "questions": out,
                    "offer_modification": False,
                    "modification_summary": "",
                }
        except Exception:
            pass

    return _empty_followup()


# ============================================================
# Preset questions — 个性化预设问题（基于历史对话）
# ============================================================

_PRESET_SYSTEM_TEMPLATE = """你是 FRESUME 简历助手，正在为用户准备一份"可以继续问"的预设问题列表。

【区域类型】{region_type_label}
【区域内容】
{region_paragraph_text}

【对话历史】（用户据此发问，预设问题应能"接住"上文）
{history_summary}

【任务】
生成 3 个用户接下来可能想问的中文短问题，要求：
1. 必须紧扣【对话历史】的最后几轮——尤其是最后一条 AI 回答提到的方向。
   如果 AI 回答提到了"量化数据不足"、"动词不够强"等，预设问题就应该顺着这些方向问。
2. 必须与该区域的【区域内容】相关，不能问区域里没有的东西。
3. 不能与历史中已问过的问题重复。
4. 每个问题不超过 25 字，像真人会问的口吻。
5. 不要剧透答案，只给方向。

严格输出 JSON 对象（不要 markdown 代码块、不要任何解释文字）：
{{"questions": ["问题1", "问题2", "问题3"]}}"""


def _empty_presets() -> list[str]:
    """Fallback preset questions when LLM fails — region-type-specific defaults."""
    return [
        "这段的亮点是什么？",
        "如何进一步优化？",
        "面试官会怎么追问？",
    ]


async def suggest_preset_questions(
    *,
    region: dict,
    history: list[dict],
) -> list[str]:
    """Generate personalized preset questions based on chat history.

    Called when:
      - User enters a region chat for the first time (history empty → defaults)
      - User switches back to a region chat (history non-empty → personalized)

    Returns 3 short Chinese questions. Falls back to region-type defaults
    on any LLM failure (best-effort, non-blocking UX).

    The result is cached by the caller (chat_service) in Redis under
    ``chat:presets:{chat_id}`` so re-opening a chat doesn't re-call the LLM
    within the TTL.
    """
    if not history:
        # No history → can't personalize. Return region-type defaults
        # so the caller can cache them too (avoids LLM call for first entry).
        return _empty_presets()

    try:
        llm = get_llm().bind(temperature=0.7, max_tokens=300)
    except Exception:
        return _empty_presets()

    label = _REGION_TYPE_LABELS.get(
        region.get("region_type", ""),
        region.get("region_type_label", "区域"),
    )

    # Build history summary (last 6 turns, truncated)
    turns: list[str] = []
    for m in history[-6:]:
        role = "用户" if m.get("role") == "user" else "AI"
        content = (m.get("content") or "").strip()
        if not content:
            continue
        # Keep each turn short so the prompt stays manageable
        turns.append(f"{role}: {content[:200]}")
    history_summary = "\n".join(turns) if turns else "（暂无历史）"

    region_text = (region.get("paragraph_text") or "")[:1500]
    if not region_text:
        region_text = "（区域内容未提供）"

    sys_text = _PRESET_SYSTEM_TEMPLATE.format(
        region_type_label=label,
        region_paragraph_text=region_text,
        history_summary=history_summary,
    )

    try:
        async with llm_call_guard():
            response = await llm.ainvoke([
                SystemMessage(content=sys_text),
                HumanMessage(content="请生成 3 个预设问题。"),
            ])
        raw = getattr(response, "content", None) or str(response)
    except Exception:
        return _empty_presets()

    # Reuse the JSON-array extraction logic from follow-up parsing
    import re
    fence_match = re.search(r"```(?:json)?\s*([\s\S]*?)\s*```", raw)
    text = fence_match.group(1) if fence_match else raw

    # Look for JSON object with questions array
    obj_match = re.search(r"\{[\s\S]*\}", text)
    if obj_match:
        try:
            import json as _json
            parsed = _json.loads(obj_match.group(0))
            if isinstance(parsed, dict):
                qs = parsed.get("questions") or []
                if isinstance(qs, list):
                    out: list[str] = []
                    for item in qs:
                        if isinstance(item, str):
                            t = item.strip().strip('"').strip("'")
                            if 4 <= len(t) <= 60:
                                out.append(t)
                            if len(out) >= 3:
                                break
                    if out:
                        return out
        except Exception:
            pass

    # Fall back to bare array
    arr_match = re.search(r"\[[\s\S]*?\]", text)
    if arr_match:
        try:
            import json as _json
            parsed = _json.loads(arr_match.group(0))
            if isinstance(parsed, list):
                out: list[str] = []
                for item in parsed:
                    if isinstance(item, str):
                        t = item.strip().strip('"').strip("'")
                        if 4 <= len(t) <= 60:
                            out.append(t)
                        if len(out) >= 3:
                            break
                if out:
                    return out
        except Exception:
            pass

    return _empty_presets()


def utcnow() -> datetime:
    """Consistent naive-UTC helper for archive timestamp."""
    return datetime.now(timezone.utc).replace(tzinfo=None)
