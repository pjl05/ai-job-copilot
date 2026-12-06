"""Docx builder — 从零构造简历 .docx（引导式生成专用）.

与 ``docx_service.build_full_docx``（改写型，需要原 docx）不同，本模块
从 LLM 生成的结构化简历 JSON（sections）+ user_profile_source 4 类信息
从零构造一份专业的简历 .docx，供后续 LibreOffice → PDF → PNG 渲染预览。

布局（A4，宋体正文 + 黑体标题，页边距 2cm）：
  姓名（居中，18pt 加粗）
  联系方式行（居中，10pt 灰色）
  ─────────────────
  段落标题（12pt 加粗，带下边框）
  段落正文（10.5pt，行距 1.15）
  ...
"""
from __future__ import annotations

from io import BytesIO
from typing import Any

from docx import Document  # type: ignore[import-untyped]
from docx.enum.table import WD_CELL_VERTICAL_ALIGNMENT  # type: ignore[import-untyped]
from docx.enum.text import WD_ALIGN_PARAGRAPH  # type: ignore[import-untyped]
from docx.oxml.ns import qn  # type: ignore[import-untyped]
from docx.shared import Cm, Pt, RGBColor  # type: ignore[import-untyped]

from app.core.logging import get_logger

log = get_logger("docx_builder")

# 段落标题中文映射（LLM 输出的 label 可能是英文 category）
_CATEGORY_LABELS: dict[str, str] = {
    "basic": "基本信息",
    "education": "教育背景",
    "experience": "实习/工作经历",
    "project": "项目经历",
    "skill": "技能特长",
    "award": "荣誉奖项",
    "summary": "自我评价",
    "intention": "求职意向",
}

# 段落展示顺序
_SECTION_ORDER = [
    "intention",
    "education",
    "experience",
    "project",
    "skill",
    "award",
    "summary",
]

# 正文中文字体
_FONT_BODY_CN = "宋体"
# 标题中文字体
_FONT_HEADING_CN = "黑体"
# 英文字体
_FONT_BODY_EN = "Calibri"

# 排版密度预设（normal=默认 / compact=紧凑 / ultra=超紧凑）。
# 用于「1页简历」约束下的自适应压缩：先 compact，仍超页再 ultra。
_DENSITY_PRESETS: dict[str, dict[str, float]] = {
    "normal": {
        "body_size": 10.5, "heading_size": 12, "name_size": 18, "contact_size": 9.5,
        "body_line": 1.15, "heading_line": 1.0,
        "heading_before": 10, "heading_after": 4, "body_before": 0, "body_after": 2,
        "margin_cm": 2.0, "name_after": 4, "contact_after": 6,
    },
    "compact": {
        "body_size": 10, "heading_size": 11.5, "name_size": 16, "contact_size": 9,
        "body_line": 1.05, "heading_line": 1.0,
        "heading_before": 6, "heading_after": 3, "body_before": 0, "body_after": 1,
        "margin_cm": 1.5, "name_after": 3, "contact_after": 4,
    },
    "ultra": {
        "body_size": 9.5, "heading_size": 11, "name_size": 15, "contact_size": 8.5,
        "body_line": 1.0, "heading_line": 1.0,
        "heading_before": 4, "heading_after": 2, "body_before": 0, "body_after": 1,
        "margin_cm": 1.2, "name_after": 2, "contact_after": 3,
    },
}


def _density_cfg(density: str | None) -> dict[str, float]:
    """按 density 名取排版参数；未知/None 回退 normal。"""
    if not density or density not in _DENSITY_PRESETS:
        density = "normal"
    return _DENSITY_PRESETS[density]


def _rgb(value: Any, fallback: str) -> RGBColor:
    """Parse an admin-managed six-digit hex color safely."""
    raw = str(value or fallback).strip().lstrip("#")
    if len(raw) != 6 or any(ch not in "0123456789abcdefABCDEF" for ch in raw):
        raw = fallback
    return RGBColor(int(raw[0:2], 16), int(raw[2:4], 16), int(raw[4:6], 16))


def _hex_color(value: Any, fallback: str) -> str:
    raw = str(value or fallback).strip().lstrip("#")
    if len(raw) != 6 or any(ch not in "0123456789abcdefABCDEF" for ch in raw):
        return fallback
    return raw.upper()


