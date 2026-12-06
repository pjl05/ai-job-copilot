"""JD-aware region rewriter — matching-mode specific wrapper over region_rewriter.

This module powers the REFACTORING of ``RESUME_GENERATE`` phase from the
monolithic ``full_resume_rewriter`` to a region-driven, JD-aligned rewrite.

Key differences from the base ``region_rewriter`` (analysis-mode):
  1. Injects **Job Description (JD) context** — every region rewrite must be
     aligned to the job requirements / tech stack / wording in the JD.
  2. **Per-region-type dedicated strategies** — work experience has a very
     different JD-alignment playbook than skills or self-evaluation.
     (4 types: work / project / skills / summary)
  3. **Global context injection** — a short summary of the candidate's other
     regions + JD match analysis so the LLM doesn't duplicate content across
     regions (avoids repeating the same keyword in every single section).
  4. **Streaming** — ``astream_jd_region_rewrite`` yields str (progress text)
     or dict (completed paragraph delta) mid-generation, matching the SSE
     pipeline expected by ``job_matching_pipeline.py``.
  5. **Extensible** — same call signature works for later iteration modes
     (preset-driven / supplement / free-chat) by passing optional
     ``variant_strategy`` / ``supplement_context`` kwargs.

Reuses (CRITICAL for correctness):
  - ``region_rewriter.RewriteItem`` / ``RewriteResult`` output schema
  - ``region_rewriter._parse_rewrite_json`` robust JSON extraction
  - ``region_rewriter._filter_valid_indices`` LLM hallucination guard
  - ``region_rewriter._apply_space_truncation`` space-budget hard-truncation
  - Same index space as ``_extract_paragraphs`` / ``docx_editor.apply_rewrite``

Output schema is intentionally compatible with existing code — every rewrite
produces ``{paragraph_index, new_text, reason}`` consumable by the docx
builder pipeline and ``section_comparisons`` renderer without changes.
"""
from __future__ import annotations

import json
import math
import re
from typing import Any, AsyncGenerator

from langchain_core.messages import HumanMessage, SystemMessage

from app.core.logging import get_logger
from app.llm.circuit_breaker import llm_call_guard
from app.llm.providers import get_llm
from app.llm.chains.region_rewriter import (  # direct reuse — same semantics
    RewriteItem,
    RewriteResult,
    _parse_rewrite_json,
    _filter_valid_indices,
    _apply_space_truncation,
    strip_bold_markers,
    visible_len,
)

log = get_logger("jd_region_rewriter")


# ============================================================
# Constants
# ============================================================

# LLM model params — deepseek-chat (V3) for resume rewrite tasks.
# Per project memory: deepseek-chat has stronger reasoning and creativity
# than deepseek-v4-flash. Temperature raised to 0.9 (from 0.7) because
# JD-aligned rewriting demands AGGRESSIVE restructuring — conservative
# temperature led deepseek to preserve near-identical wording for 60%+
# of work/project paragraphs (see log: work avg_change_ratio=0.089,
# project 0.232, 100%/73% FAIL rate). Higher temperature unlocks the
# "换角度重构 / 语序重排 / JD术语大规模注入" behavior we need.
_LLM_TEMPERATURE = 0.9
_LLM_MAX_TOKENS = 4096
_LLM_TIMEOUT = 120  # seconds

# Target rewrite types — these are the region types we actually rewrite.
# {personal, education, awards, other} are left untouched (equivalent to
# the "protected indices" concept in the old monolithic rewriter but with
# 100% accurate semantics because types come from user-boxed regions).
TARGET_REWRITE_TYPES = frozenset({"work", "project", "skills", "summary"})

REGION_TYPE_LABELS: dict[str, str] = {
    "work": "工作经历",
    "project": "项目经历",
    "skills": "专业技能",
    "summary": "自我评价",
    "personal": "个人信息",
    "education": "教育背景",
    "awards": "荣誉奖项",
    "other": "其他",
}

# Per-region-type char budget multipliers.
#
# ⚠️ HISTORICAL BUG FIX (log analysis, 2026-08-09):
#   The old values (work=1.15, project=1.15, skills=1.20, summary=1.00)
#   caused a CHAIN REACTION producing "no visible change":
#     ① Per-paragraph 1.15x cap gave LLM almost no headroom for
#       JD keyword injection + structural restructuring.
#     ② LLM still tried to rewrite aggressively → outputs longer than
#       budget → _apply_space_truncation HARD-CUT them from the RIGHT
#       (project: 9/15 truncated, skills: 2/4 truncated).
#     ③ Truncated versions were essentially the original sentence
#       with a chopped-off tail → char_change_ratio ≈ 0.0-0.2 →
#       100% NEAR_IDENTICAL for work, 73% for project.
#
#   Remedy (this change):
#     - Increase multipliers substantially (1.25→1.45) so LLM has ROOM
#       to actually rewrite before hitting the budget wall.
#     - Introduce REGION-SCALE POOL BUDGET (see below) so short
#       paragraphs' unused space can subsidize long ones.
#
# Per-type rationale:
#   - work     1.35x : 4-6 paragraphs, needs JD structure labels +
#                      quantified result expansion. 1.15 was only
#                      ~8 extra chars for a 50-char bullet — impossible.
#   - project  1.45x : 15 short bullet paragraphs (30-60 chars each).
#                      1.15x = ~4-7 extra chars/bullet (useless). 1.45x
#                      gives each bullet ~10-25 extra chars to actually
#                      restructure into "JD dimension: action + result".
#                      This was the MOST SEVERELY truncated region
#                      (9/15 = 60% truncated in the log).
#   - skills   1.40x : Skills need full re-grouping, JD-skill reordering,
#                      bolding and cross-region supplementation inference.
#                      Old 1.20x still produced 2/4 truncated.
#   - summary  1.10x : Old 1.00x actually did OK (0.907 change_ratio),
#                      but 1.10x gives a small safety margin so a
#                      slightly-longer rewrite isn't clipped mid-sentence.
_CHAR_BUDGET_MULTIPLIER: dict[str, float] = {
    "work": 1.35,
    "project": 1.45,
    "skills": 1.40,
    "summary": 1.10,
}

# Per-region-type POOL-BUDGET multiplier (on TOP of the per-paragraph
# multiplier). This creates a REGION-SCALE slack buffer: paragraphs
# that are rewritten SHORTER than their per-paragraph cap release
# chars into the pool; paragraphs that need MORE than their per-paragraph
# cap can borrow from the pool — as long as the REGION TOTAL stays
# within pool_budget. This eliminates the "paragraph 27 used 9 chars
# over its 1.15x cap and got hard-cut even though the 14 other
# paragraphs had 100+ unused chars" pathology seen in the log.
_POOL_BUDGET_MULTIPLIER: dict[str, float] = {
    "work": 1.05,
    "project": 1.05,
    "skills": 1.05,
    "summary": 1.03,
}

# When a single paragraph exceeds its per-paragraph cap, we allow it
# to OVERSHOOT by this factor IF the regional pool has budget left.
# Without an overshoot cap, one pathological paragraph could eat the
# entire pool and leave nothing for others.
_SINGLE_PARAGRAPH_OVERSHOOT_FACTOR: float = 1.20


# ============================================================
# Change-strength diagnostics (rewrite-vs-original similarity)
# ============================================================
#
# We need an objective way to measure "was the rewrite actually a
# substantial change or a superficial no-op?" Deepseek often returns
# near-identical text when the prompt is too vague about the
# "magnitude of change" requirement.
#
# Metric choices (deliberately simple, no numpy / sklearn dep):
#   * `_char_change_ratio` — character-level Jaccard-like dissimilarity
#     (1 - |intersection| / |union|) of character bigram multisets.
#     Fast, language-agnostic, and correlates well with human
#     perception of "this reads like the same sentence vs different".
#   * `_word_overlap_ratio` — token overlap for the 2+ char Chinese
#     words (split naively by punctuation / whitespace + length filter).
#     Useful for skills lists where char-level is noisy but adding /
#     removing a whole keyword is the signal.
#
# Interpreting scores (0 → 1):
#   0.00 — 0.30  : NEAR IDENTICAL. Human sees "basically the same sentence,
#                   a couple words swapped". FAILS our "obvious change" bar.
#   0.30 — 0.55  : LIGHT REWRITE. Structure preserved but wording changed.
#                   Borderline acceptable.
#   0.55 — 0.85  : SUBSTANTIAL REWRITE. Structure or angle clearly changed,
#                   JD keywords visibly injected. PASS.
#   0.85 — 1.00  : NEAR TOTAL REWRITE. Completely rephrased (rare).
#
# These scores are logged for DIAGNOSTIC USE ONLY — we do NOT reject
# or re-ask the LLM automatically based on them. That would double
# latency and risk infinite loops. Instead we surface a clear warning
# so developers / the UI can show the user "this change was small,
# try asking more explicitly for a different angle".


