"""Checks responsive sizing and reflow of the ten runtime tube cards."""

import os
import unittest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication

import gui


class ResponsiveTubeLayoutTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.window = gui.RuntimeGui()

    def tearDown(self):
        self.window.close()
        self.assertTrue(self.window.camera_capture.finished.wait(2))
        for stream in self.window.layer_detection_captures.values():
            self.assertTrue(stream.finished.wait(2))

    def test_width_breakpoints_are_bounded(self):
        self.assertEqual(self.window._tube_mode_for_width(799), "compact")
        self.assertEqual(self.window._tube_mode_for_width(800), "standard")
        self.assertEqual(self.window._tube_mode_for_width(1099), "standard")
        self.assertEqual(self.window._tube_mode_for_width(1100), "wide")

    def test_compact_mode_uses_three_columns_and_smaller_content(self):
        self.window._apply_tube_layout_mode("compact")

        self.assertEqual(self.window.tubes_grid.getItemPosition(3)[0:2], (1, 0))
        self.assertEqual(self.window.tube_level_indicators[1].size().width(), 44)
        self.assertEqual(self.window.tube_level_indicators[1].size().height(), 77)
        self.assertIn("13px", self.window.tube_number_labels[1].styleSheet())
        self.assertIn("12px", self.window.tube_level_labels[1].styleSheet())
        self.assertEqual(self.window.tube_grid_container.minimumHeight(), 408)

    def test_wide_mode_keeps_five_columns_and_scales_content_up(self):
        self.window._apply_tube_layout_mode("wide")

        self.assertEqual(self.window.tubes_grid.getItemPosition(5)[0:2], (1, 0))
        self.assertEqual(self.window.tube_level_indicators[1].size().width(), 64)
        self.assertEqual(self.window.tube_level_indicators[1].size().height(), 112)
        self.assertIn("17px", self.window.tube_number_labels[1].styleSheet())
        self.assertIn("14px", self.window.tube_level_labels[1].styleSheet())
        self.assertEqual(self.window.tube_grid_container.minimumHeight(), 276)

    def test_three_camera_views_have_independent_exposure_controls(self):
        self.assertEqual(self.window.primary_exposure_button.text(), "曝光设置")
        self.assertEqual(set(self.window.layer_detection_captures), {0, 5})
        self.assertEqual(set(self.window.layer_detection_image_labels), {0, 5})
        self.assertEqual(set(self.window.layer_detection_exposure_buttons), {0, 5})
        self.assertTrue(
            all(
                button.text() == "曝光设置"
                for button in self.window.layer_detection_exposure_buttons.values()
            )
        )

    def test_minimum_window_keeps_all_three_columns_inside_scroll_view(self):
        self.window.resize(960, 600)
        self.app.processEvents()
        self.window._update_tube_layout()
        self.app.processEvents()

        self.assertEqual(self.window._tube_layout_mode, "compact")
        third_card = self.window.tube_cards[3].geometry()
        fourth_card = self.window.tube_cards[4].geometry()
        self.assertLessEqual(third_card.right(), self.window.tube_scroll_area.viewport().width())
        self.assertGreaterEqual(fourth_card.top(), self.window.tube_cards[1].geometry().bottom())
        self.assertGreater(self.window.tube_scroll_area.verticalScrollBar().maximum(), 0)

    def test_numbered_sample_uses_configured_reagent_name(self):
        self.window.reagent_name_inputs[(0, 0)].setText("Wash buffer1")

        self.assertEqual(self.window._reagent_display_name("1号试剂"), "Wash buffer1")
        self.assertEqual(self.window._reagent_display_name("Custom reagent"), "Custom reagent")
        self.assertEqual(
            self.window._sample_label_text("1号试剂"),
            '样本：<span style="color:#16A34A;">Wash buffer1</span>',
        )

    def test_sample_reagent_name_is_html_escaped(self):
        self.window.reagent_name_inputs[(0, 0)].setText("Wash <buffer>&1")

        self.assertEqual(
            self.window._sample_label_text("1号试剂"),
            '样本：<span style="color:#16A34A;">Wash &lt;buffer&gt;&amp;1</span>',
        )


if __name__ == "__main__":
    unittest.main()
