"""Document rendering service (v3 方案一).

Renders a resume's .docx into PNG preview pages + extracts text-block
coordinates for the frontend hover/select overlay.

Pipeline (``parse_and_render``):
  1. download .docx bytes from OSS
  2. python-docx → ``paragraphs[]`` (text, style hint, bold, font size)
  3. LibreOffice headless → PDF  (process-wide mutex — LO can't concurrency)
  4. PyMuPDF → ``text_blocks[]`` (pixel coords) + PNG pages (DPI=200)
  5. map text_blocks → paragraph_index (fuzzy text match)
  6. upload PNG pages to OSS
  7. return render data dict (caller persists to the ``documents`` table)

This module is intentionally side-effect-free w.r.t. the DB — it only reads
the .docx and writes OSS artifacts. DB persistence lives in
``document_service`` so the rendering pipeline is unit-testable in isolation.
"""
from __future__ import annotations

import asyncio
import os
import re
import shutil
import subprocess
import tempfile
from dataclasses import dataclass
from io import BytesIO
from typing import Any

import pymupdf as fitz  # PyMuPDF (alias keeps the familiar `fitz.` API)
from PIL import Image  # Pillow — 用于把 LibreOffice 转出的多页 PNG 合并缩放成单页
from docx import Document  # type: ignore[import-untyped]
from docx.oxml.ns import qn  # type: ignore[import-untyped]
from docx.text.paragraph import Paragraph  # type: ignore[import-untyped]

from app.core.logging import get_logger
from app.storage.oss import download_bytes, public_url, upload_bytes

log = get_logger("docx_service")

# Strip leading "[段落 0]" / "段落 0:" / "【段落 0】" / "[p 0]" / "<p 0>"
# prefix that the LLM frequently copies from the prompt's paragraph_list into
# new_text, AND that the frontend's buildContextParagraphText adds when
# constructing LLM context (which then leaks into manual-edit textarea when
# the user clicks "编辑区域内容"). Stripping it here in apply_region_edit
# (legacy mode) and in docx_editor.apply_rewrite (preserve mode) ensures
# both edit paths are clean.
#
# Anchored at the start (^) and only matches a numeric index followed by
# optional punctuation/whitespace, so legitimate text like "段落内容如下" is safe.
#
# 2026-08-31: 补全全角括号 `（段落 0）` / `（段落 0) ` / `[段落 0）` / `【段落 0]`
# 等混合变体；以及全角句号 `.` (LLM 偶尔输出"段落 0。")。
_STRIP_PARA_PREFIX = re.compile(
    r"""
    ^\s*                                # leading whitespace (incl. newlines)
    (?:                                 # one of these prefix variants:
        [\[【]\s*段落\s*\d+\s*[\]】]    #   [段落 0] / 【段落 0】 / 混合 [段落 0】
      | [\[【]\s*p\s*\d+\s*[\]】]        #   [p 0] / 【p 0】
      | <p\s*\d+\s*>                     #   <p 0>
      | [\(\uff08]\s*段落\s*\d+\s*[\)\uff09]    #   (段落 0) / （段落 0） / 混合
      | 段落\s*\d+                       #   段落 0 (no brackets, e.g. "段落 0:")
    )
    [\)）:：>\s\.\u3002\uFF0E]*        # 闭合括号 + 半/全角冒号 + .。 + 空白
    """,
    re.VERBOSE | re.MULTILINE,
)

# LibreOffice headless conversion is NOT concurrency-safe: it shares a single
# user profile and will corrupt output / deadlock when two conversions race.
# Serialize all conversions behind this process-wide async lock. The blocking
# subprocess runs in a worker thread, but the lock is held across the await so
# only one render proceeds at a time. (方案一 §7 并发注意)
_SOFFICE_LOCK = asyncio.Lock()

_RENDER_DPI = 200  # PNG render DPI — balances clarity vs file size (方案一 §3.3)
_SCALE = _RENDER_DPI / 72.0  # PDF points → pixels


def _find_soffice() -> str:
    """Locate the LibreOffice executable across common install paths."""
    for cand in (
        shutil.which("soffice"),
        shutil.which("libreoffice"),
        r"C:\Program Files\LibreOffice\program\soffice.exe",
        r"C:\Program Files (x86)\LibreOffice\program\soffice.exe",
        "/Applications/LibreOffice.app/Contents/MacOS/soffice",
        "/usr/bin/soffice",
        "/usr/bin/libreoffice",
        "/opt/libreoffice/program/soffice",
    ):
        if cand and os.path.exists(cand):
            return cand
    raise RuntimeError("未找到 LibreOffice (soffice)，请先安装 LibreOffice")


@dataclass
class _RenderedPage:
    png_bytes: bytes
    width: int
    height: int


