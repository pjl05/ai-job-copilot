"""Safe renderer registry for administrator-managed resume templates.

The database contains presentation data only.  It never contains executable
Python or arbitrary import paths; every renderer must be registered here.
"""
from __future__ import annotations

from typing import Any

from app.core.exceptions import ValidationError
from app.services.docx_builder import build_docx_from_scratch


SUPPORTED_RENDERERS = {"classic_single", "accent_single", "compact_single"}


def render_resume_template(
    *,
    renderer_key: str,
    config: dict[str, Any],
    basic: dict[str, Any],
    socials: list[dict[str, Any]],
    career_intention: str,
    sections: list[dict[str, Any]],
    section_order: list[str] | None,
    photo_bytes: bytes | None,
    density: str,
) -> bytes:
    if renderer_key not in SUPPORTED_RENDERERS:
        raise ValidationError("该简历模板的渲染器不可用", code="template_renderer_invalid")

    # Renderer-specific defaults remain in code; admins can override safe style tokens.
    defaults: dict[str, dict[str, Any]] = {
        "classic_single": {},
        "accent_single": {
            "primary_color": "315E8A",
            "heading_color": "21415F",
            "section_line_color": "315E8A",
            "header_align": "left",
        },
        "compact_single": {
            "primary_color": "2F6B59",
            "heading_color": "234F43",
            "section_line_color": "76A696",
            "header_align": "left",
            "margin_cm": 1.5,
        },
    }
    theme = {**defaults[renderer_key], **(config or {})}
    return build_docx_from_scratch(
        basic=basic,
        socials=socials,
        career_intention=career_intention,
        sections=sections,
        section_order=section_order,
        photo_bytes=photo_bytes,
        density=density,
        template_config=theme,
    )
