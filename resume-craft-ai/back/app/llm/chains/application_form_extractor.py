"""Application form extractor chain — 网申包方式A §阶段3.

从「用户上传的网申截图 OCR 文本」中映射出网申包需要的 8 类结构化字段
+ extra_fields 扩展字段。与现有 ``application_pack_extractor``（从适配
简历抽取经历）区分：

  - 输入：多张截图 OCR 文本拼接（带 "--- 图 N ---" 分隔标记）+ 主库 4 类快照
    （basic/education/awards/socials，仅作参考提示，LLM 不应直接用它填充）
  - 输出：与 pack_json 结构对齐的 JSON，未识别字段留空字符串/空数组
    （合并由 service 层 ``_merge_screenshot_and_main`` 完成，不在 LLM 内做）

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

log = get_logger("application_form_extractor")


# --------------------------------------------------------------------
# Mock-mode 占位（开发联调用）
# --------------------------------------------------------------------

_MOCK_RESULT: dict[str, Any] = {
    "basic": {
        "name": "张三",
        "gender": "男",
        "phone": "13800138000",
        "email": "",
        "birth": "",
        "location": "北京",
    },
    "education": [
        {
            "school": "示例大学",
            "degree": "本科",
            "major": "计算机科学",
            "start": "2019-09",
            "end": "2023-06",
        }
    ],
    "awards": "",
    "socials": [],
    "experience": [
        {
            "company": "示例公司",
            "title": "前端工程师",
            "start": "2023-07",
            "end": "至今",
            "desc": "（占位）mock 模式生成的网申经历描述，配置 LLM_API_KEY 后替换为真实映射。",
            "type": "work",
        }
    ],
    "self_evaluation": "",
    "extra_fields": [
        {"label": "期望薪资", "value": "面议"},
    ],
}


# --------------------------------------------------------------------
# System prompt
# --------------------------------------------------------------------

_SYSTEM_PROMPT = """你是网申表单字段映射助手。用户消息会给你网申截图的 OCR 文本和候选人主库已知信息，你需要把 OCR 文本里的表单字段映射到下方结构。

【任务】
识别用户消息里 OCR 文本中的"字段名+字段值"对，映射到下方结构，输出严格 JSON（不要任何解释、不要 markdown 代码块）：

{
  "basic": {
    "name": "姓名",
    "gender": "性别",
    "birth": "出生日期（YYYY-MM-DD 或 YYYY-MM，未知则空字符串）",
    "phone": "手机",
    "email": "邮箱",
    "location": "所在地点",
    "hukou": "户口",
    "politics": "政治面貌",
    "nationality": "国籍",
    "hometown": "家乡"
  },
  "education": [
    {
      "school": "学校",
      "degree": "学历（大专/本科/硕士/博士）",
      "major": "专业",
      "major_courses": "主修课程（可选）",
      "start": "开始时间（YYYY-MM）",
      "end": "结束时间（YYYY-MM）",
      "gpa": "GPA（可选）"
    }
  ],
  "awards": "个人奖项（文本，多条用换行分隔）",
  "socials": [
    {"platform": "平台（如 GitHub/微博）", "account": "账号", "url": "链接"}
  ],
  "experience": [
    {
      "company": "公司/单位名",
      "title": "职位/角色",
      "start": "开始时间（YYYY-MM）",
      "end": "结束时间（YYYY-MM，至今填至今）",
      "desc": "经历描述（含关键业绩/技术栈）",
      "type": "work | project | internship"
    }
  ],
  "self_evaluation": "自我评价（文本）",
  "extra_fields": [
    {"label": "字段名", "value": "字段值"}
  ]
}

【映射规则】
1. 只识别 OCR 文本里出现的字段；截图未问到的字段留空字符串/空数组，不要用
   主库已知信息里的值填充（合并由后端完成）。
2. basic 字段：识别到填值，未识别的字段留空字符串。
3. education/socials/experience：识别到几条就输出几条；未识别则空数组 []。
   experience.type：work（正式工作）/ project（项目）/ internship（实习）。
4. awards/self_evaluation：识别到则填，未识别则空字符串。
5. extra_fields：截图里识别到但无法映射到上述 6 类的字段（如期望薪资、
   可入职时间、紧急联系人、求职意向等）放入此数组，每项 {"label": ..., "value": ...}。
   没有则空数组 []。