@dataclass
class _TextBlock:
    index: int
    page: int
    x0: float
    y0: float
    x1: float
    y1: float
    text: str
    paragraph_index: int | None = None


def _extract_paragraphs(docx_bytes: bytes) -> list[dict[str, Any]]:
    """Walk the docx body in reading order, returning a paragraph list.

    Mirrors ``docx_parser_service._read_paragraph`` but keeps per-paragraph
    metadata (style hint, bold, font size) the frontend needs to detect
    section headings. Table cells are walked too (via ``body.iter``), since
    resumes are frequently table-laid-out and body-level paragraphs alone
    would miss most of the content.
    """
    doc = Document(BytesIO(docx_bytes))
    out: list[dict[str, Any]] = []
    idx = 0

    # Walk every <w:p> in body order and assign ``index`` in walking order
    # so it mirrors the resume's top-to-bottom visual layout 1:1. Downstream
    # rewriters rely on ``paragraph_index`` being stable for the same docx,
    # and on ``apply_rewrite`` being able to relocate the same <w:p> when
    # it re-walks the body. Keep the mapping dense (no skipped indices) so
    # any ``paragraph_index`` we emit can be re-located on the same docx.
    #
    # Duplicate-copy handling
    # ------------------------
    # Some docx templates (and edits made in older versions of Word) keep
    # a near-duplicate copy of every paragraph inside a SECOND
    # ``<w:txbxContent>`` container as an editing artifact. Without
    # filtering, ``body.iter(qn("w:p"))`` would walk BOTH copies and
    # surface each real paragraph twice — breaking downstream indexing.
    #
    # Strategy: walk paragraphs in document order, and skip any paragraph
    # whose full trimmed text has already been seen. Because the duplicate
    # copy sits at a sibling position in the body and is added *after*
    # the original, full-text de-dup cleanly removes it without affecting
    # real resume content (which never has two adjacent identical
    # paragraphs).
    seen_texts: set[str] = set()

    for p_elem in doc.element.body.iter(qn("w:p")):
        para = Paragraph(p_elem, doc)
        text = para.text.strip()
        if not text:
            continue
        # De-dup adjacent identical paragraphs (kills the
        # ``<w:txbxContent>`` sibling copy).
        if text in seen_texts:
            continue
        seen_texts.add(text)

        style_name = (
            (para.style.name or "").lower() if para.style else ""
        )
        hint = ""
        if "heading 1" in style_name or "标题 1" in style_name:
            hint = "# "
        elif "heading 2" in style_name or "标题 2" in style_name:
            hint = "## "
        elif "heading 3" in style_name or "标题 3" in style_name:
            hint = "### "
        # r.bold is True/False/None (None = inherit); treat True as bold.
        # Skip whitespace-only runs so empty table cells don't get marked
        # bold.
        bold = any(
            r.bold is True and (r.text or "").strip()
            for r in para.runs
        )
        # annotated_text wraps bold runs in ** so the LLM can see the
        # original bold pattern. Whitespace-only runs are dropped to avoid
        # stray ** markers (e.g. blank table cells producing ****). For
        # runs that mix content and trailing whitespace (e.g. "张三   "),
        # we strip the trailing whitespace before wrapping so the ** close
        # marker sits flush against the actual bold content.
        annotated_parts: list[str] = []
        for run in para.runs:
            t = run.text or ""
            stripped = t.strip()
            if not stripped:
                continue
            if run.bold is True:
                annotated_parts.append(f"**{stripped}**")
            else:
                annotated_parts.append(stripped)
        annotated_text = "".join(annotated_parts)
        font_size = None
        for r in para.runs:
            if r.font.size and (r.text or "").strip():
                font_size = r.font.size.pt
                break
        out.append(
            {
                "index": idx,
                "text": text,
                "annotated_text": annotated_text,
                "style_hint": hint,
                "bold": bold,
                "font_size": font_size,
            }
        )
        idx += 1
    return out


