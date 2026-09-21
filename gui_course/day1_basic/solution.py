"""第一天练习参考答案：帮助页、历史页和可暂停计数器。"""

import sys

from PySide6.QtCore import QTimer
from PySide6.QtWidgets import (
    QApplication,
    QHBoxLayout,
    QLabel,
    QMainWindow,
    QPushButton,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)


class DayOneSolution(QMainWindow):
    def __init__(self) -> None:
        super().__init__()
        self.setWindowTitle("第一天练习答案")
        self.resize(900, 560)
        self.count = 0

        root = QWidget()
        root_layout = QHBoxLayout(root)
        nav = QVBoxLayout()
        self.pages = QStackedWidget()

        for title, description in (
            ("监控", "模拟刷新中的监控页面"),
            ("设置", "参数设置页面"),
            ("历史记录", "这里将展示操作历史"),
            ("帮助", "点击左侧按钮可切换页面"),
        ):
            button = QPushButton(title)
            index = self.pages.count()
            button.clicked.connect(
                lambda checked=False, page_index=index: self.pages.setCurrentIndex(page_index)
            )
            nav.addWidget(button)

            page = QWidget()
            page_layout = QVBoxLayout(page)
            page_layout.addWidget(QLabel(f"{title}\n\n{description}"))
            if title == "监控":
                self.counter = QLabel("计数：0")
                self.pause_button = QPushButton("暂停")
                self.pause_button.setCheckable(True)
                self.pause_button.toggled.connect(self._toggle_timer)
                page_layout.addWidget(self.counter)
                page_layout.addWidget(self.pause_button)
            page_layout.addStretch()
            self.pages.addWidget(page)

        nav.addStretch()
        root_layout.addLayout(nav)
        root_layout.addWidget(self.pages, 1)
        self.setCentralWidget(root)

        self.timer = QTimer(self)
        self.timer.setInterval(500)
        self.timer.timeout.connect(self._tick)
        self.timer.start()

    def _tick(self) -> None:
        self.count += 1
        self.counter.setText(f"计数：{self.count}")

    def _toggle_timer(self, paused: bool) -> None:
        self.pause_button.setText("继续" if paused else "暂停")
        if paused:
            self.timer.stop()
        else:
            self.timer.start()


def main() -> int:
    app = QApplication(sys.argv)
    window = DayOneSolution()
    window.show()
    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())

