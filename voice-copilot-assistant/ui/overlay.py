"""置顶回答层：Windows 使用可排除捕获的文字形状窗口，其他平台保持透明。

所有显示参数实时读取 config.overlay，设置面板改动后立即生效（热更新）。
"""

import sys

from PyQt6.QtCore import Qt, QTimer, QPropertyAnimation, QEasingCurve, pyqtSignal, QPointF
from PyQt6.QtGui import (
    QBitmap,
    QBrush,
    QColor,
    QFont,
    QFontMetrics,
    QPainter,
    QPainterPath,
    QPen,
    QPixmap,
)
from PyQt6.QtWidgets import QWidget, QApplication

from config import config
from ui.capture_protection import set_capture_excluded


class OverlayWindow(QWidget):
    """
    绘制回答文字的置顶窗口。
    - Windows: 非分层窗口裁剪成文字形状，兼顾无色板与捕获排除
    - 其他平台: 全屏透明背景
    - 置顶、鼠标穿透
    - 文字填充 + 可选描边
    """

    PANEL_PADDING_X = 16
    PANEL_PADDING_Y = 10

    # 线程安全信号
    sig_set_text = pyqtSignal(str)
    sig_show_normal = pyqtSignal()
    sig_hide = pyqtSignal()
    sig_capture_protection_failed = pyqtSignal(str)

    def __init__(self):
        super().__init__()
        self._text = ''
        self._fade_anim = None
        self._preview_mode = False  # 预览模式下不自动隐藏
        self._last_capture_error = ''
        self._capture_protected_win_id = None
        self._windows_masked_text = sys.platform == 'win32'
        self._lines: list[str] = ['']
        self._text_frame: QPixmap | None = None

        self._display_timer = QTimer(self)
        self._display_timer.setSingleShot(True)
        self._display_timer.timeout.connect(self._fade_out)

        self._setup_window()
        # 信号
        self.sig_set_text.connect(self._on_set_text)
        self.sig_show_normal.connect(self._on_show_normal)
        self.sig_hide.connect(self._on_hide)

    def _setup_window(self):
        self.setWindowFlags(
            Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowStaysOnTopHint
            | Qt.WindowType.Tool
            | Qt.WindowType.NoDropShadowWindowHint
        )
        if self._windows_masked_text:
            # WA_TranslucentBackground 会在 Windows 上创建 WS_EX_LAYERED 窗口。
            # 部分 Windows 11 版本对此类窗口调用 SetWindowDisplayAffinity
            # 会失败并返回 ERROR_NOT_ENOUGH_MEMORY (8)。这里保持非分层窗口，
            # 再用窗口 mask 只保留文字像素，因此不需要背景色板。
            self.setAttribute(Qt.WidgetAttribute.WA_OpaquePaintEvent, True)
            self.setAttribute(Qt.WidgetAttribute.WA_NoSystemBackground, True)
            self.resize(1, 1)
        else:
            self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
            screen = QApplication.primaryScreen().geometry()
            self.setGeometry(screen)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating, True)

    # ---- 信号槽 ----

    def _on_set_text(self, text: str):
        self._text = text
        self._update_window_geometry()
        self.update()

    def _on_show_normal(self):
        """正常回答显示：退出预览模式，按配置时长自动结束显示。"""
        self._preview_mode = False
        if self._fade_anim is not None:
            self._fade_anim.stop()
            self._fade_anim = None
        self._reset_window_opacity()
        # 流式回答的每个 token 都会触发本方法；窗口已经安全显示时不重复
        # 调用 Win32 API，下次从隐藏状态重新显示时再验证。
        if (
            not self._current_window_is_protected()
            and not self._ensure_capture_protection()
        ):
            self._text = ''
            self.hide()
            return
        self.show()
        self.raise_()
        self._display_timer.start(int(config.overlay['display_duration_ms']))

    def _on_hide(self):
        self._preview_mode = False
        self._display_timer.stop()
        if self._fade_anim is not None:
            self._fade_anim.stop()
            self._fade_anim = None
        self._text = ''
        self._reset_window_opacity()
        self.hide()

    def _fade_out(self):
        if self._windows_masked_text:
            # QWidget.windowOpacity 会重新引入 WS_EX_LAYERED，因此 Windows
            # 文字形状窗口到期后直接隐藏，不执行整窗透明度动画。
            self._on_fade_finished()
            return
        self._fade_anim = QPropertyAnimation(self, b'windowOpacity')
        self._fade_anim.setDuration(int(config.overlay['fade_ms']))
        self._fade_anim.setStartValue(1.0)
        self._fade_anim.setEndValue(0.0)
        self._fade_anim.setEasingCurve(QEasingCurve.Type.OutQuad)
        self._fade_anim.finished.connect(self._on_fade_finished)
        self._fade_anim.start()

    def _on_fade_finished(self):
        self._text = ''
        self._reset_window_opacity()
        self.hide()

    # ---- 外部接口 ----

    def show_text(self, text: str):
        """显示回答文字（正常模式，会自动结束显示）。"""
        self.sig_set_text.emit(text)
        self.sig_show_normal.emit()

    def show_preview(self, text: str):
        """预览模式：设置面板调参时显示，不自动隐藏。"""
        self._preview_mode = True
        self._display_timer.stop()
        self._text = text
        self._update_window_geometry()
        self._reset_window_opacity()
        if not self._ensure_capture_protection():
            self._text = ''
            self.hide()
            return
        self.show()
        self.raise_()
        self.update()

    def refresh_preview(self, text: str):
        """预览内容/样式更新（窗口已显示时调用，避免重启计时器）。"""
        self._preview_mode = True
        self._text = text
        self._update_window_geometry()
        self._reset_window_opacity()
        if (
            not self._current_window_is_protected()
            and not self._ensure_capture_protection()
        ):
            self._text = ''
            self.hide()
            return
        if not self.isVisible():
            self.show()
            self.raise_()
        self.update()

    def end_preview(self):
        """结束预览，隐藏窗口。"""
        self.sig_hide.emit()

    def hide_now(self):
        self.sig_hide.emit()

    def _ensure_capture_protection(self) -> bool:
        """在显示前启用并回读验证 Windows 捕获排除。"""
        ok, message = set_capture_excluded(self, True)
        if ok:
            self._capture_protected_win_id = int(self.winId())
            self._last_capture_error = ''
            return True

        self._capture_protected_win_id = None
        # 同一个错误只通知一次，避免流式回答触发大量托盘消息。
        if message != self._last_capture_error:
            self._last_capture_error = message
            print(f'[隐私保护] 回答窗口未显示：{message}')
            self.sig_capture_protection_failed.emit(message)
        return False

    def _current_window_is_protected(self) -> bool:
        """Qt 重建原生窗口句柄后，强制重新应用捕获排除。"""
        return self._capture_protected_win_id == int(self.winId())

    def _reset_window_opacity(self):
        """Windows 文字窗口禁止使用会创建 WS_EX_LAYERED 的整窗透明度。"""
        if not self._windows_masked_text:
            self.setWindowOpacity(1.0)

    def _font_and_metrics(self) -> tuple[QFont, QFontMetrics]:
        font = QFont('Microsoft YaHei', int(config.overlay['font_size']))
        font.setBold(True)
        return font, QFontMetrics(font)

    def _update_window_geometry(self):
        """把 Windows 文字窗口收紧到内容区域并放到配置的位置。"""
        if not self._windows_masked_text or not self._text:
            return

        screen = QApplication.primaryScreen().geometry()
        _font, fm = self._font_and_metrics()
        max_text_width = self._max_text_width(screen.width())
        self._lines = self._wrap_text(self._text, fm, max_text_width)

        text_width = max(fm.horizontalAdvance(line) for line in self._lines)
        panel_width = min(
            screen.width(),
            max(1, text_width + self.PANEL_PADDING_X * 2),
        )
        panel_height = max(
            1,
            len(self._lines) * fm.height() + self.PANEL_PADDING_Y * 2,
        )

        alignment = config.overlay['alignment']
        side_margin = int(screen.width() * 0.05)
        if alignment == 'left':
            x = screen.left() + side_margin
        elif alignment == 'right':
            x = screen.right() - panel_width - side_margin + 1
        else:
            x = screen.left() + (screen.width() - panel_width) // 2

        center_y = (
            screen.top()
            + screen.height() * config.overlay['position_y'] / 100.0
        )
        y = int(center_y - panel_height / 2)
        x = max(screen.left(), min(x, screen.right() - panel_width + 1))
        y = max(screen.top(), min(y, screen.bottom() - panel_height + 1))
        # 尺寸、裁剪形状和绘制内容必须一起更新。原先 setGeometry /
        # setMask 后只调用异步 update，Windows 会短暂把旧像素用于新文字
        # 形状，拖动行宽时就像出现乱码。暂停中间重绘，生成完整帧后同步刷新。
        updates_enabled = self.updatesEnabled()
        self.setUpdatesEnabled(False)
        try:
            self.setGeometry(x, y, panel_width, panel_height)
            self._update_windows_text_mask()
        finally:
            self.setUpdatesEnabled(updates_enabled)
        if updates_enabled:
            self.repaint()

    def _max_text_width(self, screen_width: int) -> int:
        """预览与回答共用最大行宽，并为文字边缘预留空间。"""
        percent = max(10, min(90, int(config.overlay['max_width_percent'])))
        return max(1, int(screen_width * percent / 100) - self.PANEL_PADDING_X * 2)

    def _build_text_path(
        self,
        font: QFont,
        fm: QFontMetrics,
        lines: list[str],
        start_y: float,
    ) -> QPainterPath:
        """按当前对齐方式生成可复用于绘制和窗口裁剪的文字路径。"""
        path = QPainterPath()
        line_height = fm.height()
        for i, line in enumerate(lines):
            text_width = fm.horizontalAdvance(line)
            alignment = config.overlay['alignment']
            if self._windows_masked_text and alignment == 'left':
                x = self.PANEL_PADDING_X
            elif self._windows_masked_text and alignment == 'right':
                x = self.width() - text_width - self.PANEL_PADDING_X
            elif self._windows_masked_text:
                x = (self.width() - text_width) / 2
            elif alignment == 'left':
                x = self.width() * 0.05
            elif alignment == 'right':
                x = self.width() - text_width - self.width() * 0.05
            else:
                x = (self.width() - text_width) / 2
            y = start_y + i * line_height + fm.ascent()
            path.addText(QPointF(x, y), font, line)
        return path

    def _update_windows_text_mask(self):
        """把非分层 Windows 窗口裁成文字和描边形状，移除矩形色板。"""
        if not self._windows_masked_text or not self._text:
            return
        font, fm = self._font_and_metrics()
        path = self._build_text_path(
            font,
            fm,
            self._lines,
            self.PANEL_PADDING_Y,
        )
        # 先在内存中完成整帧绘制。像素初始化后再绘制文字，避免透明边缘
        # 或新暴露区域包含上次的内容；窗口 mask 仍只允许文字像素可见。
        ratio = self.devicePixelRatioF()
        frame = QPixmap(
            max(1, round(self.width() * ratio)),
            max(1, round(self.height() * ratio)),
        )
        frame.setDevicePixelRatio(ratio)
        frame.fill(QColor(*config.overlay['outline_color']))
        frame_painter = QPainter(frame)
        self._draw_text_path(frame_painter, path)
        frame_painter.end()

        bitmap = QBitmap(self.size())
        bitmap.fill(Qt.GlobalColor.color0)
        mask_painter = QPainter(bitmap)
        mask_painter.setBrush(QBrush(Qt.GlobalColor.color1))
        mask_width = max(1.0, float(config.overlay['outline_width']))
        mask_pen = QPen(Qt.GlobalColor.color1, mask_width)
        mask_pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
        mask_pen.setCapStyle(Qt.PenCapStyle.RoundCap)
        mask_painter.setPen(mask_pen)
        mask_painter.drawPath(path)
        mask_painter.end()
        self._text_frame = frame
        self.setMask(bitmap)

    # ---- 绘制 ----

    def paintEvent(self, event):
        if not self._text:
            return

        if self._windows_masked_text:
            # 使用与当前 mask 同时生成的完整帧，不在 paintEvent 期间再次
            # 读取可能正在改变的配置、换行或文字路径。
            if self._text_frame is not None:
                painter = QPainter(self)
                painter.drawPixmap(0, 0, self._text_frame)
                painter.end()
            return

        op = config.overlay
        painter = QPainter(self)
        font, fm = self._font_and_metrics()

        max_width = self._max_text_width(self.width())
        lines = self._wrap_text(self._text, fm, max_width)
        total_height = len(lines) * fm.height()
        center_y = self.height() * op['position_y'] / 100.0
        start_y = center_y - total_height / 2
        path = self._build_text_path(font, fm, lines, start_y)
        self._draw_text_path(painter, path)
        painter.end()

    def _draw_text_path(self, painter: QPainter, path: QPainterPath):
        """屏幕绘制和 Windows 离屏帧使用同一套文字样式。"""
        op = config.overlay
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setRenderHint(QPainter.RenderHint.TextAntialiasing)

        alpha = int(op['opacity'])
        fr, fg, fb = op['font_color']
        or_, og, ob = op['outline_color']
        # 非分层 Windows 窗口无法做整窗 alpha 合成；窗口已经被裁成文字
        # 形状，因此直接绘制实色文字，不会出现矩形背景。
        fill_color = QColor(
            fr,
            fg,
            fb,
            255 if self._windows_masked_text else alpha,
        )

        # 填充
        painter.setBrush(QBrush(fill_color))
        # 描边
        outline_w = float(op['outline_width'])
        if outline_w > 0:
            pen = QPen(QColor(
                or_,
                og,
                ob,
                255 if self._windows_masked_text else alpha,
            ), outline_w)
            pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
            pen.setCapStyle(Qt.PenCapStyle.RoundCap)
            painter.setPen(pen)
        else:
            painter.setPen(Qt.PenStyle.NoPen)
        painter.drawPath(path)

    @staticmethod
    def _wrap_text(text: str, fm: QFontMetrics, max_width: int) -> list[str]:
        """按字符宽度换行（支持中英文混排与显式 \\n）。"""
        lines = []
        current_line = ''
        for char in text:
            if char == '\n':
                lines.append(current_line)
                current_line = ''
                continue
            test_line = current_line + char
            if fm.horizontalAdvance(test_line) > max_width and current_line:
                lines.append(current_line)
                current_line = char
            else:
                current_line = test_line
        if current_line:
            lines.append(current_line)
        return lines if lines else ['']
