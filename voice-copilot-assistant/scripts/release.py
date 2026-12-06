#!/usr/bin/env python3
"""face-assistant 构建、签名和 OSS 发布辅助工具。"""

from __future__ import annotations

import argparse
import base64
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import zipfile
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import quote, urlparse


PROJECT_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT_ROOT))

from version import APP_VERSION  # noqa: E402


DEFAULT_OSS_DESTINATION = os.environ.get(
    'OSS_DESTINATION',
    'oss://your-bucket/face-assistant',
)
DEFAULT_PUBLIC_BASE_URL = os.environ.get(
    'OSS_PUBLIC_BASE_URL',
    'https://oss.example.com/face-assistant',
)
DEFAULT_MANIFEST_URL = os.environ.get(
    'UPDATE_MANIFEST_URL',
    DEFAULT_PUBLIC_BASE_URL + '/latest.json',
)
DEFAULT_MODEL_MANIFEST_URL = os.environ.get(
    'MODEL_MANIFEST_URL',
    DEFAULT_PUBLIC_BASE_URL + '/models/small-1.json',
)
SIGNING_CONTEXT = b'face-assistant-artifact-v1\0'
VERSION_RE = re.compile(
    r'^(0|[1-9]\d*)\.(0|[1-9]\d*)\.(0|[1-9]\d*)'
    r'(?:-[0-9A-Za-z.-]+)?(?:\+[0-9A-Za-z.-]+)?$'
)


def fail(message: str) -> None:
    raise SystemExit(f'错误：{message}')


def require_https(value: str, label: str) -> str:
    parsed = urlparse(value)
    if parsed.scheme != 'https' or not parsed.netloc:
        fail(f'{label}必须是 HTTPS 地址：{value}')
    return value.rstrip('/')


def password_bytes(required: bool = False) -> bytes | None:
    value = os.environ.get('FACE_ASSISTANT_SIGNING_PRIVATE_KEY_PASSWORD', '')
    if required and not value:
        fail('请先设置 FACE_ASSISTANT_SIGNING_PRIVATE_KEY_PASSWORD 环境变量。')
    return value.encode('utf-8') if value else None


def load_public_key(path: Path):
    try:
        from cryptography.hazmat.primitives import serialization
        return serialization.load_pem_public_key(path.read_bytes())
    except Exception as exc:
        fail(f'无法读取更新公钥 {path}：{exc}')


def load_private_key(path: Path):
    try:
        from cryptography.hazmat.primitives import serialization
        return serialization.load_pem_private_key(
            path.read_bytes(),
            password=password_bytes(),
        )
    except Exception as exc:
        fail(f'无法读取更新私钥 {path}，请检查文件和密码：{exc}')


def public_key_raw_b64(path: Path) -> str:
    from cryptography.hazmat.primitives import serialization
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey

    key = load_public_key(path)
    if not isinstance(key, Ed25519PublicKey):
        fail(f'公钥不是 Ed25519：{path}')
    raw = key.public_bytes(
        encoding=serialization.Encoding.Raw,
        format=serialization.PublicFormat.Raw,
    )
    return base64.b64encode(raw).decode('ascii')


def validate_version() -> tuple[int, int, int]:
    match = VERSION_RE.fullmatch(APP_VERSION)
    if not match:
        fail(f'version.py 中的 APP_VERSION 不是有效 SemVer：{APP_VERSION}')
    return int(match.group(1)), int(match.group(2)), int(match.group(3))


def sha256_path(path: Path) -> tuple[str, bytes]:
    digest = hashlib.sha256()
    with path.open('rb') as source:
        for chunk in iter(lambda: source.read(4 * 1024 * 1024), b''):
            digest.update(chunk)
    return digest.hexdigest(), digest.digest()


