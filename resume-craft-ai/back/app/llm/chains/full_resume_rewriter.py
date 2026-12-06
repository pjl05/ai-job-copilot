"""Full resume rewriter chain — 岗位匹配新流程 §RESUME_GENERATE 阶段.

按 JD 全量重写简历：保留头部+教育（protected_indices），重写经历/项目/
技能/评价。复用 ``region_rewriter._parse_rewrite_json`` /
``_apply_space_truncation`` 和 ``docx_editor.apply_rewrite``（选择性改写
原 docx，保留格式与段落结构）。

与 ``region_rewriter`` 的差异：
- region_rewriter：单区域、多策略变体、用户在对比模态选择
- full_resume_rewriter：全简历、单版本、首版 1 个按需追加、保留个人信息

流式契约（"进度流"模式）：改写是结构化 JSON 输出，真 markdown 流式与
docx 内容脱节，所以本 generator 先 yield 进度文本(str)，最后 yield 结果
dict。调用方用 ``isinstance(item, str)`` 区分进度与结果：
  - str → SSE delta（进度提示，前端展示）
  - dict → {"summary": str, "rewrites": [{paragraph_index,new_text,reason}]}
"""
from __future__ import annotations

import math
import re
from difflib import SequenceMatcher
from typing import Any

from langchain_core.messages import HumanMessage, SystemMessage

from app.core.logging import get_logger
from app.llm.chains.region_rewriter import (
    _apply_space_truncation,
    _parse_rewrite_json,
)
from app.llm.circuit_breaker import llm_call_guard
from app.llm.providers import get_llm

log = get_logger("full_resume_rewriter")


