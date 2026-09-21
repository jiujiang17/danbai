"""Checks that inactive camera-layer tube cards retain their last information."""

import ast
from pathlib import Path
import unittest


SOURCE = (Path(__file__).resolve().parents[2] / "gui.py").read_text(encoding="utf-8")
TREE = ast.parse(SOURCE)


def load_update_runtime(namespace: dict) -> None:
    runtime_gui = next(
        node for node in TREE.body
        if isinstance(node, ast.ClassDef) and node.name == "RuntimeGui"
    )
    method = next(
        node for node in runtime_gui.body
        if isinstance(node, ast.FunctionDef) and node.name == "update_runtime"
    )
    exec(compile(ast.Module(body=[method], type_ignores=[]), "gui.py", "exec"), namespace)


class FakeLabel:
    def __init__(self, text: str):
        self.text = text

    def setText(self, text: str) -> None:
        self.text = text


class FakeIndicator:
    def __init__(self):
        self.fill_ratio = None

    def set_fill_ratio(self, fill_ratio) -> None:
        self.fill_ratio = fill_ratio


class FakeCard:
    def __init__(self):
        self.running = False

    def set_running(self, running: bool) -> None:
        self.running = running


class FakeSelector:
    def currentIndex(self) -> int:
        return 0


class FakeFrame:
    def copy(self):
        return self


class LayerTubeInfoRetentionTests(unittest.TestCase):
    def test_switching_layers_keeps_inactive_layer_information(self):
        namespace = {"_qimage_from_bgr": lambda frame: frame}
        load_update_runtime(namespace)
        update_runtime = namespace["update_runtime"]
        gui = type("FakeGui", (), {})()
        gui.tube_level_labels = {
            tube: FakeLabel("液面：等待检测") for tube in range(1, 11)
        }
        gui.tube_level_indicators = {
            tube: FakeIndicator() for tube in range(1, 11)
        }
        gui.tube_sample_labels = {
            tube: FakeLabel("样本：") for tube in range(1, 11)
        }
        gui.tube_state_labels = {
            tube: FakeLabel("状态：等待加试剂") for tube in range(1, 11)
        }
        gui.tube_cards = {tube: FakeCard() for tube in range(1, 11)}
        gui.latest_layer_frames = {0: None, 5: None}
        gui.current_layer_selector = FakeSelector()
        gui._render_runtime_image = lambda: None
        reagent_names = {"1号试剂": "Wash buffer1", "2号试剂": "Wash buffer2"}
        gui._sample_label_text = lambda reagent: (
            f'样本：<span style="color:#16A34A;">'
            f'{reagent_names.get(reagent, reagent or "")}'
            f'</span>'
        )
        frame = FakeFrame()

        upper_info = {
            tube: ("IDLE", "2号试剂", "1号试剂", f"{tube * 10:.1f}%", tube / 10)
            for tube in range(1, 6)
        }
        update_runtime(gui, frame, "upper", frame, upper_info)
        frozen_upper = {
            tube: (
                gui.tube_level_labels[tube].text,
                gui.tube_sample_labels[tube].text,
                gui.tube_state_labels[tube].text,
                gui.tube_level_indicators[tube].fill_ratio,
            )
            for tube in range(1, 6)
        }

        lower_info = {
            tube: ("RUNNING", "3号试剂", "2号试剂", f"{tube * 5:.1f}%", tube / 20)
            for tube in range(6, 11)
        }
        update_runtime(gui, frame, "lower", frame, lower_info)

        self.assertEqual(
            frozen_upper,
            {
                tube: (
                    gui.tube_level_labels[tube].text,
                    gui.tube_sample_labels[tube].text,
                    gui.tube_state_labels[tube].text,
                    gui.tube_level_indicators[tube].fill_ratio,
                )
                for tube in range(1, 6)
            },
        )
        for tube in range(6, 11):
            self.assertEqual(
                gui.tube_sample_labels[tube].text,
                '样本：<span style="color:#16A34A;">Wash buffer2</span>',
            )
            self.assertEqual(gui.tube_state_labels[tube].text, "状态：正在加3号试剂")
            self.assertTrue(gui.tube_cards[tube].running)


if __name__ == "__main__":
    unittest.main()