def sign_file(
    input_path: Path,
    private_key_path: Path,
    signature_path: Path,
    artifact_id: str,
) -> str:
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

    key = load_private_key(private_key_path)
    if not isinstance(key, Ed25519PrivateKey):
        fail(f'私钥不是 Ed25519：{private_key_path}')
    _, digest = sha256_path(input_path)
    signature_message = SIGNING_CONTEXT + artifact_id.encode('utf-8') + b'\0' + digest
    signature = base64.b64encode(key.sign(signature_message)).decode('ascii')
    signature_path.parent.mkdir(parents=True, exist_ok=True)
    signature_path.write_text(signature + '\n', encoding='utf-8')
    return signature


def command_generate_keys(args) -> None:
    from cryptography.hazmat.primitives import serialization
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

    private_path = Path(args.private_key).expanduser().resolve()
    public_path = Path(args.public_key).expanduser().resolve()
    if private_path.exists() or public_path.exists():
        fail('目标密钥文件已经存在。为防止覆盖有效密钥，请先选择新的路径。')
    password = password_bytes(required=True)
    key = Ed25519PrivateKey.generate()
    private_path.parent.mkdir(parents=True, exist_ok=True)
    public_path.parent.mkdir(parents=True, exist_ok=True)
    private_path.write_bytes(key.private_bytes(
        encoding=serialization.Encoding.PEM,
        format=serialization.PrivateFormat.PKCS8,
        encryption_algorithm=serialization.BestAvailableEncryption(password),
    ))
    public_path.write_bytes(key.public_key().public_bytes(
        encoding=serialization.Encoding.PEM,
        format=serialization.PublicFormat.SubjectPublicKeyInfo,
    ))
    print(f'私钥已生成：{private_path}')
    print(f'公钥已生成：{public_path}')
    print('请立即备份私钥和密码；不要把私钥提交到 Git。')


def command_prepare_build(args) -> None:
    validate_version()
    if not re.fullmatch(r'[0-9A-Za-z][0-9A-Za-z._-]{0,63}', args.model_version):
        fail(f'模型版本号无效：{args.model_version}')
    public_key = Path(args.public_key).expanduser().resolve()
    if not public_key.is_file():
        fail(f'更新公钥不存在：{public_key}')
    manifest_url = require_https(args.manifest_url, '应用更新清单地址')
    if args.model_manifest_url:
        model_manifest_url = require_https(args.model_manifest_url, '模型清单地址')
    else:
        update_base = manifest_url.rsplit('/', 1)[0]
        model_manifest_url = require_https(
            public_url(update_base, 'models', f'{args.model_version}.json'),
            '模型清单地址',
        )
    generated = PROJECT_ROOT / 'generated_release_config.py'
    generated.write_text(
        '# 此文件由 build-update.ps1 临时生成，请勿提交。\n'
        f'UPDATE_MANIFEST_URL = {manifest_url!r}\n'
        f'MODEL_MANIFEST_URL = {model_manifest_url!r}\n'
        f'REQUIRED_MODEL_VERSION = {args.model_version!r}\n'
        f'UPDATE_PUBLIC_KEY = {public_key_raw_b64(public_key)!r}\n',
        encoding='utf-8',
    )
    print(f'已生成正式发布配置：{generated}')


def command_write_version_info(_args) -> None:
    major, minor, patch = validate_version()
    output = PROJECT_ROOT / 'build_metadata' / 'version_info.txt'
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(
        f"""# UTF-8
VSVersionInfo(
  ffi=FixedFileInfo(
    filevers=({major}, {minor}, {patch}, 0),
    prodvers=({major}, {minor}, {patch}, 0),
    mask=0x3f,
    flags=0x0,
    OS=0x40004,
    fileType=0x1,
    subtype=0x0,
    date=(0, 0)
  ),
  kids=[
    StringFileInfo([
      StringTable('080404B0', [
        StringStruct('CompanyName', 'FaceHelper'),
        StringStruct('FileDescription', 'face-assistant'),
        StringStruct('FileVersion', '{APP_VERSION}'),
        StringStruct('InternalName', 'face-assistant'),
        StringStruct('OriginalFilename', 'face-assistant.exe'),
        StringStruct('ProductName', 'face-assistant'),
        StringStruct('ProductVersion', '{APP_VERSION}')
      ])
    ]),
    VarFileInfo([VarStruct('Translation', [2052, 1200])])
  ]
)
""",
        encoding='utf-8',
    )
    print(f'已生成 EXE 版本信息：{output}')


