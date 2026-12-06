"""本地 Whisper ASR 模型（faster-whisper-small）一键下载脚本。

默认使用国内镜像（hf-mirror.com），失败时自动回退至 HuggingFace 官方源；
纯 Python 标准库实现，无需额外安装第三方依赖。

用法：
    python download_model.py
    python download_model.py --source huggingface
    python download_model.py --force
"""

from __future__ import annotations

import argparse
import sys
import urllib.error
import urllib.request
from pathlib import Path

MODEL_REPO = 'Systran/faster-whisper-small'
MODEL_FILES = (
    'config.json',
    'tokenizer.json',
    'vocabulary.txt',
    'model.bin',
)

SOURCE_BASES = {
    'mirror': f'https://hf-mirror.com/{MODEL_REPO}/resolve/main',
    'huggingface': f'https://huggingface.co/{MODEL_REPO}/resolve/main',
}


def default_model_dir() -> Path:
    return Path(__file__).resolve().parent / 'models' / 'small'


def _build_urls(filename: str, source: str) -> list[tuple[str, str]]:
    if source == 'auto':
        return [
            ('hf-mirror', f"{SOURCE_BASES['mirror']}/{filename}"),
            ('huggingface', f"{SOURCE_BASES['huggingface']}/{filename}"),
        ]
    if source in SOURCE_BASES:
        return [(source, f'{SOURCE_BASES[source]}/{filename}')]
    raise ValueError(f'不支持的下载源: {source}')


def _download_single_file(
    url: str,
    dest_path: Path,
    *,
    timeout: int = 30,
    chunk_size: int = 1024 * 256,
    opener=urllib.request.urlopen,
) -> int:
    part_path = dest_path.with_name(dest_path.name + '.part')
    part_path.unlink(missing_ok=True)
    req = urllib.request.Request(
        url,
        headers={'User-Agent': 'ai-job-copilot-model-downloader/1.0'},
    )
    downloaded = 0
    try:
        with opener(req, timeout=timeout) as resp, open(part_path, 'wb') as out:
            header_len = resp.headers.get('Content-Length')
            total = int(header_len) if header_len and header_len.isdigit() else 0
            while True:
                chunk = resp.read(chunk_size)
                if not chunk:
                    break
                out.write(chunk)
                downloaded += len(chunk)
                if total > 0:
                    pct = min(100.0, downloaded * 100.0 / total)
                    mb_done = downloaded / (1024 * 1024)
                    mb_total = total / (1024 * 1024)
                    print(
                        f'\r    {dest_path.name}: {pct:5.1f}% ({mb_done:.1f} / {mb_total:.1f} MB)',
                        end='',
                        flush=True,
                    )
                else:
                    mb_done = downloaded / (1024 * 1024)
                    print(
                        f'\r    {dest_path.name}: {mb_done:.1f} MB',
                        end='',
                        flush=True,
                    )
        if total > 0 and downloaded != total:
            raise RuntimeError(
                f'{dest_path.name} 下载不完整（已接收 {downloaded} / 预期 {total} 字节）'
            )
        if downloaded <= 0:
            raise RuntimeError(f'{dest_path.name} 下载为空文件')
        part_path.replace(dest_path)
        print()
        return downloaded
    except Exception:
        part_path.unlink(missing_ok=True)
        print()
        raise


def download_small_model(
    dest_dir: Path | None = None,
    *,
    source: str = 'auto',
    force: bool = False,
    timeout: int = 30,
    opener=urllib.request.urlopen,
) -> Path:
    """下载 faster-whisper-small 全部所需文件到目标目录。"""
    target_dir = Path(dest_dir) if dest_dir is not None else default_model_dir()
    target_dir.mkdir(parents=True, exist_ok=True)

    print(f'[ASR 模型下载] 仓库: {MODEL_REPO}')
    print(f'[ASR 模型下载] 目标目录: {target_dir}')

    for filename in MODEL_FILES:
        dest_path = target_dir / filename
        if not force and dest_path.is_file() and dest_path.stat().st_size > 0:
            size_mb = dest_path.stat().st_size / (1024 * 1024)
            print(f'[跳过] {filename} 已存在 ({size_mb:.2f} MB)')
            continue

        candidates = _build_urls(filename, source)
        last_error: Exception | None = None
        for label, url in candidates:
            print(f'[下载] {filename} <- {label} ({url})')
            try:
                _download_single_file(
                    url,
                    dest_path,
                    timeout=timeout,
                    opener=opener,
                )
                last_error = None
                break
            except (urllib.error.URLError, TimeoutError, OSError, RuntimeError) as exc:
                last_error = exc
                print(f'[警告] 从 {label} 下载 {filename} 失败: {exc}')

        if last_error is not None:
            raise RuntimeError(
                f'下载 {filename} 失败: {last_error}。'
                '请检查网络或尝试 --source huggingface / 手动下载模型文件。'
            ) from last_error

    print('[完成] faster-whisper-small 已就绪，现在可以运行 python main.py 启动语音助手。')
    return target_dir


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description='一键下载 voice-copilot-assistant 所需的本地 Whisper small 语音模型',
    )
    parser.add_argument(
        '--source',
        choices=('auto', 'mirror', 'huggingface'),
        default='auto',
        help='下载源：auto（优先国内 hf-mirror，失败回退 huggingface）、mirror 或 huggingface',
    )
    parser.add_argument(
        '--dest',
        type=Path,
        default=None,
        help='模型保存目录（默认为项目根目录下的 models/small）',
    )
    parser.add_argument(
        '--force',
        action='store_true',
        help='强制重新下载并覆盖已有文件',
    )
    parser.add_argument(
        '--timeout',
        type=int,
        default=30,
        help='单次请求超时秒数（默认 30）',
    )
    args = parser.parse_args(argv)
    try:
        download_small_model(
            args.dest,
            source=args.source,
            force=args.force,
            timeout=args.timeout,
        )
        return 0
    except Exception as exc:
        print(f'[错误] {exc}', file=sys.stderr)
        return 1


if __name__ == '__main__':
    raise SystemExit(main())
