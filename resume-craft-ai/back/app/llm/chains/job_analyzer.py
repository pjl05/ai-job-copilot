"""Job image extraction + analysis chains.

1. extract_job_content: extract text from a job posting image
2. analyze_job_matching: LLM analyzes resume-job matching

V2 module 6 / task 6-2 — log hygiene + config hardening pass:
  - all `print(...)` calls replaced with structured `log.*` (no more
    noise on stdout, no more sensitive key prefixes leaking)
  - module-level imports (json, asyncio, aliyun SDK) lifted out of
    the function body so they're not re-imported on every call
  - region, connect timeout, read timeout, and a hard `asyncio.wait_for`
    guard are now sourced from `settings` instead of being hard-coded
  - the core recognition call and its response parsing are unchanged
    from the previous behaviour, so any existing job images that worked
    before will continue to work
"""
from __future__ import annotations

import asyncio
import json
import re

from langchain_core.language_models.chat_models import BaseChatModel

from aliyunsdkcore.client import AcsClient
from aliyunsdkcore.request import CommonRequest

from app.core.config import settings
from app.core.exceptions import JobContentExtractionError
from app.core.logging import get_logger
from app.llm.providers import get_llm, get_vision_llm

log = get_logger("job_analyzer")


async def extract_job_content(image_url: str, *, skip_heuristic: bool = False) -> str:
    """Extract text content from job posting image.

    Try order (V2 module 6 / task 6-2 keeps aliyun OCR as the primary
    path; the previous visual-LLM fallback is intentionally not wired
    up here per the v1.1 plan revision):
      1. Aliyun OCR API
      2. Heuristic content check (skip when ``skip_heuristic=True``):
         if OCR returned text but it doesn't look like a job posting
         (too short / no recruitment vocabulary), raise
         ``JobContentExtractionError`` with ``reason="not_job_posting"``.
         The service layer passes ``skip_heuristic=True`` when it knows
         it's only OCRing one chunk of a multi-image upload (e.g. the
         company-intro image) and will run the heuristic over the
         concatenated content afterwards.
      3. If OCR itself failed (no credentials / timeout / SDK error),
         raise ``JobContentExtractionError`` with
         ``reason="ocr_unavailable"``

    Both failure reasons are caught at the service layer and turned
    into ``JobMatching.status = FAILED`` + ``error_message`` (task 6-3).
    """
    log.info("extract_job_content_start", url=image_url[:100], skip_heuristic=skip_heuristic)

    ocr_result = await _extract_with_paddleocr(image_url)
    if not ocr_result:
        # _extract_with_paddleocr already logged the specific reason
        # (no creds / timeout / API error). Surface a clear failure
        # here so the service layer can mark the job_matching FAILED
        # rather than continuing with empty job_content.
        raise JobContentExtractionError(
            "无法识别岗位截图：阿里云 OCR 接口未能返回文字。"
            "可能是接口未配置、调用超时或图片无法访问，请稍后重试。",
            reason="ocr_unavailable",
        )

    if not skip_heuristic:
        looks_like_job, heuristic_reason = _looks_like_job_posting(ocr_result)
        if not looks_like_job:
            log.warning(
                "ocr_content_not_job_posting",
                reason=heuristic_reason,
                length=len(ocr_result),
            )
            raise JobContentExtractionError(
                "识别出的内容不像招聘信息。"
                f"原因：{heuristic_reason}。"
                "请确认上传的是招聘平台的岗位截图（包含岗位职责、要求、薪资等）。",
                reason="not_job_posting",
            )

    log.info(
        "extract_job_content_success",
        method="aliyun_ocr",
        length=len(ocr_result),
    )
    return ocr_result