def _render_pdf_and_extract(
    docx_bytes: bytes,
) -> tuple[list[_RenderedPage], list[_TextBlock]]:
    """docx → PDF (LibreOffice) → PNG pages + text blocks (PyMuPDF).

    Blocking; must run in a worker thread. Caller holds ``_SOFFICE_LOCK``.
    """
    soffice = _find_soffice()
    soffice_dir = os.path.dirname(soffice)
    # Stage the .docx in a temp dir; LibreOffice writes input.pdf next to it.
    with tempfile.TemporaryDirectory(prefix="docx_render_") as tmp:
        docx_path = os.path.join(tmp, "input.docx")
        with open(docx_path, "wb") as f:
            f.write(docx_bytes)

        cmd = [
            soffice,
            "--headless",
            "--nologo",
            "--norestore",
            "--nofirststartwizard",
            "--convert-to",
            "pdf",
            "--outdir",
            tmp,
            docx_path,
        ]
        env = os.environ.copy()
        env["PATH"] = soffice_dir + os.pathsep + env.get("PATH", "")
        bootstrap_ini = os.path.join(soffice_dir, "fundamental.ini")
        if os.path.exists(bootstrap_ini):
            env["URE_BOOTSTRAP"] = (
                f"vnd.sun.star.pathname:{os.path.normpath(bootstrap_ini)}"
            )
        log.info("libreoffice_convert_start")
        proc = subprocess.run(cmd, capture_output=True, timeout=180, cwd=soffice_dir, env=env)
        if proc.returncode != 0:
            err = proc.stderr.decode(errors="replace") or proc.stdout.decode(errors="replace")
            raise RuntimeError(f"LibreOffice 转换失败: {err[:500]}")
        pdf_path = os.path.join(tmp, "input.pdf")
        if not os.path.exists(pdf_path):
            raise RuntimeError("LibreOffice 未生成 PDF 文件")
        with open(pdf_path, "rb") as f:
            pdf_bytes = f.read()

    pages: list[_RenderedPage] = []
    text_blocks: list[_TextBlock] = []
    doc = fitz.open(stream=pdf_bytes, filetype="pdf")
    try:
        mat = fitz.Matrix(_SCALE, _SCALE)
        block_idx = 0
        for page_no, page in enumerate(doc):
            # Render PNG at DPI=200.
            pix = page.get_pixmap(matrix=mat, alpha=False)
            pages.append(
                _RenderedPage(
                    png_bytes=pix.tobytes("png"),
                    width=pix.width,
                    height=pix.height,
                )
            )
            # 2026-08-31: 改用 get_text("dict") 按 line 颗粒度产出 text_block。
            #
            # 之前用 get_text("blocks")，PyMuPDF 会按行距/字号把视觉上挨得近的几行
            # 聚合成 1 个 block —— 用户框选 5、6 行只命中 1 个 paragraph_index，
            # 后续修改/手动调整就只能改第一行。
            #
            # get_text("dict") 结构: page → blocks → lines → spans。每一 line 是
            # 一个独立 bbox + 完整文本，刚好对应 docx 里一行的视觉位置。
            # 用 line 而非 span 是因为 span 经常被空格/标点切成多段；line 才是
            # 稳定颗粒度。block_type == 0 表示文本 block，跳过图片块。
            page_dict = page.get_text("dict")
            for block in page_dict.get("blocks", []):
                if block.get("type") != 0:
                    continue
                for line in block.get("lines", []):
                    line_bbox = line.get("bbox")
                    line_text_parts: list[str] = []
                    for span in line.get("spans", []):
                        span_text = span.get("text", "")
                        if span_text:
                            line_text_parts.append(span_text)
                    text_clean = "".join(line_text_parts).strip()
                    if not text_clean or not line_bbox:
                        continue
                    x0, y0, x1, y1 = line_bbox
                    text_blocks.append(
                        _TextBlock(
                            index=block_idx,
                            page=page_no,
                            x0=round(x0 * _SCALE, 2),
                            y0=round(y0 * _SCALE, 2),
                            x1=round(x1 * _SCALE, 2),
                            y1=round(y1 * _SCALE, 2),
                            text=text_clean,
                        )
                    )
                    block_idx += 1
    finally:
        doc.close()

    # 2026-08-31: 把 LibreOffice 转出来的 N 页 PNG 合并缩放为单页 PNG。
    #
    # 背景：LibreOffice 跟 Word/WPS 在 CJK 字体度量/默认 margin 上有差异，
    # 用户在 WPS 里是 1 页的简历，LO 转 PDF 经常被算成 2 页。导出走的还是
    # docx 原文所以 WPS 打开正常，但前端预览按 LO 的实际页数展示 → 用户
    # 看到"页数变多"会误解简历被改坏。
    #
    # 修复策略（不截断，等比缩放后垂直拼接）：
    #   1. 以 pages[0].width 为目标宽度（与原始页一致），各页等比缩放到该宽
    #   2. 垂直 stack 合成一张 PNG → 最终 page_height = Σ 各页缩放后高度
    #   3. text_blocks 的 (x, y) 按新坐标系重映射：
    #        new_x = old_x * (final_width / old_page_width)
    #        new_y = old_y * (final_width / old_page_width) + 该页在新 PNG 里的
    #               垂直偏移
    #      关键：x/y 用**同一个**缩放因子（横向等比 + 垂直拼接），所以块的
    #      相对位置与 PNG 像素 1:1 对应，前端 CoordinateOverlay 无需改动
    #   4. 所有 block.page 置为 0（合并后只有一个 page index）
    #
    # 何时合并 vs 保留多页（关键判定）：
    #   如果只是"LO 渲染溢出产生第 2 页"（即第 2 页只有少量内容擦边），
    #   合并为单页是正确的；如果是"用户原 docx 真的超过 1 页容量"，保留
    #   多页是正确的。判断依据：除首页外的所有页的总高度 < 单页高度 × 阈值
    #   （默认 0.5），视为溢出，应合并。
    #   阈值取 0.5：考虑到 LO 排版通常比 WPS 略宽松，溢出产生的"半页内容"
    #   往往在原 docx 里完全装得下首页，合并安全；真 2 页一般 ≥ 0.8 页。
    #
    # page_count 由 caller 用 len(pages) 算 → 合并后自动变 1。
    if len(pages) > 1:
        first_page_h = pages[0].height
        overflow_h = sum(p.height for p in pages[1:])
        _overflow_threshold = 0.5
        should_merge = overflow_h < first_page_h * _overflow_threshold

        if should_merge:
            target_width = pages[0].width
            scale_factors: list[float] = []
            scaled_heights: list[int] = []
            page_imgs: list[Image.Image] = []
            for pg in pages:
                img = Image.open(BytesIO(pg.png_bytes)).convert("RGB")
                page_imgs.append(img)
                scale = target_width / img.width
                scale_factors.append(scale)
                scaled_heights.append(int(round(img.height * scale)))

            total_height = sum(scaled_heights)
            merged = Image.new("RGB", (target_width, total_height), (255, 255, 255))
            y_cursor = 0
            y_offsets: list[int] = []  # 每页在新 PNG 里的垂直起点
            for img, h in zip(page_imgs, scaled_heights):
                # 等比缩放到 target_width
                resized = img.resize((target_width, h), Image.LANCZOS)
                merged.paste(resized, (0, y_cursor))
                y_offsets.append(y_cursor)
                y_cursor += h

            buf = BytesIO()
            merged.save(buf, format="PNG", optimize=True)
            merged_bytes = buf.getvalue()

            # 重映射 text_blocks 坐标到合并后的单页坐标系
            for b in text_blocks:
                p = b.page
                if p >= len(scale_factors):
                    # 越界保护（理论上不会发生）
                    b.page = 0
                    continue
                scale = scale_factors[p]
                y_off = y_offsets[p]
                b.x0 = round(b.x0 * scale, 2)
                b.y0 = round(b.y0 * scale + y_off, 2)
                b.x1 = round(b.x1 * scale, 2)
                b.y1 = round(b.y1 * scale + y_off, 2)
                b.page = 0  # 合并后只有 1 页

            pages = [
                _RenderedPage(
                    png_bytes=merged_bytes,
                    width=target_width,
                    height=total_height,
                )
            ]
            log.info(
                "pages_merged_to_single",
                original_pages=len(page_imgs),
                overflow_ratio=round(overflow_h / first_page_h, 3),
                target_width=target_width,
                total_height=total_height,
                blocks_remapped=len(text_blocks),
            )
        else:
            log.info(
                "pages_kept_multi",
                pages=len(pages),
                overflow_ratio=round(overflow_h / first_page_h, 3),
                reason="overflow exceeds single-page threshold, kept original pagination",
            )

    log.info("render_done", pages=len(pages), blocks=len(text_blocks))
    return pages, text_blocks


