"""Extension form-field matcher chain — maps form controls to QuickFill schema paths.

Invoked by the browser extension when the heuristic matcher produces
low-confidence fields. The LLM receives only form-field *metadata*
(label/name/placeholder/options/surrounding text) and returns a mapping
to a QuickFill schema path. It never sees the user's actual QuickFill
data — that stays in the extension and is filled client-side.

Design mirrors quickfill_translator.py: single LLM call, JSON output,
failures swallowed and logged (return empty matches so the caller can
degrade gracefully).
"""
from __future__ import annotations

import json
import re
from typing import Any

from langchain_core.language_models.chat_models import BaseChatModel
from langchain_core.messages import HumanMessage, SystemMessage

from app.core.config import settings
from app.core.logging import get_logger
from app.llm.providers import get_llm, is_llm_configured

log = get_logger("extension_matcher")

# QuickFill schema 路径清单 —— 与 extension/src/shared/quickfill-schema.js 一一对应。
# 传给 LLM 作为可映射目标，避免它编造不存在的路径。
_QUICKFILL_SCHEMA_TEXT = """QuickFill 字段路径清单（field 必须从下列选取，否则填 null）：

基本信息 basic.*:
  - basic.name        姓名
  - basic.gender      性别（男/女）
  - basic.birth       出生年月
  - basic.phone       电话/手机
  - basic.email       邮箱
  - basic.location    所在地/现居地
  - basic.hukou       户籍/户口
  - basic.politics    政治面貌

求职期望 expectation.*:
  - expectation.position   意向岗位
  - expectation.city       意向城市
  - expectation.salary     期望薪资
  - expectation.industry   意向行业

文本信息 text.*:
  - text.certificates  证书
  - text.languages     语言能力
  - text.awards        奖项
  - text.about         自我介绍
  - text.family        家庭信息
  - text.emergency     紧急联系人

教育经历 education[0].*（第一条）:
  - education[0].school  学校
  - education[0].degree  学历
  - education[0].major   专业
  - education[0].start   开始时间
  - education[0].end     结束时间
  - education[0].gpa     GPA

工作/实习经历 experience[0].*（第一条）:
  - experience[0].company  公司
  - experience[0].title    职位
  - experience[0].start    开始时间
  - experience[0].end      结束时间
  - experience[0].desc     工作描述

技能 skills[0].*（第一条）:
  - skills[0].name   技能名称
  - skills[0].level  掌握程度"""

_SYSTEM_PROMPT = """你是表单字段映射助手。给定一组网页表单字段的元数据，将每个字段映射到 QuickFill schema 路径。

映射规则：
1. 根据字段的 label / placeholder / name / id / surrounding_text / options 综合判断它对应哪个 QuickFill 字段
2. field 必须从下方的「QuickFill 字段路径清单」中选取，无法确定时填 null
3. confidence 取 0.0-1.0，表示你对这次映射的把握
4. reason 简短说明判断依据（如 "label 为「手机号」"）

输出格式：严格的 JSON 数组，每个元素形如：
  {"selector": "...", "field": "basic.name", "confidence": 0.9, "reason": "..."}

要求：
- 直接输出 JSON 数组，不要加 markdown 代码块，不要加任何解释
- 输入有几个字段，输出就有几个元素，顺序对应
- field 为 null 时 confidence 填 0.0

""" + _QUICKFILL_SCHEMA_TEXT


def _clean_json_text(text: str) -> str:
    """去除 LLM 可能添加的 markdown 代码块和多余空白。"""
    cleaned = text.strip()
    cleaned = re.sub(r"^```(?:json)?\s*\n?", "", cleaned)
    cleaned = re.sub(r"\n?```\s*$", "", cleaned)
    return cleaned.strip()


def _truncate(s: str, n: int = 200) -> str:
    if not s:
        return ""
    s = str(s).strip()
    return s if len(s) <= n else s[:n] + "..."