def command_sign(args) -> None:
    input_path = Path(args.input).resolve()
    private_key = Path(args.private_key).expanduser().resolve()
    signature_path = Path(args.signature or f'{input_path}.sig').resolve()
    if not input_path.is_file():
        fail(f'待签名文件不存在：{input_path}')
    signature = sign_file(input_path, private_key, signature_path, args.artifact_id)
    sha256, _ = sha256_path(input_path)
    print(f'签名文件：{signature_path}')
    print(f'SHA-256：{sha256}')
    print(f'签名：{signature}')


def public_url(base: str, *parts: str) -> str:
    return base.rstrip('/') + '/' + '/'.join(quote(part, safe='') for part in parts)


def run_ossutil(local_path: Path, remote_path: str) -> None:
    command = shutil.which('ossutil.exe') or shutil.which('ossutil')
    if not command:
        fail('没有找到 ossutil。请先安装并执行 ossutil config。')
    print(f'上传 {local_path} -> {remote_path}')
    result = subprocess.run([command, 'cp', str(local_path), remote_path, '-f'])
    if result.returncode != 0:
        fail(f'ossutil 上传失败，退出码 {result.returncode}')


def command_publish(args) -> None:
    validate_version()
    base = require_https(args.public_base_url, 'OSS 公网地址')
    destination = args.oss_destination.rstrip('/')
    installer = (
        PROJECT_ROOT / 'dist' / 'installer' /
        f'FaceAssistant_{APP_VERSION}_x64-setup.exe'
    )
    signature_path = Path(str(installer) + '.sig')
    if not installer.is_file():
        fail(f'没有找到当前版本安装包：{installer}\n请先运行 build-update.ps1。')
    if not signature_path.is_file():
        fail(f'没有找到安装包签名：{signature_path}')
    signature = signature_path.read_text(encoding='utf-8').strip()
    try:
        if len(base64.b64decode(signature, validate=True)) != 64:
            raise ValueError
    except Exception:
        fail(f'签名文件内容无效：{signature_path}')
    sha256, _ = sha256_path(installer)
    manifest = {
        'schema': 1,
        'version': APP_VERSION,
        'notes': args.notes,
        'pub_date': datetime.now(timezone.utc).isoformat().replace('+00:00', 'Z'),
        'platforms': {
            'windows-x86_64': {
                'url': public_url(base, APP_VERSION, installer.name),
                'signature': signature,
                'sha256': sha256,
                'size': installer.stat().st_size,
            }
        },
    }
    output = PROJECT_ROOT / 'dist' / 'update' / 'latest.json'
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    print(f'已生成：{output}')
    if args.dry_run:
        print('dry-run：未上传 OSS。')
        return
    version_destination = f'{destination}/{APP_VERSION}'
    run_ossutil(installer, f'{version_destination}/{installer.name}')
    run_ossutil(signature_path, f'{version_destination}/{signature_path.name}')
    # 清单永远最后上传，避免客户端看到尚未完整发布的新版本。
    run_ossutil(output, f'{destination}/latest.json')
    print(f'发布完成：{public_url(base, "latest.json")}')


def zip_model(source: Path, destination: Path) -> None:
    if not (source / 'model.bin').is_file():
        fail(f'模型目录缺少 model.bin：{source}')
    destination.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(
        destination,
        'w',
        compression=zipfile.ZIP_DEFLATED,
        compresslevel=6,
        allowZip64=True,
    ) as bundle:
        for path in sorted(source.rglob('*')):
            if path.is_file():
                bundle.write(path, path.relative_to(source).as_posix())


