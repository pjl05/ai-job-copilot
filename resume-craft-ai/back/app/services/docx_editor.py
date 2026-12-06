"""Docx editor abstraction — format-preserving paragraph rewriting.

Why this module exists:
    The legacy `_set_paragraph_text` in `docx_service.py` only keeps the first
    run's formatting, so if a paragraph starts with a short bold heading
    followed by long normal body text, the entire rewritten paragraph would be
    bolded (user-reported bug #1). This module implements a smarter
    format-preservation algorithm based on "character-weighted majority vote"
    per attribute, plus an abstract `DocxEditor` interface so a future
    `SpireDocEditor` can swap in without touching business code.

Design:
    - `DocxEditor` (Protocol): abstract interface for `apply_rewrite` and
      `analyze_format`. Phase 1 ships `PythonDocxEditor`; a future Phase 4
      could add `SpireDocEditor` to replace both python-docx AND LibreOffice
      (Spire can edit docx + render PDF natively).
    - `PythonDocxEditor`: current implementation based on python-docx. The
      format analysis walks all runs in a paragraph, weights each attribute by
      the run's character count, and picks the majority value. This correctly
      identifies "dominant" format (long body text wins over short bold
      headings) instead of blindly using the first run.
    - `apply_rewrite`: writes back LLM-produced `rewrites` (a list of
      `{paragraph_index, new_text, reason}` dicts) into the docx. Crucially
      preserves paragraph STRUCTURE — no paragraphs added or removed — so
      `paragraph_indices` and the user's region rectangle stay stable.

Reuses:
    - `_PLACEHOLDER_TEXT` and the "iterate body.iter(w:p) + skip empty
      paragraphs" pattern from `docx_service.apply_region_edit`, so the index
      space matches what `_extract_paragraphs` produces.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from io import BytesIO
from typing import Any, Protocol, runtime_checkable

from docx import Document  # type: ignore[import-untyped]
from docx.oxml.ns import qn  # type: ignore[import-untyped]
from docx.shared import Pt, RGBColor  # type: ignore[import-untyped]
from docx.text.paragraph import Paragraph  # type: ignore[import-untyped]
from lxml import etree  # type: ignore[import-untyped]

from app.core.logging import get_logger
from app.services.docx_service import _PLACEHOLDER_TEXT, _STRIP_PARA_PREFIX

log = get_logger("docx_editor")

# Regex for **bold** markers in LLM-generated text.
# Matches **text** where text is one or more non-newline chars (non-greedy).
_BOLD_MARKER_RE = re.compile(r"\*\*(.+?)\*\*")


# ============================================================
# Data structures
# ============================================================


@dataclass
class ParagraphFormat:
    """Dominant format of a paragraph, computed by character-weighted voting.

    All fields are optional — when None, the run will inherit the paragraph
    style's default (we do NOT explicitly write `None` to the run, leaving
    Word's cascade to do the right thing).
    """

    bold: bool = False
    italic: bool = False
    font_size: float | None = None  # pt
    font_name: str | None = None  # latin font
    east_asia_font: str | None = None  # CJK eastAsia font (separate XML attr)
    color_rgb: str | None = None  # hex RGB string, e.g. "FFFFFF" for white text


# ============================================================
# Abstract interface
# ============================================================


@runtime_checkable
class DocxEditor(Protocol):
    """Abstract interface for docx editing + format analysis.

    Phase 1: ``PythonDocxEditor`` (this module)
    Phase 4 (optional): ``SpireDocEditor`` — drop-in replacement using
    Spire.Doc for Python when the python-docx algorithm proves insufficient
    in 20% edge cases. Business code (``document_service``,
    ``api/v1/documents.py``, frontend) stays unchanged.
    """

    def apply_rewrite(
        self,
        *,
        docx_bytes: bytes,
        paragraph_indices: list[int],
        rewrites: list[dict[str, Any]],
    ) -> bytes:
        """Rewrite paragraphs in the .docx according to ``rewrites``.

        Args:
            docx_bytes: original .docx bytes (modified_key or original_key)
            paragraph_indices: valid paragraph indices for this region
                (used to validate LLM-produced indices)
            rewrites: list of ``{paragraph_index, new_text, reason}`` dicts.
                LLM may omit some indices (those paragraphs keep their
                original text) or set ``new_text=""`` (paragraph filled with
                ZWSP placeholder to keep indexing stable).

        Returns:
            Modified .docx bytes. Paragraph STRUCTURE is preserved — the
            number of non-empty paragraphs in the body stays the SAME before
            and after the edit, so ``paragraph_indices`` stay valid across
            re-renders and the region rectangle doesn't shift.
        """
        ...

    def analyze_format(self, para: Paragraph) -> ParagraphFormat:
        """Compute the dominant format of a paragraph.

        Uses character-weighted voting per attribute. See
        ``PythonDocxEditor.analyze_format`` for the algorithm rationale.
        """
        ...


# ============================================================
# python-docx helpers (XML-level, since python-docx hides CJK fonts)
# ============================================================


def _parse_bold_segments(text: str) -> list[tuple[str, bool]]:
    """Parse ``**bold**`` markers from text into (text, is_bold) segments.

    Example: ``**个人优势：**AI 应用开发方向`` → ``[("个人优势：", True), ("AI 应用开发方向", False)]``

    If no markers are present, returns a single non-bold segment.
    """
    segments: list[tuple[str, bool]] = []
    last_end = 0
    for match in _BOLD_MARKER_RE.finditer(text):
        if match.start() > last_end:
            segments.append((text[last_end : match.start()], False))
        segments.append((match.group(1), True))
        last_end = match.end()
    if last_end < len(text):
        segments.append((text[last_end:], False))
    return segments if segments else [(text, False)]


def _apply_format_to_run(run: Any, fmt: ParagraphFormat) -> None:
    """Apply dominant ParagraphFormat to a single run.

    2026-08-31: 修复 CJK 字体回退乱码。
    之前 if/elif 分支下：如果原 run 没声明 ascii/hAnsi（只有 eastAsia="宋体"），
    fmt.font_name=None、fmt.east_asia_font="宋体" → 只写 eastAsia，ascii/hAnsi
    从段落默认继承（Calibri）→ Calibri 渲染中文 → □。

    现在统一保证 ascii/hAnsi + eastAsia **同时被覆盖**：优先用 fmt.font_name
    作为 latin（英文/数字）字体；eastAsia 优先用 fmt.east_asia_font，否则
    回落到 fmt.font_name。两者都缺时跳过字体写入，run 继承段落默认（段落
    默认通常已是中文字体，原行为不变）。
    """
    if fmt.bold:
        run.bold = True
    if fmt.italic:
        run.italic = True
    if fmt.font_size is not None:
        run.font.size = Pt(fmt.font_size)
    if fmt.font_name or fmt.east_asia_font:
        # 必须同时写 latin 与 eastAsia，否则 CJK 字符会被段落默认 latin 字体
        # （通常 Calibri）渲染成 □。
        latin_name = fmt.font_name or fmt.east_asia_font
        ea_name = fmt.east_asia_font or fmt.font_name
        run.font.name = latin_name  # ascii + hAnsi
        _write_east_asia_font(run, ea_name)  # eastAsia
    if fmt.color_rgb:
        try:
            run.font.color.rgb = RGBColor.from_string(fmt.color_rgb)
        except Exception:
            pass


def _clear_paragraph_runs(para: Paragraph) -> None:
    """Remove all runs from a paragraph element."""
    for r in list(para.runs):
        parent = r._element.getparent()
        if parent is not None:
            parent.remove(r._element)


def _read_east_asia_font(run: Any) -> str | None:
    """Read the ``w:eastAsia`` attribute from a run's ``w:rFonts`` element.

    python-docx's ``run.font.name`` only reads the ``w:ascii`` / ``w:hAnsi``
    (latin) attributes. Chinese resumes typically set the eastAsia attribute
    separately (e.g. "宋体" for CJK, "Times New Roman" for latin), so reading
    only ``run.font.name`` would miss the actual CJK font. We need to walk
    the run's ``<w:rPr>/<w:rFonts>`` XML directly.
    """
    rpr = run._element.find(qn("w:rPr"))
    if rpr is None:
        return None
    rfonts = rpr.find(qn("w:rFonts"))
    if rfonts is None:
        return None
    # w:eastAsia is the attribute name (qn() expands the namespace prefix)
    return rfonts.get(qn("w:eastAsia"))


def _write_east_asia_font(run: Any, font_name: str | None) -> None:
    """Write the ``w:eastAsia`` attribute on a run's ``<w:rFonts>``.

    Creates ``<w:rPr>`` / ``<w:rFonts>`` if missing. Idempotent. When
    ``font_name`` is None, no-op (leave the run inheriting style).
    """
    if not font_name:
        return
    rpr = run._element.get_or_add_rPr()
    rfonts = rpr.find(qn("w:rFonts"))
    if rfonts is None:
        rfonts = etree.SubElement(rpr, qn("w:rFonts"))
    rfonts.set(qn("w:eastAsia"), font_name)


def _format_from_style(para: Paragraph) -> ParagraphFormat:
    """Fallback: derive a default ParagraphFormat from the paragraph's style.

    Used when the paragraph has no usable runs (all empty / all inherited).
    Returns a ParagraphFormat with whatever the style declares; missing
    attributes stay None (run inherits naturally).
    """
    fmt = ParagraphFormat()
    style = para.style
    if not style or not style.font:
        return fmt
    # style.font.bold may be None (inherit); coerce to bool
    fmt.bold = bool(style.font.bold)
    fmt.italic = bool(style.font.italic)
    if style.font.size:
        fmt.font_size = style.font.size.pt
    fmt.font_name = style.font.name
    # style.font.name is latin; we don't read eastAsia from style here —
    # leave None so the run inherits the style's eastAsia (if any)
    return fmt


# ============================================================
# PythonDocxEditor implementation
# ============================================================


class PythonDocxEditor:
    """Concrete `DocxEditor` based on python-docx + character-weighted voting.

    Format algorithm rationale:
        The naive "keep first run's format" approach (legacy
        `_set_paragraph_text`) is wrong for paragraphs like:

            **项目名**：负责后端架构设计，包括服务拆分、数据库选型...

        Here the first run is a short bold heading; the body is long normal
        text. Naive first-run inheritance bolds the entire paragraph.

        The naive "majority vote by run count" is also wrong: one long body
        run + one short bold run gives a 50/50 split, no clear winner.

        **Character-weighted voting** is the fix: for each attribute, weight
        each run's vote by its character count. Bold is true only if
        `bold_chars * 2 > total_chars` (>50%). Font size / name take the
        value backed by the most characters. This correctly identifies the
        dominant format — long body text wins over short bold headings.
    """

    def analyze_format(self, para: Paragraph) -> ParagraphFormat:
        """Compute the paragraph's dominant format via character-weighted vote.

        See class docstring for the algorithm rationale.
        """
        # Collect (run, length) pairs, skipping whitespace-only runs.
        # Use len(run.text) not len(run.text.strip()) — punctuation counts.
        runs_with_len = [
            (r, len(r.text or ""))
            for r in para.runs
            if (r.text or "").strip()
        ]
        total_len = sum(length for _, length in runs_with_len)

        if total_len == 0:
            # No text-bearing runs — fall back to style defaults
            return _format_from_style(para)

        # Per-attribute accumulators
        bold_chars = 0
        italic_chars = 0
        size_buckets: dict[float, int] = {}  # pt -> char count
        name_buckets: dict[str, int] = {}  # latin name -> char count
        east_asia_buckets: dict[str, int] = {}  # CJK name -> char count
        color_buckets: dict[str, int] = {}  # hex RGB -> char count

        for run, length in runs_with_len:
            # run.bold is True / False / None (inherit). Only True counts;
            # None and False both mean "not explicitly bold" for voting.
            if run.bold is True:
                bold_chars += length
            if run.italic is True:
                italic_chars += length
            # run.font.size is EMU-like Length object or None; .pt converts
            if run.font.size is not None:
                pt_val = run.font.size.pt
                size_buckets[pt_val] = size_buckets.get(pt_val, 0) + length
            # latin font name (w:ascii / w:hAnsi)
            name = run.font.name
            if name:
                name_buckets[name] = name_buckets.get(name, 0) + length
            # CJK eastAsia font name (separate XML attribute)
            ea_name = _read_east_asia_font(run)
            if ea_name:
                east_asia_buckets[ea_name] = east_asia_buckets.get(ea_name, 0) + length
            # Font color (hex RGB string). None means "no explicit color set"
            # (inherits from style). We only record explicitly set colors.
            try:
                rgb = run.font.color.rgb
                if rgb is not None:
                    # 2026-08-31: 修复颜色记录错误。python-docx 的 RGBColor.__str__
                    # 返回 "RGBColor(r, g, b)"（不是 hex），原代码 str(rgb) 当
                    # hex 字符串存进 buckets 并最终传给 RGBColor.from_string()，
                    # 导致 ValueError 被吞 → 颜色丢失。改成手工拼 hex。
                    color_hex = f"{rgb.r:02X}{rgb.g:02X}{rgb.b:02X}"
                    color_buckets[color_hex] = color_buckets.get(color_hex, 0) + length
            except Exception:
                pass  # color may be None, inherit, or theme — skip

        # Pick the winner per attribute (most chars wins)
        def mode(buckets: dict) -> Any:
            if not buckets:
                return None
            return max(buckets.items(), key=lambda kv: kv[1])[0]

        # Bold/Italic: True only if >50% of chars are explicitly bold/italic.
        # This avoids the "short bold heading pollutes whole paragraph" bug.
        # Note: a paragraph where bold_chars == total_len (all bold) gives
        # bold_chars * 2 == 2 * total_len > total_len → True. Correct.
        bold = bold_chars * 2 > total_len
        italic = italic_chars * 2 > total_len

        # Font size/name: fall back to style default if no run declared one
        style_fmt = _format_from_style(para)
        font_size = mode(size_buckets)
        if font_size is None:
            font_size = style_fmt.font_size
        font_name = mode(name_buckets)
        if font_name is None:
            font_name = style_fmt.font_name
        # eastAsia: no style fallback (python-docx can't easily read it from
        # style); leave None if no run declared it
        east_asia_font = mode(east_asia_buckets)

        # color: no style fallback; leave None if no run declared it
        color_rgb = mode(color_buckets)

        return ParagraphFormat(
            bold=bold,
            italic=italic,
            font_size=font_size,
            font_name=font_name,
            east_asia_font=east_asia_font,
            color_rgb=color_rgb,
        )

    def _set_paragraph_text_v2(
        self, para: Paragraph, text: str, fmt: ParagraphFormat
    ) -> None:
        """Replace a paragraph's text, preserving bold semantics via ``**markers**``.

        Strategy:
        1. Parse ``**bold**`` markers from the LLM-generated text. This lets the
           LLM decide which words should be bold (e.g. section headings like
           ``**个人优势：**`` or keywords like ``**Python**``).
        2. If markers are present, create runs with appropriate bold flags,
           applying the dominant format (font/size/color) from ``fmt``.
        3. If no markers are present, fall back to uniform dominant format
           (single run) — this is safe because the LLM controls bold via markers.

        The old proportional-distribution approach (split new text across original
        runs by character ratio) is removed: it caused random bold fragments when
        the original paragraph's run boundaries didn't align with the new text's
        semantic boundaries (e.g. "**个人优势：**AI应用开发方向" → new text
        "AI 应用开发方向..." would get "AI应用开" bolded).
        """
        segments = _parse_bold_segments(text)
        has_bold_markers = any(is_bold for _, is_bold in segments)

        if not has_bold_markers:
            # No bold markers → uniform format fallback
            self._set_single_run_dominant(para, text, fmt)
            return

        # Has bold markers → create semantic runs
        _clear_paragraph_runs(para)
        for seg_text, is_bold in segments:
            if not seg_text:
                continue
            # Handle \n within a segment via line breaks
            sub_segments = seg_text.split("\n")
            for j, sub in enumerate(sub_segments):
                run = para.add_run(sub)
                # Apply dominant format for font/size/color (bold is
                # overridden below by the semantic segment).
                _apply_format_to_run(run, fmt)
                # Semantic bold overrides dominant format bold
                run.bold = is_bold
                if j < len(sub_segments) - 1:
                    run.add_break()

    @staticmethod
    def _all_runs_same_format(runs: list) -> bool:
        """Check if all runs have identical bold/italic/font/color attributes.

        When true, proportional split is pointless — a single dominant run
        produces the same visual result. Used to skip the proportional path
        for uniformly-formatted paragraphs (the common case).
        """
        if not runs:
            return True
        first = runs[0]
        try:
            first_color = str(first.font.color.rgb) if first.font.color and first.font.color.rgb else None
        except Exception:
            first_color = None
        ref = (
            bool(first.bold),
            bool(first.italic),
            first.font.size.pt if first.font.size else None,
            first.font.name,
            _read_east_asia_font(first),
            first_color,
        )
        for r in runs[1:]:
            try:
                r_color = str(r.font.color.rgb) if r.font.color and r.font.color.rgb else None
            except Exception:
                r_color = None
            cur = (
                bool(r.bold),
                bool(r.italic),
                r.font.size.pt if r.font.size else None,
                r.font.name,
                _read_east_asia_font(r),
                r_color,
            )
            if cur != ref:
                return False
        return True

    def _set_single_run_dominant(
        self, para: Paragraph, text: str, fmt: ParagraphFormat
    ) -> None:
        """Fallback: clear all runs and write text with dominant format.

        Used when the paragraph has no runs, or the new text has no ``**bold**``
        markers.  Also handles ``\\n`` in text via ``Run.add_break()``.

        Bold markers in text are parsed and applied as semantic segments.
        """
        _clear_paragraph_runs(para)

        # Parse bold markers; if none, treat whole text as a single non-bold segment
        segments = _parse_bold_segments(text)
        has_bold = any(is_bold for _, is_bold in segments)

        if not has_bold:
            # No bold markers — write as uniform runs split by \n
            lines = text.split("\n")
            for i, line in enumerate(lines):
                run = para.add_run(line)
                _apply_format_to_run(run, fmt)
                if i < len(lines) - 1:
                    run.add_break()
            return

        # Has bold markers — write semantic runs split by \n within each segment
        for seg_text, is_bold in segments:
            if not seg_text:
                continue
            sub_lines = seg_text.split("\n")
            for j, sub in enumerate(sub_lines):
                run = para.add_run(sub)
                _apply_format_to_run(run, fmt)
                # Semantic bold overrides dominant format bold
                run.bold = is_bold
                if j < len(sub_lines) - 1:
                    run.add_break()

    def apply_rewrite(
        self,
        *,
        docx_bytes: bytes,
        paragraph_indices: list[int],
        rewrites: list[dict[str, Any]],
    ) -> bytes:
        """Rewrite paragraphs in the .docx per LLM-produced ``rewrites``.

        Invariant: paragraph structure is PRESERVED — same number of
        non-empty paragraphs before and after. This keeps
        ``paragraph_indices`` stable across re-renders so the region
        rectangle (x0/y0/x1/y1) stays exactly where the user drew it.

        Per-paragraph handling:
            - paragraph_index in rewrites + new_text non-empty → rewrite
              with dominant format applied (preserves bold/font/CJK)
            - paragraph_index in rewrites + new_text empty → fill ZWSP
              placeholder (keeps the paragraph indexed, invisible in render)
            - paragraph_index NOT in rewrites → leave paragraph unchanged
              (LLM chose not to edit it; do NOT clear, avoid accidental data
              loss)

        Args:
            docx_bytes: original .docx bytes
            paragraph_indices: valid indices for this region (for validation)
            rewrites: LLM output, list of dicts with paragraph_index /
                new_text / reason

        Returns:
            Modified .docx bytes.
        """
        doc = Document(BytesIO(docx_bytes))
        target_set = set(paragraph_indices)

        # Walk body in reading order, collecting (idx, element) for targets.
        # Mirrors apply_region_edit's iteration so the index space matches
        # _extract_paragraphs.
        target_elems: list[tuple[int, Any]] = []
        idx = 0
        for p_elem in doc.element.body.iter(qn("w:p")):
            para = Paragraph(p_elem, doc)
            if not para.text.strip():
                continue
            if idx in target_set:
                target_elems.append((idx, p_elem))
            idx += 1

        if not target_elems:
            raise ValueError("未找到区域对应的段落，可能简历内容已变更")

        # Pre-compute dominant format for each target paragraph (single pass).
        format_by_idx: dict[int, ParagraphFormat] = {
            i: self.analyze_format(Paragraph(el, doc)) for i, el in target_elems
        }

        # Build lookup: paragraph_index → new_text (from LLM rewrites)
        rewrite_map: dict[int, str] = {}
        for r in rewrites:
            pi = r.get("paragraph_index")
            if pi is None or pi not in target_set:
                # Invalid index — silently drop (LLM hallucinated)
                log.warning(
                    "rewrite_invalid_index_dropped",
                    paragraph_index=pi,
                    valid_indices=sorted(target_set),
                )
                continue
            # Strip surrounding whitespace but preserve internal structure
            cleaned = (r.get("new_text") or "").strip()
            # Defense-in-depth: LLM frequently copies the "[段落 N]" prefix
            # from the prompt's paragraph_list into new_text (user-reported
            # bug — the prefix leaked into the rewritten docx). Strip any
            # leading "[段落 <digits>]" tag, plus a few common variants the
            # LLM may produce (e.g. "段落 N:", "【段落 N】"). Strips only at
            # the start so legitimate text containing those words is safe.
            cleaned = _STRIP_PARA_PREFIX.sub("", cleaned).strip()
            rewrite_map[pi] = cleaned

        # Apply: iterate target paragraphs in order, rewrite per LLM coverage.
        for i, p_elem in target_elems:
            para = Paragraph(p_elem, doc)
            fmt = format_by_idx[i]
            if i in rewrite_map:
                new_text = rewrite_map[i]
                if new_text:
                    self._set_paragraph_text_v2(para, new_text, fmt)
                else:
                    # LLM explicitly emptied this paragraph (merge intent) —
                    # fill ZWSP so _extract_paragraphs still indexes it.
                    self._set_paragraph_text_v2(para, _PLACEHOLDER_TEXT, fmt)
            # else: paragraph not in rewrite_map → leave unchanged

        buf = BytesIO()
        doc.save(buf)
        log.info(
            "rewrite_applied",
            target_indices=paragraph_indices,
            target_count=len(target_elems),
            rewritten_count=len(rewrite_map),
        )
        return buf.getvalue()


# ============================================================
# Default instance — business code uses this singleton.
# Swap to SpireDocEditor() here in Phase 4 if/when upgrading.
# ============================================================

_default_editor: DocxEditor = PythonDocxEditor()


def get_docx_editor() -> DocxEditor:
    """Return the active DocxEditor instance.

    Phase 1: PythonDocxEditor (free, python-docx based).
    Phase 4 (optional): swap to SpireDocEditor by changing this single line.
    """
    return _default_editor