def _build_user_message(fields: list[dict]) -> str:
    """把字段元数据列表格式化成 LLM 可读的 JSON。"""
    items = []
    for f in fields:
        items.append({
            "selector": _truncate(f.get("selector", ""), 120),
            "type": f.get("type", ""),
            "label": _truncate(f.get("label", ""), 80),
            "placeholder": _truncate(f.get("placeholder", ""), 80),
            "name": _truncate(f.get("name", ""), 60),
            "id": _truncate(f.get("id", ""), 60),
            "options": (f.get("options") or [])[:20],
            "surrounding_text": _truncate(f.get("surrounding_text", ""), 120),
        })
    return "待映射的表单字段：\n" + json.dumps(items, ensure_ascii=False, indent=2)


def _normalize_matches(raw: Any, fields: list[dict]) -> list[dict]:
    """把 LLM 输出归一化成 [{selector, field, confidence, reason}]。

    容错：LLM 可能输出单对象、缺字段、顺序错乱等。按 selector 对齐回输入。
    """
    if isinstance(raw, dict):
        raw = [raw]
    if not isinstance(raw, list):
        return []

    # 按 selector 建索引（LLM 输出顺序应与输入一致，但保险起见用 selector 对齐）
    by_selector: dict[str, dict] = {}
    for item in raw:
        if not isinstance(item, dict):
            continue
        sel = str(item.get("selector", "")).strip()
        if sel:
            by_selector[sel] = item

    result = []
    for f in fields:
        sel = str(f.get("selector", "")).strip()
        item = by_selector.get(sel)
        if not item:
            # 找不到对应项，标记为未映射
            result.append({
                "selector": sel,
                "field": None,
                "confidence": 0.0,
                "reason": "LLM 未返回该字段的映射",
            })
            continue

        field = item.get("field")
        if field is not None:
            field = str(field).strip()
            if field.lower() in ("null", "none", "n/a", ""):
                field = None

        try:
            confidence = float(item.get("confidence", 0.0))
        except (TypeError, ValueError):
            confidence = 0.0
        confidence = max(0.0, min(1.0, confidence))

        result.append({
            "selector": sel,
            "field": field,
            "confidence": confidence,
            "reason": str(item.get("reason", ""))[:200],
        })
    return result


async def match_fields(
    fields: list[dict],
    llm: BaseChatModel | None = None,
) -> list[dict]:
    """将表单字段元数据映射到 QuickFill schema 路径。

    Args:
        fields: 字段元数据列表，每项是 dict（来自 ExtensionMatchRequest.fields）。
        llm: 可选的 LLM 实例，默认用 get_llm()。

    Returns:
        映射结果列表 [{selector, field, confidence, reason}]，与输入顺序一致。
        失败时返回空列表（caller 降级为「跳过这些字段」）。
    """
    if not fields:
        return []

    if settings.mock_mode or not is_llm_configured():
        log.info("extension_match_mock_mode", field_count=len(fields))
        return []

    if llm is None:
        llm = get_llm()

    # 分批：每批最多 20 个字段，避免 token 超限
    BATCH = 20
    all_results: list[dict] = []
    for i in range(0, len(fields), BATCH):
        batch = fields[i:i + BATCH]
        try:
            user_msg = _build_user_message(batch)
            response = await llm.ainvoke(
                [SystemMessage(content=_SYSTEM_PROMPT), HumanMessage(content=user_msg)]
            )
            content = getattr(response, "content", None) or str(response)
            cleaned = _clean_json_text(content)
            parsed = json.loads(cleaned)
            all_results.extend(_normalize_matches(parsed, batch))
            log.info("extension_match_batch_ok", batch_size=len(batch))
        except Exception:
            log.exception("extension_match_batch_failed", batch_index=i // BATCH)
            # 失败的批次：所有字段标记为未映射，不阻塞其它批次
            for f in batch:
                all_results.append({
                    "selector": str(f.get("selector", "")),
                    "field": None,
                    "confidence": 0.0,
                    "reason": "LLM 调用失败",
                })

    return all_results
