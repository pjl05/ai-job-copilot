# -*- mode: python ; coding: utf-8 -*-
"""PyInstaller 打包配置：onedir 文件夹模式，模型由客户端从 OSS 下载。

构建：powershell.exe -NoProfile -ExecutionPolicy Bypass -File .\\build.ps1
产物：dist\\face-assistant\\face-assistant.exe
"""

from PyInstaller.utils.hooks import collect_all

from pathlib import Path

datas = []
binaries = []
hiddenimports = ['webrtcvad', 'pyaudiowpatch']

# 完整收集含二进制/数据文件的第三方包
for pkg in ['pyaudiowpatch', 'faster_whisper', 'ctranslate2', 'tokenizers']:
    try:
        d, b, h = collect_all(pkg)
        datas += d
        binaries += b
        hiddenimports += h
    except Exception:
        pass

a = Analysis(
    ['main.py'],
    pathex=[],
    binaries=binaries,
    datas=datas,
    hiddenimports=hiddenimports,
    # Local hook fixes the distribution-name mismatch between the importable
    # `webrtcvad` module and the installed `webrtcvad-wheels` package.
    hookspath=['hooks'],
    hooksconfig={},
    runtime_hooks=[],
    excludes=['tkinter', 'matplotlib', 'PIL', 'pandas', 'sounddevice'],
    noarchive=False,
)

pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name='face-assistant',
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    console=False,          # 无黑色控制台窗口
    disable_windowed_traceback=False,
    version=(
        'build_metadata/version_info.txt'
        if Path('build_metadata/version_info.txt').exists()
        else None
    ),
)

coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=False,
    upx_exclude=[],
    name='face-assistant',
)