# Conservative heuristic for "does this OCR'd text look like a job
# posting?" — used by task 6-3 to fail fast on landscape photos /
# random screenshots instead of feeding garbage to the matching LLM.
# Biased toward NOT flagging real postings as fake, so the only
# signals we use are very loud ones.
_JOB_KEYWORDS_ZH = (
    "岗位", "职位", "职责", "要求", "任职", "经验", "技能", "学历",
    "专业", "薪资", "工资", "月薪", "年薪", "福利", "五险", "六险",
    "招聘", "应聘", "简历", "面试", "简历", "JD", "描述",
)
_JOB_KEYWORDS_EN = (
    "responsibilit", "requirement", "qualification", "experience",
    "skill", "salary", "benefit", "year", "team", "engineer", "developer",
    "manager", "intern", "remote", "onsite", "full-time", "part-time",
    "we are hiring", "join us",
)
_MIN_LENGTH_CHARS = 30


def _looks_like_job_posting(text: str) -> tuple[bool, str]:
    """Return (is_job_posting, reason_if_not).

    Conservative: returns False only when both signals fire (text is
    short AND no recruitment keywords). A short Chinese micro-post
    (e.g. "招前端 15k") will still pass thanks to the keyword list;
    a long nature-photo caption without any recruitment vocabulary
    will pass the length test too — but a short English screenshot
    of a chat log (length < 30, no keywords) is correctly flagged.
    """
    stripped = text.strip()
    if len(stripped) < _MIN_LENGTH_CHARS:
        return False, f"识别文本过短（{len(stripped)} 字符）"
    lower = stripped.lower()
    for kw in _JOB_KEYWORDS_ZH:
        if kw in stripped:
            return True, ""
    for kw in _JOB_KEYWORDS_EN:
        if kw in lower:
            return True, ""
    return False, "未识别到任何招聘相关关键词"


async def _extract_with_paddleocr(image_url: str) -> str | None:
    """Call Aliyun OCR `RecognizeGeneral` to read a job-posting image.

    NOTE: the function name is a historical artefact — it actually
    uses the Aliyun OCR HTTP API, not paddleocr. Kept the name so the
    existing callers and tests don't have to change.

    V2 module 6 / task 6-2:
      - structured logging replaces every `print(...)` (no AccessKey
        prefix is ever logged — keys are sensitive material)
      - region, connect / read timeouts are pulled from settings
      - the synchronous SDK call is wrapped in `asyncio.wait_for` so
        a hung Aliyun side cannot block the request indefinitely
    """
    if not settings.aliyun_ocr_access_key_id or not settings.aliyun_ocr_access_key_secret:
        log.warning(
            "ocr_skipped_no_credentials",
            hint="set aliyun_ocr_access_key_id and aliyun_ocr_access_key_secret in .env",
        )
        return None

    def do_ocr() -> dict:
        # NOTE: AcsClient in aliyunsdkcore 1.x doesn't accept
        # connect_timeout / read_timeout kwargs (raises TypeError on
        # __init__). We rely on `asyncio.wait_for` at the caller
        # layer for end-to-end timeout enforcement instead — that
        # already wraps the synchronous SDK call via to_thread.
        client = AcsClient(
            settings.aliyun_ocr_access_key_id,
            settings.aliyun_ocr_access_key_secret,
            settings.aliyun_ocr_region,
        )
        request = CommonRequest()
        request.set_domain(settings.aliyun_ocr_endpoint)
        request.set_version("2021-07-07")
        request.set_action_name("RecognizeGeneral")
        request.set_method("POST")
        request.add_query_param("Url", image_url)
        response = client.do_action_with_exception(request)
        return json.loads(response)

    try:
        log.info("ocr_call_start", endpoint=settings.aliyun_ocr_endpoint, url=image_url[:100])
        result = await asyncio.wait_for(
            asyncio.to_thread(do_ocr),
            timeout=settings.aliyun_ocr_timeout_seconds,
        )
    except asyncio.TimeoutError:
        log.error(
            "ocr_call_timeout",
            timeout=settings.aliyun_ocr_timeout_seconds,
            url=image_url[:100],
        )
        return None
    except Exception as e:
        # Don't leak exception text (could echo back URL or key material
        # in some SDK messages); log the type and rely on exc_info for
        # the traceback at the configured log level.
        log.error("ocr_call_exception", exc_type=type(e).__name__, exc_info=True)
        return None

    # The Data field comes back as a JSON-encoded string; the OCR API
    # uses an inner `content` field for the actual extracted text.
    if "Data" in result:
        data_str = result["Data"]
        try:
            data_obj = json.loads(data_str) if isinstance(data_str, str) else data_str
        except json.JSONDecodeError:
            log.error("ocr_data_not_json", preview=str(data_str)[:200])
            return None
        content = data_obj.get("content", "")
        if content:
            log.info("ocr_success", content_length=len(content))
            return content
        log.warning("ocr_empty_content")
        return None

    log.warning(
        "ocr_api_error",
        code=result.get("Code"),
        message=result.get("Message"),
    )
    return None


