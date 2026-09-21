"""第 3 步：信号、槽、页面切换和定时刷新。"""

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


class NavigationWindow(QMainWindow):
    def __init__(self) -> None:
        super().__init__()
        self.setWindowTitle("第 3 步：信号与页面")
        self.resize(900, 560)
        self.frame_count = 0

        root = QWidget()
        layout = QHBoxLayout(root)

        navigation = QVBoxLayout()
        monitor_button = QPushButton("监控页面")
        settings_button = QPushButton("设置页面")
        navigation.addWidget(monitor_button)
        navigation.addWidget(settings_button)
        navigation.addStretch()

        self.pages = QStackedWidget()
        self.pages.addWidget(self._create_monitor_page())
        self.pages.addWidget(self._create_settings_page())

        layout.addLayout(navigation)
        layout.addWidget(self.pages, 1)
        self.setCentralWidget(root)

        # clicked 是信号；setCurrentIndex 是接收信号后执行的槽。
        monitor_button.clicked.connect(lambda: self.pages.setCurrentIndex(0))
        settings_button.clicked.connect(lambda: self.pages.setCurrentIndex(1))

        self.timer = QTimer(self)
        self.timer.setInterval(500)
        self.timer.timeout.connect(self._update_counter)
        self.timer.start()

    def _create_monitor_page(self) -> QWidget:
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.addWidget(QLabel("监控页面"))
        self.counter_label = QLabel("已收到模拟帧：0")
        layout.addWidget(self.counter_label)
        layout.addStretch()
        return page

    @staticmethod
    def _create_settings_page() -> QWidget:
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.addWidget(QLabel("设置页面"))
        layout.addWidget(QLabel("这里以后会放液位阈值、刷新频率等设置。"))
        layout.addStretch()
        return page

    def _update_counter(self) -> None:
        self.frame_count += 1
        self.counter_label.setText(f"已收到模拟帧：{self.frame_count}")


def main() -> int:
    app = QApplication(sys.argv)
    window = NavigationWindow()
    window.show()
    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())

