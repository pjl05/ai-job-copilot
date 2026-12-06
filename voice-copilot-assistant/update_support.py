"""应用更新与外置模型下载共用的无界面逻辑。"""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import os
import re
import shutil
import tempfile
import urllib.request
import zipfile
from dataclasses import dataclass
from pathlib import Path, PurePosixPath
from typing import Callable
from urllib.parse import urlparse


MAX_MANIFEST_BYTES = 1024 * 1024
MAX_MODEL_EXPANDED_BYTES = 2 * 1024 * 1024 * 1024
SEMVER_RE = re.compile(
    r'^(0|[1-9]\d*)\.(0|[1-9]\d*)\.(0|[1-9]\d*)'
    r'(?:-([0-9A-Za-z-]+(?:\.[0-9A-Za-z-]+)*))?'
    r'(?:\+[0-9A-Za-z-]+(?:\.[0-9A-Za-z-]+)*)?$'
)


class UpdateError(RuntimeError):
    pass


class DownloadCancelled(UpdateError):
    pass


@dataclass(frozen=True)
class SemVer:
    major: int
    minor: int
    patch: int
    prerelease: tuple[str, ...] = ()

    @classmethod
    def parse(cls, value: str) -> 'SemVer':
        match = SEMVER_RE.fullmatch(str(value).strip())
        if not match:
            raise UpdateError(f'无效的 SemVer 版本号：{value}')
        prerelease = tuple(match.group(4).split('.')) if match.group(4) else ()
        return cls(int(match.group(1)), int(match.group(2)), int(match.group(3)), prerelease)

    def _compare_prerelease(self, other: 'SemVer') -> int:
        if not self.prerelease and not other.prerelease:
            return 0
        if not self.prerelease:
            return 1
        if not other.prerelease:
            return -1
        for left, right in zip(self.prerelease, other.prerelease):
            if left == right:
                continue
            left_number = int(left) if left.isdigit() else None
            right_number = int(right) if right.isdigit() else None
            if left_number is not None and right_number is not None:
                return -1 if left_number < right_number else 1
            if left_number is not None:
                return -1
            if right_number is not None:
                return 1
            return -1 if left < right else 1
        if len(self.prerelease) == len(other.prerelease):
            return 0
        return -1 if len(self.prerelease) < len(other.prerelease) else 1

    def __lt__(self, other: 'SemVer') -> bool:
        left = (self.major, self.minor, self.patch)
        right = (other.major, other.minor, other.patch)
        if left != right:
            return left < right
        return self._compare_prerelease(other) < 0


@dataclass(frozen=True)
class RemoteArtifact:
    url: str
    signature: str
    sha256: str
    size: int
    signed_id: str


@dataclass(frozen=True)
class AppUpdate:
    version: str
    notes: str
    pub_date: str
    artifact: RemoteArtifact


@dataclass(frozen=True)
class ModelRelease:
    model: str
    version: str
    artifact: RemoteArtifact


def _require_https(url: str, label: str) -> str:
    parsed = urlparse(str(url))
    if parsed.scheme != 'https' or not parsed.netloc:
        raise UpdateError(f'{label}必须是 HTTPS 地址：{url}')
    return url


def fetch_json(url: str, timeout: int = 20) -> dict:
    _require_https(url, '清单地址')
    request = urllib.request.Request(
        url,
        headers={
            'Accept': 'application/json',
            'User-Agent': 'FaceAssistant-Updater/1',
            'Cache-Control': 'no-cache',
        },
    )
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            _require_https(response.geturl(), '清单重定向地址')
            length = response.headers.get('Content-Length')
            if length and int(length) > MAX_MANIFEST_BYTES:
                raise UpdateError('更新清单异常：文件过大')
            raw = response.read(MAX_MANIFEST_BYTES + 1)
    except UpdateError:
        raise
    except Exception as exc:
        raise UpdateError(f'无法连接更新服务器：{exc}') from exc
    if len(raw) > MAX_MANIFEST_BYTES:
        raise UpdateError('更新清单异常：文件过大')
    try:
        value = json.loads(raw.decode('utf-8'))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise UpdateError(f'更新清单不是有效 JSON：{exc}') from exc
    if not isinstance(value, dict):
        raise UpdateError('更新清单根节点必须是对象')
    return value


