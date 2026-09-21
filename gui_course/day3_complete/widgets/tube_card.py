"""试管状态卡片。"""

from PySide6.QtWidgets import QFrame, QLabel, QProgressBar, QVBoxLayout

from ..models import TubeState


class TubeCard(QFrame):
    def __init__(self, number: int, parent=None) -> None:
        super().__init__(parent)
        self.number = number
        self.setObjectName("tubeCard")
        self.setMinimumWidth(125)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(10, 9, 10, 9)
        layout.setSpacing(5)

        self.name_label = QLabel(f"{number} 号试管")
        self.name_label.setObjectName("cardTitle")
        self.reagent_label = QLabel("未配置试剂")
        self.reagent_label.setObjectName("mutedText")
        self.level_bar = QProgressBar()
        self.level_bar.setRange(0, 100)
        self.level_bar.setFormat("%p%")
        self.status_label = QLabel("等待数据")

        layout.addWidget(self.name_label)
        layout.addWidget(self.reagent_label)
        layout.addWidget(self.level_bar)
        layout.addWidget(self.status_label)

    def set_state(self, state: TubeState) -> None:
        level = max(0, min(100, state.level))
        self.reagent_label.setText(state.reagent)
        self.level_bar.setValue(level)
        self.status_label.setText(state.status)
        self.setProperty("lowLevel", state.status == "液位偏低")
        self.style().unpolish(self)
        self.style().polish(self)

