"""Application pack extractor chain — 岗位网申包 §阶段3.

从「按 JD 适配后生成的新简历」中抽取网申包需要的 4 类匹配字段中的 2 类
结构化数据：``experience``（工作/项目/实习，含 type）与 ``self_evaluation``。
另外 2 类匹配字段（无）——网申包的 basic/education/awards/socials 由 service
层直接从主库 UserProfileSource 快照复制，不走本 chain。

输入：
  - ``rewrites``           新简历的段落级改写（paragraph_index/new_text/reason），
                           来自匹配生成 Resume.parsed_json.rewrites
  - ``paragraphs``          新简历渲染后的段落文本（优先用它，覆盖更全），
                           来自匹配生成 Resume.parsed_json.paragraphs
  - ``original_parsed_json`` 原简历结构化数据（experiences/projects），
                           作为「公司/职位/时间」结构骨架提示，让 LLM 产出
                           与候选人真实经历对齐的条目，仅描述用适配后的内容
  - ``jd_summary``          目标岗位核心要求（JobMatching.requirement_summary）

输出：``{"experience": [...], "self_evaluation": str}``，与
ApplicationPackData.experience / self_evaluation 同构。

硬约束（project_memory）：
  - get_llm() 已全局 extra_body={"thinking":{"type":"disabled"}} 关闭推理，本
    chain 直接 get_llm().bind(...)，不再单独传 thinking
  - reasoning_effort='none' 在 V4 非法，禁用
  - 不能用 model_kwargs 传 thinking
  - 服务端偶发空响应（已知 bug）：检测 content.strip() 为空则 1 次重试兜底
"""
from __future__ import annotations

import json
import re
from typing import Any

from langchain_core.language_models.chat_models import BaseChatModel
from langchain_core.messages import HumanMessage, SystemMessage

from app.core.config import settings
from app.core.logging import get_logger
from app.llm.circuit_breaker import llm_call_guard
from app.llm.providers import get_llm, is_llm_configured

log = get_logger("application_pack_extractor")


# --------------------------------------------------------------------
# Mock-mode 占位（开发联调用）
# --------------------------------------------------------------------

_MOCK_RESULT: dict[str, Any] = {
    "experience": [
        {
            "company": "示例公司",
            "title": "示例岗位",
            "start": "2023-06",
            "end": "2024-03",
            "desc": "（占位）mock 模式生成的网申包经历描述，配置 LLM_API_KEY 后替换为真实抽取。",
            "type": "work",
        }
    ],
    "self_evaluation": "（占位）mock 模式生成的自我评价，配置 LLM_API_KEY 后替换为真实抽取。",
}


# --------------------------------------------------------------------
# 输入构造
# --------------------------------------------------------------------

_SYSTEM_PROMPT = """你是简历结构化抽取助手。用户消息会给你目标岗位核心要求、候选人原始经历结构和适配后的新简历全文，你需要从中抽取网申填表需要的字段。

【任务】
抽取以下两类字段，输出严格 JSON（不要任何解释、不要 markdown 代码块）：

{
  "experience": [
    {
      "company": "公司/单位名",
      "title": "职位/角色",
      "start": "开始时间（如 2023-06，未知则空字符串）",
      "end": "结束时间（如 2024-03，至今填至今，未知则空字符串）",
      "desc": "这段经历的描述（用新简历里适配后的表述，120-260 字，含关键业绩/技术栈）",
      "type": "work | project | internship"
    }
  ],
  "self_evaluation": "自我评价（150-300 字，从新简历的概述/评价段落提炼，突出与 JD 的匹配度）"
}

【抽取规则】
1. experience 按「工作经历 / 项目经历 / 实习经历」三类归入同一列表，用 type 区分：
   - work：正式工作经历（有公司+职位）
   - project：项目经历（无明确公司或以项目为主）
   - internship：实习经历
2. 每条 desc 必须用新简历适配后的表述（不要照抄原始结构骨架里的旧描述）。
3. 若新简历未涉及某类经历，对应列表为空数组 []，不要编造。
4. self_evaluation 从新简历的开篇概述/自我评价段落提炼，不要凭空生成；若新简历无相关段落则填空字符串。
5. 时间格式统一为 YYYY-MM；只有年份时用 YYYY。
6. 只输出 JSON，不要加 ```json 围栏。"""


def _build_resume_text(
    *,
    rewrites: list[dict] | None,
    paragraphs: list | None,
    original_parsed_json: dict[str, Any] | None,
) -> str:
    """拼出适配后新简历的纯文本。

    优先用 paragraphs（渲染全量段落）；其次用 rewrites 的 new_text（按
    paragraph_index 排序）；两者都空时回退原简历 summary，保证 prompt 非空。
    """
    # 1) paragraphs：渲染后的完整段落（最全）
    if isinstance(paragraphs, list) and paragraphs:
        bits = [p.get("text") if isinstance(p, dict) else p for p in paragraphs]
        text = "\n".join(b for b in bits if b and str(b).strip())
        if text.strip():
            return text

    # 2) rewrites：按 paragraph_index 排序拼 new_text
    if isinstance(rewrites, list) and rewrites:
        ordered = sorted(
            (r for r in rewrites if isinstance(r, dict)),
            key=lambda r: r.get("paragraph_index", 0) or 0,
        )
        text = "\n".join(
            str(r.get("new_text") or "").strip()
            for r in ordered
            if str(r.get("new_text") or "").strip()
        )
        if text.strip():
            return text

    # 3) 回退：原简历 summary
    if original_parsed_json:
        summary = original_parsed_json.get("summary") or ""
        if summary.strip():
            return summary
    return "（新简历内容不可用）"