def _normalize(s: str) -> str:
    """Collapse whitespace + lowercase for fuzzy text matching.

    2026-08-31: 保留此函数供其他场景使用（如日志/调试），但
    ``_map_blocks_to_paragraphs`` 不再使用 fuzzy text 匹配 —— 旧策略会把
    视觉上挨得近的多行文本块全部绑定到同一段，导致用户框选 5、6 行只命中
    1 个 paragraph_index。新策略改用 y 区间归段（见下）。
    """
    return re.sub(r"\s+", "", s or "").lower()


def _map_blocks_to_paragraphs(
    text_blocks: list[_TextBlock], paragraphs: list[dict[str, Any]]
) -> None:
    """Map each line-level text block to a paragraph index (in place).

    2026-08-31: 由 fuzzy text match 改为 y 区间归段。

    背景：旧实现用文本模糊匹配（containment / 8 字符前缀），当一行文本块恰好
    是某段开头 8 字符时，所有视觉上连续的多行都被错误绑到同一段 → 用户框
    选 5、6 行只命中 1 个 paragraph_index，无法多段修改。

    新策略（按行归段）：
      1. 先用 docx 的 paragraphs 顺序，在 PDF 上找每个 paragraph 的首行文本
         块（text 模糊包含 paragraph.text 的归一化前缀），用其 y0 作为该段
         的 y 起点；段落 y 区间通过相邻段起点切分。
      2. 每个 line-level text block 用 y 中点落入哪个 paragraph 的 y 区间就
         归属哪个 paragraph。y 区间天然按行分隔，不会跨段。

    边界处理：
      - 同一段内的多行 line block → 全部归属该段（预期行为）
      - 段落未匹配到任何 line block（PDF 渲染丢失）→ 仍标注该段 y 区间，
        让 line block 仍能落到最近的段
      - 表格/标题块独立（type==0）→ 不会跨段归属
    """
    if not paragraphs:
        return

    # 1) 给每个 paragraph 找一个 anchor line block：text 中包含该 paragraph
    #    文本前缀的那个 line block。anchor 的 y0 作为该段的 y 起点。
    para_anchor_y: list[tuple[int, float]] = []  # (paragraph_index, anchor_y0)
    used_block_ids: set[int] = set()
    for p in paragraphs:
        p_norm = _normalize(p.get("text", ""))
        if not p_norm:
            continue
        # 取 paragraph 文本前 12 字符作前缀（足够长以减少误匹配，又不至于太
        # 严苛错过空格差异）
        prefix = p_norm[:12]
        anchor_y: float | None = None
        for b in text_blocks:
            if b.index in used_block_ids:
                continue
            bn = _normalize(b.text)
            if len(bn) >= 4 and (prefix in bn or bn[: len(prefix)] == prefix):
                anchor_y = b.y0
                used_block_ids.add(b.index)
                break
        if anchor_y is not None:
            para_anchor_y.append((p["index"], anchor_y))

    # 2) 构造 paragraph 的 y 区间 [y_start, y_end)。相邻 anchor 的 y0 即
    #    上一段的 y_end，最后一段延伸到页面底部。
    if not para_anchor_y:
        # 所有都未匹配 → 全部置 None
        for b in text_blocks:
            b.paragraph_index = None
        return

    # 按 paragraph_index 升序保证区间拼接单调
    para_anchor_y.sort(key=lambda x: x[1])
    page_height_max = max((b.y1 for b in text_blocks), default=0.0) + 1e6

    # (pidx, y_start, y_end)
    para_intervals: list[tuple[int, float, float]] = []
    for i, (pidx, y_start) in enumerate(para_anchor_y):
        if i + 1 < len(para_anchor_y):
            y_end = para_anchor_y[i + 1][1]
        else:
            y_end = page_height_max
        para_intervals.append((pidx, y_start, y_end))

    # 3) 每个 line block 按 y 中点落入区间 → 归属
    for b in text_blocks:
        mid_y = (b.y0 + b.y1) / 2
        match = None
        # 线性扫描（每页 text_blocks 通常 <200 条，开销可忽略）
        for pidx, y_start, y_end in para_intervals:
            if y_start <= mid_y < y_end:
                match = pidx
                break
        b.paragraph_index = match