def _bigrams(text: str) -> dict[str, int]:
    """Character bigram multiset counts.

    Chinese-friendly: we operate on raw Unicode code points as
    characters, so each Chinese char contributes (c[i], c[i+1]) pairs.
    For English the same logic works naturally ("hello" → "he","el","ll","lo").
    Returns a dict {bigram: occurrence_count}.
    """
    cleaned = re.sub(r"\s+", "", text or "")
    n = len(cleaned)
    out: dict[str, int] = {}
    if n < 2:
        return out
    for i in range(n - 1):
        bg = cleaned[i:i + 2]
        out[bg] = out.get(bg, 0) + 1
    return out


def _char_change_ratio(a: str, b: str) -> float:
    """0 = identical, 1 = completely different (bigram Jaccard dissimilarity).

    Formally: 1 - (sum min(A_bigram, B_bigram) / sum max(A_bigram, B_bigram)).
    This is the well-known "multiset Jaccard index" a.k.a. the
    count-weighted Sørensen-Dice variant on bigrams. Robust to
    reordering within a sentence, which matches human intuition of
    "same meaning regardless of clause order".
    """
    if not a and not b:
        return 0.0
    if not a or not b:
        return 1.0
    a = a.strip()
    b = b.strip()
    if a == b:
        return 0.0
    bgA = _bigrams(a)
    bgB = _bigrams(b)
    keys = set(bgA.keys()) | set(bgB.keys())
    if not keys:
        return 0.0
    inter = 0
    uni = 0
    for k in keys:
        ca = bgA.get(k, 0)
        cb = bgB.get(k, 0)
        inter += min(ca, cb)
        uni += max(ca, cb)
    if uni == 0:
        return 0.0
    return 1.0 - (inter / uni)


def _change_bucket(score: float) -> str:
    """Human-readable label for _char_change_ratio."""
    if score < 0.30:
        return "NEAR_IDENTICAL(<0.30)·FAIL"
    if score < 0.55:
        return "LIGHT(0.30-0.55)·BORDERLINE"
    if score < 0.85:
        return "SUBSTANTIAL(0.55-0.85)·PASS"
    return "TOTAL(>0.85)·EXCELLENT"


# ============================================================
# Per-region-type JD-aligned Prompt strategies
# ============================================================
#
# Design notes:
#   * Each strategy block is injected as a separate section into the
#     system prompt. This lets us tune one type's behaviour without
#     touching the others.
#   * All strategies share the same "hard output rules" block (JSON schema,
#     index validity, space budget, bold rules) defined in the shared
#     base template below.
#   * We keep strategy text in NATURAL Chinese — direct imperative tone
#     works better with deepseek-chat than vague/abstract guidance.
#
# ------------------------------------------------------------------

_JD_WORK_STRATEGY = """【工作经历 — JD 适配改写策略】
1. **按 JD 任职要求逐条对齐结构**：
   先通读 JD 列出的 3-5 条核心任职要求，把原文平铺直叙的经历改写为
   "JD 维度标签：具体手段 + 量化成果" 的分段结构。例如 JD 要求
   "熟悉自动化测试框架" → 该段改写为 "自动化测试：基于 Pytest+Allure
   搭建接口自动化框架，覆盖核心链路 80+ 用例，回归测试周期从 2 天 → 4h"。
2. **替换为 JD 原文术语**：
   原文写 "做接口测试" 但 JD 写 "API Testing / Postman / TestNG" →
   直接把表述换成 JD 术语。技术栈名称必须与 JD 完全一致（大小写、品牌名）。
3. **JD 最看重的经验前置**：
   如果某段经历最匹配 JD 第一条，优先展开这条；次要经验压缩到同段后半。
4. **强制量化强化**：
   每段经历至少一个具体数字（覆盖率、耗时压缩比例、QPS、用户数、bug 数、
   节省人力等），原文模糊的按合理区间推断（如"处理大量数据"→"日均处理 10w+
   请求"），并在 reason 中标注"量化推断"。
5. **强动词替换**：
   "负责/参与/完成" → "主导/架构/落地/重构/驱动/攻坚"。"""

_JD_PROJECT_STRATEGY = """【项目经历 — JD 适配改写策略】
1. **筛选最相关的技术亮点，弱化无关内容**：
   如果某项目使用的技术栈是 JD 的核心要求，优先展开；与 JD 无关的
   技术细节（如 JD 要求后端却展开了前端 UI 实现）压缩或简化。
2. **STAR 法则重构，突出 JD 关键词**：
   Situation（业务背景，贴合 JD 场景）→ Task（任务目标，用 JD 术语表述）
   → Action（行动，核心是 JD 要求的技术栈 / 方法论）→ Result（量化成果）。
3. **改写角度，替换 JD 语境**：
   原文"实现了 XX 模块" → "采用 JD 要求的 [技术栈] 落地 XX 模块，解决了
   [业务痛点]，实现 [量化收益]"。让项目读起来就是对方正在招的人做的。
4. **技术栈标注优先用 JD 术语**：
   原文写 "关系型数据库" 但 JD 写 "MySQL 8.0 / InnoDB" → 直接写 JD 表述。
5. **控制项目数量**：如果区域内包含多个项目，优先把 JD 最匹配的 2 个
   展开写，其余项目精炼为一句话（保留不展开）。"""

_JD_SKILLS_STRATEGY = """【专业技能 — JD 适配改写策略】
1. **按 JD 优先级重分组并重排序**：
   先读 JD 的技能要求（通常有分组：编程语言 / 框架 / 中间件 / 数据库等），
   按 JD 的分组方式和顺序重排你的技能列表。JD 没提到的技能分组放最后。
2. **JD 核心技能前置并加粗（首次出现）**：
   JD 排在最前的 3-5 个核心技能，放在每组的最前面，首次出现的关键词
   用 ** 包裹加粗（例如 **Java 8+**，详见共享输出规则 11）。
3. **主动补充简历有但没写的 JD 相关技能**：
   如果你在其他区域（工作/项目）看到候选人实际用过某个 JD 核心技能
   但技能列表没写，可以主动补充（并在 reason 中标注"基于经历补充"）。
4. **删除与 JD 完全无关的冷门技能**：
   如 JD 招后端测试却写了"熟练使用 Photoshop" → 移除。
5. **技能分组标签与 JD 对齐**：
   JD 写 "质量保障体系" 就不要用"测试方法"；JD 写 "CI/CD 工具链"
   就不要用"部署工具"——分组标题必须与 JD 用词一致。
6. **允许稍多扩容**：本区域允许 1.20x 字数，但不要出现冗余描述
   （每个技能标签保持短语，不要写长句）。"""

_JD_SUMMARY_STRATEGY = """【自我评价 — JD 适配改写策略】
1. **完全重写，首句点明匹配度**：
   第一句直接把候选人的核心身份与 JD 岗位绑定。例如"3 年后端开发经验，
   精通 Java/Spring 生态，与岗位技术栈和业务要求高度契合"。
2. **突出 2-3 个与 JD 最相关的核心竞争力**：
   从工作/项目经历中提炼与 JD 最匹配的亮点（如"主导过 2 个百万级 DAU
   后端服务架构设计，具备完整的自动化测试落地经验"）。
3. **全文替换为 JD 关键词语境**：
   原文"熟悉人工智能"但 JD 招后端测试 → 整个语境转向测试/质量保障/
   后端工程方向，不要出现与 JD 无关的行业术语。
4. **精炼有力，2-3 句收尾**：
   不要写鸡汤（"学习能力强、认真负责"），用事实说话。最后一句可点出
   与企业文化 / JD 软性要求的契合。
5. **严格不扩容**：字数与原文持平（1.00x 预算），靠换角度、删废话
   腾出空间，不要靠加字数。"""

# Generic fallback strategy if region_type is none of the 4 target types.
# Should almost never trigger since orchestrator filters TARGET_REWRITE_TYPES.
_JD_GENERIC_STRATEGY = """【通用 — JD 适配改写策略】
在不改变该区域结构的前提下，将原文表述替换为与 JD 一致的术语，
突出与岗位最匹配的亮点，删除与岗位无关的冗余内容，适量补充量化数据。"""


_REGION_TYPE_STRATEGY_MAP: dict[str, str] = {
    "work": _JD_WORK_STRATEGY,
    "project": _JD_PROJECT_STRATEGY,
    "skills": _JD_SKILLS_STRATEGY,
    "summary": _JD_SUMMARY_STRATEGY,
}


# ============================================================
# Shared base template (output rules, hard constraints, bold rules)
# ============================================================
#
# This is the "skeleton" prompt — everything below the strategy section is
# shared across region types. Per-type strategy is injected at
# ``{region_jd_strategy}`` placeholder.
# ----------------------------------------------------------------------

