import unittest

from PyQt6.QtCore import QRect

from ui.status_dot import StatusDot


class StatusDotPositionTest(unittest.TestCase):
    def test_places_dot_at_bottom_center_of_available_screen(self):
        screen = QRect(-1920, 20, 1920, 1040)

        x, y = StatusDot._bottom_center_position(screen)

        self.assertEqual(x + StatusDot.SIZE // 2, screen.center().x())
        self.assertEqual(
            y + StatusDot.SIZE + StatusDot.BOTTOM_MARGIN,
            screen.bottom() + 1,
        )


if __name__ == '__main__':
    unittest.main()