def _parse_artifact(value: object, signed_id: str) -> RemoteArtifact:
    if not isinstance(value, dict):
        raise UpdateError('更新清单缺少平台安装包信息')
    url = _require_https(str(value.get('url', '')).strip(), '下载地址')
    signature = str(value.get('signature', '')).strip()
    sha256 = str(value.get('sha256', '')).strip().lower()
    try:
        size = int(value.get('size', 0))
    except (TypeError, ValueError) as exc:
        raise UpdateError('更新文件大小无效') from exc
    if not signature:
        raise UpdateError('更新清单缺少 Ed25519 签名')
    if not re.fullmatch(r'[0-9a-f]{64}', sha256):
        raise UpdateError('更新清单中的 SHA-256 无效')
    if size <= 0:
        raise UpdateError('更新文件大小必须大于 0')
    return RemoteArtifact(url, signature, sha256, size, signed_id)


def parse_app_manifest(value: dict, platform: str = 'windows-x86_64') -> AppUpdate:
    if value.get('schema') != 1:
        raise UpdateError(f'不支持的应用更新清单版本：{value.get("schema")}')
    version = str(value.get('version', '')).strip()
    SemVer.parse(version)
    platforms = value.get('platforms')
    if not isinstance(platforms, dict):
        raise UpdateError('更新清单缺少 platforms')
    return AppUpdate(
        version=version,
        notes=str(value.get('notes', '')).strip() or '本次更新未提供说明。',
        pub_date=str(value.get('pub_date', '')).strip(),
        artifact=_parse_artifact(
            platforms.get(platform),
            f'app:{version}:{platform}',
        ),
    )


def parse_model_manifest(value: dict, expected_model: str = 'small') -> ModelRelease:
    if value.get('schema') != 1:
        raise UpdateError(f'不支持的模型清单版本：{value.get("schema")}')
    model = str(value.get('model', '')).strip()
    version = str(value.get('version', '')).strip()
    if model != expected_model:
        raise UpdateError(f'模型清单类型不匹配：期望 {expected_model}，实际 {model or "空"}')
    if not re.fullmatch(r'[0-9A-Za-z][0-9A-Za-z._-]{0,63}', version):
        raise UpdateError(f'模型版本号无效：{version}')
    return ModelRelease(
        model,
        version,
        _parse_artifact(value, f'model:{model}:{version}'),
    )


def is_newer_version(remote: str, current: str) -> bool:
    return SemVer.parse(current) < SemVer.parse(remote)


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open('rb') as source:
        for chunk in iter(lambda: source.read(1024 * 1024), b''):
            digest.update(chunk)
    return digest.hexdigest()


def verify_file_signature(
    path: Path,
    signature_b64: str,
    public_key_b64: str,
    signed_id: str,
) -> None:
    if not public_key_b64:
        raise UpdateError('当前构建没有嵌入更新公钥，无法验证下载文件')
    try:
        public_key_raw = base64.b64decode(public_key_b64, validate=True)
        signature = base64.b64decode(signature_b64, validate=True)
        if len(public_key_raw) != 32 or len(signature) != 64:
            raise ValueError('密钥或签名长度不正确')
        from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey
        public_key = Ed25519PublicKey.from_public_bytes(public_key_raw)
        # 签名对象是带协议前缀的 SHA-256 摘要，避免验证数百 MB 的模型或
        # 安装包时把整个文件读入内存。发布脚本使用完全相同的消息格式。
        digest = bytes.fromhex(sha256_file(path))
        identity = signed_id.encode('utf-8')
        message = b'face-assistant-artifact-v1\0' + identity + b'\0' + digest
        public_key.verify(signature, message)
    except UpdateError:
        raise
    except Exception as exc:
        raise UpdateError('下载文件签名验证失败，文件可能被篡改') from exc


