"""第 2 步：用布局管理侧栏和主内容区。"""

import sys

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QApplication,
    QFrame,
    QHBoxLayout,
    QLabel,
    QMainWindow,
    QPushButton,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)


class LayoutWindow(QMainWindow):
    def __init__(self) -> None:
        super().__init__()
        self.setWindowTitle("第 2 步：布局")
        self.resize(960, 600)

        root = QWidget()
        root_layout = QHBoxLayout(root)
        root_layout.setContentsMargins(0, 0, 0, 0)
        root_layout.setSpacing(0)

        sidebar = QFrame()
        sidebar.setFixedWidth(190)
        sidebar.setStyleSheet("background: #172033; color: white;")
        sidebar_layout = QVBoxLayout(sidebar)
        sidebar_layout.addWidget(QLabel("  DANBAI LAB"))
        sidebar_layout.addSpacing(24)
        sidebar_layout.addWidget(QPushButton("监控"))
        sidebar_layout.addWidget(QPushButton("设置"))
        sidebar_layout.addStretch()
        sidebar_layout.addWidget(QLabel("  学习模式"))

        content = QFrame()
        content.setStyleSheet("background: #f3f6fa;")
        content_layout = QVBoxLayout(content)
        title = QLabel("实时监控")
        title.setStyleSheet("font-size: 28px; font-weight: 700;")
        content_layout.addWidget(title)

        camera_placeholder = QLabel("主摄像头画面\n（现在只是占位区域）")
        camera_placeholder.setAlignment(Qt.AlignmentFlag.AlignCenter)
        camera_placeholder.setMinimumSize(360, 240)
        camera_placeholder.setSizePolicy(
            QSizePolicy.Policy.Expanding,
            QSizePolicy.Policy.Expanding,
        )
        camera_placeholder.setStyleSheet(
            "background: #101827; color: #cbd5e1; border-radius: 10px;"
        )
        content_layout.addWidget(camera_placeholder, 1)

        root_layout.addWidget(sidebar)
        root_layout.addWidget(content, 1)
        self.setCentralWidget(root)


def main() -> int:
    app = QApplication(sys.argv)
    window = LayoutWindow()
    window.show()
    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())

