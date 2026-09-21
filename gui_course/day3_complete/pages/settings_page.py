"""设置页：只收集输入并发出信号，不直接操作数据源。"""

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QFormLayout,
    QFrame,
    QLabel,
    QSlider,
    QSpinBox,
    QVBoxLayout,
    QWidget,
)


class SettingsPage(QWidget):
    interval_changed = Signal(int)
    threshold_changed = Signal(int)

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        layout = QVBoxLayout(self)

        title = QLabel("检测设置")
        title.setObjectName("pageTitle")
        description = QLabel("修改参数后会立即作用于学习版模拟数据。")
        description.setObjectName("mutedText")
        layout.addWidget(title)
        layout.addWidget(description)

        card = QFrame()
        card.setObjectName("settingsCard")
        form = QFormLayout(card)
        form.setContentsMargins(22, 22, 22, 22)
        form.setSpacing(16)

        self.interval_spin = QSpinBox()
        self.interval_spin.setRange(100, 2000)
        self.interval_spin.setSingleStep(100)
        self.interval_spin.setSuffix(" ms")
        self.interval_spin.setValue(400)

        threshold_host = QWidget()
        threshold_layout = QVBoxLayout(threshold_host)
        threshold_layout.setContentsMargins(0, 0, 0, 0)
        self.threshold_slider = QSlider(Qt.Orientation.Horizontal)
        self.threshold_slider.setRange(0, 100)
        self.threshold_spin = QSpinBox()
        self.threshold_spin.setRange(0, 100)
        self.threshold_spin.setSuffix(" %")
        self.threshold_slider.setValue(30)
        self.threshold_spin.setValue(30)
        threshold_layout.addWidget(self.threshold_slider)
        threshold_layout.addWidget(self.threshold_spin)

        form.addRow("模拟刷新间隔", self.interval_spin)
        form.addRow("低液位阈值", threshold_host)
        layout.addWidget(card)
        layout.addStretch()

        self.threshold_slider.valueChanged.connect(self.threshold_spin.setValue)
        self.threshold_spin.valueChanged.connect(self.threshold_slider.setValue)
        self.interval_spin.valueChanged.connect(self.interval_changed)
        self.threshold_spin.valueChanged.connect(self.threshold_changed)

