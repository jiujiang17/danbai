"""Checks for the GUI-configured right-arm secondary aspiration volume."""

import ast
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import call, Mock, patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication
import detection_settings as settings
import gui


SOURCE = (Path(__file__).resolve().parents[2] / "arm_part.py").read_text(encoding="utf-8")
TREE = ast.parse(SOURCE)


def load_right_line(name: str, namespace: dict) -> None:
    node = next(node for node in TREE.body if isinstance(node, ast.FunctionDef) and node.name == name)
    exec(compile(ast.Module(body=[node], type_ignores=[]), "arm_part.py", "exec"), namespace)


class SecondaryAspirationSettingsTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def test_reader_accepts_only_integer_1_to_10(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "detection_settings.json"
            with patch.object(settings, "DETECTION_SETTINGS_PATH", path):
                self.assertEqual(settings.read_secondary_aspiration_ml(), 3)
                for value in range(1, 11):
                    path.write_text(f'{{"secondary_aspiration_ml": {value}}}', encoding="utf-8")
                    self.assertEqual(settings.read_secondary_aspiration_ml(), value)
                for payload in ('{"secondary_aspiration_ml": 0}', '{"secondary_aspiration_ml": 11}',
                                '{"secondary_aspiration_ml": 2.5}', '{"secondary_aspiration_ml": true}',
                                "not json"):
                    path.write_text(payload, encoding="utf-8")
                    self.assertEqual(settings.read_secondary_aspiration_ml(), 3)

    def test_gui_selection_is_saved_and_restored(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "detection_settings.json"
            with patch.object(gui, "DETECTION_SETTINGS_PATH", path):
                window = gui.RuntimeGui()
                try:
                    window.secondary_aspiration_selector.setCurrentIndex(9)
                    self.assertEqual(window.secondary_aspiration_ml, 10)
                    self.assertIn('"secondary_aspiration_ml": 10', path.read_text(encoding="utf-8"))
                finally:
                    window.close()
                    self.assertTrue(window.camera_capture.finished.wait(2))
                reopened = gui.RuntimeGui()
                try:
                    self.assertEqual(reopened.secondary_aspiration_selector.currentIndex(), 9)
                finally:
                    reopened.close()
                    self.assertTrue(reopened.camera_capture.finished.wait(2))

    def test_right_line_1_5_splits_target_into_four_ml_batches(self):
        for volume_ml in range(1, 11):
            with self.subTest(volume_ml=volume_ml):
                commands = {"电机复位": "reset", "二次吸液1ml": "aspirate",
                            "吐尽液体": "dispense", "退枪头": "eject"}
                send = Mock()
                arm = Mock()
                next_bottle_position = Mock(return_value=(2, 3))
                board_to_real_bottle = Mock(side_effect=lambda x, y, level: [x, y, level])
                garbage_pose = ["garbage"]
                namespace = {
                    "read_arm_speeds": Mock(return_value={"RIGHT_ARM_L_SPEED": 30,
                                                           "RIGHT_ARM_J_SPEED": 20}),
                    "read_secondary_aspiration_ml": Mock(return_value=volume_ml),
                    "refresh_applied_ui_coordinates": Mock(), "send_modbus_rtu_data": send,
                    "gun_command": commands, "arm_right": arm, "logger": Mock(), "time": Mock(),
                    "lijitong_base_coordinate": garbage_pose,
                    "next_qiangtou_position": Mock(return_value=(0, 0)),
                    "next_bottle_position": next_bottle_position,
                    "board_to_real_qingtou": Mock(return_value=[0] * 6),
                    "board_to_real_bottle": board_to_real_bottle,
                    "board_to_real_tubejia_right": Mock(return_value=[1] * 6),
                }
                load_right_line("_run_right_line_1_5", namespace)
                namespace["_run_right_line_1_5"](1)

                batch_count = (volume_ml + 3) // 4
                aspiration_calls = [item for item in send.call_args_list
                                    if item.kwargs.get("data_hex") == "aspirate"]
                dispense_calls = [item for item in send.call_args_list
                                  if item.kwargs.get("data_hex") == "dispense"]
                self.assertEqual(len(aspiration_calls), volume_ml + batch_count)
                self.assertEqual(len(dispense_calls), batch_count)
                self.assertEqual(send.call_args_list.count(call(data_hex="eject")), 1)
                next_bottle_position.assert_called_once_with(1)
                self.assertTrue(all(item.args[:2] == (2, 3)
                                    for item in board_to_real_bottle.call_args_list))

                garbage_call = call.rm_movel(garbage_pose, 30, 0, 0, 1)
                garbage_indices = [index for index, item in enumerate(arm.method_calls)
                                   if item == garbage_call]
                self.assertEqual(len(garbage_indices), batch_count)
                return_transition = call.rm_movej(
                    [95.658,6.539,-99.615,22.372,-57.823,94.277], 20, 0, 0, 1
                )
                transition_indices = [index for index, item in enumerate(arm.method_calls)
                                      if item == return_transition]
                self.assertEqual(len(transition_indices), batch_count)
                if batch_count == 2:
                    self.assertGreater(transition_indices[1], garbage_indices[0])

    def test_right_line_6_10_splits_target_into_four_ml_batches(self):
        for volume_ml in range(1, 11):
            with self.subTest(volume_ml=volume_ml):
                commands = {"电机复位": "reset", "二次吸液1ml": "aspirate",
                            "吐尽液体": "dispense", "退枪头": "eject"}
                send = Mock()
                arm = Mock()
                next_bottle_position = Mock(return_value=(2, 3))
                board_to_real_bottle = Mock(side_effect=lambda x, y, level: [x, y, level])
                garbage_pose = ["garbage"]
                namespace = {
                    "read_arm_speeds": Mock(return_value={"RIGHT_ARM_L_SPEED": 30,
                                                           "RIGHT_ARM_J_SPEED": 20}),
                    "read_secondary_aspiration_ml": Mock(return_value=volume_ml),
                    "refresh_applied_ui_coordinates": Mock(), "send_modbus_rtu_data": send,
                    "gun_command": commands, "arm_right": arm, "logger": Mock(), "time": Mock(),
                    "lijitong_base_coordinate": garbage_pose,
                    "next_qiangtou_position": Mock(return_value=(0, 0)),
                    "next_bottle_position": next_bottle_position,
                    "board_to_real_qingtou": Mock(return_value=[0] * 6),
                    "board_to_real_bottle": board_to_real_bottle,
                    "board_to_real_tubejia_right": Mock(return_value=[0] * 6),
                }
                load_right_line("_run_right_line_6_10", namespace)
                namespace["_run_right_line_6_10"](6)

                batch_count = (volume_ml + 3) // 4
                aspiration_calls = [item for item in send.call_args_list
                                    if item.kwargs.get("data_hex") == "aspirate"]
                dispense_calls = [item for item in send.call_args_list
                                  if item.kwargs.get("data_hex") == "dispense"]
                self.assertEqual(len(aspiration_calls), volume_ml + batch_count)
                self.assertEqual(len(dispense_calls), batch_count)
                self.assertEqual(send.call_args_list.count(call(data_hex="eject")), 1)
                next_bottle_position.assert_called_once_with(6)
                self.assertTrue(all(item.args[:2] == (2, 3)
                                    for item in board_to_real_bottle.call_args_list))

                garbage_call = call.rm_movel(garbage_pose, 30, 0, 0, 1)
                garbage_indices = [index for index, item in enumerate(arm.method_calls)
                                   if item == garbage_call]
                self.assertEqual(len(garbage_indices), batch_count)
                return_transition = call.rm_movej(
                    [95.658,6.539,-99.615,22.372,-57.823,94.277], 20, 0, 0, 1
                )
                transition_indices = [index for index, item in enumerate(arm.method_calls)
                                      if item == return_transition]
                self.assertEqual(len(transition_indices), batch_count)
                if batch_count == 2:
                    self.assertGreater(transition_indices[1], garbage_indices[0])


if __name__ == "__main__":
    unittest.main()
