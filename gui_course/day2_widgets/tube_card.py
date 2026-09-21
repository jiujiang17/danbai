"""单根试管的状态卡片。"""

from PySide6.QtWidgets import QFrame, QLabel, QProgressBar, QVBoxLayout


class TubeCard(QFrame):
    def __init__(self, tube_number: int, parent=None) -> None:
        super().__init__(parent)
        self.tube_number = tube_number
        self.setObjectName("tubeCard")
        self.setMinimumWidth(130)

        layout = QVBoxLayout(self)
        self.name_label = QLabel(f"{tube_number} 号试管")
        self.name_label.setObjectName("cardTitle")

        self.level_bar = QProgressBar()
        self.level_bar.setRange(0, 100)
        self.level_bar.setFormat("%p%")

        self.status_label = QLabel("等待数据")
        self.status_label.setObjectName("mutedText")

        layout.addWidget(self.name_label)
        layout.addWidget(self.level_bar)
        layout.addWidget(self.status_label)

    def set_level(self, level: int, status: str | None = None) -> None:
        """公开方法只接收业务数据，不要求调用者了解内部控件。"""
        safe_level = max(0, min(100, int(level)))
        self.level_bar.setValue(safe_level)
        if status is None:
            status = "液位偏低" if safe_level < 30 else "液位正常"
        self.status_label.setText(status)
        self.setProperty("lowLevel", safe_level < 30)

        # 动态属性变化后，重新应用一次样式。
        self.style().unpolish(self)
        self.style().polish(self)

