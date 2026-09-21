"""Hardware-free checks: .venv/Scripts/python -m unittest tests.camera.test_camera_picker."""

import os
import tempfile
import threading
import time
import unittest
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import numpy as np
import cv2
from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QApplication, QDialog

from camera_picker import CameraPicker, CameraStream
from camera_backend import auto_exposure_setting, is_auto_exposure


class FakeCapture:
    def __init__(self, source, factory):
        self.source = source
        self.factory = factory
        self.released = False
        self.properties = {}

    def isOpened(self):
        return self.source in (0, 2)

    def read(self):
        if self.factory.block.is_set():
            self.factory.entered.set()
            self.factory.unblock.wait(3)
        if self.factory.fail:
            return False, None
        return True, np.full((120, 160, 3), self.source + 10, np.uint8)

    def release(self):
        self.released = True

    def get(self, prop):
        return self.properties.get(prop, 0.0)

    def set(self, prop, value):
        self.properties[prop] = value
        return True


class FakeFactory:
    def __init__(self):
        self.captures = []
        self.block = threading.Event()
        self.entered = threading.Event()
        self.unblock = threading.Event()
        self.fail = False

    def __call__(self, source, *backend):
        capture = FakeCapture(source, self)
        capture.backend = backend
        self.captures.append(capture)
        return capture


class CameraTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.factory = FakeFactory()
        self.stream = CameraStream(capture_factory=self.factory)

    def tearDown(self):
        self.factory.unblock.set()
        self.stream.release()
        self.assertTrue(self.stream.finished.wait(2), "camera worker did not stop")
        self.assertTrue(all(c.released for c in self.factory.captures))

    def until(self, predicate, timeout=3):
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            self.app.processEvents()
            if predicate():
                return
            time.sleep(0.01)
        self.fail("condition did not become true")

    def test_scan_skips_missing_indexes_and_releases_every_capture(self):
        token = self.stream.scan(3)
        found = []
        while True:
            event = self.stream.events.get(timeout=2)
            self.assertEqual(event[0], token)
            if event[1] == "thumbnail":
                found.append(event[2])
            if event[1] == "done":
                break
        self.assertEqual(found, [0, 2])
        self.assertTrue(all(c.released for c in self.factory.captures))

    def test_platform_scan_and_selection_use_same_backend(self):
        for platform, backend in (("win32", cv2.CAP_DSHOW), ("linux", cv2.CAP_V4L2)):
            with self.subTest(platform=platform), patch("camera_backend.sys.platform", platform):
                start = len(self.factory.captures)
                token = self.stream.scan(3)
                found = []
                while True:
                    event = self.stream.events.get(timeout=2)
                    self.assertEqual(event[0], token)
                    if event[1] == "thumbnail":
                        found.append(event[2])
                    if event[1] == "done":
                        break
                self.assertEqual(found, [0, 2])
                self.stream.select(2)
                self.until(self.stream.isOpened)
                opened = self.factory.captures[start:]
                self.assertEqual([c.source for c in opened], [0, 1, 2, 3, 2])
                self.assertTrue(all(c.backend == (backend,) for c in opened))

    def test_explicit_backend_and_string_sources(self):
        from unittest.mock import Mock

        factory = Mock()
        stream = CameraStream(backend="v4l2", capture_factory=factory)
        try:
            stream._open(2)
            factory.assert_called_with(2, cv2.CAP_V4L2)
            for source in ("/dev/video0", "sample.mp4", "rtsp://localhost/camera"):
                stream._open(source)
                factory.assert_called_with(source)
        finally:
            stream.release()
            self.assertTrue(stream.finished.wait(2))

    def test_cli_platform_fallback_releases_failed_capture(self):
        from unittest.mock import Mock, call
        from vision_functions import open_capture

        for platform, expected in (("linux", [cv2.CAP_V4L2, cv2.CAP_ANY]),
                                   ("win32", [cv2.CAP_DSHOW, cv2.CAP_MSMF, cv2.CAP_ANY])):
            with self.subTest(platform=platform), patch("camera_backend.sys.platform", platform):
                captures = [Mock() for _ in expected]
                for capture in captures[:-1]:
                    capture.isOpened.return_value = False
                captures[-1].isOpened.return_value = True
                with patch("vision_functions.cv2.VideoCapture", side_effect=captures) as factory:
                    self.assertIs(open_capture(2, "auto"), captures[-1])
                self.assertEqual(factory.call_args_list, [call(2, api) for api in expected])
                for capture in captures[:-1]:
                    capture.release.assert_called_once()
                captures[-1].release.assert_not_called()

    def test_switch_discards_inflight_old_frame(self):
        self.factory.block.set()
        self.stream.select(0)
        self.assertTrue(self.factory.entered.wait(2))
        self.stream.select(2)
        self.assertFalse(self.stream.isOpened())
        self.factory.unblock.set()
        self.until(self.stream.isOpened)
        self.assertEqual(int(self.stream.read()[1][0, 0, 0]), 12)
        self.assertTrue(self.factory.captures[0].released)

    def test_read_failure_clears_frame_and_reconnect_works(self):
        self.stream.select(0)
        self.until(self.stream.isOpened)
        self.factory.fail = True
        self.until(lambda: "读取失败" in self.stream.snapshot()[1])
        self.assertFalse(self.stream.read()[0])
        self.factory.fail = False
        self.stream.select(2)
        self.until(self.stream.isOpened)
        self.assertEqual(int(self.stream.read()[1][0, 0, 0]), 12)

    def test_exposure_is_applied_on_owner_thread(self):
        self.stream.select(0)
        self.until(self.stream.isOpened)
        self.assertTrue(self.stream.set(15, -6))
        self.assertEqual(self.stream.get(15), -6)

    def test_exposure_modes_use_backend_specific_values(self):
        from vision_functions import configure_camera_exposure

        self.assertEqual(auto_exposure_setting("manual", "dshow"), 0.25)
        self.assertEqual(auto_exposure_setting("auto", "dshow"), 0.75)
        self.assertEqual(auto_exposure_setting("manual", "v4l2"), 1.0)
        self.assertEqual(auto_exposure_setting("auto", "v4l2"), 3.0)
        self.assertFalse(is_auto_exposure(1.0, "v4l2"))
        self.assertTrue(is_auto_exposure(3.0, "v4l2"))

        capture = FakeCapture(0, self.factory)
        with patch("builtins.print"):
            configure_camera_exposure(capture, "manual", 156.0, None, "v4l2")
        self.assertEqual(capture.properties[cv2.CAP_PROP_AUTO_EXPOSURE], 1.0)
        self.assertEqual(capture.properties[cv2.CAP_PROP_EXPOSURE], 156.0)

    def test_linux_exposure_value_is_not_clamped_to_twenty(self):
        import gui

        window = None
        try:
            with patch.object(gui, "CameraStream", return_value=self.stream):
                window = gui.RuntimeGui(camera_backend="v4l2")
                window.set_camera_exposure_handler(lambda mode, exposure: (1.0, 156.0))
                self.assertEqual(window.exposure_value_input.value(), 156.0)
                self.assertEqual(
                    window.exposure_mode_selector.currentData(), "manual"
                )
        finally:
            if window is not None:
                window.close()

    def test_picker_thumbnail_preview_accept_and_cancel_restore(self):
        picker = CameraPicker(self.stream)
        picker.maximum.setValue(3)
        picker.show()
        self.until(lambda: picker.list.count() == 2)
        picker.select_item(picker.list.item(1))
        self.until(lambda: picker.use_button.isEnabled())
        self.assertEqual(self.stream.source, 2)
        picker.accept()
        self.assertEqual(picker.result(), QDialog.DialogCode.Accepted)
        picker2 = CameraPicker(self.stream)
        picker2.maximum.setValue(3)
        picker2.show()
        self.until(lambda: picker2.list.count() == 2)
        picker2.select_item(picker2.list.item(0))
        self.until(lambda: picker2.use_button.isEnabled())
        picker2.reject()
        self.until(lambda: self.stream.isOpened() and self.stream.source == 2)

    def test_main_without_camera_keeps_gui_open_until_closed(self):
        import gui
        import main
        windows = []
        original_gui = gui.RuntimeGui

        def build(**kwargs):
            window = original_gui(**kwargs)
            window.choose_camera = lambda: None
            QTimer.singleShot(200, window.close)
            windows.append(window)
            return window

        old_cwd = os.getcwd()
        try:
            with tempfile.TemporaryDirectory() as directory:
                os.chdir(directory)
                with patch.object(gui, "CameraStream", lambda backend: self.stream), \
                     patch.object(gui, "RuntimeGui", build), \
                     patch("sys.argv", ["main.py", "--arm-mode", "virtual"]), \
                     patch.object(main, "load_arm_part_line_functions") as robot_loader:
                    main.main()
                    self.assertTrue(windows[0].closed)
                    robot_loader.assert_not_called()
                os.chdir(old_cwd)
        finally:
            os.chdir(old_cwd)

    def test_real_manual_point_handler_does_not_wait_for_camera(self):
        import gui
        import main
        from unittest.mock import Mock

        windows = []
        errors = []
        original_gui = gui.RuntimeGui
        robot_module = Mock()
        robot_module.arm_right = Mock()
        robot_module.arm_left = Mock()
        actions = tuple(Mock() for _ in range(20))

        def build(**kwargs):
            window = original_gui(**kwargs)
            window.choose_camera = lambda: None

            def run_before_camera():
                try:
                    self.assertIsNotNone(window._manual_point_run_handler)
                    window._manual_point_run_handler("枪头盘", [1.0] * 6)
                except Exception as error:
                    errors.append(error)
                window.close()

            QTimer.singleShot(50, run_before_camera)
            windows.append(window)
            return window

        old_cwd = os.getcwd()
        try:
            with tempfile.TemporaryDirectory() as directory:
                os.chdir(directory)
                with patch.object(gui, "CameraStream", lambda backend: self.stream), \
                     patch.object(gui, "RuntimeGui", build), \
                     patch("sys.argv", ["main.py", "--warmup-frames", "0"]), \
                     patch.object(main, "load_arm_part_line_functions", return_value=(robot_module, actions)) as loader:
                    main.main()
                    self.assertEqual(errors, [])
                    loader.assert_called_once_with()
                    robot_module.run_ui_coordinate_point.assert_called_once_with("枪头盘", [1.0] * 6)
                    self.assertEqual(
                        robot_module.set_robot_command_paused.call_args_list,
                        [unittest.mock.call(False), unittest.mock.call(True)],
                    )
                    robot_module.arm_right.rm_delete_robot_arm.assert_called_once_with()
                    robot_module.arm_left.rm_delete_robot_arm.assert_called_once_with()
                    self.assertTrue(windows[0].closed)
                os.chdir(old_cwd)
        finally:
            os.chdir(old_cwd)

    def test_runtime_camera_parameters_picker_callback_and_cleanup(self):
        import gui

        old_cwd = os.getcwd()
        window = None
        try:
            with tempfile.TemporaryDirectory() as directory:
                os.chdir(directory)
                with patch.object(gui, "CameraStream", return_value=self.stream) as stream_type, \
                    patch.object(gui, "CameraPicker") as picker_type:
                    window = gui.RuntimeGui(camera_backend="msmf", camera_source="2")
                    self.assertEqual(stream_type.call_count, 3)
                    stream_type.assert_has_calls(
                        [unittest.mock.call(backend="msmf")] * 3
                    )
                    window.tube_rois = {}

                    def accept_camera():
                        self.stream.select(2)
                        self.until(self.stream.isOpened)
                        return QDialog.DialogCode.Accepted

                    picker_type.return_value.exec.side_effect = accept_camera
                    with patch.object(window, "_camera_changed_handler") as changed:
                        window.choose_camera()
                        changed.assert_called_once_with()
                    picker_type.assert_called_once_with(self.stream, source_hint="2", parent=window)
                    self.assertEqual(window.camera_source, "2")
                    self.assertIsNotNone(window.latest_frame)
                    self.assertFalse(window._camera_picker_open)

                    window.camera_runtime_ready = True
                    window.scheduling_started = True
                    with patch.object(gui.QMessageBox, "warning") as warning:
                        window.choose_camera()
                        warning.assert_called_once()
                    self.assertEqual(picker_type.call_count, 1)
                    window.close()
                    self.assertFalse(window.camera_timer.isActive())
                    self.assertTrue(self.stream.finished.wait(2))
                os.chdir(old_cwd)
        finally:
            if window is not None:
                window.close()
            os.chdir(old_cwd)

    def test_main_virtual_camera_switch_uses_new_frames(self):
        import gui
        import main
        windows = []
        switched = []
        errors = []
        original_gui = gui.RuntimeGui

        def build(**kwargs):
            window = original_gui(**kwargs)
            window.tube_rois = {1: (10, 10, 20, 60)}
            window.tube_panel_rois = {}
            window.choose_camera = lambda: self.stream.select(0)

            def switch():
                try:
                    if window._camera_changed_handler is None:
                        QTimer.singleShot(30, switch)
                        return
                    self.stream.select(2)
                    self.until(self.stream.isOpened)
                    window._camera_changed_handler()
                    switched.append(self.stream.source)
                except Exception as error:
                    errors.append(error)
                QTimer.singleShot(150, window.close)

            QTimer.singleShot(150, switch)
            QTimer.singleShot(2500, window.close)
            windows.append(window)
            return window

        old_cwd = os.getcwd()
        try:
            with tempfile.TemporaryDirectory() as directory:
                os.chdir(directory)
                with patch.object(gui, "CameraStream", lambda backend: self.stream), \
                     patch.object(gui, "RuntimeGui", build), \
                     patch("sys.argv", ["main.py", "--arm-mode", "virtual", "--warmup-frames", "0"]), \
                     patch.object(main, "load_saved_tube_rois", return_value={1: (10, 10, 20, 60)}), \
                     patch.object(main, "load_saved_tube_panel_rois", return_value={}):
                    main.main()
                    self.assertEqual(errors, [])
                    self.assertEqual(switched, [2])
                    self.assertTrue(windows[0].closed)
                os.chdir(old_cwd)
        finally:
            os.chdir(old_cwd)


if __name__ == "__main__":
    unittest.main()
