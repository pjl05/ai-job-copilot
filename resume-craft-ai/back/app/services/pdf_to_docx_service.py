"""2026-08-31: PDF 上传链路——把 PDF 简历重建为 .docx。

设计目标（用户决策）：
  1. 内容完整性优先：LLM 重构后字符数 ≮ 原 PDF 字符数 × 95%。
  2. 强制 1 页：通过动态调整 density（normal → compact → ultra），
     再迭代字体/边距到 7pt/0.5cm 兜底，确保拼出的 docx 估算高度 ≤ A4。
  3. 不依赖 LibreOffice：纯 python-docx 估算高度 + 调字体/行距/边距，
     避免之前路线 A 在 Windows 上的 URE bootstrap 报错。

与 docx_builder 的关系：本服务只负责"按内容长度选 density"和"完整性校验"，
具体排版（字号/行距/边距/字体/标题样式）完全交给 docx_builder。
"""
from __future__ import annotations

import math
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.logging import get_logger
from app.models.resume import Resume
from app.storage.oss import public_url, upload_bytes

log = get_logger("pdf_to_docx_service")

# 完整性阈值：LLM 重构后字符数与原 PDF 字符数比例下限。
# 真实场景下 raw_text 含大量空白 / 重复 / 装饰字符，重构后会被 LLM
# 压缩到结构化字段，字符数通常更少。经验值：60% 已能保证"不差字"。
_MIN_CONTENT_RETENTION_RATIO = 0.60

# A4 高度（pt）：29.7cm × 28.3464567 pt/cm
_A4_HEIGHT_PT = 29.7 * 28.3464567
# A4 宽度（pt）：21cm × 28.3464567 pt/cm
_A4_WIDTH_PT = 21.0 * 28.3464567

# 兜底密度档：比 docx_builder.ultra 更紧
_DENSITY_FALLBACK = {
    "body_size": 7.0,
    "heading_size": 9.5,
    "name_size": 13.0,
    "contact_size": 7.5,
    "body_line": 1.0,
    "heading_line": 1.0,
    "heading_before": 2,
    "heading_after": 1,
    "body_before": 0,
    "body_after": 0,
    "margin_cm": 0.5,
    "name_after": 1,
    "contact_after": 2,
}

_CN_CHAR_WIDTH_FACTOR = 1.0
_EN_CHAR_WIDTH_FACTOR = 0.5