def command_publish_model(args) -> None:
    if not re.fullmatch(r'[0-9A-Za-z][0-9A-Za-z._-]{0,63}', args.model_version):
        fail(f'模型版本号无效：{args.model_version}')
    source = Path(args.model_dir).resolve()
    private_key = Path(args.private_key).expanduser().resolve()
    base = require_https(args.public_base_url, 'OSS 公网地址')
    destination = args.oss_destination.rstrip('/')
    release_dir = PROJECT_ROOT / 'dist' / 'model-release'
    archive = release_dir / f'{args.model_version}.zip'
    print(f'正在压缩模型：{source}')
    zip_model(source, archive)
    signature_path = Path(str(archive) + '.sig')
    signature = sign_file(
        archive,
        private_key,
        signature_path,
        f'model:{args.model}:{args.model_version}',
    )
    sha256, _ = sha256_path(archive)
    manifest = {
        'schema': 1,
        'model': args.model,
        'version': args.model_version,
        'url': public_url(base, 'models', args.model_version, archive.name),
        'signature': signature,
        'sha256': sha256,
        'size': archive.stat().st_size,
    }
    manifest_path = release_dir / f'model-{args.model_version}.json'
    manifest_path.write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2) + '\n',
        encoding='utf-8',
    )
    print(f'已生成模型清单：{manifest_path}')
    if args.dry_run:
        print('dry-run：未上传 OSS。')
        return
    remote_dir = f'{destination}/models/{args.model_version}'
    run_ossutil(archive, f'{remote_dir}/{archive.name}')
    run_ossutil(signature_path, f'{remote_dir}/{signature_path.name}')
    # 版本清单永久保留，确保旧应用以后重新安装时仍能取得其要求的模型。
    run_ossutil(manifest_path, f'{destination}/models/{args.model_version}.json')
    run_ossutil(manifest_path, f'{destination}/models/latest.json')
    print(f'模型发布完成：{public_url(base, "models", "latest.json")}')


def create_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest='command', required=True)

    generate = commands.add_parser('generate-keys', help='生成独立的 Ed25519 更新密钥')
    generate.add_argument('--private-key', required=True)
    generate.add_argument('--public-key', required=True)
    generate.set_defaults(handler=command_generate_keys)

    prepare = commands.add_parser('prepare-build', help='生成带公钥的正式构建配置')
    prepare.add_argument('--public-key', required=True)
    prepare.add_argument('--manifest-url', default=DEFAULT_MANIFEST_URL)
    prepare.add_argument('--model-manifest-url', default='')
    prepare.add_argument('--model-version', default='small-1')
    prepare.set_defaults(handler=command_prepare_build)

    version_info = commands.add_parser('write-version-info', help='生成 Windows EXE 版本资源')
    version_info.set_defaults(handler=command_write_version_info)

    sign = commands.add_parser('sign', help='签名安装包或模型压缩包')
    sign.add_argument('--input', required=True)
    sign.add_argument('--private-key', required=True)
    sign.add_argument('--signature')
    sign.add_argument('--artifact-id', required=True)
    sign.set_defaults(handler=command_sign)

    publish = commands.add_parser('publish', help='生成应用清单并上传 OSS')
    publish.add_argument('--notes', default='修复问题并改进使用体验。')
    publish.add_argument('--oss-destination', default=DEFAULT_OSS_DESTINATION)
    publish.add_argument('--public-base-url', default=DEFAULT_PUBLIC_BASE_URL)
    publish.add_argument('--dry-run', action='store_true')
    publish.set_defaults(handler=command_publish)

    model = commands.add_parser('publish-model', help='压缩、签名并上传模型')
    model.add_argument('--model-dir', default=str(PROJECT_ROOT / 'models' / 'small'))
    model.add_argument('--model', default='small')
    model.add_argument('--model-version', required=True)
    model.add_argument('--private-key', required=True)
    model.add_argument('--oss-destination', default=DEFAULT_OSS_DESTINATION)
    model.add_argument('--public-base-url', default=DEFAULT_PUBLIC_BASE_URL)
    model.add_argument('--dry-run', action='store_true')
    model.set_defaults(handler=command_publish_model)
    return parser


def main() -> None:
    args = create_parser().parse_args()
    args.handler(args)


if __name__ == '__main__':
    main()
