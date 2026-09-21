"""Checks responsive sizing and reflow of the ten runtime tube cards."""

import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import numpy as np

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import Qt
from PySide6.QtGui import QColor, QImage
from PySide6.QtWidgets import QApplication, QSizePolicy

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

    def test_liquid_surface_sprite_runs_at_about_twelve_frames_per_second(self):
        indicator = self.window.tube_level_indicators[1]
        self.assertEqual(indicator.SURFACE_FRAME_COUNT, 8)
        self.assertEqual(indicator._surface_timer.interval(), 83)
        sprite = indicator._generated_water_sprite()
        self.assertTrue(sprite.hasAlphaChannel())
        self.assertEqual(sprite.width(), 543 * indicator.SURFACE_FRAME_COUNT)

        initial_frame = indicator._surface_frame
        for _ in range(indicator.SURFACE_FRAME_COUNT):
            indicator._advance_surface_frame()
        self.assertEqual(indicator._surface_frame, initial_frame)

    def test_small_predicted_level_steps_are_rendered_without_dead_band(self):
        indicator = self.window.tube_level_indicators[1]
        indicator._display_ratio = 0.50
        indicator._target_ratio = 0.50

        indicator.set_fill_ratio(0.4998)

        self.assertAlmostEqual(indicator._display_ratio, 0.4998)

    def test_display_prediction_rates_are_validated_saved_and_restored(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "detection_settings.json"
            path.write_text('{"future_setting": 7}', encoding="utf-8")
            with patch.object(gui, "DETECTION_SETTINGS_PATH", path):
                self.window.display_blind_fall_rate_input.setText("0.03")
                self.window.display_catch_down_rate_input.setText("0.8")
                self.window.display_wait_fall_rate_input.setText("0.004")
                self.window._apply_display_prediction_rates()

                payload = json.loads(path.read_text(encoding="utf-8"))
                self.assertEqual(payload["future_setting"], 7)
                self.assertEqual(
                    payload["display_blind_fall_percent_per_second"], 0.03
                )
                self.assertEqual(
                    payload["display_catch_down_percent_per_second"], 0.8
                )
                self.assertEqual(
                    payload["display_wait_fall_percent_per_second"], 0.004
                )

                self.window.display_blind_fall_percent_per_second = 0.02
                self.window.display_catch_down_percent_per_second = 0.5
                self.window.display_wait_fall_percent_per_second = 0.005
                self.window._load_detection_settings()
                self.assertEqual(
                    self.window.display_blind_fall_percent_per_second, 0.03
                )
                self.assertEqual(
                    self.window.display_catch_down_percent_per_second, 0.8
                )
                self.assertEqual(
                    self.window.display_wait_fall_percent_per_second, 0.004
                )

    def test_compact_mode_uses_three_columns_and_smaller_content(self):
        self.window._apply_tube_layout_mode("compact")

        self.assertEqual(self.window.tubes_grid.getItemPosition(3)[0:2], (1, 0))
        self.assertEqual(self.window.tube_level_indicators[1].size().width(), 44)
        self.assertEqual(self.window.tube_level_indicators[1].size().height(), 77)
        self.assertIn("13px", self.window.tube_number_labels[1].styleSheet())
        self.assertIn("12px", self.window.tube_level_labels[1].styleSheet())
        self.assertEqual(self.window.tube_grid_container.minimumHeight(), 408)

    def test_wide_mode_uses_more_rows_and_scales_content_up(self):
        self.window._apply_tube_layout_mode("wide")

        self.assertEqual(self.window.tubes_grid.getItemPosition(4)[0:2], (1, 0))
        self.assertEqual(self.window.tube_level_indicators[1].size().width(), 64)
        self.assertEqual(self.window.tube_level_indicators[1].size().height(), 112)
        self.assertIn("17px", self.window.tube_number_labels[1].styleSheet())
        self.assertIn("14px", self.window.tube_level_labels[1].styleSheet())
        self.assertEqual(self.window.tube_grid_container.minimumHeight(), 420)
        self.assertEqual(
            [self.window.tubes_grid.rowStretch(row) for row in range(4)],
            [1, 1, 1, 0],
        )

    def test_tube_rows_expand_to_fill_the_information_panel(self):
        self.window.resize(1600, 800)
        self.window.show()
        self.app.processEvents()
        self.window._update_tube_layout()
        self.app.processEvents()

        columns = 4
        last_row = (len(self.window.tube_cards) - 1) // columns
        last_row_cards = [
            card
            for index, card in enumerate(self.window.tube_cards.values())
            if index // columns == last_row
        ]
        self.assertTrue(all(card.sizePolicy().verticalPolicy() == QSizePolicy.Policy.Expanding for card in last_row_cards))
        self.assertLessEqual(
            self.window.tube_grid_container.contentsRect().bottom()
            - max(card.geometry().bottom() for card in last_row_cards),
            2,
        )

    def test_three_camera_views_have_independent_settings_menus(self):
        self.assertEqual(self.window.primary_settings_button.text(), "设置")
        self.assertEqual(
            [action.text() for action in self.window.primary_settings_button.menu().actions()],
            ["曝光设置", "试管框选"],
        )
        self.assertEqual(set(self.window.layer_detection_captures), {0, 5})
        self.assertEqual(set(self.window.layer_detection_image_labels), {0, 5})
        self.assertEqual(set(self.window.layer_detection_settings_buttons), {0, 5})
        self.assertTrue(
            all(
                [action.text() for action in button.menu().actions()]
                == ["曝光设置"]
                for button in self.window.layer_detection_settings_buttons.values()
            )
        )
        with patch.object(self.window, "open_camera_exposure_settings") as exposure:
            self.window.primary_settings_button.menu().actions()[0].trigger()
            exposure.assert_called_once_with(None)
        with patch.object(self.window, "open_camera_exposure_settings") as exposure:
            self.window.layer_detection_settings_buttons[5].menu().actions()[0].trigger()
            exposure.assert_called_once_with(5)

    def test_auxiliary_cameras_refresh_every_tick_without_detection(self):
        streams = tuple(self.window.layer_detection_captures.values())
        frame = np.zeros((48, 64, 3), dtype=np.uint8)
        with patch.object(
            streams[0], "snapshot", return_value=(frame, "已连接")
        ) as first_snapshot, patch.object(
            streams[1], "snapshot", return_value=(frame, "已连接")
        ) as second_snapshot, patch.object(
            self.window,
            "_annotate_layer_detection_frame",
            side_effect=AssertionError("auxiliary preview must not run detection"),
        ):
            self.window._refresh_layer_detection_previews()
            self.window._refresh_layer_detection_previews()

        self.assertEqual(first_snapshot.call_count, 2)
        self.assertEqual(second_snapshot.call_count, 2)

    def test_camera_column_and_tube_information_are_horizontally_resizable(self):
        self.assertEqual(
            self.window.monitor_splitter.orientation(), Qt.Orientation.Horizontal
        )
        self.assertEqual(self.window.monitor_splitter.count(), 2)
        self.assertIs(
            self.window.monitor_splitter.widget(0), self.window.camera_column
        )
        self.assertEqual(self.window.camera_column_layout.count(), 3)
        self.assertNotIn(
            "试管框选",
            [button.text() for button in self.window.navigation_buttons],
        )

    def test_all_three_camera_views_stay_visible_without_camera_scroll(self):
        self.window.resize(960, 600)
        self.window.show()
        self.app.processEvents()

        camera_panels = [
            self.window.camera_column_layout.itemAt(index).widget()
            for index in range(3)
        ]
        self.assertFalse(hasattr(self.window, "camera_column_scroll"))
        self.assertTrue(all(panel is not None and panel.isVisible() for panel in camera_panels))
        self.assertTrue(all(panel.height() > 0 for panel in camera_panels))
        self.assertLessEqual(
            camera_panels[-1].geometry().bottom(),
            self.window.camera_column.contentsRect().bottom(),
        )

    def test_primary_liquid_detection_camera_is_visually_dominant(self):
        self.assertEqual(self.window.primary_camera_title.text(), "主液位检测 · 实时画面")
        self.assertEqual(self.window.camera_column_layout.rowStretch(0), 2)
        self.assertEqual(self.window.camera_column_layout.rowStretch(1), 1)
        self.assertEqual(self.window.camera_column_layout.columnStretch(0), 1)
        self.assertEqual(self.window.camera_column_layout.columnStretch(1), 1)
        self.assertEqual(
            self.window.camera_column_layout.getItemPosition(0), (0, 0, 1, 2)
        )
        self.assertEqual(
            self.window.camera_column_layout.getItemPosition(1), (1, 0, 1, 1)
        )
        self.assertEqual(
            self.window.camera_column_layout.getItemPosition(2), (1, 1, 1, 1)
        )

        self.window.resize(960, 700)
        self.window.show()
        self.app.processEvents()
        camera_panels = [
            self.window.camera_column_layout.itemAt(index).widget()
            for index in range(3)
        ]
        self.assertGreater(camera_panels[0].height(), camera_panels[1].height())
        self.assertGreater(camera_panels[0].height(), camera_panels[2].height())
        self.assertGreater(camera_panels[0].width(), camera_panels[1].width())
        self.assertEqual(camera_panels[1].width(), camera_panels[2].width())

    def test_all_camera_frames_fit_inside_their_image_labels_without_cropping(self):
        self.window.resize(960, 600)
        self.window.show()
        self.app.processEvents()
        image = QImage(640, 480, QImage.Format.Format_RGB888)
        image.fill(QColor("red"))

        self.window.camera_image = image
        self.window._render_runtime_image()
        self.window.layer_detection_images[0] = image
        self.window._render_layer_detection_image(0)

        for label in (
            self.window.runtime_image_label,
            self.window.layer_detection_image_labels[0],
        ):
            pixmap = label.pixmap()
            self.assertIsNotNone(pixmap)
            self.assertLessEqual(pixmap.width(), label.contentsRect().width())
            self.assertLessEqual(pixmap.height(), label.contentsRect().height())
            self.assertAlmostEqual(pixmap.width() / pixmap.height(), 4 / 3, places=1)

    def test_fixed_camera_rois_are_saved_separately_from_main_trigger_rois(self):
        main_rois = dict(self.window.tube_rois)
        self.window.layer_detection_rois[0] = {1: (10, 20, 30, 40)}
        self.window.layer_detection_panel_rois[0] = {
            1: (0.10, 0.20, 0.30, 0.40)
        }

        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "fixed_camera_rois.json"
            with patch.object(gui, "FIXED_CAMERA_ROI_CONFIG_PATH", path):
                self.assertTrue(self.window._save_fixed_camera_rois())
                rois, panel_rois = self.window._load_fixed_camera_rois()

        self.assertEqual(rois[0][1], (10, 20, 30, 40))
        self.assertEqual(panel_rois[0][1], (0.10, 0.20, 0.30, 0.40))
        self.assertEqual(self.window.tube_rois, main_rois)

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
