import sys
from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
    QMainWindow,
    QApplication
)

class GridWindow(QMainWindow):
    def __init__(self) -> None:
        super().__init__()
        self.setWindowTitle("QGridLayout 示例")
        self.resize(500, 300)

        container = QWidget()
        layout = QGridLayout(container)

        name_label = QLabel("姓名：")

        name_input = QLineEdit()

        age_label = QLabel("年龄：")
        age_input = QLineEdit()

        save_button = QPushButton("保存")
        cancel_button = QPushButton("取消")

        save_button.setSizePolicy(
            QSizePolicy.Policy.Fixed,
            QSizePolicy.Policy.Fixed,
        )

        cancel_button.setSizePolicy(
            QSizePolicy.Policy.Fixed,
            QSizePolicy.Policy.Fixed,
        )

        title = QLabel("用户信息")

        title.setStyleSheet("""
         QLabel {
        background-color: #2563eb;
        color: white;
        font-size: 20px;
        font-weight: bold;
        padding: 12px;
        border-radius: 8px;
         }
            """)
        title.setSizePolicy(
            QSizePolicy.Policy.Fixed,
            QSizePolicy.Policy.Fixed,
        )

        layout.addWidget(title, 0, 0, 1, 2)
        layout.addWidget(name_label, 1, 0)
        layout.addWidget(name_input, 1, 1)

        layout.addWidget(age_label, 2, 0)
        layout.addWidget(age_input, 2, 1)

        layout.addWidget(save_button, 3, 0)
        layout.addWidget(cancel_button, 3, 1)

        layout.setColumnStretch(0, 1)
        layout.setColumnStretch(1, 3)
        layout.setRowStretch(0, 1)
        layout.setRowStretch(1, 10)
        layout.setRowStretch(2, 1)
        layout.setRowStretch(3, 1)
        self.setCentralWidget(container)

class FirstWindow(QMainWindow):
    def __init__(self):
        super(FirstWindow,self).__init__()
        self.setWindowTitle("我的第一个 Danbai GUI")
        self.resize(720,420)

        message = QLabel("hello,world!\n\n下一步：用布局组织更多控件。")

        message.setStyleSheet("font-size: 24px; padding: 40px;")
        self.setCentralWidget(message)

def main():
    app = QApplication(sys.argv)
    window = GridWindow()
    window.show()
    return app.exec()

if __name__ == "__main__":
    raise SystemExit(main())