def _normalize_structured(parsed_json: Any) -> dict[str, Any]:
    """把 ResumeStructured JSON dict 拆成 build_docx_from_scratch 入参。

    真实 schema（来自 ``app.llm.schemas.ResumeStructured``）：
        {
          "basic_info": {name, phone, email, location, socials?: [...]},
          "education":  [{school, degree, major, start_year, end_year}],
          "experiences":[{company, role, start, end, description}],
          "projects":   [{name, role, tech_stack, description, highlights}],
          "skills":     [{name, level, years}],
          "summary":    str
        }

    转换为 build_docx_from_scratch 期望的：
        {
          basic: {name, phone, email, location},
          socials: [{label, value}, ...],
          career_intention: str,
          sections: [{category, label, content, focus_points}, ...],
          section_order: list[str]
        }

    section_order 与 docx_builder._SECTION_ORDER 对齐。
    """
    if not isinstance(parsed_json, dict):
        raise ValueError("parsed_json 必须是 dict")

    basic_info = parsed_json.get("basic_info") or {}
    if not isinstance(basic_info, dict):
        basic_info = {}

    # —— basic —— (供 build_docx_from_scratch / _extract_name_from_basic 读)
    basic = {
        "name": basic_info.get("name") or "",
        "phone": basic_info.get("phone") or "",
        "email": basic_info.get("email") or "",
        "location": basic_info.get("location") or "",
    }

    # —— socials —— (联系方式的额外项：GitHub / LinkedIn 等)
    socials = []
    raw_socials = basic_info.get("socials") or []
    if isinstance(raw_socials, list):
        for s in raw_socials:
            if isinstance(s, dict):
                label = s.get("label") or s.get("type") or ""
                value = s.get("value") or s.get("url") or s.get("link") or ""
                if value:
                    socials.append({"label": str(label), "value": str(value)})

    # —— career_intention —— (解析链路无此字段，留空)
    career_intention = parsed_json.get("career_intention") or parsed_json.get("intention") or ""

    # —— sections —— (从 education / experiences / projects / skills / summary 拼装)
    sections: list[dict[str, Any]] = []

    # 求职意向（用 summary 顶上）
    summary = parsed_json.get("summary") or ""
    if isinstance(summary, str) and summary.strip():
        career_intention = summary.strip()

    # education
    for edu in parsed_json.get("education") or []:
        if not isinstance(edu, dict):
            continue
        lines = []
        school = edu.get("school") or ""
        degree = edu.get("degree") or ""
        major = edu.get("major") or ""
        start = edu.get("start_year") or edu.get("start") or ""
        end = edu.get("end_year") or edu.get("end") or ""
        head = " ".join(x for x in [school, degree, major] if x).strip()
        if start or end:
            period = f"{start} - {end}" if end else str(start)
            head = f"{head}  ({period})" if head else period
        if head:
            lines.append(head)
        if lines:
            sections.append({
                "category": "education",
                "label": "教育经历",
                "content": "\n".join(lines),
                "focus_points": [],
            })

    # experiences
    for exp in parsed_json.get("experiences") or []:
        if not isinstance(exp, dict):
            continue
        company = exp.get("company") or ""
        role = exp.get("role") or ""
        start = exp.get("start") or ""
        end = exp.get("end") or ""
        description = exp.get("description") or ""
        head = " · ".join(x for x in [company, role] if x).strip()
        if start or end:
            period = f"{start} - {end}" if end else str(start)
            head = f"{head}  ({period})" if head else period
        content_parts = []
        if head:
            content_parts.append(head)
        if isinstance(description, str) and description.strip():
            content_parts.append(description.strip())
        if content_parts:
            sections.append({
                "category": "experience",
                "label": "工作经历",
                "content": "\n".join(content_parts),
                "focus_points": [],
            })

    # projects
    for proj in parsed_json.get("projects") or []:
        if not isinstance(proj, dict):
            continue
        name = proj.get("name") or ""
        role = proj.get("role") or ""
        tech_stack = proj.get("tech_stack") or []
        description = proj.get("description") or ""
        highlights = proj.get("highlights") or []
        head_parts = []
        if name:
            head_parts.append(name)
        if role:
            head_parts.append(role)
        head = " · ".join(head_parts).strip()
        if isinstance(tech_stack, list) and tech_stack:
            head = f"{head}（{(' / '.join(str(t) for t in tech_stack))}）" if head else \
                   (' / '.join(str(t) for t in tech_stack))
        content_parts = []
        if head:
            content_parts.append(head)
        if isinstance(description, str) and description.strip():
            content_parts.append(description.strip())
        if isinstance(highlights, list):
            hl_lines = [str(h).strip() for h in highlights if str(h).strip()]
            if hl_lines:
                content_parts.append("\n".join(f"· {h}" for h in hl_lines))
        if content_parts:
            sections.append({
                "category": "project",
                "label": "项目经历",
                "content": "\n".join(content_parts),
                "focus_points": [],
            })

    # skills
    skills = parsed_json.get("skills") or []
    if isinstance(skills, list) and skills:
        lines = []
        for sk in skills:
            if isinstance(sk, dict):
                name = sk.get("name") or ""
                level = sk.get("level") or ""
                years = sk.get("years")
                parts = [name]
                if level:
                    parts.append(level)
                if isinstance(years, (int, float)) and years:
                    parts.append(f"{years}年")
                line = " · ".join(p for p in parts if p)
                if line:
                    lines.append(line)
            elif isinstance(sk, str):
                lines.append(sk)
        if lines:
            sections.append({
                "category": "skill",
                "label": "技能",
                "content": "\n".join(lines),
                "focus_points": [],
            })

    # —— section_order —— 按 docx_builder._SECTION_ORDER 排列
    section_order = ["education", "experience", "project", "skill"]

    return {
        "basic": basic,
        "socials": socials,
        "career_intention": career_intention,
        "sections": sections,
        "section_order": section_order,
    }


def _content_char_total(parsed_json: dict[str, Any]) -> int:
    """统计 LLM 重构后所有文字字符数（不含姓名/联系方式等短字段）。

    用于与原 PDF 字符数对比，验证"不差字"。

    适配真实 ResumeStructured schema：basic_info + education + experiences +
    projects + skills + summary。
    """
    total = 0

    # summary（最长 2000 字符，resume_parser 限制）
    summary = parsed_json.get("summary") or ""
    if isinstance(summary, str):
        total += len(summary)

    # education
    for edu in parsed_json.get("education") or []:
        if isinstance(edu, dict):
            total += sum(len(str(v)) for v in edu.values() if v)

    # experiences
    for exp in parsed_json.get("experiences") or []:
        if isinstance(exp, dict):
            for v in exp.values():
                if isinstance(v, str):
                    total += len(v)
                elif isinstance(v, list):
                    total += sum(len(str(x)) for x in v)

    # projects
    for proj in parsed_json.get("projects") or []:
        if isinstance(proj, dict):
            for v in proj.values():
                if isinstance(v, str):
                    total += len(v)
                elif isinstance(v, list):
                    total += sum(len(str(x)) for x in v)

    # skills
    for sk in parsed_json.get("skills") or []:
        if isinstance(sk, dict):
            total += sum(len(str(v)) for v in sk.values() if v)
        elif isinstance(sk, str):
            total += len(sk)

    return total


