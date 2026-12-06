"""公开发布配置。

正式构建时 build-update.ps1 会临时生成 generated_release_config.py，嵌入
实际的更新公钥和清单地址。普通源码运行不会携带公钥，因此自动更新和 OSS
模型下载会保持禁用，开发者仍可使用项目根目录中的 models/small。
"""

import os

DEFAULT_UPDATE_MANIFEST_URL = 'https://oss.example.com/face-assistant/latest.json'
DEFAULT_MODEL_MANIFEST_URL = 'https://oss.example.com/face-assistant/models/small-1.json'

try:
    from generated_release_config import (  # type: ignore
        MODEL_MANIFEST_URL,
        REQUIRED_MODEL_VERSION,
        UPDATE_MANIFEST_URL,
        UPDATE_PUBLIC_KEY,
    )
except ImportError:
    UPDATE_MANIFEST_URL = os.environ.get(
        'UPDATE_MANIFEST_URL',
        DEFAULT_UPDATE_MANIFEST_URL,
    )
    MODEL_MANIFEST_URL = os.environ.get(
        'MODEL_MANIFEST_URL',
        DEFAULT_MODEL_MANIFEST_URL,
    )
    UPDATE_PUBLIC_KEY = ''
    REQUIRED_MODEL_VERSION = 'small-1'
