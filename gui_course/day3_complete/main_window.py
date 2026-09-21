"""主窗口：组装页面并连接信号，不负责生成业务数据。"""

from PySide6.QtGui import QCloseEvent
from PySide6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QLabel,
    QMainWindow,
    QPushButton,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from .pages import MonitorPage, SettingsPage
from .services import FakeRuntime
from .styles import APP_STYLE


class MainWindow(QMainWindow):
    def __init__(self) -> None:
        super().__init__()
        self.setWindowTitle("Danbai GUI 三天学习版")
        self.resize(1280, 820)
        self.setMinimumSize(760, 640)
        self.setStyleSheet(APP_STYLE)

        root = QWidget()
        root.setObjectName("root")
        root_layout = QHBoxLayout(root)
        root_layout.setContentsMargins(0, 0, 0, 0)
        root_layout.setSpacing(0)

        sidebar = QFrame()
        sidebar.setObjectName("sidebar")
        sidebar.setFixedWidth(190)
        sidebar_layout = QVBoxLayout(sidebar)
        sidebar_layout.setContentsMargins(14, 18, 14, 18)
        brand = QLabel("DANBAI LAB")
        brand.setObjectName("brand")
        sidebar_layout.addWidget(brand)
        sidebar_layout.addSpacing(20)

        self.monitor_button = self._make_nav_button("实时监控")
        self.settings_button = self._make_nav_button("参数设置")
        sidebar_layout.addWidget(self.monitor_button)
        sidebar_layout.addWidget(self.settings_button)
        sidebar_layout.addStretch()
        self.runtime_status = QLabel("● 模拟服务未启动")
        self.runtime_status.setStyleSheet("color: #94a3b8; padding: 8px;")
        sidebar_layout.addWidget(self.runtime_status)

        self.pages = QStackedWidget()
        page_host = QWidget()
        page_layout = QVBoxLayout(page_host)
        page_layout.setContentsMargins(18, 16, 18, 16)
        page_layout.addWidget(self.pages)

        root_layout.addWidget(sidebar)
        root_layout.addWidget(page_host, 1)
        self.setCentralWidget(root)

        self.monitor_page = MonitorPage()
        self.settings_page = SettingsPage()
        self.pages.addWidget(self.monitor_page)
        self.pages.addWidget(self.settings_page)
        self.monitor_button.setChecked(True)

        self.runtime = FakeRuntime(self)
        self._connect_signals()
        self.runtime.start()

    @staticmethod
    def _make_nav_button(text: str) -> QPushButton:
        button = QPushButton(text)
        button.setObjectName("navButton")
        button.setCheckable(True)
        return button

    def _connect_signals(self) -> None:
        self.monitor_button.clicked.connect(lambda: self.show_page(0))
        self.settings_button.clicked.connect(lambda: self.show_page(1))

        self.runtime.frame_ready.connect(self.monitor_page.set_frame)
        self.runtime.tubes_updated.connect(self.monitor_page.set_tube_states)
        self.runtime.running_changed.connect(self._show_runtime_state)
        self.monitor_page.pause_requested.connect(self.runtime.set_paused)
        self.settings_page.interval_changed.connect(self.runtime.set_interval)
        self.settings_page.threshold_changed.connect(self.runtime.set_low_threshold)

    def show_page(self, index: int) -> None:
        if index not in range(self.pages.count()):
            return
        self.pages.setCurrentIndex(index)
        self.monitor_button.setChecked(index == 0)
        self.settings_button.setChecked(index == 1)

    def _show_runtime_state(self, running: bool) -> None:
        text = "● 模拟服务运行中" if running else "● 模拟服务已暂停"
        color = "#86efac" if running else "#fbbf24"
        self.runtime_status.setText(text)
        self.runtime_status.setStyleSheet(f"color: {color}; padding: 8px;")

    def closeEvent(self, event: QCloseEvent) -> None:  # noqa: N802
        self.runtime.stop()
        super().closeEvent(event)