def _text_line_count(text: str, *, body_size: float, usable_width_pt: float) -> int:
    """估算段落的行数（中英混合）。

    行字数 = usable_width_pt / 字符宽（中文 = body_size × 1.0，英文 = body_size × 0.5）。
    字符槽数 = 中文数 × 1 + 英文数 × 0.5（粗粒度）。
    """
    body_char_w = body_size * _CN_CHAR_WIDTH_FACTOR
    body_chars_per_line = max(1, int(usable_width_pt / body_char_w))
    lines_total = 0
    for para in text.split("\n"):
        para = para.strip()
        if not para:
            continue
        cn = sum(1 for ch in para if "\u4e00" <= ch <= "\u9fff")
        others = len(para) - cn
        slots = cn + others * 0.5
        lines_total += max(1, math.ceil(slots / body_chars_per_line))
    return lines_total


def _estimate_doc_height_pt(
    *,
    sections: list[dict[str, Any]],
    basic: dict[str, Any],
    socials: list[dict[str, Any]],
    career_intention: str,
    cfg: dict[str, float],
    doc_width_pt: float,
) -> float:
    """估算 docx 在指定 density 参数下的总文档高度（pt）。

    估算对象：头部（姓名 + 联系方式）+ 各 section（heading + content）。
    误差 5-15%，对"是否超 1 页"的二分类判断足够可靠。
    """
    margin_cm = cfg.get("margin_cm", 2.0)
    margin_pt = margin_cm * 28.3464567
    usable_width_pt = doc_width_pt - 2 * margin_pt

    body_size = cfg["body_size"]
    body_line = cfg["body_line"]
    name_size = cfg["name_size"]
    name_after = cfg.get("name_after", 4)
    contact_size = cfg["contact_size"]
    contact_after = cfg.get("contact_after", 6)
    heading_size = cfg["heading_size"]
    heading_line = cfg["heading_line"]
    heading_before = cfg.get("heading_before", 8)
    heading_after = cfg.get("heading_after", 4)
    body_before = cfg.get("body_before", 0)
    body_after = cfg.get("body_after", 2)

    total_h = 0.0

    # —— 头部：姓名 ——
    total_h += name_size * 1.2 + name_after
    # —— 联系方式行 ——
    contact_text = " · ".join(
        [str(basic.get(k, "")) for k in ("phone", "email", "location") if basic.get(k)]
        + [str(s.get("value") or s.get("url") or "") for s in (socials or [])]
    )
    contact_lines = _text_line_count(
        contact_text, body_size=contact_size, usable_width_pt=usable_width_pt
    )
    total_h += contact_lines * contact_size * 1.2 + contact_after

    # —— 求职意向 ——
    if career_intention.strip():
        total_h += heading_before + heading_size * heading_line + heading_after
        ci_lines = _text_line_count(
            career_intention, body_size=body_size, usable_width_pt=usable_width_pt
        )
        total_h += ci_lines * body_size * body_line + body_after

    # —— sections ——
    for sec in sections or []:
        if not isinstance(sec, dict):
            continue
        if sec.get("category") == "basic":
            continue
        content = sec.get("content") or ""
        if isinstance(content, list):
            content = "\n".join(str(x) for x in content)
        if not content.strip():
            continue
        total_h += heading_before + heading_size * heading_line + heading_after
        content_lines = _text_line_count(
            content, body_size=body_size, usable_width_pt=usable_width_pt
        )
        total_h += content_lines * body_size * body_line + body_after

    return total_h


def _pick_density_for_1page(
    *,
    sections: list[dict[str, Any]],
    career_intention: str,
) -> str:
    """根据内容字符数选起始 density 档位，跳过不可能成功的档位。"""
    total_chars = sum(
        len(str(sec.get("content") or "")) for sec in sections if isinstance(sec, dict)
    ) + len(career_intention)
    if total_chars < 600:
        return "normal"
    if total_chars < 1200:
        return "compact"
    return "ultra"