def _set_run_font(run, *, cn: str = _FONT_BODY_CN, en: str = _FONT_BODY_EN,
                  size: float = 10.5, bold: bool = False,
                  color: RGBColor | None = None) -> None:
    """统一设置 run 的中英文字体、字号、粗体、颜色。"""
    run.font.size = Pt(size)
    run.bold = bold
    if color is not None:
        run.font.color.rgb = color
    run.font.name = en
    # 中文字体需通过 rPr 的 eastAsia 设置（python-docx 不直接支持）
    rPr = run._element.get_or_add_rPr()  # type: ignore[union-attr]
    rFonts = rPr.find(qn("w:rFonts"))  # type: ignore[union-attr]
    if rFonts is None:
        rFonts = rPr.makeelement(qn("w:rFonts"), {})  # type: ignore[union-attr]
        rPr.append(rFonts)  # type: ignore[union-attr]
    rFonts.set(qn("w:eastAsia"), cn)
    rFonts.set(qn("w:ascii"), en)
    rFonts.set(qn("w:hAnsi"), en)


def _set_paragraph_spacing(para, *, before: float = 0, after: float = 4,
                           line: float = 1.15) -> None:
    """设置段落间距（before/after 为磅，line 为倍数）。"""
    pf = para.paragraph_format
    pf.space_before = Pt(before)
    pf.space_after = Pt(after)
    pf.line_spacing = line


def _add_section_heading(doc: Document, text: str, *,
                         cfg: dict[str, float] | None = None,
                         theme: dict[str, Any] | None = None) -> None:
    """添加段落标题（黑体加粗，带底部细线边框）。字号/间距由 cfg 决定。"""
    c = cfg or _DENSITY_PRESETS["normal"]
    para = doc.add_paragraph()
    _set_paragraph_spacing(para, before=c["heading_before"], after=c["heading_after"], line=c["heading_line"])
    t = theme or {}
    run = para.add_run(text)
    _set_run_font(
        run,
        cn=str(t.get("heading_font_cn") or _FONT_HEADING_CN),
        en=str(t.get("body_font_en") or _FONT_BODY_EN),
        size=c["heading_size"],
        bold=True,
        color=_rgb(t.get("heading_color"), "1A1A1A"),
    )
    # 底部边框（通过 XML 添加）
    pPr = para._element.get_or_add_pPr()  # type: ignore[union-attr]
    pBdr = pPr.makeelement(qn("w:pBdr"), {})  # type: ignore[union-attr]
    bottom = pBdr.makeelement(qn("w:bottom"), {})  # type: ignore[union-attr]
    bottom.set(qn("w:val"), "single")
    bottom.set(qn("w:sz"), "6")  # 0.75pt
    bottom.set(qn("w:space"), "1")
    bottom.set(qn("w:color"), _hex_color(t.get("section_line_color"), "CCCCCC"))
    pBdr.append(bottom)  # type: ignore[union-attr]
    pPr.append(pBdr)  # type: ignore[union-attr]


def _add_content_paragraph(doc: Document, text: str, *, bold: bool = False,
                           size: float | None = None,
                           cfg: dict[str, float] | None = None,
                           theme: dict[str, Any] | None = None) -> None:
    """添加正文段落（按 \\n 拆成多行，每行一个 run 带 line break）。

    字号/间距由 cfg 决定；显式传入 size 时覆盖 cfg 的字号（保留兼容）。
    """
    if not text:
        return
    c = cfg or _DENSITY_PRESETS["normal"]
    t = theme or {}
    body_size = size if size is not None else c["body_size"]
    lines = text.split("\n")
    para = doc.add_paragraph()
    _set_paragraph_spacing(para, before=c["body_before"], after=c["body_after"], line=c["body_line"])
    for i, line in enumerate(lines):
        if i > 0:
            run = para.add_run()
            run.add_break()
        run = para.add_run(line)
        _set_run_font(
            run,
            cn=str(t.get("body_font_cn") or _FONT_BODY_CN),
            en=str(t.get("body_font_en") or _FONT_BODY_EN),
            size=body_size,
            bold=bold,
            color=_rgb(t.get("body_color"), "333333"),
        )


def _extract_name_from_basic(basic: dict[str, Any]) -> str:
    """从 basic dict 提取姓名。"""
    return (basic.get("name") or "").strip() or "简历"