async def parse_and_render(
    *,
    resume_id: str,
    file_url: str,
    user_id: str,
    original_key: str,
) -> dict[str, Any]:
    """Run the full render pipeline. Returns a dict of DocumentData fields.

    The caller (``document_service`` / the route) is responsible for
    persisting the returned fields to the ``documents`` row.
    """
    # 1. download .docx
    docx_bytes = await download_bytes(file_url)
    log.info("docx_downloaded", resume_id=resume_id, bytes=len(docx_bytes))

    # 2. paragraphs (sync lib → thread)
    paragraphs = await asyncio.to_thread(_extract_paragraphs, docx_bytes)

    # 3-4. LibreOffice + PyMuPDF (blocking → thread), serialized by lock
    async with _SOFFICE_LOCK:
        pages, text_blocks = await asyncio.to_thread(_render_pdf_and_extract, docx_bytes)

    # 5. map blocks → paragraphs
    _map_blocks_to_paragraphs(text_blocks, paragraphs)

    # 6. upload PNGs to OSS（并发上传，2026-09-01 优化）
    doc_prefix = f"documents/{resume_id}"
    preview_keys: list[str] = [f"{doc_prefix}/preview/page_{i}.png" for i in range(len(pages))]

    # 把 PNG bytes 提前从 dataclass 提取出来（避免并发访问 dataclass 字段触发
    # 任何 lazy-load 行为）；asyncio.gather 按入参顺序返回结果。任一页失败直接
    # 抛出第一个异常——保持原有失败行为，避免空字符串污染 preview_urls/preview_keys。
    upload_tasks = [
        upload_bytes(key, pg.png_bytes, "image/png") for key, pg in zip(preview_keys, pages)
    ]
    await asyncio.gather(*upload_tasks)
    preview_urls: list[str] = [public_url(key) for key in preview_keys]

    page_width = pages[0].width if pages else 0
    page_height = pages[0].height if pages else 0

    log.info(
        "parse_and_render_done",
        resume_id=resume_id,
        pages=len(pages),
        paragraphs=len(paragraphs),
        blocks=len(text_blocks),
    )

    return {
        "user_id": user_id,
        "resume_id": resume_id,
        "original_key": original_key,
        "preview_keys": preview_keys,
        "preview_urls": preview_urls,
        "metadata_key": f"{doc_prefix}/metadata.json",
        "page_count": len(pages),
        "page_width": page_width,
        "page_height": page_height,
        "paragraphs": paragraphs,
        "text_blocks": [
            {
                "index": b.index,
                "page": b.page,
                "x0": b.x0,
                "y0": b.y0,
                "x1": b.x1,
                "y1": b.y1,
                "text": b.text,
                "paragraph_index": b.paragraph_index,
            }
            for b in text_blocks
        ],
    }