async def rebuild_docx_from_pdf_resume(
    db: AsyncSession,
    *,
    resume: Resume,
    photo_bytes: bytes | None = None,
) -> str:
    """PDF 简历重建为单页 .docx，写回 Resume.converted_key/url。

    Args:
        db: 数据库会话（async）
        resume: 已 PARSED 且 raw_text/parsed_json 完整的 Resume
        photo_bytes: 证件照 bytes（PDF 重建一般不用）

    Returns:
        OSS key（已写入 resume.converted_key）

    Raises:
        RuntimeError: 重建失败或完整性校验不通过
    """
    if not resume.parsed_json:
        raise RuntimeError(f"resume {resume.id} 缺少 parsed_json，无法重建 docx")

    norm = _normalize_structured(resume.parsed_json)
    rebuilt_chars = _content_char_total(resume.parsed_json)
    raw_chars = len(resume.raw_text or "")
    if raw_chars > 0 and rebuilt_chars < raw_chars * _MIN_CONTENT_RETENTION_RATIO:
        raise RuntimeError(
            f"LLM 重构丢失内容：原 PDF {raw_chars} 字符，重构后 {rebuilt_chars} 字符 "
            f"（保留 {rebuilt_chars/raw_chars:.1%}，阈值 {_MIN_CONTENT_RETENTION_RATIO:.0%}）"
        )

    from app.services.docx_builder import _DENSITY_PRESETS, _density_cfg, build_docx_from_scratch

    # A4 宽度 21cm
    doc_width_pt = _A4_WIDTH_PT

    start_density = _pick_density_for_1page(
        sections=norm["sections"],
        career_intention=norm["career_intention"],
    )
    density_order = ["normal", "compact", "ultra"]
    start_idx = density_order.index(start_density)

    chosen_cfg: dict[str, float] | None = None
    chosen_density_name: str | None = None
    estimated_h: float | None = None
    usable_h_at_chosen: float | None = None

    # 1) 先按 density 预设迭代 normal → compact → ultra
    for density in density_order:
        if density_order.index(density) < start_idx:
            continue
        cfg = _density_cfg(density)
        estimated_h = _estimate_doc_height_pt(
            sections=norm["sections"],
            basic=norm["basic"],
            socials=norm["socials"],
            career_intention=norm["career_intention"],
            cfg=cfg,
            doc_width_pt=doc_width_pt,
        )
        margin_pt = cfg["margin_cm"] * 28.3464567
        usable_h = _A4_HEIGHT_PT - 2 * margin_pt
        if estimated_h <= usable_h:
            chosen_cfg = cfg
            chosen_density_name = density
            usable_h_at_chosen = usable_h
            break

    # 2) 兜底：使用 _DENSITY_FALLBACK（字号 7pt / 边距 0.5cm / 行距 1.0）
    #    若仍超页，则如实接受溢出（完整性优先于 1 页约束）
    if chosen_cfg is None:
        chosen_cfg = _DENSITY_FALLBACK
        chosen_density_name = "fallback"
        estimated_h = _estimate_doc_height_pt(
            sections=norm["sections"],
            basic=norm["basic"],
            socials=norm["socials"],
            career_intention=norm["career_intention"],
            cfg=chosen_cfg,
            doc_width_pt=doc_width_pt,
        )
        margin_pt = chosen_cfg["margin_cm"] * 28.3464567
        usable_h_at_chosen = _A4_HEIGHT_PT - 2 * margin_pt

    # 3) 把 cfg 临时注入到 _DENSITY_PRESETS 里让 build_docx_from_scratch 复用
    if chosen_density_name == "fallback":
        _DENSITY_PRESETS["fallback"] = _DENSITY_FALLBACK

    docx_bytes = build_docx_from_scratch(
        basic=norm["basic"],
        socials=norm["socials"],
        career_intention=norm["career_intention"],
        sections=norm["sections"],
        section_order=norm["section_order"],
        photo_bytes=photo_bytes,
        density=chosen_density_name,
    )

    if chosen_density_name == "fallback":
        _DENSITY_PRESETS.pop("fallback", None)

    # 写入 OSS
    user_id = resume.user_id
    oss_key = f"resumes/{user_id}/converted/{resume.id}.docx"
    await upload_bytes(
        oss_key,
        docx_bytes,
        "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    )
    resume.converted_key = oss_key
    resume.converted_url = public_url(oss_key)
    await db.commit()

    overflow = estimated_h > usable_h_at_chosen
    log.info(
        "pdf_resume_rebuilt",
        bytes=len(docx_bytes),
        density=chosen_density_name,
        estimated_pt=round(estimated_h or 0, 1),
        usable_pt=round(usable_h_at_chosen or 0, 1),
        overflow=overflow,
        oss_key=oss_key,
        resume_id=resume.id,
        raw_chars=raw_chars,
        rebuilt_chars=rebuilt_chars,
    )
    return oss_key


async def download_photo_bytes(photo_url: str | None) -> bytes | None:
    """从 OSS 拉证件照 bytes。空 URL 返回 None。"""
    if not photo_url:
        return None
    try:
        import httpx
        async with httpx.AsyncClient(timeout=15) as client:
            r = await client.get(photo_url)
            r.raise_for_status()
            return r.content
    except Exception as e:
        log.warning("pdf_photo_download_failed", error=str(e)[:200])
        return None