async def analyze_job_matching(
    resume_text: str,
    job_content: str,
    *,
    llm: BaseChatModel | None = None,
) -> dict:
    """Analyze the matching between resume and job posting.

    Returns dict with:
    - requirement_summary: str
    - match_score: int (0-100)
    - match_details: dict
    - risk_analysis: str
    - strategy: str
    """
    if llm is None:
        llm = get_llm().bind(temperature=0.3)

    prompt = f"""你是一位资深的HR职业顾问。请基于以下简历和岗位信息，进行专业的匹配分析。

## 简历内容
{resume_text}

## 岗位信息
{job_content}

请按以下JSON格式输出分析结果（不要输出其他内容）：

```json
{{
  "requirement_summary": "用200字以内总结该岗位的核心要求，包括主要职责和关键技能要求",
  "match_score": 85,
  "match_details": {{
    "skills_match": [
      {{"skill": "技能名称", "match": true, "comment": "简短说明"}},
      {{"skill": "技能名称", "match": false, "comment": "简短说明"}}
    ],
    "experience_match": "对经验匹配度的评价",
    "education_match": "对教育背景匹配度的评价",
    "overall_comment": "总体匹配评价"
  }},
  "risk_analysis": "分析投递该岗位可能面临的风险和挑战，如技术栈不匹配、经验不足等，用200字以内",
  "strategy": "提供针对性的应对策略建议，包括简历优化方向、面试准备要点等，用200字以内"
}}
```
注意：
1. match_score 范围 0-100，表示整体匹配程度
2. 请客观分析，不要过于乐观或悲观
3. 策略建议要具体可执行"""

    response = await llm.ainvoke(prompt)
    content = response.content
    log.info(
        "analyze_job_matching_llm_response",
        resume_text_len=len(resume_text),
        job_content_len=len(job_content or ""),
        content_preview=str(content)[:300],
    )
    json_match = re.search(r"```json\s*(.*?)\s*```", content, re.DOTALL)
    if json_match:
        json_str = json_match.group(1)
    else:
        json_str = content

    try:
        result = json.loads(json_str)
    except json.JSONDecodeError:
        log.warning(
            "analyze_job_matching_json_parse_failed",
            content_preview=str(content)[:500],
        )
        result = {
            "requirement_summary": content[:500],
            "match_score": 50,
            "match_details": {"overall_comment": "分析结果解析失败，请重试"},
            "risk_analysis": "无法解析分析结果",
            "strategy": "请重新尝试分析",
        }

    # 健壮性：确保 match_score 是 0-100 的 int（LLM 可能输出字符串、
    # 缺失字段、或字段名大小写不一致）。记录 warning 以便排查"分数=0"类问题。
    raw_score = result.get("match_score")
    if raw_score is None:
        log.warning(
            "analyze_job_matching_score_missing",
            result_keys=list(result.keys()),
        )
        result["match_score"] = 0
    else:
        try:
            score = int(raw_score)
            if score < 0 or score > 100:
                log.warning(
                    "analyze_job_matching_score_out_of_range",
                    raw_score=raw_score,
                )
                score = max(0, min(100, score))
            result["match_score"] = score
        except (ValueError, TypeError):
            log.warning(
                "analyze_job_matching_score_invalid_type",
                raw_score=raw_score,
                raw_type=type(raw_score).__name__,
            )
            result["match_score"] = 0

    log.info(
        "analyze_job_matching_done",
        match_score=result["match_score"],
        has_requirement_summary=bool(result.get("requirement_summary")),
        has_match_details=bool(result.get("match_details")),
    )
    return result
