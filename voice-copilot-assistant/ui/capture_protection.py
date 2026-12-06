"""Windows 窗口捕获排除。

在支持的 Windows 版本上，WDA_EXCLUDEFROMCAPTURE 让窗口继续显示在
本机显示器上，但从使用受支持系统捕获 API 的截图、录屏和屏幕共享中排除。
"""

from __future__ import annotations

import ctypes
import sys
from ctypes import wintypes


WDA_NONE = 0x00000000
WDA_EXCLUDEFROMCAPTURE = 0x00000011
MIN_EXCLUDE_FROM_CAPTURE_BUILD = 19041  # Windows 10 version 2004


def set_capture_excluded(widget, excluded: bool = True) -> tuple[bool, str]:
    """设置并验证 QWidget 的捕获排除状态。

    非 Windows 平台跳过该功能并返回成功，以保持开发环境的原有显示行为。
    Windows 上任何不支持、调用失败或回读不一致都会返回失败；调用方应采用
    fail-closed 行为，不再显示可能被共享出去的窗口。
    """

    if sys.platform != 'win32':
        return True, '当前平台不是 Windows，已跳过捕获排除'

    try:
        windows_version = sys.getwindowsversion()
        # platform_version 来自 RtlGetVersion，不受应用清单的兼容版本影响。
        platform_version = getattr(windows_version, 'platform_version', ())
        build = (
            int(platform_version[2])
            if len(platform_version) >= 3
            else int(windows_version.build)
        )
    except Exception as exc:
        return False, f'无法读取 Windows 版本: {exc}'

    if build < MIN_EXCLUDE_FROM_CAPTURE_BUILD:
        return False, (
            f'Windows Build {build} 不支持 WDA_EXCLUDEFROMCAPTURE；'
            f'需要 Build {MIN_EXCLUDE_FROM_CAPTURE_BUILD} 或更高版本'
        )

    try:
        hwnd_value = int(widget.winId())
    except Exception as exc:
        return False, f'无法获取窗口句柄: {exc}'

    if not hwnd_value:
        return False, '无法获取窗口句柄'

    try:
        user32 = ctypes.WinDLL('user32', use_last_error=True)

        set_affinity = user32.SetWindowDisplayAffinity
        set_affinity.argtypes = [wintypes.HWND, wintypes.DWORD]
        set_affinity.restype = wintypes.BOOL

        get_affinity = user32.GetWindowDisplayAffinity
        get_affinity.argtypes = [
            wintypes.HWND,
            ctypes.POINTER(wintypes.DWORD),
        ]
        get_affinity.restype = wintypes.BOOL

        requested = WDA_EXCLUDEFROMCAPTURE if excluded else WDA_NONE
        hwnd = wintypes.HWND(hwnd_value)

        ctypes.set_last_error(0)
        if not set_affinity(hwnd, requested):
            error_code = ctypes.get_last_error()
            detail = ''
            if error_code == 8:
                detail = '；该错误通常表示当前窗口类型不受支持，并非内存不足'
            return False, (
                'SetWindowDisplayAffinity 调用失败'
                f'（Windows 错误码 {error_code}{detail}）'
            )

        actual = wintypes.DWORD()
        ctypes.set_last_error(0)
        if not get_affinity(hwnd, ctypes.byref(actual)):
            error_code = ctypes.get_last_error()
            return False, (
                'GetWindowDisplayAffinity 验证失败'
                f'（Windows 错误码 {error_code}）'
            )

        if actual.value != requested:
            return False, (
                '捕获排除回读不一致：'
                f'期望 0x{requested:X}，实际 0x{actual.value:X}'
            )

        return True, '捕获排除已启用' if excluded else '捕获排除已关闭'
    except Exception as exc:
        return False, f'配置捕获排除时发生异常: {exc}'
