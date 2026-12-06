"""Windows 全局快捷键：Ctrl+Space。"""

import ctypes
import sys
from ctypes import wintypes
from typing import Callable

from PyQt6.QtCore import QAbstractNativeEventFilter, QCoreApplication


WM_HOTKEY = 0x0312
MOD_CONTROL = 0x0002
MOD_NOREPEAT = 0x4000
VK_SPACE = 0x20
HOTKEY_ID = 0x4648  # "FH"


class GlobalHotkey(QAbstractNativeEventFilter):
    """使用 Windows RegisterHotKey 注册无需焦点的 Ctrl+Space。"""

    def __init__(self, callback: Callable[[], None]):
        super().__init__()
        self._callback = callback
        self._registered = False

    def register(self) -> bool:
        if sys.platform != 'win32':
            return False

        user32 = ctypes.windll.user32
        self._registered = bool(user32.RegisterHotKey(
            None,
            HOTKEY_ID,
            MOD_CONTROL | MOD_NOREPEAT,
            VK_SPACE,
        ))
        if self._registered:
            QCoreApplication.instance().installNativeEventFilter(self)
        return self._registered

    def unregister(self):
        if not self._registered:
            return
        QCoreApplication.instance().removeNativeEventFilter(self)
        ctypes.windll.user32.UnregisterHotKey(None, HOTKEY_ID)
        self._registered = False

    def nativeEventFilter(self, event_type, message):
        msg = wintypes.MSG.from_address(int(message))
        if msg.message == WM_HOTKEY and msg.wParam == HOTKEY_ID:
            self._callback()
            return True, 0
        return False, 0