def _extract_contact_line(basic: dict[str, Any],
                          socials: list[dict[str, Any]]) -> str:
    """构造联系方式行：电话 | 邮箱 | 所在地 | 社交账号。"""
    parts: list[str] = []
    if basic.get("phone"):
        parts.append(basic["phone"])
    if basic.get("email"):
        parts.append(basic["email"])
    if basic.get("location"):
        parts.append(basic["location"])
    # 社交账号：GitHub/博客 等放联系方式行
    for s in socials[:3]:
        platform = s.get("platform", "")
        account = s.get("account", "")
        if account:
            parts.append(f"{platform}: {account}" if platform else account)
    return " | ".join(parts)


def _set_table_no_border(table) -> None:
    """隐藏表格所有边框（用于头部姓名+照片布局）。"""
    tbl = table._element  # type: ignore[union-attr]
    tblPr = tbl.find(qn("w:tblPr"))
    if tblPr is None:
        tblPr = tbl.makeelement(qn("w:tblPr"), {})
        tbl.insert(0, tblPr)
    borders = tblPr.find(qn("w:tblBorders"))
    if borders is None:
        borders = tblPr.makeelement(qn("w:tblBorders"), {})
        tblPr.append(borders)
    for edge in ("top", "left", "bottom", "right", "insideH", "insideV"):
        el = borders.makeelement(qn(f"w:{edge}"), {})
        el.set(qn("w:val"), "nil")
        borders.append(el)


def _add_header(doc: Document, *, name: str, contact: str,
                photo_bytes: bytes | None = None,
                cfg: dict[str, float] | None = None,
                theme: dict[str, Any] | None = None) -> None:
    """文档头部：有照片时用无边框表格（左姓名+联系 / 右证件照），
    无照片时保持原有居中布局。照片插入失败则降级为居中布局。

    字号/间距由 cfg 决定（name_size/contact_size/name_after/contact_after）。
    """
    c = cfg or _DENSITY_PRESETS["normal"]
    t = theme or {}
    header_left = t.get("header_align") == "left"
    if not photo_bytes:
        name_para = doc.add_paragraph()
        name_para.alignment = WD_ALIGN_PARAGRAPH.LEFT if header_left else WD_ALIGN_PARAGRAPH.CENTER
        _set_paragraph_spacing(name_para, before=0, after=c["name_after"], line=1.0)
        name_run = name_para.add_run(name)
        _set_run_font(name_run, cn=str(t.get("heading_font_cn") or _FONT_HEADING_CN),
                      en=str(t.get("body_font_en") or _FONT_BODY_EN),
                      size=c["name_size"], bold=True,
                      color=_rgb(t.get("primary_color"), "1A1A1A"))
        if contact:
            contact_para = doc.add_paragraph()
            contact_para.alignment = WD_ALIGN_PARAGRAPH.LEFT if header_left else WD_ALIGN_PARAGRAPH.CENTER
            _set_paragraph_spacing(contact_para, before=0, after=c["contact_after"], line=1.0)
            contact_run = contact_para.add_run(contact)
            _set_run_font(contact_run, cn=str(t.get("body_font_cn") or _FONT_BODY_CN),
                          en=str(t.get("body_font_en") or _FONT_BODY_EN), size=c["contact_size"],
                          color=_rgb(t.get("muted_color"), "666666"))
        return

    # 有照片：1×2 无边框表格，左列姓名+联系方式，右列证件照
    table = doc.add_table(rows=1, cols=2)
    table.allow_autofit = False
    _set_table_no_border(table)
    left = table.cell(0, 0)
    right = table.cell(0, 1)
    left.width = Cm(13.5)
    right.width = Cm(3.0)
    left.vertical_alignment = WD_CELL_VERTICAL_ALIGNMENT.CENTER
    right.vertical_alignment = WD_CELL_VERTICAL_ALIGNMENT.CENTER

    name_para = left.paragraphs[0]
    name_para.alignment = WD_ALIGN_PARAGRAPH.LEFT
    _set_paragraph_spacing(name_para, before=0, after=c["name_after"], line=1.0)
    name_run = name_para.add_run(name)
    _set_run_font(name_run, cn=str(t.get("heading_font_cn") or _FONT_HEADING_CN),
                  en=str(t.get("body_font_en") or _FONT_BODY_EN),
                  size=c["name_size"], bold=True,
                  color=_rgb(t.get("primary_color"), "1A1A1A"))
    if contact:
        contact_para = left.add_paragraph()
        contact_para.alignment = WD_ALIGN_PARAGRAPH.LEFT
        _set_paragraph_spacing(contact_para, before=0, after=0, line=1.0)
        contact_run = contact_para.add_run(contact)
        _set_run_font(contact_run, cn=str(t.get("body_font_cn") or _FONT_BODY_CN),
                      en=str(t.get("body_font_en") or _FONT_BODY_EN), size=c["contact_size"],
                      color=_rgb(t.get("muted_color"), "666666"))

    photo_para = right.paragraphs[0]
    photo_para.alignment = WD_ALIGN_PARAGRAPH.RIGHT
    _set_paragraph_spacing(photo_para, before=0, after=0, line=1.0)
    run = photo_para.add_run()
    try:
        run.add_picture(BytesIO(photo_bytes), width=Cm(2.5))
    except Exception:
        log.exception("docx_add_photo_failed")


