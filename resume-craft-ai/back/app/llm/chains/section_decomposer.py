"""Two-stage resume analysis chains.

Stage 1 - `section_decomposer`: full resume text -> list of parts.
Stage 2 - `point_extractor`:    single part content -> list of
   fine-grained points (one per sentence / skill / metric).

Both stages use plain text + JSON parsing rather than
`with_structured_output(method="function_calling")` because some
providers (notably DeepSeek via the OpenAI-compatible endpoint)
return `None` from function-calling chains even on HTTP 200.
"""
from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from functools import lru_cache
from typing import Any

from langchain_core.prompts import ChatPromptTemplate
from langchain_core.runnables import Runnable

from app.llm.providers import get_llm
from app.llm.prompts.section_decomposer import (
    POINT_EXTRACTOR_SYSTEM,
    POINT_EXTRACTOR_USER,
    SECTION_DECOMPOSER_SYSTEM,
    SECTION_DECOMPOSER_USER,
)


VALID_CATEGORIES = {
    "personal_info",
    "education",
    "internship",
    "work",
    "project",
    "campus",
    "practice",
    "skill",
    "award",
    "summary",
    "other",
}

VALID_POINT_TYPES = {
    "fact",
    "skill",
    "responsibility",
    "achievement",
    "metric",
    "award",
    "other",
}


@dataclass
class ResumePart:
    category: str
    label: str
    content: str


@dataclass
class SectionDecomposition:
    parts: list[ResumePart] = field(default_factory=list)


@dataclass
class FocusPoint:
    point_text: str
    point_type: str = "fact"
    source_quote: str | None = None


@dataclass
class PointExtraction:
    points: list[FocusPoint] = field(default_factory=list)


def _extract_json_array(text: str, key: str) -> list[dict] | None:
    """Pull `{"key": [...]}` out of an LLM response. Tolerates
    markdown fences, chatty preambles, and trailing garbage.
    """
    if not text:
        return None
    fenced = re.search(r"```(?:json)?\s*(\{.*?\})\s*```", text, re.DOTALL)
    candidate = fenced.group(1) if fenced else None
    if candidate is None:
        first = text.find("{")
        last = text.rfind("}")
        if first == -1 or last == -1 or last <= first:
            return None
        candidate = text[first : last + 1]
    try:
        data = json.loads(candidate)
    except json.JSONDecodeError:
        return None
    if not isinstance(data, dict):
        return None
    arr = data.get(key)
    if not isinstance(arr, list):
        return None
    return arr


@lru_cache
def get_section_decomposer() -> Runnable:
    llm = get_llm().bind(temperature=0.2)
    prompt = ChatPromptTemplate.from_messages(
        [("system", SECTION_DECOMPOSER_SYSTEM), ("user", SECTION_DECOMPOSER_USER)]
    )
    return prompt | llm


@lru_cache
def get_point_extractor() -> Runnable:
    llm = get_llm().bind(temperature=0.2)
    prompt = ChatPromptTemplate.from_messages(
        [("system", POINT_EXTRACTOR_SYSTEM), ("user", POINT_EXTRACTOR_USER)]
    )
    return prompt | llm


def _coerce_category(value: Any) -> str:
    if isinstance(value, str) and value in VALID_CATEGORIES:
        return value
    # Common LLM variations.
    aliases = {
        "personal": "personal_info",
        "basic_info": "personal_info",
        "basics": "personal_info",
        "experience": "internship",
        "employment": "work",
        "job": "work",
        "campus_activity": "campus",
        "school_activity": "campus",
        "social_practice": "practice",
        "tech": "skill",
        "skills": "skill",
        "stack": "skill",
        "tech_stack": "skill",
        "honor": "award",
        "honors": "award",
        "awards": "award",
        "self_eval": "summary",
        "summary_text": "summary",
    }
    if isinstance(value, str):
        return aliases.get(value.lower().strip(), "other")
    return "other"


def _coerce_point_type(value: Any) -> str:
    if isinstance(value, str) and value in VALID_POINT_TYPES:
        return value
    if isinstance(value, str):
        return "other"
    return "fact"


async def decompose_resume(raw_text: str) -> SectionDecomposition:
    """Stage 1: split the resume into free-form parts."""
    if not raw_text.strip():
        return SectionDecomposition(parts=[])

    chain = get_section_decomposer()
    response = await chain.ainvoke({"raw_text": raw_text})
    text = getattr(response, "content", None) or str(response)
    rows = _extract_json_array(text, "parts")

    parts: list[ResumePart] = []
    if rows:
        for row in rows:
            if not isinstance(row, dict):
                continue
            content = str(row.get("content", "")).strip()
            if not content:
                continue
            parts.append(
                ResumePart(
                    category=_coerce_category(row.get("category")),
                    label=str(row.get("label", "")).strip() or content[:30],
                    content=content,
                )
            )
    return SectionDecomposition(parts=parts)


async def extract_points(*, category: str, label: str, content: str) -> PointExtraction:
    """Stage 2: pull fine-grained points from a single part."""
    if not content.strip():
        return PointExtraction(points=[])

    chain = get_point_extractor()
    response = await chain.ainvoke(
        {"category": category, "label": label, "content": content}
    )
    text = getattr(response, "content", None) or str(response)
    rows = _extract_json_array(text, "points")

    points: list[FocusPoint] = []
    if rows:
        for row in rows:
            if not isinstance(row, dict):
                continue
            point_text = str(row.get("point_text", "")).strip()
            if not point_text:
                continue
            source_quote = row.get("source_quote")
            points.append(
                FocusPoint(
                    point_text=point_text,
                    point_type=_coerce_point_type(row.get("point_type")),
                    source_quote=str(source_quote).strip() if isinstance(source_quote, str) and source_quote.strip() else None,
                )
            )
    return PointExtraction(points=points)