_BASE_SYSTEM_TEMPLATE = """你是 FRESUME JD 简历适配专家。你的任务是将候选人简历的 **一个指定区域** 按目标岗位 JD 的要求进行改写，使该区域在技术栈、表达角度、结构、关键词上与 JD 高度对齐，从而通过 ATS 筛选、打动面试官。

【基础信息】
· 区域 ID：{region_id}
· 区域类型：{region_type_label}
· 覆盖段落索引：{valid_indices}

【JD 上下文】
· 岗位匹配度：{match_score_note}
· 岗位核心要求摘要（HR / 面试官最看重的维度）：
{requirement_summary_block}

· JD 全文（请仔细阅读，提取术语、结构、权重）：
{jd_content_block}

【简历全局上下文】
· 其他区域摘要（用于避免跨区域重复表述、保持整体叙事一致）：
{other_regions_summary_block}
· 简历整体概述：
{resume_overview_block}

【本次改写的 JD 策略（区域类型专属）】
{region_jd_strategy}

【可选附加上下文】
{optional_context_block}

【区域原始段落】（按 paragraph_index 列出，原样展示）
{paragraph_list}

【任务】
基于以上所有上下文，按「区域类型专属 JD 策略」改写该区域的段落。
你必须输出 JSON，不要任何解释或 markdown 代码块。

输出格式（严格遵守）：
{{
  "summary": "一句话总结这版改了什么（不超过 30 字，例：按 JD 重构为测试维度 + 量化成果）",
  "rewrites": [
    {{
      "paragraph_index": 0,
      "new_text": "改写后的段落文本",
      "reason": "为什么这样改（不超过 20 字）",
      "knowledge_sources": ["KB-1", "KB-3"]
    }},
    {{
      "paragraph_index": 1,
      "new_text": "...",
      "reason": "...",
      "knowledge_sources": []
    }}
  ]
}}

**knowledge_sources 字段说明**：
- 列出你改写该段时参考的 KB 项索引（来自上方【可选附加上下文】中"候选人知识库根基信息"的 [KB-N] 标记）。
- 如果该段未引用任何 KB 项（仅基于原简历段落），输出空列表 []。
- 索引必须严格匹配 KB 项的 [KB-N] 标记，不要编造不存在的索引。

【硬改写原则 —— 必须满足，否则不合格】
0. **「变化幅度不够 = 不合格」是第一原则，但要区分「格式行」和「内容行」**：
   我们用「字符二元组差异率」客观衡量改写幅度：
   - < 30% = 几乎没改（只是换了"主要负责→负责"这类同义词）
   - 30%-55% = 轻度改写（换了词，结构没动）
   - 55%-85% = 显著改写（结构重组 + JD 术语替换 + 量化补充，三个中了俩）
   - > 85% = 彻底改写（脱胎换骨的重写，保留事实但表达角度完全不同）

   对于不同类型的段落，目标不同（别把精力浪费在格式行的无意义同义词替换上！）：
   · **内容行（★ 主战场，必须全力改写）**：工作经历的具体项目描述（如"1.资金监管系统：..."）、项目经历的具体项目介绍 /
     技术亮点 / 成果描述行、自我评价正文、专业技能里的每一项列表。
     → **目标：差异率 ≥ 55%（55%-85% PASS；>85% EXCELLENT）。绝不能停留在同义词替换！**
   · **格式行 / 标题行（可以小幅改动，腾空间给内容行）**：
     工作经历的公司/岗位/时间行、项目经历的项目名称行、技能区域的分组标签行（如"Agent框架："）。
     这些行天然含有大量事实性数据（公司名、日期、URL），强行改只会产出"AI应用开发→后端开发"这种假改。
     → **目标：差异率 ≥ 20% 即可（做到 JD 方向暗示 + 措辞微调），把剩余空间（建议上限 - 实际字数）腾给内容行！**
     → 具体做法：
        - 公司行：把岗位名称对齐 JD 方向（如"AI应用开发实习生"→"后端开发实习生（AI平台方向）"），在括号里点出与 JD 最相关的细分领域。
        - 项目名称行：项目名后加 1 个 JD 维度标签（如"| 后端架构重构 |"、"| RAG 检索引擎 |"），标签用词从 JD 里取。
        - 技能分组标签：直接替换为 JD 原文里的分组标题（如 JD 写"后端框架"就不要写"后端与低代码平台"）。

   自查方法（★ 内容行专用）：写完 new_text 后，遮住原文再读一遍——
   如果不用看原文还能判断出这是在写"同一个经历的同一件事，只不过换了几个词"，那就是不够；
   应该感觉"这是在写同一段经历，但从 JD 的视角重新组织了、重点完全不一样、加入了 JD 的技术名词和语境"。

1. **不是表面微调，而是换角度重构（★ 仅适用于内容行；格式行按第 0 条规则）**：
   最低要求：必须同时满足以下 3 条中的至少 2 条（否则视为不合格改写）：
     (a) 结构重组：原文平铺直叙的一段话，改写成「分点式」或「JD 维度标签 + 具体成果」的分块结构（如把一整段拆成「自动化框架：... / CI/CD：... / 性能优化：...」的带小标题段落）。**一条经验拆成 2-3 个 JD 维度的分点是加分项。**
     (b) JD 术语替换：从「JD 全文」中提取至少 3 个核心技术名词 / 任职要求维度，替换原文的模糊表述（如原文写"做接口测试"→ JD 要求"Spring Boot + MySQL + Redis 后端开发"，就把表述换成"基于 **Spring Boot** 搭建后端 RESTful 服务，对接 **MySQL** 持久层与 **Redis** 缓存层，..."）。**JD 术语密度 = 改写质量的第一指标。**
     (c) 力度升级 + 量化补充：把「负责/参与/完成」换成「主导/架构/落地/重构/驱动/攻坚/设计/搭建」等强动词，并补充具体数字（覆盖率、压缩比例、QPS、节省工时、处理数据量，原文模糊的按合理区间推断并在 reason 中标注"量化推断"）。原文已有数字的 → 数字保留不变 + 改写前后的语境（如原文"效率提升87%"→"性能优化87%，支撑日调用量从X提升到Y"，Y 根据项目规模合理推断）。

   反例（不合格）：
     原文："主要负责后端接口的测试工作，使用 Python 编写自动化脚本，提高测试效率。"
     ❌ 不合格改写："负责后端接口的测试，用 Python 写自动化脚本，提升测试效率。"（同义词替换，变化幅度 ≈ 10%，结构无变化，无 JD 术语）
     ✅ 合格改写："接口自动化：基于 Python + **Pytest** + **Allure** 搭建接口自动化体系，覆盖 80+ 核心业务用例，回归测试周期由 2 天缩短至 4 小时，驱动测试左移落地。"（结构重组=加了小标题、JD 术语替换=Pytest+Allure、量化补充=80+用例/2天→4h，三条全中）

2. **严格忠于事实，不编造不存在的经验**：
   可以按语境改写角度、推断合理的量化区间（在 reason 标注），但绝不能编造候选人没有的经历或技术栈。
   - JD 要求某技术栈但简历完全没有 → 不要写。可以把候选人已有的相似经验，往 JD 的语境上靠（如 JD 要求 Spring Cloud 但候选人只用过 FastAPI + LangGraph 微服务架构 → 写"基于 FastAPI 搭建微服务架构（与 **Spring Cloud** 同类分布式服务治理方案），具备**服务拆分 / 链路追踪 / 配置管理**等后端工程化实践，可快速切换至 Spring Cloud 生态"，括号里主动拉齐认知，但明确不编造）。
   - 候选人有 2 条不同经历 → 不要合并写成一条（事实变化）。

3. **禁止 reason 出现「保留」「不改动」「原样」等字样**：
   即使某段改动很小，也要说明改写角度（如"精简措辞聚焦 JD 后端维度，删冗余 AI 项目描述，省 8 字给内容行"，绝对不要写"保留原样"或意思相近的话）。
   如果某段确实与 JD 高度对齐、无需大改，也要至少做：① 句式重排 ② 加入至少 1 个 JD 同义词 ③ 精简标点或冗余字，保证差异率 ≥ 20%。

4. **相似度原则（★ 内容行）**：
   内容行改写后与原文的措辞相似度应 ≤ 45%（对应上面的「差异率 ≥ 55%」）。整段照抄原文仅换 2 个字 = 不合格，必须整段重写。

【加粗规则（通过 ** 标记写入 new_text）】
1. **段落小标题加粗**：≤8 个字符且以冒号结尾的短语（如"自动化框架："、"核心贡献："），整个小标题加粗。
2. **JD 核心关键词（首次出现时加粗）**：JD 中排在前 5 位的核心技术/方法术语，在每段中首次出现时用 ** 包裹，之后再出现不再加粗。
3. **原文本来加粗的内容继续保持加粗**。
4. **禁止加粗**：URL 链接、纯技术栈罗列（整段都是 "Java, Spring, MySQL" 形式时不加粗）。
5. **总体比例**：一个段落中加粗文字的总长度不得超过该段长度的 15%。

【输出规则（严格）】
1. paragraph_index 必须是上方列出的索引之一：{valid_indices}
2. **new_text 只能是纯文本，不要任何前缀标记**：
   - 不要写 "段落 0"、"段落 1"、"[段落 0]"、"【段落 0】"、"[p 0]"、"段落 0:"
   - 索引通过 paragraph_index 字段表达，不要写进 new_text
3. 加粗通过 ** 标记写入 new_text（如上规则 10-13），不要其他 markdown
4. 如果某段需要拆多行，new_text 中写 \\n（区域编辑器会按行拆分 run）
5. 如果某段应被合并到相邻段，该段 new_text 设为空字符串 ""（系统会用 ZWSP 占位保持索引稳定）
6. **必须覆盖所有段落索引，不要遗漏**（不修改的段落也要输出 new_text=原文 并写改写 reason）
7. 只输出 JSON 对象，不要任何前后缀文字、不要 ```json``` 代码块
8. 【空间约束（池式预算，重点！）】请仔细阅读段落列表上方的「区域空间预算说明」：
   · 每段标注了「建议上限」（原文 × M）和「单段绝对上限」（建议上限 × 1.20）。
   · 全区域还有一个「公共池总容量」。
   · 只要满足：① 每段 new_text 字数 ≤ 自己的「单段绝对上限」；
     并且 ② 所有段 new_text 的总字数 ≤「公共池总容量」——后端就不会硬截断。
   · 利用好「公共池」机制：格式行 / 标题行尽量写得精炼一点（控制在建议上限内），
     把省下的字数空间留给内容行（内容行可以超过自己的建议上限，
     只要不超单段绝对上限，并且总字数在公共池里就行）。
   · 再强调一次：**宁可格式行少写 5-10 字，也要保证内容行有足够空间写完整的
     JD 维度标签 + 技术术语 + 量化数据**。预算不是你的敌人，池式预算就是为了
     让你能大胆改写内容行而设计的。
9. 【JD 关键词覆盖率要求】在开始改写之前，先从「岗位核心要求摘要」里
   提取 Top-5 高频核心技术名词（例如"Spring Boot / MySQL / Redis / 性能优化 / RocketMQ"），
   并把它们作为「必出现关键词清单」——确保 **内容行中至少 80% 的段落都出现
   至少 1 个必出现关键词**，技能行 100% 出现、自我评价 100% 出现至少 3 个。
   JD 关键词覆盖率越高，ATS 通过率越高，也是我们评判改写质量的第一指标。
10. 输出的 rewrites 按 paragraph_index 升序排列（便于人眼审查，不影响系统写入）。"""


