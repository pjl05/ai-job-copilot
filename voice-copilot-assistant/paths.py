"""路径管理：兼容开发环境与 PyInstaller 打包后的环境。

- app_dir():       应用目录（exe 同目录 / 项目根）
- user_data_dir(): 用户配置、日志、模型和更新缓存的可写目录
- resource_dir():  只读程序资源目录（打包后为 _internal）
"""

import os
import sys
from pathlib import Path


def is_frozen() -> bool:
    """是否运行在 PyInstaller 打包后的环境中。"""
    return getattr(sys, 'frozen', False)


def app_dir() -> Path:
    """应用可写目录：打包后为 exe 所在文件夹，开发时为项目根目录。"""
    if is_frozen():
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parent


def resource_dir() -> Path:
    """只读资源目录：打包后为 sys._MEIPASS（onedir 即 _internal）。"""
    if is_frozen():
        return Path(sys._MEIPASS)
    return Path(__file__).resolve().parent


def user_data_dir() -> Path:
    """应用持久数据目录；安装升级和卸载程序文件时不会被覆盖。"""
    local_app_data = os.environ.get('LOCALAPPDATA')
    if local_app_data:
        return Path(local_app_data) / 'FaceHelper'
    if sys.platform == 'win32':
        return Path.home() / 'AppData' / 'Local' / 'FaceHelper'
    return Path.home() / '.face-helper'


def config_path() -> Path:
    r"""用户配置文件路径。

    Windows 正式运行时保存到 %LOCALAPPDATA%\FaceHelper\config.json，避免把
    API Key 写到程序安装目录。非 Windows 开发环境使用 ~/.face-helper。
    """
    return user_data_dir() / 'config.json'


def log_path() -> Path:
    return user_data_dir() / 'logs' / 'app.log'


def updates_dir() -> Path:
    return user_data_dir() / 'updates'


def model_storage_dir(model_name: str) -> Path:
    """正式安装使用的外置模型目录。"""
    return user_data_dir() / 'models' / model_name


def model_dir(model_name: str) -> Path:
    """返回模型目录；开发环境允许回退到项目内 models。"""
    installed = model_storage_dir(model_name)
    if (installed / 'model.bin').exists():
        return installed

    if not is_frozen():
        development = resource_dir() / 'models' / model_name
        if (development / 'model.bin').exists():
            return development

    return installed
