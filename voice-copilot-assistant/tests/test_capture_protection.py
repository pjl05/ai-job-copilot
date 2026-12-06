import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

from ui import capture_protection


class CaptureProtectionTest(unittest.TestCase):
    def test_non_windows_is_a_noop_success(self):
        widget = SimpleNamespace(winId=lambda: 123)

        with patch.object(capture_protection.sys, 'platform', 'darwin'):
            ok, message = capture_protection.set_capture_excluded(widget)

        self.assertTrue(ok)
        self.assertIn('跳过', message)

    def test_unsupported_windows_build_fails_closed_before_getting_hwnd(self):
        widget = SimpleNamespace(winId=lambda: self.fail('不应获取窗口句柄'))

        with patch.object(capture_protection.sys, 'platform', 'win32'), patch.object(
            capture_protection.sys,
            'getwindowsversion',
            return_value=SimpleNamespace(build=18363),
            create=True,
        ):
            ok, message = capture_protection.set_capture_excluded(widget)

        self.assertFalse(ok)
        self.assertIn('19041', message)

    def test_missing_window_handle_fails(self):
        widget = SimpleNamespace(winId=lambda: 0)

        with patch.object(capture_protection.sys, 'platform', 'win32'), patch.object(
            capture_protection.sys,
            'getwindowsversion',
            return_value=SimpleNamespace(build=22631),
            create=True,
        ):
            ok, message = capture_protection.set_capture_excluded(widget)

        self.assertFalse(ok)
        self.assertIn('窗口句柄', message)

    def test_supported_windows_sets_and_verifies_exclusion(self):
        widget = SimpleNamespace(winId=lambda: 12345)
        set_affinity = Mock(return_value=True)

        def write_affinity(_hwnd, affinity_pointer):
            affinity_pointer._obj.value = (
                capture_protection.WDA_EXCLUDEFROMCAPTURE
            )
            return True

        get_affinity = Mock(side_effect=write_affinity)
        fake_user32 = SimpleNamespace(
            SetWindowDisplayAffinity=set_affinity,
            GetWindowDisplayAffinity=get_affinity,
        )

        with patch.object(capture_protection.sys, 'platform', 'win32'), patch.object(
            capture_protection.sys,
            'getwindowsversion',
            return_value=SimpleNamespace(build=22631),
            create=True,
        ), patch.object(
            capture_protection.ctypes,
            'WinDLL',
            return_value=fake_user32,
            create=True,
        ), patch.object(
            capture_protection.ctypes,
            'set_last_error',
            create=True,
        ):
            ok, message = capture_protection.set_capture_excluded(widget)

        self.assertTrue(ok)
        self.assertIn('已启用', message)
        self.assertEqual(set_affinity.call_args.args[1], 0x11)
        get_affinity.assert_called_once()

    def test_windows_api_failure_is_reported(self):
        widget = SimpleNamespace(winId=lambda: 12345)
        fake_user32 = SimpleNamespace(
            SetWindowDisplayAffinity=Mock(return_value=False),
            GetWindowDisplayAffinity=Mock(),
        )

        with patch.object(capture_protection.sys, 'platform', 'win32'), patch.object(
            capture_protection.sys,
            'getwindowsversion',
            return_value=SimpleNamespace(build=22631),
            create=True,
        ), patch.object(
            capture_protection.ctypes,
            'WinDLL',
            return_value=fake_user32,
            create=True,
        ), patch.object(
            capture_protection.ctypes,
            'set_last_error',
            create=True,
        ), patch.object(
            capture_protection.ctypes,
            'get_last_error',
            return_value=8,
            create=True,
        ):
            ok, message = capture_protection.set_capture_excluded(widget)

        self.assertFalse(ok)
        self.assertIn('错误码 8', message)
        self.assertIn('并非内存不足', message)
        fake_user32.GetWindowDisplayAffinity.assert_not_called()


if __name__ == '__main__':
    unittest.main()
