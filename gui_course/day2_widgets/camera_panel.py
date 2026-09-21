"""保持宽高比显示图像的可复用控件。"""

from PySide6.QtCore import Qt
from PySide6.QtGui import QPixmap, QResizeEvent
from PySide6.QtWidgets import QFrame, QLabel, QSizePolicy, QVBoxLayout


class CameraPanel(QFrame):
    """一个标题、画面和状态文字组成的摄像头面板。"""

    def __init__(self, title: str, parent=None) -> None:
        super().__init__(parent)
        self._source_pixmap = QPixmap()
        self.setObjectName("cameraPanel")
        self.setMinimumSize(240, 170)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(12, 12, 12, 12)

        self.title_label = QLabel(title)
        self.title_label.setObjectName("panelTitle")

        self.image_label = QLabel("等待模拟画面")
        self.image_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.image_label.setMinimumSize(160, 100)
        self.image_label.setSizePolicy(
            QSizePolicy.Policy.Expanding,
            QSizePolicy.Policy.Expanding,
        )

        self.status_label = QLabel("状态：未启动")
        self.status_label.setObjectName("mutedText")

        layout.addWidget(self.title_label)
        layout.addWidget(self.image_label, 1)
        layout.addWidget(self.status_label)

    def set_frame(self, pixmap: QPixmap) -> None:
        """保存原图并根据当前显示区域缩放。"""
        self._source_pixmap = pixmap
        self.status_label.setText("状态：模拟画面运行中")
        self._render_frame()

    def _render_frame(self) -> None:
        if self._source_pixmap.isNull():
            return
        target = self.image_label.contentsRect().size()
        if target.width() <= 0 or target.height() <= 0:
            return
        scaled = self._source_pixmap.scaled(
            target,
            Qt.AspectRatioMode.KeepAspectRatio,
            Qt.TransformationMode.SmoothTransformation,
        )
        self.image_label.setPixmap(scaled)

    def resizeEvent(self, event: QResizeEvent) -> None:  # noqa: N802 - Qt 命名约定
        super().resizeEvent(event)
        self._render_frame()