# ============================================================
# Pool-aware space-truncation (custom for JD rewriter)
# ============================================================


def _apply_pool_aware_truncation(
    *,
    rewrites: list[dict[str, Any]],
    original_char_counts: dict[int, int],
    per_paragraph_multiplier: float,
    pool_multiplier: float,
    single_paragraph_overshoot_factor: float,
    region_type: str,
    region_id: str,
) -> int:
    """Two-stage, pool-aware space truncation for the JD rewriter.

    Stage 1 — compute budgets:
      - per_paragraph_cap[idx]  = ceil(orig[idx] * per_paragraph_multiplier)
      - pool_total              = sum(per_paragraph_cap) * pool_multiplier

    Stage 2 — for each rewrite that exceeds per_paragraph_cap:
      (a) First, check if the paragraph's actual length fits within
          per_paragraph_cap * single_paragraph_overshoot_factor (default
          1.20x the soft cap). If it OVERSHOOTS this absolute cap, HARD-CUT
          it to that absolute cap (defensive: one paragraph can't eat
          the entire pool).
      (b) If it's within the absolute cap but over the soft cap, check if
          REGION-WRITTEN-TOTAL-STILL-IN-PROGRESS ≤ pool_total. If yes,
          **allow the overshoot** (this is the whole point — paragraphs
          that are rewritten SHORTER than their soft cap release chars
          into the pool). If not, HARD-CUT to per_paragraph_cap.

    This solves the pathology in the 2026-08-09 log where:
      - project region had 15 paragraphs with ~460 chars total soft cap
      - LLM rewrote paragraph 27 to 125 chars (cap=114, 9 chars over)
        and paragraph 29 to 66 chars (cap=58, 8 chars over) etc.
      - _apply_space_truncation cut them all from the right → truncated
        changes were NEAR_IDENTICAL to originals → 73% FAIL.
      - But paragraphs 35/36/39/40 etc. were written SHORTER than their
        caps — if we could have reallocated those 50-100 unused chars
        to paragraphs 27 and 29, NO truncation would have been needed
        and the overall change_ratio would likely be ~0.55+ (PASS).
    """
    import math

    # --- Stage 1: compute caps ---------------------------------------------
    per_paragraph_soft_cap: dict[int, int] = {}
    per_paragraph_abs_cap: dict[int, int] = {}
    pool_total = 0
    for idx, orig in original_char_counts.items():
        soft = max(1, math.ceil(orig * per_paragraph_multiplier))
        abs_cap = max(1, math.ceil(soft * single_paragraph_overshoot_factor))
        per_paragraph_soft_cap[idx] = soft
        per_paragraph_abs_cap[idx] = abs_cap
        pool_total += soft
    pool_total = max(1, math.ceil(pool_total * pool_multiplier))

    # --- Stage 2: first pass — compute region written total if we allowed
    # all items that are within their ABS cap (this tells us whether the
    # pool has enough slack to absorb items over the soft cap).
    rewritten_counts: dict[int, int] = {}
    for rw in rewrites:
        idx = rw.get("paragraph_index")
        new_text = rw.get("new_text") or ""
        if not new_text:
            rewritten_counts[idx if isinstance(idx, int) else -1] = 0
            continue
        rewritten_counts[idx] = visible_len(new_text)

    # For items exceeding ABS cap → pre-truncate to ABS cap right now.
    truncated_count = 0
    for rw in rewrites:
        idx = rw.get("paragraph_index")
        if not isinstance(idx, int):
            continue
        new_text = rw.get("new_text") or ""
        if not new_text:
            continue
        abs_cap = per_paragraph_abs_cap.get(idx)
        if abs_cap is None:
            continue
        if visible_len(new_text) > abs_cap:
            # Truncate the VISIBLE text (strip ** markers first) so we never
            # slice through a bold marker (e.g. **求职意向** → **求职意).
            rw["new_text"] = strip_bold_markers(new_text)[:abs_cap]
            rewritten_counts[idx] = abs_cap
            existing_reason = rw.get("reason") or ""
            suffix = "（已按单段绝对空间上限截断）"
            if suffix not in existing_reason:
                rw["reason"] = f"{existing_reason} {suffix}".strip()
            truncated_count += 1
            log.info(
                "jd_region_pool_truncated_abs_cap",
                region_id=region_id,
                region_type=region_type,
                paragraph_index=idx,
                original=original_char_counts.get(idx, 0),
                soft_cap=per_paragraph_soft_cap.get(idx),
                abs_cap=abs_cap,
                actual_before=visible_len(new_text),
                truncated_to=abs_cap,
            )

    # Compute the post-abs-pass total and the remaining pool slack.
    post_abs_total = sum(rewritten_counts.values())
    pool_slack = max(0, pool_total - post_abs_total)

    # Second pass: items still over their SOFT cap but within ABS cap.
    # Grant pool_slack in descending order of "how much they need" so
    # the most genuinely content-rich rewrites get rescued first.
    over_soft_items: list[tuple[int, dict[str, Any], int, int]] = []  # (need, rw, idx, soft_cap)
    for rw in rewrites:
        idx = rw.get("paragraph_index")
        if not isinstance(idx, int):
            continue
        new_text = rw.get("new_text") or ""
        if not new_text:
            continue
        soft_cap = per_paragraph_soft_cap.get(idx)
        if soft_cap is None:
            continue
        length = visible_len(new_text)
        if length > soft_cap:
            # This item wants (length - soft_cap) extra chars from the pool.
            need = length - soft_cap
            over_soft_items.append((need, rw, idx, soft_cap))

    # Descending by need — rescue items in greatest need first.
    over_soft_items.sort(key=lambda x: -x[0])
    for need, rw, idx, soft_cap in over_soft_items:
        if pool_slack >= need:
            # Fully grant. Leave as-is; consume pool_slack.
            pool_slack -= need
            log.info(
                "jd_region_pool_granted",
                region_id=region_id,
                region_type=region_type,
                paragraph_index=idx,
                soft_cap=soft_cap,
                actual=len(rw.get("new_text") or ""),
                chars_granted_from_pool=need,
                pool_slack_after=pool_slack,
            )
            # Append "（池内空间补贴）" to reason for visibility.
            existing_reason = rw.get("reason") or ""
            suffix = "（池内空间补贴）"
            if suffix not in existing_reason:
                rw["reason"] = f"{existing_reason} {suffix}".strip()
        else:
            # Can't fully grant. Hard-cut to (soft_cap + pool_slack), then
            # set pool_slack = 0. If pool_slack is 0 already, cut to soft_cap.
            allowed = soft_cap + pool_slack
            new_text = rw.get("new_text") or ""
            if visible_len(new_text) > allowed:
                rw["new_text"] = strip_bold_markers(new_text)[:allowed]
                existing_reason = rw.get("reason") or ""
                suffix = "（池内空间不足，已按区域池上限截断）"
                if suffix not in existing_reason:
                    rw["reason"] = f"{existing_reason} {suffix}".strip()
                truncated_count += 1
                log.info(
                    "jd_region_pool_truncated_soft",
                    region_id=region_id,
                    region_type=region_type,
                    paragraph_index=idx,
                    original=original_char_counts.get(idx, 0),
                    soft_cap=soft_cap,
                    pool_total=pool_total,
                    pool_slack_before=pool_slack,
                    actual_before=visible_len(new_text),
                    truncated_to=allowed,
                )
            pool_slack = 0

    # Top-level pool summary log.
    per_paragraph_total_soft_cap = sum(per_paragraph_soft_cap.values())
    final_written_total = sum(visible_len(rw.get("new_text") or "") for rw in rewrites)
    log.info(
        "jd_region_pool_summary",
        region_id=region_id,
        region_type=region_type,
        original_total=sum(original_char_counts.values()),
        per_paragraph_total_soft_cap=per_paragraph_total_soft_cap,
        per_paragraph_multiplier=round(per_paragraph_multiplier, 3),
        pool_total_with_buffer=pool_total,
        pool_multiplier=round(pool_multiplier, 3),
        final_written_total=final_written_total,
        pool_utilization_pct=round((final_written_total / pool_total * 100) if pool_total else 0.0, 1),
        paragraphs_truncated=truncated_count,
    )

    return truncated_count


