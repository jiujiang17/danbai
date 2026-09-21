"""第二天完整示例：组件、模拟画面和响应式试管布局。"""

import math
import sys

from PySide6.QtCore import QTimer, Qt
from PySide6.QtGui import QColor, QLinearGradient, QPainter, QPixmap, QResizeEvent
from PySide6.QtWidgets import (
    QApplication,
    QGridLayout,
    QHBoxLayout,
    QMainWindow,
    QSplitter,
    QVBoxLayout,
    QWidget,
)

from .camera_panel import CameraPanel
from .tube_card import TubeCard


STYLE = """
QMainWindow { background: #edf2f7; }
#cameraPanel, #tubeCard {
    background: white;
    border: 1px solid #d8e0ea;
    border-radius: 10px;
}
#tubeCard[lowLevel="true"] { border: 2px solid #ef8354; }
#panelTitle, #cardTitle { color: #172033; font-size: 15px; font-weight: 700; }
#mutedText { color: #667085; }
QProgressBar { border: 0; background: #e7edf4; height: 12px; border-radius: 6px; }
QProgressBar::chunk { background: #2f80ed; border-radius: 6px; }
"""


class MonitorDemo(QMainWindow):
    def __init__(self) -> None:
        super().__init__()
        self.setWindowTitle("第二天：可复用控件")
        self.resize(1180, 760)
        self.setMinimumSize(720, 560)
        self.setStyleSheet(STYLE)
        self._tick = 0
        self._card_columns = 0

        root = QWidget()
        root_layout = QVBoxLayout(root)

        cameras = QSplitter(Qt.Orientation.Horizontal)
        self.main_camera = CameraPanel("主摄像头")
        self.side_camera = CameraPanel("辅助摄像头")
        cameras.addWidget(self.main_camera)
        cameras.addWidget(self.side_camera)
        cameras.setStretchFactor(0, 2)
        cameras.setStretchFactor(1, 1)

        card_host = QWidget()
        self.card_layout = QGridLayout(card_host)
        self.card_layout.setContentsMargins(0, 0, 0, 0)
        self.cards = [TubeCard(number) for number in range(1, 11)]

        root_layout.addWidget(cameras, 3)
        root_layout.addWidget(card_host, 2)
        self.setCentralWidget(root)

        self.timer = QTimer(self)
        self.timer.setInterval(250)
        self.timer.timeout.connect(self._update_demo)
        self.timer.start()

        QTimer.singleShot(0, self._update_layout)

    def _update_layout(self) -> None:
        columns = 2 if self.width() < 900 else 5
        self._apply_card_columns(columns)

    def _apply_card_columns(self, columns: int) -> None:
        if columns == self._card_columns:
            return

        while self.card_layout.count():
            self.card_layout.takeAt(0)
        for index, card in enumerate(self.cards):
            row, column = divmod(index, columns)
            self.card_layout.addWidget(card, row, column)
        for column in range(columns):
            self.card_layout.setColumnStretch(column, 1)
        self._card_columns = columns

    def _update_demo(self) -> None:
        self._tick += 1
        self.main_camera.set_frame(self._make_frame("主摄像头", QColor("#2563eb")))
        self.side_camera.set_frame(self._make_frame("辅助摄像头", QColor("#14b8a6")))

        for index, card in enumerate(self.cards):
            level = round(50 + 45 * math.sin((self._tick + index * 5) / 18))
            card.set_level(level)

    def _make_frame(self, name: str, color: QColor) -> QPixmap:
        """用 QPainter 生成假画面；这里没有读取任何摄像头。"""
        pixmap = QPixmap(960, 540)
        gradient = QLinearGradient(0, 0, pixmap.width(), pixmap.height())
        gradient.setColorAt(0, color.darker(180))
        gradient.setColorAt(1, color.lighter(125))

        painter = QPainter(pixmap)
        painter.fillRect(pixmap.rect(), gradient)
        painter.setPen(Qt.GlobalColor.white)
        painter.drawText(
            pixmap.rect(),
            Qt.AlignmentFlag.AlignCenter,
            f"{name}\n模拟帧 {self._tick}",
        )
        painter.end()
        return pixmap

    def resizeEvent(self, event: QResizeEvent) -> None:  # noqa: N802 - Qt 命名约定
        super().resizeEvent(event)
        self._update_layout()


def main() -> int:
    app = QApplication(sys.argv)
    window = MonitorDemo()
    window.show()
    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())