_FULL_REWRITE_SYSTEM_TEMPLATE = """你是 FRESUME 简历撰写专家，正在基于候选人的真实经历和目标岗位 JD，**重新撰写**简历的每一段内容。

【候选人简历摘要】
{resume_summary}

【目标岗位 JD】
{jd_content}

【岗位匹配分析】
匹配分数：{match_score}/100
核心要求：{requirement_summary}

{knowledge_section}

【候选人简历段落】（按 paragraph_index 列出；标记 [保留] 的段落**不得修改**，不要出现在 rewrites 里）
{paragraph_list}

【核心定位 —— 重新撰写，不是改写】
你**不是在修改原文的措辞**，而是基于候选人的真实经历，按 JD 要求**重新撰写**每一段内容。
- 你可以完全重新组织信息结构、改变表述方式、重新排列要点顺序
- new_text 可以与原文完全不同，只要基于候选人的真实经历
- 你是在"按 JD 要求为候选人重新写一份简历"，而不是"在原简历上做修改"
- **如果 JD 岗位方向与候选人当前方向不同（如 AI→后端、前端→测试），你必须转换每一段的表述角度，让简历看起来就是为这个岗位写的，而不是"改了几个词"**

【任务】
按目标岗位 JD，对所有**未标记 [保留]** 的段落进行**重新撰写**。你**必须**输出 JSON，不要任何解释或 markdown 代码块。

输出格式（严格遵守）：
{{
  "summary": "一句话总结这版改了什么（不超过 30 字）",
  "rewrites": [
    {{
      "paragraph_index": 0,
      "new_text": "重新撰写后的段落文本",
      "reason": "为什么这样写（不超过 20 字）",
      "knowledge_sources": ["KB-1", "KB-3"]
    }}
  ]
}}

**knowledge_sources 字段说明**：
- 列出你撰写该段时参考的 KB 项索引（来自上方【候选人知识库根基信息】中的 [KB-N] 标记）。
- 如果该段未引用任何 KB 项（仅基于原简历段落），输出空列表 []。
- 索引必须严格匹配上方 KB 项的 [KB-N] 标记，不要编造不存在的索引。

【撰写原则 —— 严格执行】
1. **按 JD 维度重新组织信息**：不是把"负责"换成"主导"就够了。要按 JD 的维度重新切分段落内容：
   - 经历段落：把平铺直叙的编号列表改成带标签的要点（如"API 自动化测试：..."、"性能测试：..."），每个要点对应 JD 的一项任职要求
   - 技能段落：按 JD 优先级重新分组（如"测试框架与工具 / 编程语言 / CI 与工具链 / 数据库 / 测试方法论"），JD 最看重的技能前置
   - 概述段落：完全重写，开篇即点明与岗位的匹配度，突出 JD 核心关键词
2. **JD 深度对齐**：逐条对照 JD 任职要求，把简历表述换成 JD 原文术语：
   - JD 要求"TestNG/JUnit"，简历有 Java 测试经验就显式写"使用 TestNG/JUnit 编写单元测试"
   - JD 要求"BDD/Cucumber"，简历有测试流程经验就体现 BDD 流程
   - JD 要求"REST API 测试"，简历有接口经验就显式写"REST API 自动化测试"
   - JD 强调的技能/经验要在每段经历描述中**前置**
3. **补充 JD 相关内容**：如果 JD 要求某项技能/工具/方法论，而简历有相关经验但未体现，应主动补充（在 reason 里标注"基于现有经验补充"）。例如 JD 要求"缺陷追踪"，简历有项目迭代经验就补充"使用 JIRA 记录与追踪缺陷"。
4. **量化强化**：每段经历/项目段落都必须有至少一个量化数据。把"提升效率"改成"效率提升 90%"、"处理大量数据"改成"日均处理 10w+ 请求"——即使用户没给数字，也按合理推断给出区间值（在 reason 里标注"建议核实"）。
5. **强动词替代弱动词**：把"负责/参与/完成/实现"换成"主导/架构/落地/重构/驱动"等能体现主动性与贡献度的动词。
6. **删冗余**：去掉"主要/相关/等/方面"等稀释信息密度的词，追求高信息密度。

【撰写强度要求 —— 严格执行】
	每段预算为原文字数的 1.15 倍，空间有限，但不代表只能做词汇替换。
	**大幅改写的关键是「换角度、换结构」，不是「加字数」。**

	**🚨 禁止事项（违反将导致简历被退回重写）：**
	- **禁止 reason 中出现「保留」二字**：你的 reason 里不能有"保留原文"、"保留关键信息"、"保留技术细节"、"保留标题"等任何以"保留"开头的理由。你是在重写，不是保留。
	- **禁止照抄原文**：new_text 与原文相似度超过 40% 的段落将被视为不合格。
	- **禁止只改格式不加内容**：如果原文是"AI改写引擎：LangChain设计..."，改成"**AI改写引擎**：LangChain 设计..."（只加了粗体标记）不算改写，必须重新组织表述。
	- **禁止改变标点符号就交差**：把逗号改成顿号、加空格、换行不是改写。

	**改写示例（原文 82 字 → 改写后 88 字，1.07x，但内容角度完全不同）：**

原文（AI 应用开发方向）：
"个人优势：AI应用开发方向，有10+个人作品落地经验，专注AI Agent工程化落地。实践LangGraph多Agent协作编排、RAG混合检索、Prompt Engineering。BidAgent智能标书生成系统（已开源）与NewsAgent内容聚合流水线均基于LangChain/LangGraph构建。FRESUME累计80万+浏览。擅长借助工具（Claude Code/Codex）高效完成前后端开发。"

改写后（后端开发方向，88 字）：
"**个人优势：**后端开发方向，具备全栈项目落地能力，熟悉 Java 及 Spring 生态。实践 LangGraph 多 Agent 协作编排、RAG 混合检索、Prompt Engineering，主导 FRESUME（80 万+ 浏览）与 BidAgent（已开源）后端架构设计与开发。擅长借助 Claude Code/Codex 高效完成前后端协作。"

**改写要点分析：**
- "AI应用开发方向"→"后端开发方向"：角度完全转向 JD
- "专注AI Agent工程化落地"→"熟悉 Java 及 Spring 生态"：用 JD 关键词替换原文关键词
- "均基于LangChain/LangGraph构建"→"后端架构设计与开发"：换表述角度（从"用了什么技术"到"做了什么工作"）
- 字数 82→88，仅增加 7%，但信息角度、关键词、表述方式都大幅改变

**改写要求：**
- **每段重新撰写后至少改变 60% 的文字表述**，重新组织句子结构、改变语序、换用不同表述。**严禁照抄原文**。
- **换角度比加字数重要**：你是从"AI 方向"改到"后端方向"，不是用更华丽的辞藻重写同一件事。
- **必须覆盖所有未标记 [保留] 的段落**，一个都不能遗漏。

【输出规则】
1. **只输出未标记 [保留] 段落的重新撰写**；标记 [保留] 的段落不要出现在 rewrites 里（它们保持原样）。
2. **new_text 只能是段落的纯文本内容，绝对不要包含任何前缀标记**：
   - 不要写 "段落 0"、"段落 1" 这种文字
   - 不要写 "[段落 0]"、"【段落 0】"、"[p 0]" 等任何形式的索引标记
   - 索引通过 paragraph_index 字段表达，不要写进 new_text
3. **加粗规则**（用 **文字** 包裹，不要使用 # heading 或 - list 等 markdown 语法）：
   
   **原文中的加粗信息**：原文段落中已用 ** 标记了原来加粗的部分（如 **AI改写引擎**：...），这些是原文的排版线索。改写后应合理保留加粗——原文加粗的小标题/分类标签，改写后对应位置的同类内容也应加粗。
   
   **应该加粗的场景**：
   - 段落小标题/分类标签（如 "**后端开发：**"、"**性能优化：**"）。
     注意：小标题指的是段落内部按职责/模块划分的短标签（通常 ≤8 字，后跟冒号或换行），不是整个段落。
   - JD 核心关键词**首次出现**时可加粗，但同一段落内同一词只加粗一次。
   
   **不应加粗的场景**：
   - URL 链接（如 https://example.com）——永远不要加粗，保持纯文本。
   - 技术栈罗列中的普通技术名词（如 "Python、Go、FastAPI"）——罗列时不要逐个加粗。
   - 正文叙述部分——不要整段或大段加粗。
   
   **加粗原则**：加粗的目的是帮助读者快速扫描简历结构，不是强调每一个技术名词。每段加粗内容不超过该段总字数的 15%。如原文没有加粗，改写后通常也不需要加粗，除非 JD 要求突出某个关键词。
4. 如果某段需要拆分为多行，让 new_text 含换行符 \\n
5. 【空间约束 —— 硬限制】每个段落标注了"原文 N 字，撰写后须 ≤ M 字"（M = N × 1.15，最少 N+1 字）。
   你输出的 new_text 字数【必须】≤ 该段标注的字数上限 M。超出的文字在预览中
   会被矩形裁掉，用户看不到。**1.15x 预算足够你大幅度换角度改写，只是不能大量增加新内容。**
6. **必须覆盖所有未标记 [保留] 的段落，不要遗漏。**
7. **reason 字段规则**：reason 必须描述**做了什么改写**（如"转向后端方向，突出 Java 经验"、"按 JD 重组为后端要点"、"将 AI 项目重写为后端架构描述"），**严禁出现「保留」二字**。
8. 只输出 JSON 对象，不要任何前后缀文字、不要 markdown 代码块。
"""