def download_artifact(
    artifact: RemoteArtifact,
    destination: Path,
    public_key_b64: str,
    progress: Callable[[int, int], None] | None = None,
    cancelled: Callable[[], bool] | None = None,
    timeout: int = 30,
) -> Path:
    destination.parent.mkdir(parents=True, exist_ok=True)
    partial = destination.with_name(destination.name + '.part')
    try:
        request = urllib.request.Request(
            artifact.url,
            headers={'User-Agent': 'FaceAssistant-Updater/1'},
        )
        with urllib.request.urlopen(request, timeout=timeout) as response, partial.open('wb') as output:
            _require_https(response.geturl(), '下载重定向地址')
            downloaded = 0
            digest = hashlib.sha256()
            while True:
                if cancelled and cancelled():
                    raise DownloadCancelled('下载已取消')
                chunk = response.read(1024 * 1024)
                if not chunk:
                    break
                output.write(chunk)
                digest.update(chunk)
                downloaded += len(chunk)
                if downloaded > artifact.size:
                    raise UpdateError('下载文件超过清单声明的大小')
                if progress:
                    progress(downloaded, artifact.size)
            output.flush()
            os.fsync(output.fileno())
        if downloaded != artifact.size:
            raise UpdateError(
                f'下载文件大小不匹配：收到 {downloaded} 字节，期望 {artifact.size} 字节'
            )
        if not hmac.compare_digest(digest.hexdigest(), artifact.sha256):
            raise UpdateError('下载文件 SHA-256 校验失败')
        verify_file_signature(
            partial,
            artifact.signature,
            public_key_b64,
            artifact.signed_id,
        )
        partial.replace(destination)
        return destination
    except (UpdateError, DownloadCancelled):
        partial.unlink(missing_ok=True)
        raise
    except Exception as exc:
        partial.unlink(missing_ok=True)
        raise UpdateError(f'文件下载失败：{exc}') from exc


def _safe_zip_member(member: zipfile.ZipInfo) -> PurePosixPath:
    normalized = member.filename.replace('\\', '/')
    path = PurePosixPath(normalized)
    if path.is_absolute() or '..' in path.parts or not path.parts:
        raise UpdateError(f'模型压缩包包含不安全路径：{member.filename}')
    if path.parts[0].endswith(':'):
        raise UpdateError(f'模型压缩包包含不安全路径：{member.filename}')
    mode = member.external_attr >> 16
    if mode and (mode & 0o170000) == 0o120000:
        raise UpdateError('模型压缩包不能包含符号链接')
    return path


def install_model_archive(archive: Path, target: Path, model_version: str) -> None:
    target.parent.mkdir(parents=True, exist_ok=True)
    staging = Path(tempfile.mkdtemp(prefix=f'.{target.name}-', dir=target.parent))
    backup = target.with_name(target.name + '.previous')
    try:
        expanded = 0
        with zipfile.ZipFile(archive) as bundle:
            for member in bundle.infolist():
                relative = _safe_zip_member(member)
                expanded += member.file_size
                if expanded > MAX_MODEL_EXPANDED_BYTES:
                    raise UpdateError('模型解压后体积异常，已停止安装')
                destination = staging.joinpath(*relative.parts)
                if member.is_dir():
                    destination.mkdir(parents=True, exist_ok=True)
                    continue
                destination.parent.mkdir(parents=True, exist_ok=True)
                with bundle.open(member) as source, destination.open('wb') as output:
                    shutil.copyfileobj(source, output, length=1024 * 1024)

        source_root = staging
        if not (source_root / 'model.bin').is_file():
            children = [item for item in staging.iterdir() if item.is_dir()]
            files = [item for item in staging.iterdir() if item.is_file()]
            if len(children) == 1 and not files and (children[0] / 'model.bin').is_file():
                source_root = children[0]
            else:
                raise UpdateError('模型压缩包缺少 model.bin 或目录结构不正确')

        (source_root / '.model-version').write_text(model_version + '\n', encoding='utf-8')
        if backup.exists():
            shutil.rmtree(backup)
        if target.exists():
            target.replace(backup)
        source_root.replace(target)
        if backup.exists():
            shutil.rmtree(backup)
    except Exception:
        if not target.exists() and backup.exists():
            backup.replace(target)
        raise
    finally:
        if staging.exists():
            shutil.rmtree(staging, ignore_errors=True)
