"""屏幕中下方的微型监听状态提示。"""

import sys

from PyQt6.QtCore import Qt, QTimer
from PyQt6.QtGui import QColor, QPainter, QRegion
from PyQt6.QtWidgets import QApplication, QWidget

from ui.capture_protection import set_capture_excluded


class StatusDot(QWidget):
    """短暂闪现的 8px 圆点：绿色监听，红色暂停。"""

    SIZE = 8
    BOTTOM_MARGIN = 48
    VISIBLE_MS = 550

    def __init__(self):
        super().__init__()
        self._color = QColor('#22c55e')
        self._hide_timer = QTimer(self)
        self._hide_timer.setSingleShot(True)
        self._hide_timer.timeout.connect(self.hide)

        self.setFixedSize(self.SIZE, self.SIZE)
        self.setWindowFlags(
            Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowStaysOnTopHint
            | Qt.WindowType.Tool
            | Qt.WindowType.NoDropShadowWindowHint
        )
        if sys.platform == 'win32':
            # 使用非分层的椭圆窗口，避免透明 WS_EX_LAYERED 窗口无法设置
            # WDA_EXCLUDEFROMCAPTURE（Windows 错误码 8）。
            self.setAttribute(Qt.WidgetAttribute.WA_OpaquePaintEvent, True)
            self.setMask(QRegion(
                0,
                0,
                self.SIZE,
                self.SIZE,
                QRegion.RegionType.Ellipse,
            ))
        else:
            self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating, True)

    def flash(self, listening: bool):
        self._color = QColor('#22c55e' if listening else '#ef4444')
        screen = QApplication.primaryScreen().availableGeometry()
        x, y = self._bottom_center_position(screen)
        self.move(x, y)
        ok, message = set_capture_excluded(self, True)
        if not ok:
            print(f'[隐私保护] 状态圆点未显示：{message}')
            self.hide()
            return
        self.update()
        self.show()
        self.raise_()
        self._hide_timer.start(self.VISIBLE_MS)

    @classmethod
    def _bottom_center_position(cls, screen) -> tuple[int, int]:
        """在当前可用屏幕区域水平居中，并与底部保留适当距离。"""
        return (
            screen.left() + (screen.width() - cls.SIZE) // 2,
            screen.bottom() - cls.SIZE - cls.BOTTOM_MARGIN + 1,
        )

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(self._color)
        painter.drawEllipse(0, 0, self.SIZE, self.SIZE)
        painter.end()