def _build_structure_hint(
    original_parsed_json: dict[str, Any] | None,
) -> str:
    """从原简历 parsed_json 提炼经历/项目骨架（公司/职位/时间）。

    给 LLM 一个结构参照，避免抽出来的条目公司名/职位/时间与候选人真实
    历史脱节。描述字段故意不放进骨架（防止 LLM 照抄旧描述）。
    """
    if not original_parsed_json:
        return "（原简历结构化数据不可用）"

    lines: list[str] = []

    experiences = original_parsed_json.get("experiences") or []
    if isinstance(experiences, list):
        for i, x in enumerate(experiences, start=1):
            if not isinstance(x, dict):
                continue
            company = x.get("company") or ""
            role = x.get("role") or x.get("title") or ""
            start = x.get("start") or ""
            end = x.get("end") or ""
            if not (company or role):
                continue
            lines.append(
                f"经历{i}：{company} / {role} / {start}~{end}（推断类型：work 或 internship）"
            )

    projects = original_parsed_json.get("projects") or []
    if isinstance(projects, list):
        for i, p in enumerate(projects, start=1):
            if not isinstance(p, dict):
                continue
            name = p.get("name") or ""
            role = p.get("role") or ""
            if not name:
                continue
            lines.append(f"项目{i}：{name} / {role}（类型：project）")

    return "\n".join(lines) if lines else "（原简历无可识别的经历/项目结构）"


def _clean_json_text(text: str) -> str:
    """去除 LLM 可能添加的 markdown 围栏与多余空白。"""
    cleaned = (text or "").strip()
    cleaned = re.sub(r"^```(?:json)?\s*\n?", "", cleaned)
    cleaned = re.sub(r"\n?```\s*$", "", cleaned)
    return cleaned.strip()


async def _invoke_llm(llm: BaseChatModel, prompt: str) -> str:
    """调一次 LLM 并返回 content 文本（不含清洗）。

    封装为独立函数以便「空响应重试」复用：deepseek-v4-flash 偶发返回空
    content（已知 bug），检测 content.strip() 为空则重试 1 次。
    """
    response = await llm.ainvoke(
        [SystemMessage(content=_SYSTEM_PROMPT), HumanMessage(content=prompt)]
    )
    content = getattr(response, "content", None) or str(response)
    if not content.strip():
        log.warning("application_pack_extractor_empty_response_retry")
        response = await llm.ainvoke(
            [SystemMessage(content=_SYSTEM_PROMPT), HumanMessage(content=prompt)]
        )
        content = getattr(response, "content", None) or str(response)
    return content


# --------------------------------------------------------------------
# Public entry
# --------------------------------------------------------------------

async def extract_application_pack_data(
    *,
    rewrites: list[dict] | None = None,
    paragraphs: list | None = None,
    original_parsed_json: dict[str, Any] | None = None,
    jd_summary: str = "",
    llm: BaseChatModel | None = None,
) -> dict[str, Any]:
    """从新生成适配简历抽取 ``{experience, self_evaluation}``。

    失败时抛异常（由 service 层捕获并标记 ApplicationPack.status=FAILED），
    不静默兜底——否则会产出与适配简历脱节的误导性 DONE 包。

    mock 模式（settings.mock_mode 或无 LLM_API_KEY）返回占位结构。
    """
    if settings.mock_mode or not is_llm_configured():
        log.info("application_pack_extractor_mock_mode")
        return json.loads(json.dumps(_MOCK_RESULT))  # deep copy 避免污染常量

    if llm is None:
        llm = get_llm().bind(temperature=0.3, max_tokens=3000)

    resume_text = _build_resume_text(
        rewrites=rewrites,
        paragraphs=paragraphs,
        original_parsed_json=original_parsed_json,
    )
    structure_hint = _build_structure_hint(original_parsed_json)

    prompt = (
        f"目标岗位核心要求：\n{jd_summary or '（未提供）'}\n\n"
        f"候选人原始经历结构：\n{structure_hint}\n\n"
        f"适配后的新简历全文：\n{resume_text}"
    )

    log.info("application_pack_extractor_calling_llm")
    try:
        async with llm_call_guard():
            raw = await _invoke_llm(llm, prompt)
    except Exception:
        log.exception("application_pack_extractor_llm_failed")
        raise

    cleaned = _clean_json_text(raw)
    try:
        result = json.loads(cleaned)
    except json.JSONDecodeError as e:
        log.error(
            "application_pack_extractor_json_parse_failed",
            error=str(e),
            preview=cleaned[:300],
        )
        raise

    # 归一化：确保 experience 是 list，self_evaluation 是 str，type 合法
    exp_raw = result.get("experience")
    if not isinstance(exp_raw, list):
        exp_raw = []
    norm_exp: list[dict[str, Any]] = []
    valid_types = {"work", "project", "internship"}
    for it in exp_raw:
        if not isinstance(it, dict):
            continue
        t = (it.get("type") or "work").strip()
        if t not in valid_types:
            t = "work"
        norm_exp.append({
            "company": str(it.get("company") or ""),
            "title": str(it.get("title") or ""),
            "start": str(it.get("start") or ""),
            "end": str(it.get("end") or ""),
            "desc": str(it.get("desc") or ""),
            "type": t,
        })
    self_eval = str(result.get("self_evaluation") or "")

    log.info(
        "application_pack_extractor_success",
        experience_count=len(norm_exp),
        self_evaluation_len=len(self_eval),
    )
    return {"experience": norm_exp, "self_evaluation": self_eval}