# ============================================================
# Full resume rewrite — 岗位匹配新流程 §RESUME_GENERATE 阶段
# ============================================================


def build_full_docx(
    docx_bytes: bytes,
    rewrites: list[dict[str, Any]],
) -> bytes:
    """全量改写 docx：对 ``rewrites`` 中的段落应用改写，其余段落保持原样。

    复用 ``docx_editor.get_docx_editor().apply_rewrite``（选择性改写，保留
    段落结构与 dominant format）。``rewrites`` 已由调用方过滤掉 protected
    （头部+教育）段落；``apply_rewrite`` 对不在 rewrites 里的段落保持不变，
    因此 protected 段落自动原样保留。

    ``paragraph_indices`` 传全部有效索引（用于校验 LLM 输出的 index 合法性），
    与区域编辑的 ``apply_region_edit`` 同源 —— 都基于 ``_extract_paragraphs``
    的索引空间。

    延迟 import ``get_docx_editor``：``docx_editor`` 顶部 import 了本模块的
    ``_PLACEHOLDER_TEXT`` / ``_STRIP_PARA_PREFIX``，顶部反向 import 会循环。
    """
    from app.services.docx_editor import get_docx_editor

    paragraphs = _extract_paragraphs(docx_bytes)
    all_indices = [p["index"] for p in paragraphs]
    editor = get_docx_editor()
    return editor.apply_rewrite(
        docx_bytes=docx_bytes,
        paragraph_indices=all_indices,
        rewrites=rewrites,
    )


async def render_version_preview(
    *,
    version_id: str,
    docx_bytes: bytes,
) -> dict[str, Any]:
    """为简历版本渲染 PNG 预览页 + 段落列表。

    复用 ``parse_and_render`` 的内部步骤（_extract_paragraphs →
    _render_pdf_and_extract → _map_blocks_to_paragraphs → upload PNGs），
    但跳过"下载 docx"（调用方已有 docx_bytes）。版本预览的 OSS 路径放在
    ``documents/versions/{version_id}/`` 下，与原 resume 的 ``documents/{resume_id}/``
    隔离，避免覆盖原渲染。

    返回 dict 含 preview_urls / page_count / page_width / page_height /
    paragraphs，调用方写入匹配生成 ``Resume.parsed_json`` 供预览和后续生成读取。
    """
    paragraphs = await asyncio.to_thread(_extract_paragraphs, docx_bytes)
    async with _SOFFICE_LOCK:
        pages, text_blocks = await asyncio.to_thread(_render_pdf_and_extract, docx_bytes)
    _map_blocks_to_paragraphs(text_blocks, paragraphs)

    doc_prefix = f"documents/versions/{version_id}"
    preview_keys: list[str] = [f"{doc_prefix}/page_{i}.png" for i in range(len(pages))]
    # 2026-09-01: 并发上传，与 parse_and_render 保持一致的失败语义（任一失败即抛）。
    await asyncio.gather(
        *[upload_bytes(key, pg.png_bytes, "image/png") for key, pg in zip(preview_keys, pages)]
    )
    preview_urls: list[str] = [public_url(key) for key in preview_keys]

    page_width = pages[0].width if pages else 0
    page_height = pages[0].height if pages else 0
    log.info(
        "version_preview_rendered",
        version_id=version_id,
        pages=len(pages),
        paragraphs=len(paragraphs),
    )
    return {
        "preview_urls": preview_urls,
        # 统一简历模型 apply 双写需要 key（documents.preview_keys 按约定存 key，
        # 读取时 to_response_data 拼 public_url）。缓存进 parsed_json 供
        # _upsert_matched_resume 直接使用，避免从 URL 反解。
        "preview_keys": preview_keys,
        "page_count": len(pages),
        "page_width": page_width,
        "page_height": page_height,
        "paragraphs": paragraphs,
        # 分析模式切换简历：返回 text_blocks（PyMuPDF 像素坐标），供前端
        # CoordinateOverlay 在匹配简历版本上做区域框选。原 render_version_preview
        # 已生成 text_blocks（_render_pdf_and_extract 返回值第二项）但此前丢弃，
        # 现在缓存到 parsed_json，get_version_preview 一并返回。
        # 注意：必须转成纯 dict 列表（与 parse_and_render 一致），否则
        # _TextBlock dataclass 写入 parsed_json 时 SQLAlchemy JSON 序列化
        # 报 "Object of type _TextBlock is not JSON serializable"。
        "text_blocks": [
            {
                "index": b.index,
                "page": b.page,
                "x0": b.x0,
                "y0": b.y0,
                "x1": b.x1,
                "y1": b.y1,
                "text": b.text,
                "paragraph_index": b.paragraph_index,
            }
            for b in text_blocks
        ],
    }