def build_docx_from_scratch(
    *,
    basic: dict[str, Any],
    socials: list[dict[str, Any]],
    career_intention: str,
    sections: list[dict[str, Any]],
    section_order: list[str] | None = None,
    photo_bytes: bytes | None = None,
    density: str = "normal",
    template_config: dict[str, Any] | None = None,
) -> bytes:
    """从结构化简历数据构造 .docx bytes。

    Args:
        basic: BasicBlock dict（含 name/phone/email/location 等）
        socials: SocialItem list
        career_intention: 求职意向（单独渲染为第一个 section）
        sections: LLM 生成的 section list，每项含
            category/label/content/focus_points
        section_order: 可选的自定义模块展示顺序（category 列表，如
            ["education","experience","project","skill","award","summary"]）。
            传入时覆盖默认 ``_SECTION_ORDER``，用于「从0生成简历」Step7
            用户调整模块顺序；为 None 时沿用默认顺序。未知 category 排末尾。
        photo_bytes: 证件照 bytes（可选）。
        density: 排版密度，"normal"(默认) / "compact"(紧凑) / "ultra"(超紧凑)。
            用于「1页简历」约束：normal 超页时换 compact，仍超页再换 ultra。
            compact/ultra 会减小字体、收紧行距与页边距，内容不变。

    Returns:
        .docx 文件 bytes，可直接上传 OSS 或交给 LibreOffice 渲染。
    """
    cfg = dict(_density_cfg(density))
    theme = template_config or {}
    # Safe bounded overrides. Compact/ultra still own the density behavior.
    if density == "normal" and isinstance(theme.get("margin_cm"), (int, float)):
        cfg["margin_cm"] = min(3.0, max(1.0, float(theme["margin_cm"])))
    doc = Document()

    # 页边距（按 density 调整）
    margin = Cm(cfg["margin_cm"])
    for section in doc.sections:
        section.top_margin = margin
        section.bottom_margin = margin
        section.left_margin = margin
        section.right_margin = margin

    # —— 文档头部（姓名 + 联系方式 + 可选证件照）——
    name = _extract_name_from_basic(basic)
    contact = _extract_contact_line(basic, socials)
    _add_header(doc, name=name, contact=contact, photo_bytes=photo_bytes, cfg=cfg, theme=theme)

    # —— 求职意向（如果有）——
    if career_intention.strip():
        _add_section_heading(doc, "求职意向", cfg=cfg, theme=theme)
        _add_content_paragraph(doc, career_intention.strip(), cfg=cfg, theme=theme)

    # —— 按 section_order（或默认 _SECTION_ORDER）排序渲染 sections ——
    # LLM 可能输出 basic section，但姓名/联系方式已单独渲染，跳过 basic
    order_ref = section_order if section_order else _SECTION_ORDER
    sorted_sections = sorted(
        [s for s in sections if s.get("category") != "basic"],
        key=lambda s: order_ref.index(s["category"])
        if s.get("category") in order_ref
        else len(order_ref),
    )

    for sec in sorted_sections:
        category = sec.get("category", "")
        label = sec.get("label") or _CATEGORY_LABELS.get(category, category)
        content = sec.get("content", "")
        if not content.strip():
            continue
        _add_section_heading(doc, label, cfg=cfg, theme=theme)
        _add_content_paragraph(doc, content, cfg=cfg, theme=theme)

    buf = BytesIO()
    doc.save(buf)
    docx_bytes = buf.getvalue()

    log.info(
        "docx_built_from_scratch",
        name=name,
        sections=len(sorted_sections),
        bytes=len(docx_bytes),
        density=density,
    )
    return docx_bytes


