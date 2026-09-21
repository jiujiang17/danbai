"""摄像头画面组件。"""

from PySide6.QtCore import Qt
from PySide6.QtGui import QPixmap, QResizeEvent
from PySide6.QtWidgets import QFrame, QLabel, QSizePolicy, QVBoxLayout


class CameraPanel(QFrame):
    def __init__(self, camera_id: str, title: str, parent=None) -> None:
        super().__init__(parent)
        self.camera_id = camera_id
        self._source_pixmap = QPixmap()
        self.setObjectName("cameraPanel")
        self.setMinimumSize(210, 135)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(10, 10, 10, 10)
        layout.setSpacing(7)

        self.title_label = QLabel(title)
        self.title_label.setObjectName("panelTitle")
        self.image_label = QLabel("等待画面")
        self.image_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.image_label.setMinimumSize(160, 90)
        self.image_label.setSizePolicy(
            QSizePolicy.Policy.Expanding,
            QSizePolicy.Policy.Expanding,
        )
        self.status_label = QLabel("模拟源：未启动")
        self.status_label.setObjectName("mutedText")

        layout.addWidget(self.title_label)
        layout.addWidget(self.image_label, 1)
        layout.addWidget(self.status_label)

    def set_frame(self, pixmap: QPixmap) -> None:
        self._source_pixmap = pixmap
        self.status_label.setText("模拟源：运行中")
        self._render_frame()

    def _render_frame(self) -> None:
        if self._source_pixmap.isNull():
            return
        target_size = self.image_label.contentsRect().size()
        if target_size.width() < 1 or target_size.height() < 1:
            return
        self.image_label.setPixmap(
            self._source_pixmap.scaled(
                target_size,
                Qt.AspectRatioMode.KeepAspectRatio,
                Qt.TransformationMode.SmoothTransformation,
            )
        )

    def resizeEvent(self, event: QResizeEvent) -> None:  # noqa: N802
        super().resizeEvent(event)
        self._render_frame()