6. 时间格式统一为 YYYY-MM 或 YYYY-MM-DD；只有年份时用 YYYY。
7. 只输出 JSON，不要加 ```json 围栏。"""


# --------------------------------------------------------------------
# 输入构造
# --------------------------------------------------------------------

def _build_main_snapshot_text(main_snapshot: dict[str, Any]) -> str:
    """把主库 4 类快照格式化为简洁文本，仅作 LLM 参考提示。

    作用：让 LLM 知道候选人已知哪些字段（避免它编造 OCR 文本里没有的值），
    同时明确要求 LLM 不要用主库值填充（合并由后端做）。
    """
    basic = main_snapshot.get("basic") or {}
    education = main_snapshot.get("education") or []
    awards = main_snapshot.get("awards") or ""
    socials = main_snapshot.get("socials") or []

    bits: list[str] = []
    if basic:
        kv = [f"{k}: {v}" for k, v in basic.items() if v]
        if kv:
            bits.append("basic: " + " | ".join(kv))
    if education:
        for i, edu in enumerate(education, start=1):
            if not isinstance(edu, dict):
                continue
            kv = [f"{k}: {v}" for k, v in edu.items() if v]
            if kv:
                bits.append(f"education{i}: " + " | ".join(kv))
    if awards:
        bits.append(f"awards: {awards[:200]}")
    if socials:
        for i, s in enumerate(socials, start=1):
            if not isinstance(s, dict):
                continue
            kv = [f"{k}: {v}" for k, v in s.items() if v]
            if kv:
                bits.append(f"social{i}: " + " | ".join(kv))

    return "\n".join(bits) if bits else "（主库无已知信息）"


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
        log.warning("application_form_extractor_empty_response_retry")
        response = await llm.ainvoke(
            [SystemMessage(content=_SYSTEM_PROMPT), HumanMessage(content=prompt)]
        )
        content = getattr(response, "content", None) or str(response)
    return content


# --------------------------------------------------------------------
# Public entry
# --------------------------------------------------------------------

async def extract_application_form_fields(
    *,
    ocr_text: str,
    main_snapshot: dict[str, Any] | None = None,
    llm: BaseChatModel | None = None,
) -> dict[str, Any]:
    """从网申截图 OCR 文本映射出 pack_json 结构。

    返回与 pack_json 结构对齐的 dict（未识别字段留空字符串/空数组）：
      {
        "basic": {...}, "education": [...], "awards": "",
        "socials": [...], "experience": [...], "self_evaluation": "",
        "extra_fields": [{"label": "...", "value": "..."}]
      }

    失败时抛异常（由 service 层捕获并标记 ApplicationPack.status=FAILED），
    不静默兜底——否则会产出与截图脱节的误导性 PENDING_FILLING 包。

    mock 模式（settings.mock_mode 或无 LLM_API_KEY）返回占位结构。
    """
    if settings.mock_mode or not is_llm_configured():
        log.info("application_form_extractor_mock_mode")
        return json.loads(json.dumps(_MOCK_RESULT))  # deep copy 避免污染常量

    if llm is None:
        llm = get_llm().bind(temperature=0.2, max_tokens=3500)

    main_text = _build_main_snapshot_text(main_snapshot or {})

    prompt = (
        f"网申截图 OCR 文本：\n{ocr_text or '（OCR 未识别到文本）'}\n\n"
        f"候选人主库已知信息：\n{main_text}"
    )

    log.info(
        "application_form_extractor_calling_llm",
        ocr_text_len=len(ocr_text or ""),
        has_main=bool(main_text),
    )
    try:
        async with llm_call_guard():
            raw = await _invoke_llm(llm, prompt)
    except Exception:
        log.exception("application_form_extractor_llm_failed")
        raise

    cleaned = _clean_json_text(raw)
    try:
        result = json.loads(cleaned)
    except json.JSONDecodeError as e:
        log.error(
            "application_form_extractor_json_parse_failed",
            error=str(e),
            preview=cleaned[:300],
        )
        raise

    # 归一化：确保各字段类型正确
    norm = _normalize_result(result)
    log.info(
        "application_form_extractor_success",
        basic_keys=len([v for v in norm["basic"].values() if v]),
        education_count=len(norm["education"]),
        experience_count=len(norm["experience"]),
        socials_count=len(norm["socials"]),
        extra_count=len(norm["extra_fields"]),
    )
    return norm


def _normalize_result(result: Any) -> dict[str, Any]:
    """归一化 LLM 输出，确保各字段类型与 pack_json 结构对齐。"""
    if not isinstance(result, dict):
        return {
            "basic": {}, "education": [], "awards": "",
            "socials": [], "experience": [], "self_evaluation": "",
            "extra_fields": [],
        }

    # basic: 字典，值统一为 str
    basic_raw = result.get("basic") or {}
    norm_basic: dict[str, str] = {}
    if isinstance(basic_raw, dict):
        for k, v in basic_raw.items():
            norm_basic[str(k)] = str(v) if v is not None else ""

    # education/socials/experience: 列表 of dict
    def _norm_list(raw: Any, valid_keys: set[str] | None = None) -> list[dict[str, Any]]:
        if not isinstance(raw, list):
            return []
        out: list[dict[str, Any]] = []
        for it in raw:
            if not isinstance(it, dict):
                continue
            item = {k: (str(v) if v is not None else "") for k, v in it.items()}
            out.append(item)
        return out

    norm_education = _norm_list(result.get("education"))
    norm_socials = _norm_list(result.get("socials"))

    # experience: type 归一化到合法值
    valid_types = {"work", "project", "internship"}
    exp_raw = result.get("experience") or []
    norm_exp: list[dict[str, Any]] = []
    if isinstance(exp_raw, list):
        for it in exp_raw:
            if not isinstance(it, dict):
                continue
            t = str(it.get("type") or "work").strip()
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

    # awards/self_evaluation: 文本
    norm_awards = str(result.get("awards") or "")
    norm_self_eval = str(result.get("self_evaluation") or "")

    # extra_fields: 列表 of {label, value}
    extra_raw = result.get("extra_fields") or []
    norm_extra: list[dict[str, str]] = []
    if isinstance(extra_raw, list):
        for it in extra_raw:
            if not isinstance(it, dict):
                continue
            label = str(it.get("label") or "").strip()
            if not label:
                continue
            norm_extra.append({
                "label": label,
                "value": str(it.get("value") or ""),
            })

    return {
        "basic": norm_basic,
        "education": norm_education,
        "awards": norm_awards,
        "socials": norm_socials,
        "experience": norm_exp,
        "self_evaluation": norm_self_eval,
        "extra_fields": norm_extra,
    }