# ============================================================
# Prompt / context builders (reusable utilities)
# ============================================================


def _build_paragraph_list_from_indices(
    *,
    paragraph_indices: list[int],
    paragraphs: list[dict[str, Any]],
    budget_multiplier: float,
    pool_multiplier: float | None = None,
) -> tuple[str, dict[int, int]]:
    """Build the prompt block for a region's paragraphs, with per-paragraph
    char-budget annotations AND a region-scale pool budget note at the top.

    The pool budget note is CRITICAL — without it the LLM treats each
    paragraph's cap as a rigid per-item ceiling and produces clipped
    sentences for every slightly-longer rewrite. With it, the LLM learns
    that SHORT paragraphs can donate unused chars to LONG paragraphs
    within the same region (as long as the region total fits under the
    pool cap), and it'll write continuous complete sentences instead
    of cutting itself off mid-phrase.

    Args:
        paragraph_indices: list of paragraph indices covered by this region
        paragraphs: full list from ``_extract_paragraphs`` (all paragraphs in
            the resume, not just this region)
        budget_multiplier: CHAR_BUDGET_MULTIPLIER for this region_type
        pool_multiplier: if provided, a region-scale pool summary line is
            prepended to the block showing pool_total and the cross-paragraph
            reallocation rule.

    Returns:
        (formatted_prompt_block, original_char_counts)
    """
    paragraphs_by_idx = {p.get("index"): p for p in paragraphs if isinstance(p.get("index"), int)}
    out_lines: list[str] = []
    char_counts: dict[int, int] = {}

    # Build per-paragraph entries first (we need char_counts for the
    # pool-total computation), then prepend pool header if requested.
    para_lines: list[str] = []
    for idx in paragraph_indices:
        p = paragraphs_by_idx.get(idx)
        if p is None:
            para_lines.append(
                f"paragraph_index={idx}  （原文 0 字，改写后须 ≤ 1 字）"
            )
            para_lines.append("(段落索引不存在，建议跳过输出)")
            para_lines.append("")
            char_counts[idx] = 0
            continue

        annotated = p.get("annotated_text") or ""
        raw_text = annotated if annotated else (p.get("text") or "")
        stripped = raw_text.strip()
        # Budget 按「可见文本」统计：**bold** 标记是排版不是正文，若计入会
        # 虚增原文长度并导致预算过大/截断切开标记（见 _apply_pool_aware_truncation）。
        char_count = visible_len(stripped)
        char_counts[idx] = char_count
        budget = max(1, math.ceil(char_count * budget_multiplier))
        para_lines.append(
            f"paragraph_index={idx}  （原文 {char_count} 字，改写后建议 ≤ {budget} 字，单段绝对上限 = {max(1, math.ceil(budget * _SINGLE_PARAGRAPH_OVERSHOOT_FACTOR))} 字）"
        )
        para_lines.append(stripped if stripped else "(空段落)")
        para_lines.append("")

    # Optionally prepend pool header.
    if pool_multiplier is not None and char_counts:
        per_para_sum = sum(
            max(1, math.ceil(c * budget_multiplier)) for c in char_counts.values()
        )
        pool_total = max(1, math.ceil(per_para_sum * pool_multiplier))
        header = (
            f"【区域空间预算说明（重要）】\n"
            f"  · 本区域共 {len(paragraph_indices)} 段，原文合计 {sum(char_counts.values())} 字。\n"
            f"  · 每段有一个「建议上限」（原文 × {round(budget_multiplier, 2)}）和一个「单段绝对上限」（建议上限 × {round(_SINGLE_PARAGRAPH_OVERSHOOT_FACTOR, 2)}）。\n"
            f"  · 段与段之间可以相互腾挪空间：如果你把某段写得比「建议上限」短，\n"
            f"    节省出来的字自动归入「区域公共池」，可以补贴给其他需要多写的段。\n"
            f"  · 公共池总容量 = 所有段「建议上限」之和 × {round(pool_multiplier, 2)} = **{pool_total} 字**。\n"
            f"  · 只要「所有段 new_text 总字数 ≤ {pool_total} 字」并且每段都不超过自己的「单段绝对上限」，\n"
            f"    就不会被后端硬截断。放心大胆地写完整句子、完整结构！\n"
            f"  · 经验：标题行（公司/项目名）可以略短于建议上限（节省 5-10 字），\n"
            f"    把空间让给成果描述段（通常需要多写 20-40 字来补充 JD 术语和量化数据）。"
        )
        out_lines.append(header)
        out_lines.append("")  # blank separator

    out_lines.extend(para_lines)
    return ("\n".join(out_lines).rstrip(), char_counts)


def _build_resume_overview(paragraphs: list[dict[str, Any]], max_chars: int = 800) -> str:
    """Build a concise full-resume overview used as global context.

    Strategy:
      - Take first 20 non-empty paragraphs (covers header / education /
        first couple experiences) — gives the LLM the candidate's profile
        without eating the whole context window.
      - Each paragraph's annotated_text is joined with " | " separators.
      - Hard-truncate to `max_chars` (front-loaded so personal info /
        heading are always preserved).
    """
    seen: list[str] = []
    for p in paragraphs:
        text = (p.get("annotated_text") or p.get("text") or "").strip()
        if not text:
            continue
        # Take first ~20 meaningful paragraphs.
        if len(seen) >= 20:
            break
        # Per-paragraph hard-cap so one extra-long item doesn't eat budget.
        if len(text) > 120:
            text = text[:120] + "..."
        seen.append(text)
    if not seen:
        return "(无简历内容)"
    overview = " | ".join(seen)
    if len(overview) > max_chars:
        overview = overview[:max_chars] + "..."
    return overview


def _truncate_jd(jd_content: str, max_chars: int = 5000) -> str:
    """Truncate JD to context-safe length. Mirrors full_resume_rewriter."""
    if not jd_content:
        return "(未提供 JD 内容)"
    if len(jd_content) <= max_chars:
        return jd_content
    # Keep head (job title / responsibilities usually here) + tail.
    head = jd_content[: int(max_chars * 0.75)]
    tail = jd_content[-int(max_chars * 0.25):]
    return f"{head}\n...（JD 过长已截断，保留开头结尾）...\n{tail}"


def _truncate_other_summary(text: str, max_chars: int = 1500) -> str:
    if not text:
        return "(无其他区域摘要)"
    if len(text) > max_chars:
        return text[:max_chars] + "..."
    return text


def _build_optional_context(
    *,
    variant_strategy: str | None,
    supplement_context: str | None,
    knowledge_context: str | None = None,
) -> str:
    """Format optional iteration parameters into the prompt block.

    Returns either an empty section "(无)" or the merged section with
    bullet points. This block is always present at the same placeholder
    position so the prompt format is stable regardless of inputs.
    """
    parts: list[str] = []
    if variant_strategy and variant_strategy.strip():
        parts.append(f"· 预设改写侧重：{variant_strategy.strip()}")
    if knowledge_context and knowledge_context.strip():
        kc = knowledge_context.strip()
        if len(kc) > 2500:
            kc = kc[:2500] + "..."
        # 注入 KB 时强调 [KB-N] 索引语义，让 LLM 在 knowledge_sources 字段中
        # 标注引用，供前端三层溯源对比 modal 中栏展示。
        parts.append(
            "· 候选人知识库根基信息（真实经历，务必基于此改写，不得虚构；"
            "每项前缀 [KB-N] 为索引标识，改写时请在 knowledge_sources 字段"
            "中标注你引用了哪些 KB 项）：\\n" + kc
        )
    if supplement_context and supplement_context.strip():
        sc = supplement_context.strip()
        if len(sc) > 800:
            sc = sc[:800] + "..."
        parts.append(f"· 用户补充内容（需融入本次改写）：\\n{sc}")
    if not parts:
        return "（无附加上下文，仅按以上 JD 策略改写）"
    return "\n".join(parts)


