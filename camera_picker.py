"""Background-owned camera capture and thumbnail picker (no robot dependencies)."""

from __future__ import annotations

import queue
import threading
import time

import cv2
from camera_backend import camera_backend
from PySide6.QtCore import QSize, Qt, QTimer
from PySide6.QtGui import QIcon, QImage, QPixmap
from PySide6.QtWidgets import (
    QDialog, QHBoxLayout, QLabel, QLineEdit, QListWidget, QListWidgetItem,
    QPushButton, QSizePolicy, QSpinBox, QVBoxLayout,
)


def camera_image(frame):
    rgb = cv2.cvtColor(frame, cv2.COLOR_BGR2RGB)
    return QImage(rgb.data, rgb.shape[1], rgb.shape[0], rgb.strides[0],
                  QImage.Format.Format_RGB888).copy()


class CameraStream:
    """Only the worker touches VideoCapture; callers receive copied latest frames.

    A generation invalidates in-flight reads after scan/select/disconnect, so an
    old camera frame can never be accepted as the newly selected camera.
    """

    def __init__(self, backend="auto", capture_factory=None):
        self.backend = backend
        self._factory = capture_factory or cv2.VideoCapture
        self._lock = threading.Lock()
        self._commands = queue.Queue()
        self.events = queue.Queue()
        self._stop = threading.Event()
        self.finished = threading.Event()
        self._generation = 0
        self._frame = None
        self._frame_time = 0.0
        self._minimum_read_time = 0.0
        self._discard_reads = 0
        self._properties = {}
        self.warmup_frames = 0
        self.source = None
        self.aliases = {}
        self.status = "相机未连接"
        self._thread = threading.Thread(target=self._run, name="camera-capture", daemon=True)
        self._thread.start()

    def _request(self, kind, value):
        with self._lock:
            self._generation += 1
            generation = self._generation
            self._frame = None
            self._properties = {}
            self.source = value if kind == "open" else None
            self.status = "正在连接…" if kind == "open" else "正在扫描…"
        self._commands.put((generation, kind, value))
        return generation

    def select(self, source):
        return self._request("open", source)

    def scan(self, maximum):
        return self._request("scan", maximum)

    def snapshot(self):
        with self._lock:
            if self._frame is not None and time.monotonic() - self._frame_time > 2.0:
                return None, "相机画面已超时，请检查连接或重新选择相机"
            return (None if self._frame is None else self._frame.copy(), self.status)

    def read(self):
        # Pace main.py without waiting for a potentially blocked device driver.
        self._stop.wait(0.015)
        frame, _ = self.snapshot()
        return frame is not None, frame

    def isOpened(self):
        return self.snapshot()[0] is not None

    def discard_pending_frames(self):
        """Reject in-flight frames captured before the camera finished moving."""
        with self._lock:
            self._minimum_read_time = time.monotonic()
            self._discard_reads = 3
            self._frame = None

    def get(self, prop):
        with self._lock:
            return self._properties.get(prop, 0.0)

    def set(self, prop, value):
        completed = threading.Event()
        result = []
        self._commands.put((self._generation, "set", (prop, value, completed, result)))
        completed.wait(0.3)
        return bool(result and result[0])

    def release(self):
        self._stop.set()
        with self._lock:
            self._generation += 1
            self._frame = None

    def _current(self, generation):
        return not self._stop.is_set() and generation == self._generation

    def _open(self, source):
        if isinstance(source, str):
            return self._factory(source)
        # A fixed backend keeps thumbnail indexes and selected indexes consistent.
        backend = camera_backend(self.backend)
        return self._factory(source, backend)

    def _publish(self, generation, frame, status):
        with self._lock:
            if self._current(generation):
                self._frame = frame.copy() if frame is not None else None
                self._frame_time = time.monotonic()
                self.status = status

    def _run(self):
        capture = None
        generation = -1
        warmup_remaining = 0
        try:
            while not self._stop.is_set():
                try:
                    request = self._commands.get(timeout=0.01 if capture is None else 0)
                except queue.Empty:
                    request = None
                try:
                    if request is not None:
                        token, kind, value = request
                        if not self._current(token):
                            if kind == "set":
                                value[2].set()
                            continue
                        if kind == "set":
                            prop, requested, completed, result = value
                            try:
                                result.append(capture is not None and capture.set(prop, requested))
                                if capture is not None:
                                    with self._lock:
                                        self._properties[prop] = capture.get(prop)
                            finally:
                                completed.set()
                            continue
                        if capture is not None:
                            capture.release()
                            capture = None
                        generation = token
                        if kind == "scan":
                            for index in range(value + 1):
                                if not self._current(token):
                                    break
                                self.events.put((token, "progress", index, None))
                                candidate = None
                                try:
                                    candidate = self._open(index)
                                    if candidate.isOpened():
                                        for _ in range(3):
                                            if not self._current(token):
                                                break
                                            ok, frame = candidate.read()
                                            if ok and frame is not None:
                                                self.events.put((token, "thumbnail", index, frame.copy()))
                                                break
                                except Exception:
                                    pass  # An unavailable camera must not stop the remaining scan.
                                finally:
                                    if candidate is not None:
                                        candidate.release()
                            self.events.put((token, "done", None, None))
                            continue
                        if value is None:
                            self._publish(token, None, "相机未连接")
                            continue
                        capture = self._open(value)
                        warmup_remaining = self.warmup_frames
                        if not capture.isOpened():
                            capture.release()
                            capture = None
                            self._publish(token, None, "无法打开相机：可能未连接或被其他程序占用")
                            continue
                        with self._lock:
                            self._properties = {prop: capture.get(prop) for prop in (
                                cv2.CAP_PROP_AUTO_EXPOSURE, cv2.CAP_PROP_EXPOSURE, cv2.CAP_PROP_GAIN)}
                    if capture is not None:
                        read_started = time.monotonic()
                        ok, frame = capture.read()
                        if not ok or frame is None:
                            self._publish(generation, None, "相机画面读取失败，请重新选择相机")
                            capture.release()
                            capture = None
                        else:
                            if warmup_remaining:
                                warmup_remaining -= 1
                            elif read_started >= self._minimum_read_time:
                                if self._discard_reads:
                                    self._discard_reads -= 1
                                else:
                                    name = self.aliases.get(self.source, str(self.source))
                                    self._publish(generation, frame, f"已连接：{name}")
                            self._stop.wait(0.01)
                except Exception as error:
                    if capture is not None:
                        capture.release()
                        capture = None
                    self._publish(generation, None, f"相机错误：{error}")
        finally:
            if capture is not None:
                capture.release()
            self.finished.set()


