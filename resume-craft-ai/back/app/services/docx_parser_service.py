"""Word (.docx) text extraction service (v3).

Replaces the v2 PDF + OCR pipeline. The client uploads a .docx to OSS;
the backend downloads it here and extracts structured text (paragraphs +
tables) via python-docx for the LLM parser.

Design notes:
- python-docx reads the .docx as a ZIP of XML, so it needs the raw bytes
  (not a URL). We download via httpx.
- We extract both ``paragraphs`` and ``tables`` — resumes are frequently
  table-laid-out, and skipping tables would lose most of the content.
- Paragraph style names are preserved as light structural hints (e.g.
  "## 标题1") to help the LLM parser understand hierarchy. This is
  intentionally minimal — the LLM is robust enough without heavy markup.
"""
from __future__ import annotations

from io import BytesIO

import httpx
from docx import Document  # type: ignore[import-untyped]

from app.core.logging import get_logger

log = get_logger("docx_parser")


async def extract_text_from_docx(file_url: str) -> str:
    """Download a .docx from ``file_url`` and return its full text.

    The text combines paragraph text and table cell text, preserving
    reading order as much as possible. Structural hints from paragraph
    styles (Heading 1/2/3) are prefixed as markdown-style ``#`` markers.

    Raises ``RuntimeError`` on download or parse failure so the caller
    can set the resume status to FAILED with a meaningful message.
    """
    # —— 1. Download the .docx bytes from OSS ——
    try:
        async with httpx.AsyncClient(timeout=60.0) as client:
            resp = await client.get(file_url)
            resp.raise_for_status()
        content = resp.content
    except Exception as exc:
        log.exception("docx_download_failed", url=file_url)
        raise RuntimeError(f"下载 Word 文件失败: {exc}") from exc

    if not content:
        raise RuntimeError("Word 文件内容为空")

    # —— 2. Extract text via _extract_paragraphs（与 documents 渲染同源）——
    # 复用 docx_service._extract_paragraphs：它用 body.iter(qn("w:p")) 递归
    # 遍历所有段落（含嵌套在表格 / 文本框 w:txbxContent 里的），而旧的
    # body.iterchildren() 只遍历直接子元素，文本框布局的简历会提取不到
    # 任何文本 → raw_text 为空 → 匹配评分链路拿到空简历 → match_score=0。
    from app.services.docx_service import _extract_paragraphs

    try:
        paragraphs = _extract_paragraphs(content)
    except Exception as exc:
        log.exception("docx_parse_failed", url=file_url)
        raise RuntimeError(f"Word 文件解析失败（可能不是有效的 .docx）: {exc}") from exc

    lines: list[str] = []
    for p in paragraphs:
        hint = p.get("style_hint", "")
        text = p.get("text", "")
        if text:
            lines.append(f"{hint}{text}" if hint else text)

    full_text = "\n".join(lines).strip()
    if not full_text:
        raise RuntimeError("Word 文件未提取到任何文本内容（可能为纯图片文档）")

    log.info("docx_extracted", chars=len(full_text), paragraphs=len(lines))
    return full_text


def _read_paragraph(doc, elem) -> tuple[str, str]:
    """Return (text, style_hint) for a paragraph XML element.

    ``style_hint`` is "" for normal paragraphs, or "## " / "### " for
    Heading 1 / Heading 2 styles — a light structural marker for the LLM.
    """
    # Match the XML element to a Paragraph object via identity.
    for para in doc.paragraphs:
        if para._element is elem:
            text = para.text.strip()
            if not text:
                return "", ""
            style_name = (para.style.name or "").lower() if para.style else ""
            hint = ""
            if "heading 1" in style_name or "标题 1" in style_name:
                hint = "# "
            elif "heading 2" in style_name or "标题 2" in style_name:
                hint = "## "
            elif "heading 3" in style_name or "标题 3" in style_name:
                hint = "### "
            return text, hint
    return "", ""


def _read_table(tbl_elem) -> list[str]:
    """Read all cell texts from a table XML element, row by row."""
    from docx.oxml.ns import qn  # type: ignore[import-untyped]

    lines: list[str] = []
    for tr in tbl_elem.iterchildren(qn("w:tr")):
        row_cells: list[str] = []
        for tc in tr.iterchildren(qn("w:tc")):
            # A cell can contain multiple paragraphs — join them with space.
            cell_texts: list[str] = []
            for p in tc.iterchildren(qn("w:p")):
                # Extract raw text from the paragraph's w:t nodes.
                texts = [t.text for t in p.iter(qn("w:t")) if t.text]
                cell_text = "".join(texts).strip()
                if cell_text:
                    cell_texts.append(cell_text)
            if cell_texts:
                row_cells.append(" ".join(cell_texts))
        if row_cells:
            lines.append(" | ".join(row_cells))
    return lines