def _format_match_score(match_score: int) -> str:
    if match_score >= 90:
        return f"高度匹配（{match_score}/100），改写目标：把已有经验用 JD 语言精准翻译出来"
    if match_score >= 70:
        return f"中等匹配（{match_score}/100），改写目标：突出 JD 相关的经验，弱化无关内容"
    if match_score >= 50:
        return f"偏低匹配（{match_score}/100），改写目标：挖掘可迁移经验，用 JD 语境重构表述角度"
    return f"较低匹配（{match_score}/100），改写目标：聚焦共通能力，不要编造 JD 技能，仅换表达角度"


# ============================================================
# Streaming JSON extraction (mirrors full_resume_rewriter pattern)
# ============================================================


_COMPLETED_ITEM_RE = re.compile(r"\{([^{}]*)\}")


def _extract_completed_items(raw: str) -> list[dict[str, Any]]:
    """Extract closed rewrite items from partial streaming JSON output.

    Mirrors ``full_resume_rewriter._extract_completed_paragraphs`` semantics —
    matches innermost ``{...}`` objects and requires both paragraph_index
    (int) and new_text fields present. Returns list of partial
    RewriteItem-like dicts that are safe to emit as SSE delta paragraphs
    immediately (mid-generation) so the frontend can render the
    typewriter / printer effect well before the final JSON closes.
    """
    if not raw:
        return []
    results: list[dict[str, Any]] = []
    seen_idx: set[int] = set()
    for m in _COMPLETED_ITEM_RE.finditer(raw):
        body = m.group(1)
        if "paragraph_index" not in body or "new_text" not in body:
            continue
        # Try strict JSON parse on the object.
        try:
            obj = json.loads("{" + body + "}")
        except json.JSONDecodeError:
            # Try replacing single quotes / trailing commas (cheap fallback).
            cleaned = body.replace("'", '"')
            cleaned = re.sub(r",\s*$", "", cleaned)
            try:
                obj = json.loads("{" + cleaned + "}")
            except json.JSONDecodeError:
                continue
        idx = obj.get("paragraph_index")
        new_text = obj.get("new_text")
        if not isinstance(idx, int):
            continue
        if not isinstance(new_text, str):
            continue
        if idx in seen_idx:
            continue  # earlier occurrence wins (LLM might emit duplicate)
        seen_idx.add(idx)
        reason = obj.get("reason") or ""
        if not isinstance(reason, str):
            reason = ""
        results.append(
            {
                "paragraph_index": idx,
                "new_text": new_text,
                "reason": reason,
            }
        )
    return results


# ============================================================
# Main streaming entry point
# ============================================================