# ============================================================
# apply_density_to_docx — 对已生成 docx 应用排版密度
# （不改内容，只缩字号/行距/页边距）。供匹配模式 1 页约束压缩管线使用：
# build_full_docx 输出后 → apply_density_to_docx(compact/ultra) → 重新探测页数。
# 与 build_docx_from_scratch 的 density 参数不同：本函数处理后处理既有 docx，
# 保留原模板视觉；后者从零构造并自带 density 参数。
# ============================================================

# 字号缩放系数（保留原字号相对比例，避免字号过小不可读）
_DENSITY_SCALE: dict[str, float] = {
    "normal": 1.0,
    "compact": 0.95,
    "ultra": 0.90,
}

# 行距 / 段距 / 页边距预设（与 build_docx_from_scratch 的 _DENSITY_PRESETS 对齐）
_DENSITY_LAYOUT: dict[str, dict[str, float]] = {
    "normal": {
        "line_spacing": 1.15,
        "space_before": 0,
        "space_after": 4,
        "margin_cm": 2.0,
    },
    "compact": {
        "line_spacing": 1.05,
        "space_before": 0,
        "space_after": 2,
        "margin_cm": 1.5,
    },
    "ultra": {
        "line_spacing": 1.0,
        "space_before": 0,
        "space_after": 1,
        "margin_cm": 1.2,
    },
}


def apply_density_to_docx(docx_bytes: bytes, density: str = "compact") -> bytes:
    """对已生成的 docx 应用排版密度（不改内容，只缩字号/行距/页边距）。

    供匹配模式 1 页约束压缩管线使用：build_full_docx 输出后调用本函数
    重新调整排版，再探测页数。与 build_docx_from_scratch 的 density 参数
    不同：本函数处理后处理既有 docx，保留原模板视觉；后者从零构造并自带
    density 参数。

    Args:
        docx_bytes: 已生成的 docx bytes（来自 build_full_docx）
        density: "normal"(默认) / "compact"(紧凑) / "ultra"(超紧凑)
            - compact: 字号×0.95, 行距1.05, 段距2pt, 页边距1.5cm
            - ultra:   字号×0.90, 行距1.0,  段距1pt, 页边距1.2cm

    Returns:
        调整排版后的 docx bytes。失败时返回原 docx_bytes（不阻断主流程）。
    """
    if density not in _DENSITY_SCALE:
        density = "normal"
    if density == "normal":
        # normal 不需要调整，直接返回原 docx
        return docx_bytes

    scale = _DENSITY_SCALE[density]
    layout = _DENSITY_LAYOUT[density]

    try:
        from io import BytesIO

        doc = Document(BytesIO(docx_bytes))
        margin = Cm(layout["margin_cm"])

        # 1. 页边距
        for section in doc.sections:
            section.top_margin = margin
            section.bottom_margin = margin
            section.left_margin = margin
            section.right_margin = margin

        # 2. 段落字号 / 行距 / 段距
        for para in doc.paragraphs:
            # 行距 / 段距
            pf = para.paragraph_format
            pf.line_spacing = layout["line_spacing"]
            pf.space_before = Pt(layout["space_before"])
            pf.space_after = Pt(layout["space_after"])

            # 字号缩放（保留相对比例）
            for run in para.runs:
                if run.font.size is not None:
                    # 现字号 × scale，避免字号过小不可读
                    new_size = max(8.0, float(run.font.size.pt) * scale)
                    run.font.size = Pt(new_size)

        # 3. 表格内段落（如头部姓名+照片布局）也应用相同缩放
        for table in doc.tables:
            for row in table.rows:
                for cell in row.cells:
                    for para in cell.paragraphs:
                        pf = para.paragraph_format
                        pf.line_spacing = layout["line_spacing"]
                        pf.space_before = Pt(layout["space_before"])
                        pf.space_after = Pt(layout["space_after"])
                        for run in para.runs:
                            if run.font.size is not None:
                                new_size = max(8.0, float(run.font.size.pt) * scale)
                                run.font.size = Pt(new_size)

        buf = BytesIO()
        doc.save(buf)
        result = buf.getvalue()

        log.info(
            "docx_density_applied",
            density=density,
            scale=scale,
            original_bytes=len(docx_bytes),
            result_bytes=len(result),
        )
        return result
    except Exception:
        log.exception(
            "apply_density_to_docx_failed",
            density=density,
        )
        # 失败时返回原 docx_bytes（不阻断主流程）
        return docx_bytes
