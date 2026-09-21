"""第 1 步：最小的 PySide6 主窗口。"""

import sys

from PySide6.QtWidgets import QApplication, QLabel, QMainWindow


class FirstWindow(QMainWindow):
    def __init__(self) -> None:
        super().__init__()
        self.setWindowTitle("我的第一个 Danbai GUI")
        self.resize(720, 420)

        message = QLabel("你好，PySide6！\n\n下一步：用布局组织更多控件。")
        message.setStyleSheet("font-size: 24px; padding: 40px;")
        self.setCentralWidget(message)


def main() -> int:
    app = QApplication(sys.argv)
    window = FirstWindow()
    window.show()
    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())

