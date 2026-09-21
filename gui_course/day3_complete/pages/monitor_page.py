"""主监控页面及其响应式布局。"""

from collections.abc import Iterable

from PySide6.QtCore import QTimer, Qt, Signal
from PySide6.QtGui import QPixmap, QResizeEvent
from PySide6.QtWidgets import (
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QSplitter,
    QVBoxLayout,
    QWidget,
)

from ..models import TubeState
from ..widgets import CameraPanel, TubeCard


class MonitorPage(QWidget):
    pause_requested = Signal(bool)

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self._card_columns = 0
        self._layout_mode = ""

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(12)

        header = QHBoxLayout()
        title_box = QVBoxLayout()
        title = QLabel("实时监控")
        title.setObjectName("pageTitle")
        self.summary_label = QLabel("等待模拟数据")
        self.summary_label.setObjectName("mutedText")
        title_box.addWidget(title)
        title_box.addWidget(self.summary_label)
        self.pause_button = QPushButton("暂停刷新")
        self.pause_button.setCheckable(True)
        self.pause_button.toggled.connect(self._on_pause_toggled)
        header.addLayout(title_box)
        header.addStretch()
        header.addWidget(self.pause_button)
        layout.addLayout(header)

        self.camera_panels = {
            "main": CameraPanel("main", "主摄像头"),
            "upper": CameraPanel("upper", "上层摄像头"),
            "lower": CameraPanel("lower", "下层摄像头"),
        }
        self.aux_splitter = QSplitter()
        self.aux_splitter.addWidget(self.camera_panels["upper"])
        self.aux_splitter.addWidget(self.camera_panels["lower"])
        self.camera_splitter = QSplitter()
        self.camera_splitter.addWidget(self.camera_panels["main"])
        self.camera_splitter.addWidget(self.aux_splitter)
        layout.addWidget(self.camera_splitter, 3)

        card_host = QWidget()
        self.card_layout = QGridLayout(card_host)
        self.card_layout.setContentsMargins(0, 0, 0, 0)
        self.card_layout.setSpacing(8)
        self.cards = {number: TubeCard(number) for number in range(1, 11)}
        layout.addWidget(card_host, 2)

        QTimer.singleShot(0, self._apply_responsive_layout)

    def set_frame(self, camera_id: str, pixmap: QPixmap) -> None:
        panel = self.camera_panels.get(camera_id)
        if panel is not None:
            panel.set_frame(pixmap)

    def set_tube_states(self, states: Iterable[TubeState]) -> None:
        low_count = 0
        for state in states:
            card = self.cards.get(state.number)
            if card is None:
                continue
            card.set_state(state)
            low_count += state.status == "液位偏低"
        self.summary_label.setText(f"10 根试管 · {low_count} 根液位偏低")

    def _on_pause_toggled(self, paused: bool) -> None:
        self.pause_button.setText("继续刷新" if paused else "暂停刷新")
        self.pause_requested.emit(paused)

    def _apply_responsive_layout(self) -> None:
        narrow = self.width() < 1000
        mode = "narrow" if narrow else "wide"
        columns = 2 if narrow else 5

        if mode != self._layout_mode:
            self.camera_splitter.setOrientation(
                Qt.Orientation.Vertical if narrow else Qt.Orientation.Horizontal
            )
            self.aux_splitter.setOrientation(
                Qt.Orientation.Horizontal if narrow else Qt.Orientation.Vertical
            )
            self.camera_splitter.setStretchFactor(0, 2)
            self.camera_splitter.setStretchFactor(1, 1)
            self._layout_mode = mode

        if columns != self._card_columns:
            while self.card_layout.count():
                self.card_layout.takeAt(0)
            for index, card in enumerate(self.cards.values()):
                row, column = divmod(index, columns)
                self.card_layout.addWidget(card, row, column)
            for column in range(columns):
                self.card_layout.setColumnStretch(column, 1)
            self._card_columns = columns

    def resizeEvent(self, event: QResizeEvent) -> None:  # noqa: N802
        super().resizeEvent(event)
        self._apply_responsive_layout()

