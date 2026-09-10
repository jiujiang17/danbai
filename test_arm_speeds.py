"""Exercise the four routines without importing xiao or connecting hardware."""

import ast
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock, patch


SOURCE = Path(__file__).with_name("xiao.py").read_text(encoding="utf-8")
TREE = ast.parse(SOURCE)
ROUTINES = {
    "_run_left_line_1_5": (11, "left", 39),
    "_run_left_line_6_10": (16, "left", 38),
    "_run_right_line_1_5": (1, "right", 18),
    "_run_right_line_6_10": (6, "right", 17),
}


def load_functions(names, namespace):
    nodes = [node for node in TREE.body
             if isinstance(node, ast.FunctionDef) and node.name in names]
    exec(compile(ast.Module(body=nodes, type_ignores=[]), "xiao.py", "exec"), namespace)


class ArmSpeedTests(unittest.TestCase):
    def test_env_loading_and_validation(self):
        namespace = {"os": os}
        load_functions({"load_env_file", "_load_arm_speed"}, namespace)
        read = namespace["_load_arm_speed"]
        with patch.dict(os.environ, {}, clear=True):
            self.assertEqual(read("LEFT_ARM_L_SPEED", 20), 20)
            with tempfile.TemporaryDirectory() as directory:
                path = Path(directory) / ".env"
                path.write_text("LEFT_ARM_L_SPEED=37\nRIGHT_ARM_J_SPEED=48\n", encoding="utf-8")
                namespace["load_env_file"](str(path))
            self.assertEqual(read("LEFT_ARM_L_SPEED", 20), 37)
            self.assertEqual(read("RIGHT_ARM_J_SPEED", 20), 48)
            for value in ("0", "101", "-1", "20.5", "abc", ""):
                os.environ["LEFT_ARM_L_SPEED"] = value
                with self.subTest(value=value), self.assertRaisesRegex(ValueError, "LEFT_ARM_L_SPEED"):
                    read("LEFT_ARM_L_SPEED", 20)
            for value in ("1", "100"):
                os.environ["LEFT_ARM_L_SPEED"] = value
                self.assertEqual(read("LEFT_ARM_L_SPEED", 20), int(value))

    def test_every_motion_receives_its_arm_and_motion_speed(self):
        speeds = {"LEFT_ARM_L_SPEED": 11, "LEFT_ARM_J_SPEED": 12,
                  "RIGHT_ARM_L_SPEED": 13, "RIGHT_ARM_J_SPEED": 14}
        for name, (number, side, count) in ROUTINES.items():
            with self.subTest(routine=name):
                namespace = dict(speeds)
                namespace.update(arm_left=Mock(), arm_right=Mock(), logger=Mock(), time=Mock(),
                                 refresh_applied_ui_coordinates=Mock(), send_modbus_rtu_data=Mock(),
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
                with patch("builtins.print"):
                    namespace[name](number)
                calls = namespace[f"arm_{side}"].method_calls
                self.assertEqual(len(calls), count)
                for method, args, kwargs in calls:
                    self.assertIn(method, ("rm_movej", "rm_movel"))
                    self.assertEqual(args[1], speeds[f"{side.upper()}_ARM_{method[-1].upper()}_SPEED"])
                    self.assertEqual(args[2:], (0, 0, 1))
                namespace["arm_right" if side == "left" else "arm_left"].assert_not_called()


if __name__ == "__main__":
    unittest.main()