class CameraPicker(QDialog):
    def __init__(self, stream, source_hint="0", parent=None):
        super().__init__(parent)
        self.stream = stream
        self.previous_source = stream.source
        self.scan_token = None
        self.setWindowTitle("选择相机 · 看画面确认")
        self.resize(920, 680)
        layout = QVBoxLayout(self)
        note = QLabel("先扫描缩略图，再点击相机查看实时画面。用手遮住目标镜头，即可确认。\n"
                      "编号可能随拔插变化；扫描不到时可扩大范围，或尝试关闭其他占用相机的软件。")
        note.setWordWrap(True)
        layout.addWidget(note)
        toolbar = QHBoxLayout()
        toolbar.addWidget(QLabel("扫描编号：0 到"))
        self.maximum = QSpinBox()
        self.maximum.setRange(0, 63)
        self.maximum.setValue(15)
        toolbar.addWidget(self.maximum)
        refresh = QPushButton("扫描 / 刷新缩略图")
        refresh.clicked.connect(self.scan)
        toolbar.addWidget(refresh)
        self.source_input = QLineEdit(str(source_hint))
        self.source_input.setPlaceholderText("也可输入相机编号、视频文件或 RTSP 地址")
        toolbar.addWidget(self.source_input, 1)
        preview = QPushButton("预览此来源")
        preview.clicked.connect(self.preview_source)
        toolbar.addWidget(preview)
        layout.addLayout(toolbar)
        self.list = QListWidget()
        self.list.setViewMode(QListWidget.ViewMode.IconMode)
        self.list.setResizeMode(QListWidget.ResizeMode.Adjust)
        self.list.setMovement(QListWidget.Movement.Static)
        self.list.setIconSize(QSize(180, 115))
        self.list.setGridSize(QSize(210, 150))
        self.list.setMinimumHeight(180)
        self.list.itemClicked.connect(self.select_item)
        layout.addWidget(self.list, 1)
        self.preview = QLabel("点击扫描，查找已连接相机")
        self.preview.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.preview.setMinimumSize(400, 240)
        self.preview.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Ignored)
        self.preview.setStyleSheet("background: #132033; color: #D8E2F2; border-radius: 8px;")
        layout.addWidget(self.preview, 2)
        self.status = QLabel()
        self.status.setWordWrap(True)
        layout.addWidget(self.status)
        footer = QHBoxLayout()
        footer.addWidget(QLabel("备注名（仅本次）："))
        self.alias_input = QLineEdit()
        self.alias_input.setPlaceholderText("例如：液位检测相机")
        footer.addWidget(self.alias_input)
        footer.addStretch()
        cancel = QPushButton("取消")
        cancel.clicked.connect(self.reject)
        footer.addWidget(cancel)
        self.use_button = QPushButton("使用此相机")
        self.use_button.setObjectName("primaryButton")
        self.use_button.setEnabled(False)
        self.use_button.clicked.connect(self.accept)
        footer.addWidget(self.use_button)
        layout.addLayout(footer)
        self.timer = QTimer(self)
        self.timer.timeout.connect(self.refresh)
        self.timer.start(50)
        QTimer.singleShot(0, self.scan)

    def scan(self):
        self.list.clear()
        self.preview.clear()
        self.preview.setText("正在逐台获取缩略图…")
        self.use_button.setEnabled(False)
        self.scan_token = self.stream.scan(self.maximum.value())

    def select_item(self, item):
        self.source_input.setText(str(item.data(Qt.ItemDataRole.UserRole)))
        self.preview_source()

    def preview_source(self):
        value = self.source_input.text().strip()
        if not value:
            return
        try:
            source = int(value)
        except ValueError:
            source = value
        self.scan_token = None
        self.preview.clear()
        self.preview.setText("正在连接所选相机…")
        self.use_button.setEnabled(False)
        self.stream.select(source)
        self.alias_input.setText(self.stream.aliases.get(source, ""))

    def refresh(self):
        while True:
            try:
                token, kind, index, frame = self.stream.events.get_nowait()
            except queue.Empty:
                break
            if token != self.scan_token:
                continue
            if kind == "thumbnail":
                item = QListWidgetItem(QIcon(QPixmap.fromImage(camera_image(frame))), f"相机 {index}")
                item.setData(Qt.ItemDataRole.UserRole, index)
                self.list.addItem(item)
            elif kind == "progress":
                self.status.setText(f"正在检查相机 {index}；已找到 {self.list.count()} 台。可随时点击缩略图预览。")
            else:
                self.status.setText(f"扫描完成，找到 {self.list.count()} 台。请选择缩略图；没有找到时可扩大扫描范围。")
        if self.scan_token is None:
            frame, status = self.stream.snapshot()
            self.status.setText(status)
            self.use_button.setEnabled(frame is not None)
            if frame is not None:
                self.preview.setPixmap(QPixmap.fromImage(camera_image(frame)).scaled(
                    self.preview.size(), Qt.AspectRatioMode.KeepAspectRatio,
                    Qt.TransformationMode.SmoothTransformation))
            else:
                self.preview.setText(status)

    def accept(self):
        if self.scan_token is None and self.stream.isOpened():
            alias = self.alias_input.text().strip()
            if alias:
                self.stream.aliases[self.stream.source] = alias
            else:
                self.stream.aliases.pop(self.stream.source, None)
            self.timer.stop()
            super().accept()

    def reject(self):
        self.timer.stop()
        self.stream.select(self.previous_source)
        super().reject()
