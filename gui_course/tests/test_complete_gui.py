"""第三天完整界面的关键行为测试。"""

import os
import unittest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication  # noqa: E402

from gui_course.day3_complete.main_window import MainWindow  # noqa: E402
from gui_course.day3_complete.pages.monitor_page import MonitorPage  # noqa: E402


class CompleteGuiTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.app = QApplication.instance() or QApplication([])

    def test_main_window_switches_pages(self) -> None:
        window = MainWindow()
        try:
            self.assertEqual(window.pages.count(), 2)
            window.show_page(1)
            self.assertIs(window.pages.currentWidget(), window.settings_page)
            window.show_page(0)
            self.assertIs(window.pages.currentWidget(), window.monitor_page)
        finally:
            window.close()

    def test_settings_update_runtime(self) -> None:
        window = MainWindow()
        try:
            window.settings_page.interval_spin.setValue(900)
            window.settings_page.threshold_spin.setValue(42)
            self.assertEqual(window.runtime.timer.interval(), 900)
            self.assertEqual(window.runtime.low_threshold, 42)
        finally:
            window.close()

    def test_pause_button_controls_timer(self) -> None:
        window = MainWindow()
        try:
            self.assertTrue(window.runtime.timer.isActive())
            window.monitor_page.pause_button.setChecked(True)
            self.assertFalse(window.runtime.timer.isActive())
            window.monitor_page.pause_button.setChecked(False)
            self.assertTrue(window.runtime.timer.isActive())
        finally:
            window.close()

    def test_responsive_layout_reuses_ten_cards(self) -> None:
        page = MonitorPage()
        try:
            original_cards = tuple(page.cards.values())
            page.resize(800, 700)
            page._apply_responsive_layout()
            self.assertEqual(page._card_columns, 2)

            page.resize(1200, 700)
            page._apply_responsive_layout()
            self.assertEqual(page._card_columns, 5)
            self.assertEqual(tuple(page.cards.values()), original_cards)
        finally:
            page.close()


if __name__ == "__main__":
    unittest.main()