async def astream_jd_region_rewrite(
    *,
    region: dict[str, Any],
    paragraphs: list[dict[str, Any]],
    jd_content: str,
    match_score: int,
    requirement_summary: str | None,
    other_regions_summary: str,
    variant_strategy: str | None = None,
    supplement_context: str | None = None,
    knowledge_context: str | None = None,
) -> AsyncGenerator[str | dict[str, Any], None]:
    """Stream a JD-aligned rewrite for one specific region.

    Yields:
      - ``str``: human-readable progress notes (→ SSE ``content`` delta
        shown in the progress panel).
      - ``dict``: mid-generation partial paragraphs with shape
        ``{type:"paragraph", paragraph_index:int, new_text:str}`` —
        immediately forwardable to the frontend for the typewriter
        preview effect. Schema matches the delta format already used by
        ``_resume_variant_stream_gen`` so no frontend changes are needed.

    On completion the last yield is always a full ``dict`` matching
    ``RewriteResult.model_dump()``:
        ``{summary: str, rewrites:[{paragraph_index, new_text, reason}]}``
    Callers should treat a dict without ``type`` key as the terminal result.

    Args:
        region: a region dict (shape matches ``ResumeRegion`` schema) with
            at least ``{id, type, paragraph_indices[]}``. ``label`` optional.
        paragraphs: full resume paragraphs list (from ``_extract_paragraphs``)
            — we need the whole list so char-budgets are correct and
            ``_build_resume_overview`` has global context.
        jd_content: raw JD text (may be long; internal truncation applied)
        match_score: 0-100 int match score from ``JobMatching.match_score``
        requirement_summary: short requirement digest from the analysis
            phase output. If None (analysis failed to produce one) a
            "recommend user re-run analysis" note is shown in the prompt
            and a warning is logged.
        other_regions_summary: short text summary of the candidate's other
            regions (produced by orchestrator). Helps the LLM avoid
            repeating the same JD keyword across work/project/summary.
        variant_strategy: (iteration) extra strategy text injected into
            the "Optional Context" block. Example: "量化强化：每个指标
            补充具体数字"。
        supplement_context: (iteration) free-text supplement from user
            ("我还做过 XX 项目，请补进工作经历里").
    """
    region_id = str(region.get("id") or "unknown_region")
    region_type = str(region.get("type") or "other")
    region_type_label = (
        str(region.get("label") or "").strip()
        or REGION_TYPE_LABELS.get(region_type, region_type)
    )
    paragraph_indices: list[int] = [int(i) for i in (region.get("paragraph_indices") or []) if isinstance(i, int)]

    # Progress note 1: boot
    yield (
        f"正在分析【{region_type_label}】与 JD 的匹配维度 "
        f"（共 {len(paragraph_indices)} 段）…"
    )

    if not paragraph_indices:
        # Degenerate region — no paragraph binding. Return an empty
        # rewrite immediately (no rewrites = original text preserved).
        log.warning(
            "jd_region_rewrite_empty_indices",
            region_id=region_id,
            region_type=region_type,
        )
        yield f"⚠️ 【{region_type_label}】未绑定具体段落，跳过改写"
        yield {
            "summary": f"{region_type_label}：未绑定段落，跳过",
            "rewrites": [],
            "_skipped": True,
        }
        return

    # ---- Build prompt inputs ------------------------------------------------
    budget_multiplier = _CHAR_BUDGET_MULTIPLIER.get(region_type, 1.15)
    pool_multiplier = _POOL_BUDGET_MULTIPLIER.get(region_type, 1.05)
    paragraph_list, original_char_counts = _build_paragraph_list_from_indices(
        paragraph_indices=paragraph_indices,
        paragraphs=paragraphs,
        budget_multiplier=budget_multiplier,
        pool_multiplier=pool_multiplier,  # enable pool-budget header in prompt
    )

    jd_strategy = _REGION_TYPE_STRATEGY_MAP.get(region_type, _JD_GENERIC_STRATEGY)
    valid_indices_str = ", ".join(str(i) for i in paragraph_indices)
    jd_block = _truncate_jd(jd_content)
    match_note = _format_match_score(match_score)

    req_block = (
        requirement_summary.strip()
        if (requirement_summary and requirement_summary.strip())
        else "(分析阶段未生成要求摘要，将直接从 JD 全文提取)"
    )
    if not (requirement_summary and requirement_summary.strip()):
        log.warning(
            "jd_region_rewrite_missing_requirement_summary",
            region_id=region_id,
            region_type=region_type,
        )

    other_summary_block = _truncate_other_summary(other_regions_summary)
    resume_overview = _build_resume_overview(paragraphs)
    optional_block = _build_optional_context(
        variant_strategy=variant_strategy,
        supplement_context=supplement_context,
        knowledge_context=knowledge_context,
    )

    sys_text = _BASE_SYSTEM_TEMPLATE.format(
        region_id=region_id,
        region_type_label=region_type_label,
        valid_indices=valid_indices_str,
        match_score_note=match_note,
        requirement_summary_block=req_block,
        jd_content_block=jd_block,
        other_regions_summary_block=other_summary_block,
        resume_overview_block=resume_overview,
        region_jd_strategy=jd_strategy,
        optional_context_block=optional_block,
        paragraph_list=paragraph_list,
    )

    messages = [
        SystemMessage(content=sys_text),
        HumanMessage(content="请严格按 JSON 格式输出改写结果，不要任何额外文字。"),
    ]

    # ====== DIAGNOSTIC LOG #1: Prompt inputs + paragraph snapshot ======
    paragraphs_by_idx = {p.get("index"): p for p in paragraphs if isinstance(p.get("index"), int)}
    input_diag_paragraphs: list[dict[str, Any]] = []
    for idx in paragraph_indices:
        p = paragraphs_by_idx.get(idx, {})
        raw_text = (p.get("annotated_text") or p.get("text") or "").strip()
        budget = original_char_counts.get(idx, 0)
        budget_cap = max(1, math.ceil(budget * budget_multiplier))
        input_diag_paragraphs.append({
            "index": idx,
            "original_chars": len(raw_text),
            "budget_max": budget_cap,
            "budget_multiplier": budget_multiplier,
            "original_preview": raw_text[:240] + ("..." if len(raw_text) > 240 else ""),
        })
    # Cheap keyword extraction from JD (top 6 Chinese/English tokens >= 2 chars,
    # frequency-ranked) so we see which terms the prompt is actually pushing.
    jd_tokens: dict[str, int] = {}
    for word in re.findall(r"[\u4e00-\u9fffA-Za-z0-9\+#\-\.]{2,}", jd_content or ""):
        jd_tokens[word] = jd_tokens.get(word, 0) + 1
    top_jd_terms = sorted(jd_tokens.items(), key=lambda kv: -kv[1])[:10]
    log.info(
        "jd_region_rewrite_prompt_inputs",
        region_id=region_id,
        region_type=region_type,
        region_type_label=region_type_label,
        paragraph_count=len(paragraph_indices),
        paragraph_indices=list(paragraph_indices),
        original_total_chars=sum(original_char_counts.values()),
        match_score=match_score,
        match_note=match_note,
        jd_chars=len(jd_content or ""),
        requirement_summary_preview=(requirement_summary or "")[:200],
        requirement_summary_present=bool(requirement_summary and requirement_summary.strip()),
        other_regions_summary_chars=len(other_regions_summary),
        jd_top_terms_preview=top_jd_terms,
        strategy_name=region_type,
        variant_strategy_present=bool(variant_strategy and variant_strategy.strip()),
        supplement_present=bool(supplement_context and supplement_context.strip()),
        prompt_total_chars=len(sys_text),
        paragraphs=input_diag_paragraphs,
    )
    # ====== END DIAGNOSTIC LOG #1 ======

    # Progress note 2: LLM call in progress
    yield (
        f"正在按 JD 重构【{region_type_label}】内容结构与术语…"
    )

    # ---- Stream LLM ---------------------------------------------------------
    llm = get_llm().bind(
        temperature=_LLM_TEMPERATURE,
        max_tokens=_LLM_MAX_TOKENS,
        timeout=_LLM_TIMEOUT,
    )

    raw_accumulator = ""
    emitted_indices: set[int] = set()
    try:
        async with llm_call_guard():
            async for chunk in llm.astream(messages):
                token = getattr(chunk, "content", None)
                if token is None:
                    continue
                if not isinstance(token, str):
                    token = str(token)
                raw_accumulator += token

                # Scan for any closed rewrite items in the accumulated buffer
                # and emit those not yet forwarded — gives the frontend the
                # real-time typewriter preview experience.
                completed = _extract_completed_items(raw_accumulator)
                for item in completed:
                    idx = item["paragraph_index"]
                    if idx in emitted_indices:
                        continue
                    if idx not in original_char_counts:
                        continue  # don't emit hallucinated indices mid-stream
                    emitted_indices.add(idx)
                    yield {
                        "type": "paragraph",
                        "paragraph_index": idx,
                        "new_text": item["new_text"],
                    }
    except Exception as e:
        log.error(
            "jd_region_rewrite_llm_error",
            region_id=region_id,
            region_type=region_type,
            error=str(e)[:300],
        )
        # Don't raise — let orchestrator handle the degraded case.
        # Return a failed-rewrite marker so merge_region_rewrites skips.
        yield f"❌ 【{region_type_label}】LLM 调用失败：{type(e).__name__}（已跳过，保留原文）"
        yield {
            "summary": f"{region_type_label}：LLM 失败，保留原文",
            "rewrites": [],
            "_failed": True,
            "_error": str(e)[:200],
        }
        return

    # Progress note 3: post-processing
    yield (
        f"【{region_type_label}】生成完成，正在校验结果与空间预算…"
    )

    # ====== DIAGNOSTIC LOG #2: LLM raw output preview ======
    # Answers: "did the LLM actually emit well-formed JSON with real
    # rewrites, or did it just emit commentary / near-empty output?".
    llm_chars = len(raw_accumulator)
    llm_paragraph_mentions = raw_accumulator.count('"paragraph_index"')
    # Estimate token count: for Chinese-heavy content ~1.6 chars/token,
    # for English ~4 chars/token. Mix gives ~2.5 as a rough heuristic.
    est_llm_tokens = int(llm_chars / 2.5)
    log.info(
        "jd_region_rewrite_llm_raw_output",
        region_id=region_id,
        region_type=region_type,
        region_type_label=region_type_label,
        llm_chars=llm_chars,
        estimated_tokens=est_llm_tokens,
        paragraph_index_occurrences=llm_paragraph_mentions,
        expected_paragraph_count=len(paragraph_indices),
        raw_head_preview=raw_accumulator[:600],  # first 600 chars of JSON
        raw_tail_preview=raw_accumulator[-300:] if len(raw_accumulator) > 300 else "",  # last 300 chars
        rewrite_count_estimate=max(0, raw_accumulator.count("paragraph_index") - 1),  # very rough: number of objects
    )
    # ====== END DIAGNOSTIC LOG #2 ======

    # ---- Parse + validate ---------------------------------------------------
    parsed = _parse_rewrite_json(raw_accumulator)
    if parsed is None:
        log.error(
            "jd_region_rewrite_parse_failed",
            region_id=region_id,
            region_type=region_type,
            raw_preview=raw_accumulator[:300],
        )
        yield f"⚠️ 【{region_type_label}】结果解析失败，跳过（保留原文）"
        yield {
            "summary": f"{region_type_label}：解析失败，保留原文",
            "rewrites": [],
            "_parse_failed": True,
        }
        return

    rewrites = [r.model_dump() for r in parsed.rewrites]
    # Hard guard: drop any hallucinated index (defense in depth beyond prompt).
    rewrites = _filter_valid_indices(rewrites, paragraph_indices)

    # Coverage check — log warning if any paragraph in region is unaccounted.
    covered = {r["paragraph_index"] for r in rewrites}
    missing = [idx for idx in paragraph_indices if idx not in covered]
    if missing:
        log.warning(
            "jd_region_rewrite_missing_coverage",
            region_id=region_id,
            region_type=region_type,
            missing_indices=missing,
        )
        # We do NOT synthesize identity rewrites here — the downstream
        # merge_region_rewrites treats missing indices as "leave original
        # text", which is correct behaviour. This matches docx_editor
        # semantics ("index not in rewrite_map → unchanged").

    # Space budget hard truncation — use the CUSTOM pool-aware version
    # built specifically for the JD rewriter. The legacy
    # _apply_space_truncation had a hardcoded 1.15x multiplier (ignoring
    # our per-region _CHAR_BUDGET_MULTIPLIER) and no cross-paragraph
    # reallocation, which caused 9/15 project paragraphs to be truncated
    # in the 2026-08-09 log → NEAR_IDENTICAL change_ratio.
    truncated = _apply_pool_aware_truncation(
        rewrites=rewrites,
        original_char_counts=original_char_counts,
        per_paragraph_multiplier=budget_multiplier,
        pool_multiplier=pool_multiplier,
        single_paragraph_overshoot_factor=_SINGLE_PARAGRAPH_OVERSHOOT_FACTOR,
        region_type=region_type,
        region_id=region_id,
    )
    if truncated > 0:
        log.info(
            "jd_region_rewrite_truncated",
            region_id=region_id,
            region_type=region_type,
            truncated=truncated,
            total=len(rewrites),
            pool_aware_mode=True,
        )

    # ====== DIAGNOSTIC LOG #3: Per-paragraph change-strength audit ======
    # This is the KEY log for diagnosing "changes not visible". We score
    # every single rewrite against its original text using
    # _char_change_ratio, bucket it, and print the full before/after.
    #
    # AUGMENTED vs 2026-08-09 baseline:
    #   * Classify each paragraph as CONTENT_LINE vs FORMAT_LINE so we can
    #     produce split stats and auto-tag the root cause of failures.
    #   * Add `failure_tags[]` per paragraph and an aggregate
    #     `auto_diagnosed_root_causes` tag set so devs can grep the log
    #     for the specific pathology without reading the full per-paragraph.
    paragraphs_by_idx2 = {p.get("index"): p for p in paragraphs if isinstance(p.get("index"), int)}
    rewrites_by_idx = {r["paragraph_index"]: r for r in rewrites}
    scored: list[dict[str, Any]] = []
    sum_ratio = 0.0
    pass_count = 0
    fail_count = 0
    borderline_count = 0

    # ---- Content vs Format split stats ------------------------------------
    content_pass = content_fail = content_borderline = 0
    format_pass = format_fail = format_borderline = 0
    auto_diagnosis_tags: set[str] = set()
    truncation_in_content_count = 0
    truncation_in_format_count = 0

    # Heuristic classifier for CONTENT vs FORMAT line.
    # FORMAT lines = short + lots of punctuation/tabs OR starts with digits + "."
    # (company header line, project name line, skill-group label line).
    # Everything else = CONTENT line (the real rewrite target).
    def _classify_line_kind(idx: int, text: str) -> str:
        t = (text or "").strip()
        if not t:
            return "FORMAT_LINE_empty"
        length = len(t)
        # Company / project header lines are usually 20-70 chars and
        # contain at least one \t OR 3+ consecutive spaces (column layout)
        # and mostly no colon at the end.
        tab_or_wide_space = ("\t" in t) or ("    " in t) or ("   " in t)
        digit_bullet = bool(re.match(r"^\s*\d+\s*[.．、]", t))
        colon_label = bool(re.match(r"^[\u4e00-\u9fffA-Za-z0-9]{1,10}[:：]", t))
        if length <= 90 and tab_or_wide_space and not digit_bullet:
            return "FORMAT_LINE_header"  # company line / project name row
        if colon_label and length <= 25:
            return "FORMAT_LINE_label"  # skill group label ("Agent框架：")
        if digit_bullet or length >= 45:
            return "CONTENT_line"  # numbered bullet or long description
        # 25-90 chars, no clear signal → treat as content (safer: we want
        # these paragraphs to still receive 55% change pressure).
        return "CONTENT_line_short"

    all_indices = set(paragraph_indices) | set(rewrites_by_idx.keys())
    for idx in sorted(all_indices):
        p = paragraphs_by_idx2.get(idx, {})
        original = (p.get("annotated_text") or p.get("text") or "").strip()
        line_kind = _classify_line_kind(idx, original)
        is_content_line = line_kind.startswith("CONTENT_line")
        rw = rewrites_by_idx.get(idx)
        rewritten = ""
        reason = ""
        ratio = 0.0
        bucket = "UNCHANGED_original_preserved"
        p_tags: list[str] = []
        if rw is not None:
            rewritten = (rw.get("new_text") or "").strip()
            reason = (rw.get("reason") or "").strip()
            if rewritten and original:
                ratio = round(_char_change_ratio(original, rewritten), 3)
                bucket = _change_bucket(ratio)
                # Classify FAIL and tag root-cause hypotheses.
                if ratio < 0.30:
                    fail_count += 1
                    if is_content_line:
                        content_fail += 1
                    else:
                        format_fail += 1
                    # --- Root-cause tags (content-line failures) --------
                    if is_content_line:
                        # Check if truncated: rewritten chars ~= budget soft cap
                        orig_n = len(original)
                        rew_n = len(rewritten)
                        soft_cap = max(1, math.ceil(orig_n * budget_multiplier))
                        if rew_n >= soft_cap - 2 and reason and ("截断" in reason or "pool" in reason.lower()):
                            p_tags.append("BUDGET_TRUNCATED_TAIL")
                            auto_diagnosis_tags.add("CONTENT_FAIL__truncated_no_pool")
                            truncation_in_content_count += 1
                        elif ratio == 0.0:
                            p_tags.append("IDENTICAL_OUTPUT_pure_copy")
                            auto_diagnosis_tags.add("CONTENT_FAIL__identical_output_copy")
                        elif "保留" in reason or "不改动" in reason or "原样" in reason:
                            p_tags.append("REASON_SAID_PRESERVE")
                            auto_diagnosis_tags.add("CONTENT_FAIL__reason_says_preserve")
                        else:
                            # Low ratio but not truncated → LLM just synonym-replaced.
                            p_tags.append("SUPERFICIAL_SYNONYM_REPLACE")
                            auto_diagnosis_tags.add("CONTENT_FAIL__superficial_synonym_replace")
                    else:  # format line failure
                        # Format lines with <20% change are actually OK per
                        # our new rule 0 — don't flag as pathology. Only tag
                        # truly egregious ones (<5% change = zero effort).
                        if ratio < 0.05:
                            p_tags.append("FORMAT_LINE_zero_effort")
                            auto_diagnosis_tags.add("FORMAT_FAIL__zero_effort")
                elif ratio < 0.55:
                    borderline_count += 1
                    if is_content_line:
                        content_borderline += 1
                    else:
                        format_borderline += 1
                    auto_diagnosis_tags.add("CONTENT_BORDERLINE__needs_more_JD_injection")
                else:
                    pass_count += 1
                    if is_content_line:
                        content_pass += 1
                    else:
                        format_pass += 1
                sum_ratio += ratio

                # Track truncation cross-cutting metric (regardless of ratio).
                if reason and ("截断" in reason or "truncated" in reason.lower()):
                    if is_content_line:
                        truncation_in_content_count += 1
                    else:
                        truncation_in_format_count += 1
        scored.append({
            "index": idx,
            "line_kind": line_kind,
            "is_content_line": is_content_line,
            "in_original_region": idx in paragraph_indices,
            "has_rewrite": rw is not None,
            "change_ratio": ratio,
            "change_bucket": bucket,
            "original_chars": len(original),
            "rewritten_chars": len(rewritten),
            "budget_multiplier": budget_multiplier,
            "chars_within_budget": (
                len(rewritten) <= max(1, math.ceil(len(original) * budget_multiplier))
                if original and rewritten else True
            ),
            "reason": reason[:80],
            "failure_tags": p_tags,
            "original": original[:240] + ("..." if len(original) > 240 else ""),
            "rewritten": rewritten[:240] + ("..." if len(rewritten) > 240 else ""),
        })
    total_scored = pass_count + borderline_count + fail_count
    avg_ratio = round(sum_ratio / total_scored, 3) if total_scored > 0 else 0.0

    # ---- Split aggregation: content-only ratio -----------------------------
    content_total = content_pass + content_borderline + content_fail
    content_avg_ratio = 0.0
    if content_total > 0:
        # Recompute avg for content lines only (the signal we actually care about).
        content_sum = 0.0
        for s in scored:
            if s["is_content_line"] and s["has_rewrite"] and s["change_ratio"] is not None:
                content_sum += float(s["change_ratio"])
        content_avg_ratio = round(content_sum / content_total, 3) if content_total else 0.0
    format_total = format_pass + format_borderline + format_fail

    # ---- Aggregate severity label -----------------------------------------
    fail_rate = round(fail_count / total_scored * 100, 1) if total_scored > 0 else 0.0
    # Use content-only fail rate as the primary signal (format lines are OK
    # to have low change). This matches our new rule 0 in the prompt.
    content_fail_rate = round(content_fail / content_total * 100, 1) if content_total > 0 else 0.0
    if content_fail_rate >= 50:
        severity = f"CRITICAL·CONTENT_FAIL≥50%（{content_fail}/{content_total}）"
    elif content_fail_rate >= 25:
        severity = f"WARN·CONTENT_FAIL≥25%（{content_fail}/{content_total}）"
    elif content_fail_rate > 0:
        severity = f"INFO·CONTENT_FAIL>0%（{content_fail}/{content_total}）"
    elif content_total == 0:
        severity = "WARN·NO_CONTENT_LINES_detected"
    else:
        severity = f"GOOD·0_CONTENT_FAIL（format_line_fail={format_fail}/{format_total}）"

    log.info(
        "jd_region_rewrite_change_strength_audit",
        region_id=region_id,
        region_type=region_type,
        region_type_label=region_type_label,
        summary_preview=parsed.summary[:120],
        severity=severity,
        rewrites_count=len(rewrites),
        truncated=truncated,
        total_scored=total_scored,
        missing_indices=missing,
        missing_count=len(missing),
        avg_change_ratio=avg_ratio,
        avg_change_bucket=_change_bucket(avg_ratio),
        # ---- Content vs Format split stats (THE NEW KEY METRICS) --------
        content_line_count=content_total,
        content_fail_count=content_fail,
        content_borderline_count=content_borderline,
        content_pass_count=content_pass,
        content_fail_pct=content_fail_rate,
        content_avg_change_ratio=content_avg_ratio,
        format_line_count=format_total,
        format_fail_count=format_fail,
        format_borderline_count=format_borderline,
        format_pass_count=format_pass,
        truncation_in_content=truncation_in_content_count,
        truncation_in_format=truncation_in_format_count,
        # ---- Aggregate buckets -----------------------------------------
        pass_count=pass_count,
        borderline_count=borderline_count,
        fail_count=fail_count,
        fail_percentage=fail_rate,
        # ---- Automated root-cause diagnosis tags -----------------------
        auto_diagnosed_root_causes=sorted(auto_diagnosis_tags),
        # ====== MOST IMPORTANT: per-paragraph before / after + score ======
        per_paragraph=scored,
    )
    # ====== END DIAGNOSTIC LOG #3 ======

    log.info(
        "jd_region_rewrite_success",
        region_id=region_id,
        region_type=region_type,
        rewrites_count=len(rewrites),
        truncated=truncated,
        summary_preview=parsed.summary[:80],
        avg_change_ratio=avg_ratio,  # also echo here for easier grep-ing
        fail_percentage=fail_rate,
    )

    # Final yield: the complete RewriteResult dict (no "type" field = done).
    yield {
        "summary": parsed.summary,
        "rewrites": rewrites,
        "region_id": region_id,
        "region_type": region_type,
        "region_type_label": region_type_label,
        "truncated_count": truncated,
        # Add audit aggregates to final payload so orchestrator / pipeline
        # can log top-level stats per-version without re-parsing.
        "_change_audit": {
            "avg_change_ratio": avg_ratio,
            "avg_change_bucket": _change_bucket(avg_ratio),
            "pass_count": pass_count,
            "borderline_count": borderline_count,
            "fail_count": fail_count,
            "fail_percentage": fail_rate,
            "severity": severity,
        },
        "_success": True,
    }
