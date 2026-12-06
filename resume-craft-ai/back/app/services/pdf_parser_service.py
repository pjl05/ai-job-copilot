"""PDF text extraction + PDF→DOCX conversion services (v3 PDF 上传链路).

两个职责：
1. ``extract_text_from_pdf``：PyMuPDF 抽文本，喂给 LLM 解析。**不做 OCR**。
2. ``convert_pdf_to_docx``：调 LibreOffice headless 把 PDF 转 DOCX，**版式原样
   保留**（字号/行距/页边距/字体/页眉页脚/表格分栏）。

2026-08-31 路线 A：PDF 上传后不再走 "结构化重写" 链路，而是直接用 LibreOffice
保留原版式转换。LLM 解析仍然基于 PyMuPDF 抽出的 raw_text（与版式无关）。
"""
from __future__ import annotations

import asyncio
import os
import shutil
import subprocess
import tempfile

import httpx

from app.core.logging import get_logger
from app.storage.oss import download_bytes

log = get_logger("pdf_parser")

# 复用 docx_service 里 LibreOffice 不支持并发的全局锁；同一进程内串行化
# soffice 调用，避免多个 PDF 同时转 docx 时端口冲突或临时文件互相覆盖。
try:
    from app.services.docx_service import _SOFFICE_LOCK  # type: ignore[attr-defined]
except ImportError:
    # 单独 import 失败兜底（极少见，比如测试环境）
    _SOFFICE_LOCK = asyncio.Lock()


# =============================================================================
# 文本抽取（喂给 LLM）
# =============================================================================


async def extract_text_from_pdf(file_url: str) -> str:
    """Download a PDF from ``file_url`` and return its full text.

    Raises ``RuntimeError`` on download failure; raises ``RuntimeError``
    when the PDF is image-only / encrypted (PyMuPDF returns empty text)
    so the caller can mark the resume as FAILED with a meaningful message.
    """
    # 1. Download PDF bytes
    try:
        async with httpx.AsyncClient(timeout=60.0) as client:
            resp = await client.get(file_url)
            resp.raise_for_status()
        pdf_bytes = resp.content
    except Exception as exc:
        log.exception("pdf_download_failed", url=file_url)
        raise RuntimeError(f"下载 PDF 失败: {exc}") from exc

    if not pdf_bytes:
        raise RuntimeError("PDF 文件内容为空")

    # 2. Extract text via PyMuPDF
    try:
        import fitz  # PyMuPDF
    except ImportError as exc:
        raise RuntimeError(
            "PyMuPDF 未安装，无法解析 PDF（请 pip install PyMuPDF）"
        ) from exc

    text = _extract_text_with_pymupdf(pdf_bytes)
    text = text.strip()
    if not text:
        raise RuntimeError(
            "PDF 未提取到任何文本内容（可能为扫描件、加密 PDF 或纯图片文档，暂不支持）"
        )

    log.info("pdf_extracted", chars=len(text))
    return text


def _extract_text_with_pymupdf(pdf_bytes: bytes) -> str:
    """Run PyMuPDF on raw PDF bytes and return joined paragraph text."""
    import fitz  # PyMuPDF

    doc = fitz.open(stream=pdf_bytes, filetype="pdf")
    try:
        lines: list[str] = []
        for page in doc:
            blocks = page.get_text("blocks") or []
            # 按 y0 排序：PyMuPDF 默认按 block 给出顺序大致是阅读顺序，但保险起见排一下
            blocks_sorted = sorted(blocks, key=lambda b: (round(b[1], 1), b[0]))
            for blk in blocks_sorted:
                text = (blk[4] or "").strip()
                if text:
                    lines.append(text)
        return "\n".join(lines)
    finally:
        doc.close()


# =============================================================================
# PDF → DOCX 转换（保留版式）
# =============================================================================


async def convert_pdf_to_docx(pdf_url: str) -> bytes:
    """LibreOffice headless: PDF → DOCX，版式原样保留。

    输入：OSS 上的 PDF URL。
    输出：转换后的 .docx bytes（可由 python-docx / 现有渲染管线直接消费）。

    与 docx_to_pdf（docx_service.py）互为反方向。共享 ``_SOFFICE_LOCK``
    串行化 LibreOffice 调用 —— LibreOffice 不支持多进程并发转换，
    同一时刻只能跑一个 soffice。

    Raises:
        RuntimeError: 下载失败 / soffice 缺失 / 转换失败 / 未生成 docx。
    """
    # 1. 下载 PDF
    pdf_bytes = await download_bytes(pdf_url)
    if not pdf_bytes:
        raise RuntimeError("PDF 文件内容为空")

    # 2. 串行调 LibreOffice
    async with _SOFFICE_LOCK:
        return await asyncio.to_thread(_pdf_to_docx_blocking, pdf_bytes)