def _extract_completed_paragraphs(raw: str) -> list[dict[str, Any]]:
    """从 LLM 流式输出的部分 JSON 中提取已完成的段落对象。

    LLM 输出 JSON 格式：``{"summary": "...", "rewrites": [{...}, ...]}``。
    流式输出时，已闭合的段落对象（``{...}``）可以安全提取，用于实时
    流式预览：LLM 还在输出时就把已完成的段落推给前端，实现打字机效果。

    匹配 ``\\{([^{}]*)\\}`` 只抓不嵌套花括号的对象，避免误匹配外层 JSON。
    每个对象必须同时含 ``paragraph_index`` 和 ``new_text`` 才算有效段落。
    """
    results: list[dict[str, Any]] = []
    for obj_match in re.finditer(r"\{([^{}]*)\}", raw):
        obj_str = obj_match.group(1)
        idx_match = re.search(r'"paragraph_index"\s*:\s*(\d+)', obj_str)
        text_match = re.search(r'"new_text"\s*:\s*"((?:[^"\\]|\\.)*)"', obj_str)
        if idx_match and text_match:
            idx = int(idx_match.group(1))
            new_text = text_match.group(1)
            # 反转义 JSON 字符串常见转义
            new_text = (
                new_text.replace('\\"', '"')
                .replace("\\\\", "\\")
                .replace("\\n", "\n")
                .replace("\\t", "\t")
            )
            results.append({"paragraph_index": idx, "new_text": new_text})
    return results


