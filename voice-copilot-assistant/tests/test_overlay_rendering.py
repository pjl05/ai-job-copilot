import os
import unittest
from unittest.mock import patch

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

from PyQt6.QtWidgets import QApplication

from config import config
from ui.overlay import OverlayWindow
from ui.settings_window import SettingsWindow


class MaskedOverlay(OverlayWindow):
    """在非 Windows 测试机上也运行 Windows 的文字帧生成流程。"""

    def _setup_window(self):
        self._windows_masked_text = True
        super()._setup_window()


class OverlayRenderingTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.snapshot = config.snapshot()
        self.overlay = MaskedOverlay()

    def tearDown(self):
        self.overlay.close()
        config.restore(self.snapshot)

    def test_relayout_prepares_complete_frame_before_applying_mask(self):
        text = '测试文字重排行宽，保留英文 Redis 和中文项目经历。' * 5
        original_set_mask = self.overlay.setMask

        def verify_frame(mask):
            self.assertFalse(self.overlay.updatesEnabled())
            self.assertIsNotNone(self.overlay._text_frame)
            self.assertEqual(
                self.overlay._text_frame.deviceIndependentSize().toSize(),
                self.overlay.size(),
            )
            self.assertFalse(mask.isNull())
            original_set_mask(mask)

        with patch.object(self.overlay, 'setMask', side_effect=verify_frame) as set_mask:
            for count, width in enumerate((90, 20, 70, 10, 50), start=1):
                config.overlay['max_width_percent'] = width
                self.overlay._on_set_text(text)
                self.assertTrue(self.overlay.updatesEnabled())
                self.assertEqual(''.join(self.overlay._lines), text)
                self.assertEqual(set_mask.call_count, count)

    def test_paint_uses_prepared_frame_instead_of_rebuilding_layout(self):
        self.overlay._on_set_text('旧帧不会被绘制到新文字形状中。' * 3)
        frame_key = self.overlay._text_frame.cacheKey()
        with patch.object(
            self.overlay, '_build_text_path', wraps=self.overlay._build_text_path,
        ) as build_path:
            image = self.overlay.grab().toImage()

        self.assertFalse(image.isNull())
        build_path.assert_not_called()
        self.assertEqual(self.overlay._text_frame.cacheKey(), frame_key)

    def test_default_preview_content_stays_constant_while_width_changes(self):
        with patch('ui.overlay.set_capture_excluded', return_value=(True, 'test')):
            settings = SettingsWindow(self.overlay)
            try:
                text = self.overlay._text
                for width in (90, 10, 50, 70):
                    settings.max_width_row.set_value(width)
                    self.assertEqual(self.overlay._text, text)
                settings.preview_edit.setText('自定义示例保持原文')
                settings.max_width_row.set_value(30)
                self.assertEqual(self.overlay._text, '自定义示例保持原文')
            finally:
                settings.reject()


if __name__ == '__main__':
    unittest.main()
