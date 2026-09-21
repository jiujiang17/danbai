"""Persistence and GUI checks without robot connections."""

import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication
import arm_speed_settings as settings
from gui import RuntimeGui


class SpeedSettingsTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def test_preserve_other_settings_and_remove_duplicate_keys(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / ".env"
            original = b"# keep comment\r\nOTHER_SETTING=value\r\n"
            path.write_bytes(original + b"LEFT_ARM_L_SPEED=20\r\nLEFT_ARM_L_SPEED=25\r\n")
            values = dict(zip(settings.ARM_SPEED_DEFAULTS, (31, 32, 33, 34)))
            with patch.object(settings, "ENV_PATH", path):
                settings.save_arm_speeds(values)
                self.assertEqual(settings.read_arm_speeds(), values)
                self.assertTrue(path.read_bytes().startswith(original))
                self.assertEqual(path.read_bytes().count(b"LEFT_ARM_L_SPEED="), 1)
                before = path.read_bytes()
                with self.assertRaises(ValueError):
                    settings.save_arm_speeds({**values, "LEFT_ARM_L_SPEED": 101})
                self.assertEqual(path.read_bytes(), before)
                with patch.object(settings.os, "replace", side_effect=OSError("failed")):
                    with self.assertRaises(OSError):
                        settings.save_arm_speeds(values)
                self.assertEqual(path.read_bytes(), before)
                self.assertEqual(list(Path(directory).iterdir()), [path])

    def test_gui_save_and_reopen(self):
        cwd = os.getcwd()
        try:
            with tempfile.TemporaryDirectory() as directory:
                os.chdir(directory)
                with patch.object(settings, "ENV_PATH", Path(directory) / ".env"):
                    for iteration in range(2):
                        window = RuntimeGui()
                        try:
                            for index, (key, entry) in enumerate(window.arm_speed_inputs.items()):
                                self.assertEqual((entry.minimum(), entry.maximum()), (1, 100))
                                if iteration == 0:
                                    entry.setValue(41 + index)
                                else:
                                    self.assertEqual(entry.value(), 41 + index)
                            if iteration == 0:
                                window.save_arm_speeds_button.click()
                                self.assertIn("无需重启", window.arm_speed_status.text())
                                self.assertTrue(settings.ENV_PATH.exists())
                                self.assertEqual(settings.read_arm_speeds(),
                                                 {key: 41 + i for i, key in enumerate(settings.ARM_SPEED_DEFAULTS)})
                        finally:
                            window.close()
                            self.assertTrue(window.camera_capture.finished.wait(2))
                os.chdir(cwd)
        finally:
            os.chdir(cwd)


if __name__ == "__main__":
    unittest.main()