def _find_soffice() -> str:
    """Locate the LibreOffice executable across common install paths.

    与 docx_service._find_soffice 同源（避免重复实现），独立函数以便
    pdf_parser_service 单独测试时不被 docx_service 副作用干扰。
    """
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
    raise RuntimeError(
        "未找到 LibreOffice (soffice)，PDF 转 Word 功能不可用；"
        "请安装 LibreOffice 后重启服务"
    )


def _pdf_to_docx_blocking(pdf_bytes: bytes) -> bytes:
    """阻塞的 PDF→DOCX 转换。须在 worker thread + ``_SOFFICE_LOCK`` 下调用。

    与 docx_service._docx_to_pdf_blocking 对称实现，仅方向相反。

    Windows 兼容说明：直接 subprocess.run([soffice_exe, ...]) 在某些环境下会
    抛 "Could not find platform independent libraries <prefix>" —— URE bootstrap
    无法从 argv[0] 推断 prefix。修复：
      1. cwd 设到 LibreOffice 的 program 目录（URE 期望 argv[0] 与 prefix 同级）
      2. PATH 加上 program 目录（让 soffice 子进程能找到 fundamental.ini 等资源）
      3. 显式注入 URE_BOOTSTRAP（vnd.sun.star.pathname:...fundamental.ini），
         确保 bootstrap 路径正确
    """
    soffice = _find_soffice()
    soffice_dir = os.path.dirname(soffice)
    with tempfile.TemporaryDirectory(prefix="pdf_docx_") as tmp:
        pdf_path = os.path.join(tmp, "input.pdf")
        docx_path = os.path.join(tmp, "input.docx")
        with open(pdf_path, "wb") as f:
            f.write(pdf_bytes)

        cmd = [
            soffice,
            "--headless",
            "--nologo",
            "--norestore",
            "--nofirststartwizard",
            "--convert-to",
            "docx",
            "--outdir",
            tmp,
            pdf_path,
        ]

        # 构造子进程环境：cwd=program 目录 + PATH 加 program 目录 +
        # URE_BOOTSTRAP 指向 fundamental.ini
        env = os.environ.copy()
        env["PATH"] = soffice_dir + os.pathsep + env.get("PATH", "")
        bootstrap_ini = os.path.join(soffice_dir, "fundamental.ini")
        if os.path.exists(bootstrap_ini):
            env["URE_BOOTSTRAP"] = (
                f"vnd.sun.star.pathname:{os.path.normpath(bootstrap_ini)}"
            )

        log.info(
            "libreoffice_pdf_to_docx_start",
            bytes=len(pdf_bytes),
            soffice_dir=soffice_dir,
            ure_bootstrap=env.get("URE_BOOTSTRAP"),
        )
        try:
            proc = subprocess.run(
                cmd,
                capture_output=True,
                timeout=180,
                cwd=soffice_dir,
                env=env,
            )
        except subprocess.TimeoutExpired as e:
            raise RuntimeError(
                f"LibreOffice PDF→DOCX 超时（>180s），PDF 可能过大或版式复杂"
            ) from e
        except FileNotFoundError as e:
            raise RuntimeError(
                f"找不到 LibreOffice 可执行文件: {soffice}"
            ) from e
        if proc.returncode != 0:
            err = proc.stderr.decode(errors="replace") or proc.stdout.decode(errors="replace")
            raise RuntimeError(
                f"LibreOffice PDF→DOCX 失败 (rc={proc.returncode}): {err[:500]}"
            )
        if not os.path.exists(docx_path):
            raise RuntimeError(
                f"LibreOffice 未生成 DOCX 文件（输出目录 {tmp}）"
            )
        with open(docx_path, "rb") as f:
            docx_bytes = f.read()
        log.info("libreoffice_pdf_to_docx_done", bytes=len(docx_bytes))
        return docx_bytes


__all__ = ["extract_text_from_pdf"]
# 2026-08-31: convert_pdf_to_docx 是路线 A（LibreOffice PDF→DOCX 版式还原）
# 的入口，Windows 上 URE bootstrap 不可靠。现重建链路改用 docx_builder 模板
# + 密度自适应（见 pdf_to_docx_service.rebuild_docx_from_pdf_resume），
# convert_pdf_to_docx 已不再被调用，但仍保留实现以便后续若 LibreOffice
# 部署正常可作为 fallback 恢复。
