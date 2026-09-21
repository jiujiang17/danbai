"""Exercise the four routines without importing arm_part or connecting hardware."""

import ast
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock, patch
import arm_speed_settings as settings


SOURCE = (Path(__file__).resolve().parents[2] / "arm_part.py").read_text(encoding="utf-8")
TREE = ast.parse(SOURCE)
ROUTINES = {
    "_run_left_line_1_5": (11, "left", 39),
    "_run_left_line_6_10": (16, "left", 38),
    "_run_right_line_1_5": (1, "right", 20),
    "_run_right_line_6_10": (6, "right", 18),
}


def load_functions(names, namespace):
    nodes = [node for node in TREE.body
             if isinstance(node, ast.FunctionDef) and node.name in names]
    exec(compile(ast.Module(body=nodes, type_ignores=[]), "arm_part.py", "exec"), namespace)


class ArmSpeedTests(unittest.TestCase):
    def test_env_loading_and_validation(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / ".env"
            with patch.object(settings, "ENV_PATH", path), patch.dict(os.environ, {"LEFT_ARM_L_SPEED": "99"}):
                self.assertEqual(settings.read_arm_speeds()["LEFT_ARM_L_SPEED"], 20)
                path.write_text("LEFT_ARM_L_SPEED=37\nRIGHT_ARM_J_SPEED=48\n", encoding="utf-8")
                self.assertEqual(settings.read_arm_speeds()["LEFT_ARM_L_SPEED"], 37)
                self.assertEqual(settings.read_arm_speeds()["RIGHT_ARM_J_SPEED"], 48)
                for value in ("0", "101", "-1", "20.5", "abc", ""):
                    path.write_text(f"LEFT_ARM_L_SPEED={value}\n", encoding="utf-8")
                    with self.subTest(value=value), self.assertRaisesRegex(ValueError, "LEFT_ARM_L_SPEED"):
                        settings.read_arm_speeds()
                for value in ("1", "100"):
                    path.write_text(f"LEFT_ARM_L_SPEED={value}\n", encoding="utf-8")
                    self.assertEqual(settings.read_arm_speeds()["LEFT_ARM_L_SPEED"], int(value))

    def test_every_motion_receives_its_arm_and_motion_speed(self):
        speeds = {"LEFT_ARM_L_SPEED": 11, "LEFT_ARM_J_SPEED": 12,
                  "RIGHT_ARM_L_SPEED": 13, "RIGHT_ARM_J_SPEED": 14}
        for name, (number, side, count) in ROUTINES.items():
            with self.subTest(routine=name):
                namespace = {"read_arm_speeds": settings.read_arm_speeds}
                namespace.update(arm_left=Mock(), arm_right=Mock(), logger=Mock(), time=Mock(),
                                 refresh_applied_ui_coordinates=Mock(), send_modbus_rtu_data=Mock(),
                                 read_secondary_aspiration_ml=Mock(return_value=3),
                                 gun_command=Mock(), lijitong_base_coordinate=[0] * 6)
                # Build the command dictionary from the actual routine's keys.
                fn = next(n for n in TREE.body if isinstance(n, ast.FunctionDef) and n.name == name)
                namespace["gun_command"] = {n.slice.value: "command" for n in ast.walk(fn)
                    if isinstance(n, ast.Subscript) and isinstance(n.value, ast.Name)
                    and n.value.id == "gun_command"}
                for helper in ("next_qiangtou_position", "next_bottle_position", "next_tubepan_position"):
                    namespace[helper] = Mock(return_value=(0, 0))
                for helper in ("board_to_real_qingtou", "board_to_real_bottle", "board_to_real_tubepan",
                               "board_to_real_tubejia_left", "board_to_real_tubejia_right"):
                    namespace[helper] = Mock(return_value=[0] * 6)
                load_functions({name}, namespace)
                new_speeds = {key: value + 20 for key, value in speeds.items()}
                arm = namespace[f"arm_{side}"]
                with tempfile.TemporaryDirectory() as directory, patch("builtins.print"):
                    with patch.object(settings, "ENV_PATH", Path(directory) / ".env"):
                        settings.save_arm_speeds(speeds)
                        changed = False

                        def save_during_motion(*args):
                            nonlocal changed
                            if not changed:
                                settings.save_arm_speeds(new_speeds)
                                changed = True
                            return 0

                        arm.rm_movej.side_effect = save_during_motion
                        arm.rm_movel.side_effect = save_during_motion
                        for expected in (speeds, new_speeds):
                            arm.reset_mock()
                            namespace[name](number)
                            calls = arm.method_calls
                            self.assertEqual(len(calls), count)
                            for method, args, kwargs in calls:
                                self.assertIn(method, ("rm_movej", "rm_movel"))
                                self.assertEqual(args[1], expected[f"{side.upper()}_ARM_{method[-1].upper()}_SPEED"])
                                self.assertEqual(args[2:], (0, 0, 1))
                self.assertEqual(namespace["arm_right" if side == "left" else "arm_left"].method_calls, [])


if __name__ == "__main__":
    unittest.main()