async def docx_to_pdf(docx_bytes: bytes) -> bytes:
    """docx → PDF via LibreOffice headless，返回 pdf bytes。

    供面试指南 pdf 导出复用。与 ``_render_pdf_and_extract`` 的 docx→pdf 步骤
    同源，但只到 pdf bytes（不做 PyMuPDF PNG/text-block 提取）。串行化复用
    ``_SOFFICE_LOCK``（LibreOffice 不支持并发转换）。
    """
    async with _SOFFICE_LOCK:
        return await asyncio.to_thread(_docx_to_pdf_blocking, docx_bytes)


async def count_pdf_pages(docx_bytes: bytes) -> int:
    """轻量页数判断：docx → PDF (LibreOffice) → PyMuPDF 读 page_count。

    与 ``render_version_preview`` 不同，**不渲染 PNG、不提取 text_blocks**，
    仅用于「1页简历」约束下的快速页数探测。耗时主要来自 LibreOffice 转 PDF
    （约 5-15s）；PyMuPDF 读 page_count 是瞬时操作。复用 ``_SOFFICE_LOCK``
    串行化 LibreOffice 调用。失败时返回 -1（不阻断主流程，由调用方降级）。
    """
    try:
        pdf_bytes = await docx_to_pdf(docx_bytes)
        doc = fitz.open(stream=pdf_bytes, filetype="pdf")
        try:
            return doc.page_count
        finally:
            doc.close()
    except Exception:
        log.exception("count_pdf_pages_failed")
        return -1


def _docx_to_pdf_blocking(docx_bytes: bytes) -> bytes:
    """阻塞的 docx→pdf 转换，须在 worker thread + ``_SOFFICE_LOCK`` 下调用。

    2026-08-31: 与 pdf_parser_service._pdf_to_docx_blocking 同步加入 URE bootstrap
    修复（Windows 下避免 "Could not find platform independent libraries" 报错）。
    """
    soffice = _find_soffice()
    soffice_dir = os.path.dirname(soffice)
    with tempfile.TemporaryDirectory(prefix="docx_pdf_") as tmp:
        docx_path = os.path.join(tmp, "input.docx")
        with open(docx_path, "wb") as f:
            f.write(docx_bytes)
        cmd = [
            soffice,
            "--headless",
            "--nologo",
            "--norestore",
            "--nofirststartwizard",
            "--convert-to",
            "pdf",
            "--outdir",
            tmp,
            docx_path,
        ]
        env = os.environ.copy()
        env["PATH"] = soffice_dir + os.pathsep + env.get("PATH", "")
        bootstrap_ini = os.path.join(soffice_dir, "fundamental.ini")
        if os.path.exists(bootstrap_ini):
            env["URE_BOOTSTRAP"] = (
                f"vnd.sun.star.pathname:{os.path.normpath(bootstrap_ini)}"
            )
        proc = subprocess.run(cmd, capture_output=True, timeout=180, cwd=soffice_dir, env=env)
        if proc.returncode != 0:
            err = proc.stderr.decode(errors="replace") or proc.stdout.decode(errors="replace")
            raise RuntimeError(f"LibreOffice 转换失败: {err[:500]}")
        pdf_path = os.path.join(tmp, "input.pdf")
        if not os.path.exists(pdf_path):
            raise RuntimeError("LibreOffice 未生成 PDF 文件")
        with open(pdf_path, "rb") as f:
            return f.read()


# ============================================================
# Region content edit-backfill (方案一 §10 第二阶段)
# ============================================================


