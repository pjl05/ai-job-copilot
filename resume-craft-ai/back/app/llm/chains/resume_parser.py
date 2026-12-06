"""resume_parser chain: raw OCR text -> ResumeStructured.

We don't use `with_structured_output(method="function_calling")` because
some providers (notably DeepSeek via the OpenAI-compatible endpoint)
return `None` from the chain even on a successful HTTP 200 when the
model decides not to call a tool. Instead we ask the LLM for plain
JSON, parse the response, and validate with Pydantic. If parsing or
validation fails, we fall back to a minimal `ResumeStructured` with
the raw text as the summary so downstream section analysis can still
proceed.
"""
from __future__ import annotations

import json
import re
from functools import lru_cache

from langchain_core.prompts import ChatPromptTemplate
from langchain_core.runnables import Runnable

from app.llm.providers import get_llm
from app.llm.prompts.resume_parser import RESUME_PARSER_SYSTEM, RESUME_PARSER_USER
from app.llm.schemas import ResumeStructured


@lru_cache
def get_resume_parser() -> Runnable:
    llm = get_llm().bind(temperature=0.1)
    prompt = ChatPromptTemplate.from_messages(
        [("system", RESUME_PARSER_SYSTEM), ("user", RESUME_PARSER_USER)]
    )
    return prompt | llm


def _extract_json(text: str) -> dict | None:
    """Pull the first JSON object out of an LLM response. Handles
    markdown code fences and chatty preambles.
    """
    if not text:
        return None
    # Strip ```json ... ``` fences if present.
    fenced = re.search(r"```(?:json)?\s*(\{.*?\})\s*```", text, re.DOTALL)
    if fenced:
        candidate = fenced.group(1)
    else:
        # Greedy match from the first '{' to the last '}'.
        first = text.find("{")
        last = text.rfind("}")
        if first == -1 or last == -1 or last <= first:
            return None
        candidate = text[first : last + 1]
    try:
        return json.loads(candidate)
    except json.JSONDecodeError:
        return None


async def parse_resume_text(raw_text: str) -> ResumeStructured:
    chain = get_resume_parser()
    response = await chain.ainvoke({"raw_text": raw_text})
    text = getattr(response, "content", None) or str(response)
    data = _extract_json(text)
    if data is None:
        # Graceful degradation so section analysis can still run on
        # the raw text alone.
        return ResumeStructured(
            basic_info={},  # type: ignore[arg-type]
            education=[],
            experiences=[],
            projects=[],
            skills=[],
            summary=raw_text[:2000],
        )
    try:
        return ResumeStructured.model_validate(data)
    except Exception:
        return ResumeStructured(
            basic_info={},  # type: ignore[arg-type]
            education=[],
            experiences=[],
            projects=[],
            skills=[],
            summary=raw_text[:2000],
        )