async def astream_full_resume_rewrite(
    *,
    resume_summary: str,
    jd_content: str,
    match_score: int,
    requirement_summary: str | None,
    paragraphs: list[dict[str, Any]],
    protected_indices: set[int],
    knowledge_context: str = "",
):
    """流式生成全量简历重写。

    yield 顺序：进度文本(str) × N → 最终结果(dict)。
    调用方用 ``isinstance(item, str)`` 区分进度与结果。
    结果 dict 形如 ``{"summary": str, "rewrites": [{paragraph_index,new_text,reason,knowledge_sources}]}``。

    Args:
        paragraphs: 来自 ``_extract_paragraphs`` 的段落列表，每项含
            ``index`` / ``text``。protected_indices 中的段落保持原样。
        protected_indices: 头部+教育段落的索引集合（由 section category
            fuzzy 匹配得到），prompt 标记 [保留] 且后端兜底过滤。
        knowledge_context: 候选人知识库文本（带 [KB-N] 索引前缀，由
            ``build_knowledge_context_with_indices`` 生成）。LLM 输出
            rewrite 时返回 knowledge_sources: ["KB-1", "KB-3"] 标注引用，
            供前端三层溯源对比 modal 中栏展示。空字符串时不注入 KB 段。
    """
    # ====== 去重：相同文本的段落只保留 canonical（第一个出现），减少 LLM 冗余处理 ======
    # 去重后的 canonical 段落列表，以及 canonical → 所有重复 index 的映射
    text_to_canonical: dict[str, int] = {}
    duplicate_map: dict[int, list[int]] = {}  # canonical_index → [all indices sharing same text]
    canonical_paragraphs: list[dict[str, Any]] = []

    for p in paragraphs:
        idx = p["index"]
        text = p["text"]
        if text in text_to_canonical:
            canonical_idx = text_to_canonical[text]
            duplicate_map[canonical_idx].append(idx)
        else:
            text_to_canonical[text] = idx
            duplicate_map[idx] = [idx]
            canonical_paragraphs.append(p)

    # 重新计算 canonical 的 protected_indices
    canonical_protected: set[int] = set()
    for p in canonical_paragraphs:
        if p["index"] in protected_indices:
            canonical_protected.add(p["index"])

    dedup_ratio = f"{len(canonical_paragraphs)}/{len(paragraphs)}"
    if len(canonical_paragraphs) < len(paragraphs):
        log.info(
            "full_rewrite_dedup",
            original_count=len(paragraphs),
            canonical_count=len(canonical_paragraphs),
            dedup_ratio=dedup_ratio,
        )
    # ====== END 去重 ======

    # 构造 paragraph_list + original_char_counts
    paragraph_list_lines: list[str] = []
    original_char_counts: dict[int, int] = {}
    rewritable_indices: list[int] = []
    for p in canonical_paragraphs:
        idx = p["index"]
        text = p["text"]
        # Use annotated_text (with **bold** markers) so the LLM can see the
        # original bold pattern and replicate it in the rewrite.
        annotated = p.get("annotated_text", text)
        orig_len = len(text)
        budget = max(orig_len + 1, math.ceil(orig_len * 1.15))
        original_char_counts[idx] = orig_len
        if idx in canonical_protected:
            paragraph_list_lines.append(
                f"paragraph_index={idx} [保留] 原文 {orig_len} 字：\n{text}"
            )
        else:
            rewritable_indices.append(idx)
            paragraph_list_lines.append(
                f"paragraph_index={idx} 原文 {orig_len} 字，改写后须 ≤ {budget} 字：\n{annotated}"
            )
    paragraph_list = "\n\n".join(paragraph_list_lines)

    # ====== DEBUG: 记录发送给 LLM 的段落信息 ======
    log.info(
        "full_rewrite_paragraphs_input",
        total_paragraphs=len(canonical_paragraphs),
        protected_count=len(canonical_protected),
        protected_indices=sorted(canonical_protected),
        rewritable_count=len(rewritable_indices),
        rewritable_indices=sorted(rewritable_indices),
        dedup_ratio=dedup_ratio,
    )
    for p in canonical_paragraphs:
        idx = p["index"]
        if idx in canonical_protected:
            continue
        orig = p["text"]
        annotated = p.get("annotated_text", orig)
        budget = original_char_counts.get(idx, 0)
        budget_max = max(budget + 1, math.ceil(budget * 1.15))
        log.info(
            "full_rewrite_paragraph_detail",
            index=idx,
            orig_len=len(orig),
            budget=budget_max,
            orig_text=orig[:200],
            annotated_text=annotated[:200],
        )
    # ====== END DEBUG ======

    # 知识库段：有 KB 时注入【候选人知识库根基信息】+ [KB-N] 索引；
    # 无 KB 时注入空段（保持模板格式正确，不让 LLM 看到 KB 字段）。
    if knowledge_context and knowledge_context.strip():
        knowledge_section = (
            "【候选人知识库根基信息】\n"
            "（每项前缀 [KB-N] 为索引标识，撰写段落时请在 knowledge_sources "
            "字段中标注你引用了哪些 KB 项）\n"
            f"{knowledge_context}"
        )
    else:
        knowledge_section = "（候选人未提供知识库根基信息）"

    system_text = _FULL_REWRITE_SYSTEM_TEMPLATE.format(
        resume_summary=resume_summary,
        jd_content=(jd_content or "")[:5000],
        match_score=match_score,
        requirement_summary=(requirement_summary or "（无）")[:1000],
        knowledge_section=knowledge_section,
        paragraph_list=paragraph_list,
    )
    messages = [
        SystemMessage(content=system_text),
        HumanMessage(content="请开始重写所有未标记 [保留] 的段落。"),
    ]

    yield "正在分析岗位核心要求…"
    yield "正在匹配简历经历与岗位关键词…"

    llm = get_llm().bind(temperature=0.7, max_tokens=8192)
    yield "正在重写经历与项目段落…"
    # 流式接收 LLM token，实时提取已完成的段落推给前端（打字机预览效果）。
    # providers.py 已全局 disable thinking，但 deepseek-v4-flash 服务端仍偶发
    # 返回空 content（已知 bug），故加一次重试兜底。
    raw = ""
    yielded_indices: set[int] = set()
    for attempt in range(2):
        async with llm_call_guard():
            async for chunk in llm.astream(messages):
                delta = getattr(chunk, "content", None) or ""
                if not delta:
                    continue
                raw += delta
                # 实时提取已完成的段落（LLM 还在输出时就把已闭合的段落对象
                # 推给前端，让左侧预览区逐段逐字渲染，打字机效果）
                for para in _extract_completed_paragraphs(raw):
                    idx = para["paragraph_index"]
                    if idx not in yielded_indices and idx not in canonical_protected:
                        yielded_indices.add(idx)
                        yield para
        if raw.strip():
            break
        log.warning(
            "full_rewrite_empty_content_retry",
            attempt=attempt + 1,
        )

    # ====== DEBUG: 记录 LLM 原始输出 ======
    log.info(
        "full_rewrite_llm_raw_output",
        raw_length=len(raw),
        raw_preview=raw[:500],
        raw_full=raw,
    )
    # ====== END DEBUG ======

    yield "正在校验字数与格式…"
    parsed = _parse_rewrite_json(raw)
    if parsed is None:
        log.error("full_rewrite_parse_failed", raw_preview=raw[:300])
        raise RuntimeError("AI 改写结果解析失败，请重试")

    rewrites = [r.model_dump() for r in parsed.rewrites]
    # 兜底过滤：移除 canonical protected 段落（prompt 已要求不输出，但 LLM 可能不听）
    rewrites = [r for r in rewrites if r["paragraph_index"] not in canonical_protected]
    # 过滤非法 index（LLM 幻觉），只允许 canonical 段落
    canonical_valid_set = {p["index"] for p in canonical_paragraphs}
    rewrites = [r for r in rewrites if r["paragraph_index"] in canonical_valid_set]

    # ====== 展开：将 canonical 改写结果复制到所有重复 index ======
    expanded_rewrites: list[dict[str, Any]] = []
    for rw in rewrites:
        canonical_idx = rw["paragraph_index"]
        for dup_idx in duplicate_map.get(canonical_idx, [canonical_idx]):
            expanded_rewrites.append({
                "paragraph_index": dup_idx,
                "new_text": rw["new_text"],
                "reason": rw.get("reason", ""),
            })
    rewrites = expanded_rewrites
    log.info(
        "full_rewrite_expand",
        canonical_count=len(parsed.rewrites),
        expanded_count=len(rewrites),
    )
    # ====== END 展开 ======

    # ====== DEBUG: 记录每段改写的前后对比 ======
    # Build a lookup: paragraph_index → original text (use original paragraphs for full coverage)
    orig_text_map: dict[int, str] = {p["index"]: p["text"] for p in paragraphs}
    for rw in rewrites:
        idx = rw["paragraph_index"]
        orig = orig_text_map.get(idx, "")
        new_text = rw.get("new_text", "")
        similarity = SequenceMatcher(None, orig, new_text).ratio()
        log.info(
            "full_rewrite_paragraph_diff",
            index=idx,
            reason=rw.get("reason", ""),
            orig_len=len(orig),
            new_len=len(new_text),
            budget=original_char_counts.get(text_to_canonical.get(orig, idx), 0),
            similarity=round(similarity, 3),
            change_pct=round((1 - similarity) * 100, 1),
            orig_text=orig[:300],
            new_text=new_text[:300],
        )
    # ====== END DEBUG ======

    # 覆盖率校验：检查是否覆盖了所有可改 canonical 段落
    canonical_returned = {r.paragraph_index for r in parsed.rewrites if r.paragraph_index in canonical_valid_set}
    missing_indices = set(rewritable_indices) - canonical_returned
    if missing_indices:
        log.warning(
            "full_rewrite_coverage_incomplete",
            total_rewritable=len(rewritable_indices),
            returned=len(canonical_returned),
            missing_count=len(missing_indices),
            missing_sample=sorted(missing_indices)[:10],
        )

    # 字数截断（复用 region_rewriter 的空间约束兜底）
    # 扩展 original_char_counts 到所有重复 index（duplicates 共享 canonical 的 budget）
    for canonical_idx, dup_indices in duplicate_map.items():
        canonical_budget = original_char_counts.get(canonical_idx, 0)
        for dup_idx in dup_indices:
            if dup_idx != canonical_idx:
                original_char_counts[dup_idx] = canonical_budget
    _apply_space_truncation(rewrites, original_char_counts)

    if not rewrites:
        raise RuntimeError("AI 未能生成任何改写内容，请重试")

    yield f"改写完成，共重写 {len(rewrites)} 个段落。"

    # 最后 yield 结果 dict（调用方用 isinstance 区分）
    yield {"summary": parsed.summary, "rewrites": rewrites}
