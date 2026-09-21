"""无需摄像头和机械臂的模拟数据源。"""

import math

from PySide6.QtCore import QObject, QTimer, Qt, Signal
from PySide6.QtGui import QColor, QLinearGradient, QPainter, QPixmap

from ..models import TubeState


class FakeRuntime(QObject):
    frame_ready = Signal(str, QPixmap)
    tubes_updated = Signal(list)
    running_changed = Signal(bool)

    CAMERA_COLORS = {
        "main": QColor("#2563eb"),
        "upper": QColor("#14b8a6"),
        "lower": QColor("#8b5cf6"),
    }

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.low_threshold = 30
        self._tick = 0
        self._paused = False
        self.timer = QTimer(self)
        self.timer.setInterval(400)
        self.timer.timeout.connect(self._produce_data)

    def start(self) -> None:
        self._paused = False
        self._produce_data()
        self.timer.start()
        self.running_changed.emit(True)

    def stop(self) -> None:
        self.timer.stop()
        self.running_changed.emit(False)

    def set_paused(self, paused: bool) -> None:
        self._paused = paused
        if paused:
            self.timer.stop()
        else:
            self.timer.start()
            self._produce_data()
        self.running_changed.emit(not paused)

    def set_interval(self, milliseconds: int) -> None:
        self.timer.setInterval(max(100, milliseconds))

    def set_low_threshold(self, threshold: int) -> None:
        self.low_threshold = max(0, min(100, threshold))

    def _produce_data(self) -> None:
        if self._paused:
            return
        self._tick += 1

        for camera_id, color in self.CAMERA_COLORS.items():
            self.frame_ready.emit(camera_id, self._make_frame(camera_id, color))

        states = []
        for index in range(10):
            level = round(50 + 45 * math.sin((self._tick + index * 5) / 18))
            states.append(
                TubeState(
                    number=index + 1,
                    level=level,
                    reagent=f"试剂 {(index % 4) + 1}",
                    status="液位偏低" if level < self.low_threshold else "液位正常",
                )
            )
        self.tubes_updated.emit(states)

    def _make_frame(self, camera_id: str, color: QColor) -> QPixmap:
        # 学习版在 GUI 主线程中生成 QPixmap。真实采集应放到 worker 中，
        # 再把安全的数据或 QImage 发送回主线程显示。
        pixmap = QPixmap(960, 540)
        gradient = QLinearGradient(0, 0, pixmap.width(), pixmap.height())
        gradient.setColorAt(0, color.darker(185))
        gradient.setColorAt(1, color.lighter(130))

        painter = QPainter(pixmap)
        painter.fillRect(pixmap.rect(), gradient)
        painter.setPen(Qt.GlobalColor.white)
        painter.drawText(
            pixmap.rect(),
            Qt.AlignmentFlag.AlignCenter,
            f"{camera_id.upper()} CAMERA\n模拟帧 {self._tick}",
        )
        painter.end()
        return pixmap