def _set_paragraph_text(para: Paragraph, text: str) -> None:
    """Replace a paragraph's text while preserving the first run's formatting.

    Clears all runs except the first (whose font/style we keep) and sets its
    text. When the paragraph has no runs, adds one inheriting the paragraph
    style. Used by ``apply_region_edit`` to rewrite a region's content.
    """
    runs = para.runs
    if runs:
        first = runs[0]
        for r in runs[1:]:
            r._element.getparent().remove(r._element)  # type: ignore[union-attr]
        first.text = text
    else:
        para.add_run(text)


# Zero-width space used to keep "cleared" paragraphs non-empty so
# _extract_paragraphs still indexes them. Without this, clearing a paragraph
# would make it disappear from the paragraph list, shifting the indices of
# all following paragraphs and breaking other regions' bindings.
# '\u200B'.strip() returns '\u200B' (non-empty) because ZWSP is not a
# Unicode whitespace char, so _extract_paragraphs won't skip it. It renders
# invisibly in both docx and PDF/PNG.
_PLACEHOLDER_TEXT = "\u200B"


def apply_region_edit(
    *,
    docx_bytes: bytes,
    paragraph_indices: list[int],
    new_text: str,
) -> bytes:
    """Rewrite a region's content in the .docx, PRESERVING paragraph structure.

    Key invariant: the number of non-empty paragraphs in the docx body stays
    the SAME before and after the edit. This keeps ``paragraph_indices``
    stable across re-renders, so other regions' bindings don't shift and
    the region's rectangle (x0/y0/x1/y1) stays exactly where the user drew it.

    Distribution:
      - Split ``new_text`` by newlines into lines (empty lines dropped).
      - M lines → first M target paragraphs each get one line (preserving
        each paragraph's first-run style).
      - If M >= N (enough lines for all target paragraphs): extra lines (M-N)
        are appended to the LAST target paragraph as line breaks
        (``Run.add_break``), keeping the content within the existing
        paragraphs — no new paragraph elements are added.
      - If M < N (fewer lines than paragraphs): remaining N-M target
        paragraphs are set to ``\\u200B`` (zero-width space) — invisible in
        PDF/PNG, but non-empty so ``_extract_paragraphs`` still indexes them
        (otherwise they'd be skipped and later paragraphs' indices shift).
    """
    doc = Document(BytesIO(docx_bytes))
    target_set = set(paragraph_indices)

    # Walk body in reading order, collecting target paragraph elements.
    target_elems: list = []
    idx = 0
    for p_elem in doc.element.body.iter(qn("w:p")):
        para = Paragraph(p_elem, doc)
        if not para.text.strip():
            continue
        if idx in target_set:
            target_elems.append(p_elem)
        idx += 1

    if not target_elems:
        raise ValueError("未找到区域对应的段落，可能简历内容已变更")

    # Split new text by newlines, dropping empty/whitespace-only lines.
    # Also strip "[段落 N]" prefix per line — defense-in-depth against the
    # frontend's buildContextParagraphText which may leak the LLM-context
    # prefix into the manual-edit textarea (user-reported bug). The prefix
    # is for LLM context only; if it leaks into new_text it gets written
    # into the docx verbatim and shows up in the PNG preview.
    raw_lines = re.split(r"\r?\n", new_text)
    lines: list[str] = []
    for ln in raw_lines:
        cleaned = _STRIP_PARA_PREFIX.sub("", ln).strip()
        if cleaned:
            lines.append(cleaned)

    n_targets = len(target_elems)
    n_lines = len(lines)

    # Distribute lines across target paragraphs.
    # First min(n_lines, n_targets) paragraphs each get one line.
    for i, p_elem in enumerate(target_elems):
        para = Paragraph(p_elem, doc)
        if i < n_lines:
            _set_paragraph_text(para, lines[i])
        else:
            # More paragraphs than lines — placeholder keeps the paragraph
            # indexed by _extract_paragraphs (stable indices).
            _set_paragraph_text(para, _PLACEHOLDER_TEXT)

    # If more lines than paragraphs, append extra lines to the last target
    # paragraph as line breaks (within the same paragraph, no new elements).
    if n_lines > n_targets and n_targets > 0:
        last_para = Paragraph(target_elems[-1], doc)
        for extra_line in lines[n_targets:]:
            run = last_para.add_run()
            run.add_break()
            run.text = extra_line

    buf = BytesIO()
    doc.save(buf)
    log.info(
        "region_edit_applied",
        target_indices=paragraph_indices,
        target_count=n_targets,
        new_lines=n_lines,
        cleared_count=max(0, n_targets - n_lines),
        extra_appended=max(0, n_lines - n_targets),
        new_text_len=len(new_text),
    )
    return buf.getvalue()
