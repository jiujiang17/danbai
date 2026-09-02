"""Qt user interface for the tube liquid-level controller."""

from __future__ import annotations

import sys
import uuid
import json
from pathlib import Path
from typing import Callable, Optional

import cv2
from PySide6.QtCore import QEvent, QRect, Qt, QTimer
from PySide6.QtGui import QBrush, QColor, QCloseEvent, QConicalGradient, QIcon, QImage, QPainter, QPalette, QPen, QPixmap
from PySide6.QtWidgets import (
    QApplication, QComboBox, QDialog, QGroupBox, QHBoxLayout, QLabel,
    QFrame, QLineEdit, QMainWindow, QMessageBox, QPushButton, QSplitter,
    QStackedWidget, QTableWidget, QTableWidgetItem, QVBoxLayout, QWidget,
    QGridLayout, QSizePolicy, QInputDialog, QTreeWidget, QTreeWidgetItem, QHeaderView,
    QDoubleSpinBox,
    QStyle, QStyledItemDelegate, QStyleOptionViewItem,
)

from vision_functions import (
    TUBE_ROI_CONFIG_PATH,
    find_central_backlight_panel,
    load_tube_roi_records,
    open_capture,
    parse_camera_source,
    save_tube_roi_records,
    roi_to_panel_coordinates,
)


FIXED_POINT_NAMES = (
    "枪头盘",
    "试剂瓶盘",
    "双层试管架（左臂）",
    "双层试管架（右臂）",
    "垃圾桶",
    "试管盘1号",
    "试管盘2号",
    "试管盘3号",
    "试管盘4号",
)
COORDINATE_FIELDS = ("name", "x", "y", "z", "rx", "ry", "rz")
COORDINATE_HEADINGS = ("点位名称", "X", "Y", "Z", "RX", "RY", "RZ")
REFERENCE_COORDINATE_RECORD_ID = "base_coordinates"
ROI_COLORS = (Qt.GlobalColor.green, Qt.GlobalColor.cyan, Qt.GlobalColor.magenta, Qt.GlobalColor.yellow)
COORDINATE_JSON_PATH = Path("points_json/coordinate_points.json")

APP_STYLE = """
QMainWindow { background: #F4F7FB; }
QWidget { color: #1E293B; font-family: "Microsoft YaHei UI", "Segoe UI", sans-serif; font-size: 14px; }
QFrame#header, QFrame#card, QFrame#tubeItem { background: #FFFFFF; border: 1px solid #E5EAF1; border-radius: 12px; }
QFrame#cameraPreview { background: #172033; border: 1px solid #273653; border-radius: 10px; }
QLabel#eyebrow { color: #64748B; font-size: 12px; font-weight: 600; }
QLabel#pageTitle { color: #10233F; font-size: 24px; font-weight: 700; }
QLabel#cardTitle { color: #172B4D; font-size: 16px; font-weight: 700; }
QLabel#muted, QLabel#tubeState { color: #718096; }
QFrame#tubeItem QLabel#muted { color: #475569; font-size: 13px; font-weight: 500; }
QFrame#tubeItem QLabel#tubeState { color: #334155; font-size: 13px; font-weight: 600; }
QLabel#statusPill { background: #E8F7EF; color: #16834B; border-radius: 12px; padding: 5px 10px; font-weight: 700; }
QLabel#cameraHint { color: #D8E2F2; font-size: 16px; font-weight: 700; }
QLabel#cameraSubHint { color: #91A4C1; }
QLabel#toast { background: #172B4D; color: white; border-radius: 18px; padding: 8px 16px; font-weight: 600; }
QPushButton#navButton { background: transparent; border: none; border-radius: 8px; color: #53657D; padding: 10px 16px; font-weight: 600; }
QPushButton#navButton:hover { background: #EAF1FA; color: #2563EB; }
QPushButton#navButton:checked { background: #E8F0FF; color: #2563EB; }
QPushButton#primaryButton { background: #2563EB; border: none; border-radius: 8px; color: white; padding: 9px 16px; font-weight: 700; }
QPushButton#primaryButton:hover { background: #1D4ED8; }
QFrame#tubeItem:hover { border: 1px solid #93B4F8; background: #F7FAFF; }
QLabel#tubeNumber { color: #2563EB; font-size: 15px; font-weight: 700; }
QLineEdit, QComboBox { background: white; border: 1px solid #CBD5E1; border-radius: 6px; padding: 7px; }
QTableWidget { background: white; border: 1px solid #E5EAF1; border-radius: 8px; gridline-color: #E5EAF1; }
QHeaderView::section { background: #F8FAFC; border: none; border-bottom: 1px solid #E5EAF1; padding: 8px; font-weight: 700; }
"""


def _application() -> QApplication:
    return QApplication.instance() or QApplication(sys.argv)


def _qimage_from_bgr(frame) -> QImage:
    rgb = cv2.cvtColor(frame, cv2.COLOR_BGR2RGB)
    height, width, channels = rgb.shape
    return QImage(rgb.data, width, height, channels * width, QImage.Format.Format_RGB888).copy()


def _scaled_pixmap(image: QImage, size) -> QPixmap:
    return QPixmap.fromImage(image).scaled(size, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation)


class AspectImageLabel(QLabel):
    """Preview label that redraws the source image when its layout size changes."""

    def __init__(self, text: str = "", parent: Optional[QWidget] = None) -> None:
        super().__init__(text, parent)
        self._source_image: Optional[QImage] = None

    def set_source_image(self, image: Optional[QImage]) -> None:
        self._source_image = image
        self._render_source_image()

    def _render_source_image(self) -> None:
        if self._source_image is None or self.contentsRect().size().isEmpty():
            self.setPixmap(QPixmap())
            return
        self.setPixmap(_scaled_pixmap(self._source_image, self.contentsRect().size()))

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        self._render_source_image()


class RunningTubeCard(QFrame):
    """A normal tube card with a soft animated border only while running."""

    def __init__(self) -> None:
        super().__init__()
        self._is_running = False
        self._border_phase = 0
        self._border_timer = QTimer(self)
        self._border_timer.setInterval(40)
        self._border_timer.timeout.connect(self._advance_border)

    def set_running(self, running: bool) -> None:
        if self._is_running == running:
            return
        self._is_running = running
        if running:
            self._border_timer.start()
        else:
            self._border_timer.stop()
            self._border_phase = 0
        self.update()

    def _advance_border(self) -> None:
        # 8° every 40 ms produces one calm 1.8-second loop.
        self._border_phase = (self._border_phase + 8) % 360
        self.update()

    def paintEvent(self, event) -> None:
        super().paintEvent(event)
        if not self._is_running:
            return
        border_rect = self.rect().adjusted(1, 1, -1, -1)
        gradient = QConicalGradient(border_rect.center(), self._border_phase)
        # A narrow light highlight travels over a stable deep-blue border,
        # making the motion legible without using a flashing effect.
        gradient.setColorAt(0.00, QColor("#1D4ED8"))
        gradient.setColorAt(0.10, QColor("#2563EB"))
        gradient.setColorAt(0.18, QColor("#93C5FD"))
        gradient.setColorAt(0.24, QColor("#E0F2FE"))
        gradient.setColorAt(0.30, QColor("#60A5FA"))
        gradient.setColorAt(0.38, QColor("#1D4ED8"))
        gradient.setColorAt(0.78, QColor("#1D4ED8"))
        gradient.setColorAt(0.90, QColor("#2563EB"))
        gradient.setColorAt(1.00, QColor("#1D4ED8"))
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.setOpacity(0.28)
        painter.setPen(QPen(QBrush(gradient), 5))
        painter.drawRoundedRect(border_rect, 11, 11)
        painter.setOpacity(1.0)
        painter.setPen(QPen(QBrush(gradient), 3))
        painter.drawRoundedRect(border_rect, 11, 11)
        painter.end()


COPY_ICON_PATH = Path(__file__).resolve().parent / "assets" / "copy.svg"


def _copy_icon() -> QIcon:
    """Load the copy symbol from SVG so it remains sharp when scaled."""
    return QIcon(str(COPY_ICON_PATH))


class CoordinateNameDelegate(QStyledItemDelegate):
    """Draw the point name and its copy icon once within a table cell."""

    def __init__(self, copy_row, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self._copy_row = copy_row
        self._icon = _copy_icon()

    @staticmethod
    def _button_rect(cell_rect: QRect) -> QRect:
        button_size = 28
        return QRect(cell_rect.left() + 8, cell_rect.center().y() - button_size // 2, button_size, button_size)

    @classmethod
    def _icon_rect(cls, cell_rect: QRect) -> QRect:
        return cls._button_rect(cell_rect).adjusted(6, 6, -6, -6)

    def paint(self, painter: QPainter, option: QStyleOptionViewItem, index) -> None:
        display_option = QStyleOptionViewItem(option)
        self.initStyleOption(display_option, index)
        display_option.text = ""
        display_option.icon = QIcon()
        style = display_option.widget.style() if display_option.widget is not None else QApplication.style()
        style.drawControl(QStyle.ControlElement.CE_ItemViewItem, display_option, painter, display_option.widget)

        button_rect = self._button_rect(option.rect)
        icon_rect = self._icon_rect(option.rect)
        is_highlighted = bool(option.state & (QStyle.StateFlag.State_Selected | QStyle.StateFlag.State_MouseOver))
        painter.save()
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setPen(QPen(QColor("#BFDBFE") if is_highlighted else QColor("#E2E8F0")))
        painter.setBrush(QColor("#DBEAFE") if is_highlighted else QColor("#F1F5F9"))
        painter.drawRoundedRect(button_rect, 7, 7)
        painter.restore()
        self._icon.paint(painter, icon_rect)
        text_rect = option.rect.adjusted(button_rect.width() + 20, 0, 6, 0)
        color_role = (
            QPalette.ColorRole.HighlightedText
            if option.state & QStyle.StateFlag.State_Selected
            else QPalette.ColorRole.Text
        )
        painter.save()
        painter.setPen(option.palette.color(color_role))
        painter.drawText(text_rect, Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignCenter, index.data())
        painter.restore()

    def editorEvent(self, event, model, option, index) -> bool:
        if (
            event.type() in (QEvent.Type.MouseButtonPress, QEvent.Type.MouseButtonRelease)
            and event.button() == Qt.MouseButton.LeftButton
            and self._button_rect(option.rect).contains(event.position().toPoint())
        ):
            if event.type() == QEvent.Type.MouseButtonRelease:
                self._copy_row(index.row())
            return True
        return super().editorEvent(event, model, option, index)


class RoiCanvas(QWidget):
    """Image canvas for selecting up to ten rectangular tube ROIs."""

    def __init__(
        self,
        image: QImage,
        maximum_selections: int = 10,
        label_offset: int = 0,
        panel: Optional[tuple[int, int, int, int]] = None,
    ) -> None:
        super().__init__()
        self.image = image
        self.maximum_selections = maximum_selections
        self.label_offset = label_offset
        self.panel = panel
        self.setFixedSize(image.size())
        self.selected: list[tuple[int, int, int, int]] = []
        self.drag_start = None
        self.pending: Optional[tuple[int, int, int, int]] = None

    def mousePressEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.LeftButton and len(self.selected) < self.maximum_selections:
            self.drag_start = event.position().toPoint()
            self.pending = None
            self.update()

    def mouseMoveEvent(self, event) -> None:
        if self.drag_start is not None:
            self._set_pending(event.position().toPoint())

    def mouseReleaseEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.LeftButton and self.drag_start is not None:
            self._set_pending(event.position().toPoint())
            self.drag_start = None

    def _set_pending(self, endpoint) -> None:
        left, right = sorted((self.drag_start.x(), endpoint.x()))
        top, bottom = sorted((self.drag_start.y(), endpoint.y()))
        width, height = right - left, bottom - top
        self.pending = (left, top, width, height) if width >= 4 and height >= 8 else None
        self.update()

    def confirm_pending(self) -> bool:
        if self.pending is None or len(self.selected) >= self.maximum_selections:
            return False
        self.selected.append(self.pending)
        self.pending = None
        self.update()
        return True

    def undo(self) -> None:
        if self.selected:
            self.selected.pop()
            self.update()

    def reset(self) -> None:
        self.selected.clear()
        self.pending = None
        self.update()

    def paintEvent(self, _event) -> None:
        painter = QPainter(self)
        painter.drawImage(0, 0, self.image)
        if self.panel is not None:
            x, y, width, height = self.panel
            panel_pen = QPen(Qt.GlobalColor.cyan, 2)
            panel_pen.setStyle(Qt.PenStyle.DashLine)
            painter.setPen(panel_pen)
            painter.drawRect(x, y, width, height)
            painter.drawText(x + 4, y + 18, "背光板")
        for index, (x, y, width, height) in enumerate(self.selected):
            painter.setPen(QPen(ROI_COLORS[index % len(ROI_COLORS)], 2))
            painter.drawRect(x, y, width, height)
            painter.drawText(x + 4, y + 16, f"T{self.label_offset + index + 1}")
        if self.pending is not None:
            x, y, width, height = self.pending
            painter.setPen(QPen(Qt.GlobalColor.white, 2))
            painter.drawRect(x, y, width, height)


class TubeRoiSelector(QDialog):
    def __init__(
        self,
        frame,
        maximum_width: int,
        maximum_height: int,
        maximum_selections: int = 10,
        label_offset: int = 0,
        layer_label: str = "试管",
        panel: Optional[tuple[int, int, int, int]] = None,
    ) -> None:
        super().__init__()
        self.setWindowTitle(f"选择{layer_label}区域")
        height, width = frame.shape[:2]
        self.scale = min(maximum_width / width, maximum_height / height, 1.0)
        if self.scale < 1.0:
            frame = cv2.resize(frame, (round(width * self.scale), round(height * self.scale)))
        self.maximum_selections = maximum_selections
        scaled_panel = (
            tuple(round(value * self.scale) for value in panel)
            if panel is not None
            else None
        )
        self.canvas = RoiCanvas(_qimage_from_bgr(frame), maximum_selections, label_offset, scaled_panel)
        layout = QVBoxLayout(self)
        layout.addWidget(QLabel("拖动鼠标框选试管，点击“确认当前框”保存；最多选择 10 个试管。"))
        layout.addWidget(self.canvas)
        controls = QHBoxLayout()
        for text, callback in (("确认当前框", self.confirm_pending), ("撤销上一个", self.canvas.undo), ("重置", self.canvas.reset)):
            button = QPushButton(text)
            button.clicked.connect(callback)
            controls.addWidget(button)
        controls.addStretch()
        self.status = QLabel("已确认 0 / 10")
        controls.addWidget(self.status)
        finish = QPushButton("确认并开始")
        finish.clicked.connect(self.finish)
        controls.addWidget(finish)
        layout.addLayout(controls)
        self.setFixedSize(self.sizeHint())

    def confirm_pending(self) -> None:
        if self.canvas.confirm_pending():
            self.status.setText(f"已确认 {len(self.canvas.selected)} / 10")

    def finish(self) -> None:
        if self.canvas.selected:
            self.accept()
        else:
            QMessageBox.warning(self, "未选择试管", "请至少确认一个试管区域。")


def select_tube_rois_in_gui(
    frame,
    maximum_width: int,
    maximum_height: int,
    maximum_selections: int = 10,
    label_offset: int = 0,
    origin: tuple[int, int] = (0, 0),
    layer_label: str = "试管",
    panel: Optional[tuple[int, int, int, int]] = None,
) -> list[tuple[int, int, int, int]]:
    _application()
    selector = TubeRoiSelector(
        frame, maximum_width, maximum_height, maximum_selections, label_offset, layer_label, panel
    )
    if selector.exec() != QDialog.DialogCode.Accepted:
        raise RuntimeError("未确认任何试管区域，已取消启动。")
    return [
        (
            round(roi[0] / selector.scale) + origin[0],
            round(roi[1] / selector.scale) + origin[1],
            round(roi[2] / selector.scale),
            round(roi[3] / selector.scale),
        )
        for roi in selector.canvas.selected
    ]


class MonitoringGui(QMainWindow):
    """Standalone Qt camera preview window."""

    def __init__(self) -> None:
        super().__init__()
        self.setWindowTitle("蛋白纯化实验监控")
        self.setMinimumSize(1000, 650)
        self.capture: Optional[cv2.VideoCapture] = None
        self.camera_image: Optional[QImage] = None
        self.timer = QTimer(self)
        self.timer.timeout.connect(self.update_frame)
        self._build_layout()

    def _build_layout(self) -> None:
        central = QWidget()
        self.setCentralWidget(central)
        layout = QVBoxLayout(central)
        toolbar = QHBoxLayout()
        toolbar.addWidget(QLabel("摄像头:"))
        self.source_input = QLineEdit("0")
        toolbar.addWidget(self.source_input)
        for text, callback in (("启动预览", self.start_camera), ("停止预览", self.stop_camera)):
            button = QPushButton(text)
            button.clicked.connect(callback)
            toolbar.addWidget(button)
        self.camera_state = QLabel("摄像头未启动")
        toolbar.addWidget(self.camera_state)
        toolbar.addStretch()
        layout.addLayout(toolbar)
        splitter = QSplitter(Qt.Orientation.Horizontal)
        camera_group = QGroupBox("摄像头实时画面")
        camera_layout = QVBoxLayout(camera_group)
        self.camera_label = QLabel("点击“启动预览”打开摄像头")
        self.camera_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.camera_label.setStyleSheet("background: #111; color: white;")
        camera_layout.addWidget(self.camera_label)
        splitter.addWidget(camera_group)
        status_group = QGroupBox("运行状态")
        status_layout = QVBoxLayout(status_group)
        status_layout.addWidget(QLabel("正在运行的点位:"))
        self.current_point = QLabel("未运行")
        self.current_point.setStyleSheet("font-size: 18px; font-weight: bold; color: #0066cc;")
        status_layout.addWidget(self.current_point)
        status_layout.addWidget(QLabel("运行日志:"))
        self.log = QLabel("界面已启动；当前仅为监控模式。")
        self.log.setWordWrap(True)
        status_layout.addWidget(self.log, 1)
        splitter.addWidget(status_group)
        splitter.setSizes((600, 600))
        layout.addWidget(splitter, 1)

    def start_camera(self) -> None:
        self.stop_camera()
        source = self.source_input.text().strip() or "0"
        self.capture = open_capture(parse_camera_source(source), "dshow")
        if not self.capture.isOpened():
            self.capture.release()
            self.capture = None
            self.camera_state.setText("无法打开摄像头")
            return
        self.camera_state.setText(f"预览中：{source}")
        self.timer.start(15)

    def stop_camera(self) -> None:
        self.timer.stop()
        if self.capture is not None:
            self.capture.release()
            self.capture = None
        self.camera_state.setText("摄像头未启动")
        self.camera_label.setPixmap(QPixmap())
        self.camera_label.setText("摄像头已停止")

    def update_frame(self) -> None:
        if self.capture is None:
            return
        ok, frame = self.capture.read()
        if not ok or frame is None:
            self.stop_camera()
            self.camera_state.setText("读取画面失败")
            return
        self.camera_image = _qimage_from_bgr(frame)
        self._render_camera()

    def _render_camera(self) -> None:
        if self.camera_image is not None:
            self.camera_label.setText("")
            self.camera_label.setPixmap(_scaled_pixmap(self.camera_image, self.camera_label.size()))

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        self._render_camera()

    def closeEvent(self, event: QCloseEvent) -> None:
        self.stop_camera()
        event.accept()


class RuntimeGui(QMainWindow):
    """Persistent Qt runtime window updated by main.py's detection loop."""

    def __init__(self) -> None:
        self.app = _application()
        self.app.setStyleSheet(APP_STYLE)
        super().__init__()
        self.setWindowTitle("蛋白纯化实验运行中")
        self.resize(1280, 720)
        self.setMinimumSize(960, 600)
        self.closed = False
        # The GUI starts with robot command dispatch paused.  main.py keeps
        # vision detection and task enqueueing active while this is paused.
        self.scheduling_paused = True
        self.scheduling_started = False
        self._robot_pause_handler = None
        self._camera_exposure_handler: Optional[Callable[[str, Optional[float]], tuple[float, float]]] = None
        self.camera_image: Optional[QImage] = None
        self.latest_frame = None
        self.latest_layer_frames = {0: None, 5: None}
        self.coordinate_point_names = list(FIXED_POINT_NAMES)
        (
            self.coordinate_records,
            self.selected_coordinate_record_id,
            self.applied_coordinate_record_id,
        ) = self._load_coordinate_records()
        self.active_roi_record_id, self.roi_records = load_tube_roi_records()
        self.selected_roi_record_id = self.active_roi_record_id
        self.tube_rois = self._active_roi_rois()
        self.tube_panel_rois = self._active_roi_panel_rois()
        self.editing_tube_rois = dict(self.tube_rois)
        self.editing_tube_panel_rois = dict(self.tube_panel_rois)
        self._build_layout()
        self.show()

    def _build_layout(self) -> None:
        central = QWidget()
        self.setCentralWidget(central)
        layout = QVBoxLayout(central)
        layout.setContentsMargins(28, 24, 28, 28)
        layout.setSpacing(18)

        header = QFrame()
        header.setObjectName("header")
        header_layout = QHBoxLayout(header)
        header_layout.setContentsMargins(22, 16, 22, 16)
        title_layout = QVBoxLayout()
        title_layout.setSpacing(2)
        eyebrow = QLabel("BIOPROCESSING · CONTROL PANEL")
        eyebrow.setObjectName("eyebrow")
        title = QLabel("蛋白纯化实验控制台")
        title.setObjectName("pageTitle")
        title_layout.addWidget(eyebrow)
        title_layout.addWidget(title)
        header_layout.addLayout(title_layout)
        header_layout.addStretch()
        self.mode_label = QLabel("● 等待开始")
        self.mode_label.setObjectName("statusPill")
        header_layout.addWidget(self.mode_label)
        layout.addWidget(header)

        navigation = QHBoxLayout()
        navigation.setSpacing(8)
        self.pages = QStackedWidget()
        work_button = QPushButton("工作信息")
        work_button.setObjectName("navButton")
        work_button.setCheckable(True)
        work_button.clicked.connect(lambda: self._switch_page(0))
        navigation.addWidget(work_button)
        coordinates_button = QPushButton("坐标点位设置")
        coordinates_button.setObjectName("navButton")
        coordinates_button.setCheckable(True)
        coordinates_button.clicked.connect(lambda: self._switch_page(1))
        navigation.addWidget(coordinates_button)
        roi_button = QPushButton("试管框选")
        roi_button.setObjectName("navButton")
        roi_button.setCheckable(True)
        roi_button.clicked.connect(lambda: self._switch_page(2))
        navigation.addWidget(roi_button)
        self.navigation_buttons = (work_button, coordinates_button, roi_button)
        navigation.addStretch()
        layout.addLayout(navigation)
        self.monitor_page = self._build_monitor_page()
        self.coordinate_page = self._build_coordinate_page()
        self.roi_page = self._build_roi_page()
        self.pages.addWidget(self.monitor_page)
        self.pages.addWidget(self.coordinate_page)
        self.pages.addWidget(self.roi_page)
        layout.addWidget(self.pages, 1)
        self._switch_page(0)
        self._refresh_run_control()

    def _switch_page(self, index: int) -> None:
        """Switch content pages and synchronize the selected navigation button."""
        self.pages.setCurrentIndex(index)
        for button_index, button in enumerate(self.navigation_buttons):
            button.setChecked(button_index == index)

    def _build_monitor_page(self) -> QWidget:
        page = QWidget()
        layout = QHBoxLayout(page)
        layout.setContentsMargins(4, 4, 4, 4)
        layout.setSpacing(16)

        camera_group = QFrame()
        camera_group.setObjectName("card")
        camera_layout = QVBoxLayout(camera_group)
        camera_layout.setContentsMargins(20, 18, 20, 20)
        camera_title = QLabel("摄像头实时画面")
        camera_title.setObjectName("cardTitle")
        camera_layout.addWidget(camera_title)
        camera_note = QLabel("液位检测与试管区域标注实时显示")
        camera_note.setObjectName("muted")
        camera_layout.addWidget(camera_note)

        self.runtime_preview = QFrame()
        self.runtime_preview.setObjectName("cameraPreview")
        preview_layout = QVBoxLayout(self.runtime_preview)
        preview_layout.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.camera_placeholder = QWidget()
        placeholder_layout = QVBoxLayout(self.camera_placeholder)
        placeholder_layout.setAlignment(Qt.AlignmentFlag.AlignCenter)
        camera_icon = QLabel("◉")
        camera_icon.setAlignment(Qt.AlignmentFlag.AlignCenter)
        camera_icon.setStyleSheet("color: #6D87AD; font-size: 44px;")
        placeholder_layout.addWidget(camera_icon)
        self.image_label = QLabel("等待摄像头画面")
        self.image_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.image_label.setObjectName("cameraHint")
        placeholder_layout.addWidget(self.image_label)
        camera_hint = QLabel("连接设备后，实时预览会显示在这里")
        camera_hint.setObjectName("cameraSubHint")
        camera_hint.setAlignment(Qt.AlignmentFlag.AlignCenter)
        placeholder_layout.addWidget(camera_hint)
        preview_layout.addWidget(self.camera_placeholder, 1)
        self.runtime_image_label = QLabel()
        self.runtime_image_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.runtime_image_label.setSizePolicy(
            QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding
        )
        self.runtime_image_label.setMinimumSize(1, 1)
        self.runtime_image_label.hide()
        preview_layout.addWidget(self.runtime_image_label, 1)
        camera_layout.addWidget(self.runtime_preview, 1)
        camera_footer = QHBoxLayout()
        source_status = QLabel("● 实时视频源已连接")
        source_status.setStyleSheet("color: #16834B; font-weight: 600;")
        camera_footer.addWidget(source_status)
        camera_footer.addStretch()
        camera_footer.addWidget(QLabel("当前框选层"))
        self.current_layer_selector = QComboBox()
        self.current_layer_selector.addItems(("上层 T1-T5", "下层 T6-T10"))
        if self.tube_rois and not any(index <= 5 for index in self.tube_rois):
            self.current_layer_selector.setCurrentIndex(1)
        self.current_layer_selector.currentIndexChanged.connect(self._update_current_layer_status)
        camera_footer.addWidget(self.current_layer_selector)
        select_current_layer = QPushButton("框选当前层")
        select_current_layer.clicked.connect(self._select_current_roi_layer)
        camera_footer.addWidget(select_current_layer)
        camera_layout.addLayout(camera_footer)
        layout.addWidget(camera_group, 4)

        task_group = QFrame()
        task_group.setObjectName("card")
        task_layout = QVBoxLayout(task_group)
        task_layout.setContentsMargins(20, 18, 20, 20)
        task_header = QHBoxLayout()
        task_title = QLabel("试管当前信息")
        task_title.setObjectName("cardTitle")
        task_header.addWidget(task_title)
        task_header.addStretch()
        self.run_control_button = QPushButton()
        self.run_control_button.setObjectName("primaryButton")
        self.run_control_button.clicked.connect(self.toggle_pause)
        task_header.addWidget(self.run_control_button)
        task_layout.addLayout(task_header)
        task_note = QLabel("液位状态与任务调度会随检测画面更新")
        task_note.setObjectName("muted")
        task_layout.addWidget(task_note)

        tubes_grid = QGridLayout()
        tubes_grid.setHorizontalSpacing(10)
        tubes_grid.setVerticalSpacing(10)
        self.tube_cards: dict[int, RunningTubeCard] = {}
        self.tube_sample_labels: dict[int, QLabel] = {}
        self.tube_state_labels: dict[int, QLabel] = {}
        for index in range(10):
            tube_item = RunningTubeCard()
            tube_item.setObjectName("tubeItem")
            tube_item.setMinimumHeight(88)
            tube_layout = QVBoxLayout(tube_item)
            tube_layout.setContentsMargins(10, 8, 10, 8)
            tube_layout.setSpacing(2)
            tube_number = QLabel(f"试管 {index + 1:02d}")
            tube_number.setObjectName("tubeNumber")
            tube_layout.addWidget(tube_number)
            tube_info = QLabel("样本：")
            tube_info.setObjectName("muted")
            tube_info.setWordWrap(True)
            tube_layout.addWidget(tube_info)
            tube_state = QLabel("状态：等待加试剂")
            tube_state.setObjectName("tubeState")
            tube_state.setWordWrap(True)
            tube_layout.addWidget(tube_state)
            self.tube_sample_labels[index + 1] = tube_info
            self.tube_state_labels[index + 1] = tube_state
            self.tube_cards[index + 1] = tube_item
            tubes_grid.addWidget(tube_item, index // 5, index % 5)
        for column in range(5):
            tubes_grid.setColumnStretch(column, 1)
        tubes_grid.setRowStretch(0, 1)
        tubes_grid.setRowStretch(1, 1)
        task_layout.addLayout(tubes_grid, 1)
        task_footer = QLabel("提示：实时更新每个试管的液位与任务状态。")
        task_footer.setObjectName("muted")
        task_layout.addWidget(task_footer)
        stop_button = QPushButton("停止运行")
        stop_button.clicked.connect(self.close)
        task_layout.addWidget(stop_button)
        layout.addWidget(task_group, 8)
        return page

    def _build_coordinate_page(self) -> QWidget:
        page = QWidget()
        layout = QVBoxLayout(page)
        title = QLabel("点位坐标设置")
        title.setStyleSheet("font-size: 24px; font-weight: bold;")
        layout.addWidget(title)
        layout.addWidget(QLabel("上方输入的 X/Y/Z 单位为 mm；表格内双击修改时单位为 m，按 Enter 自动保存。"))
        splitter = QSplitter(Qt.Orientation.Horizontal)
        menu_panel = QFrame()
        menu_panel.setMinimumWidth(420)
        menu_layout = QVBoxLayout(menu_panel)
        menu_layout.addWidget(QLabel("坐标点位"))
        self.coordinate_tree = QTreeWidget()
        self.coordinate_tree.setHeaderLabels(("坐标记录 / 点位", "状态"))
        coordinate_tree_header = self.coordinate_tree.header()
        coordinate_tree_header.setSectionResizeMode(0, QHeaderView.ResizeMode.Fixed)
        self.coordinate_tree.setColumnWidth(0, 250)
        coordinate_tree_header.setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        self.coordinate_tree.itemSelectionChanged.connect(self._select_coordinate_record_from_tree)
        menu_layout.addWidget(self.coordinate_tree, 1)
        point_controls = QHBoxLayout()
        add_record = QPushButton("新增坐标记录")
        add_record.clicked.connect(self._add_coordinate_record)
        point_controls.addWidget(add_record)
        self.delete_coordinate_record_button = QPushButton("删除坐标记录")
        self.delete_coordinate_record_button.clicked.connect(self._delete_selected_coordinate_record)
        point_controls.addWidget(self.delete_coordinate_record_button)
        self.apply_coordinate_button = QPushButton("应用当前坐标")
        self.apply_coordinate_button.clicked.connect(self._apply_selected_coordinate_record)
        point_controls.addWidget(self.apply_coordinate_button)
        menu_layout.addLayout(point_controls)
        splitter.addWidget(menu_panel)

        editor_panel = QFrame()
        editor_layout = QVBoxLayout(editor_panel)
        input_group = QGroupBox("坐标输入")
        inputs = QGridLayout(input_group)
        self.coordinate_inputs: dict[str, QLineEdit | QComboBox] = {}
        for column, (name, heading) in enumerate(zip(COORDINATE_FIELDS, COORDINATE_HEADINGS)):
            inputs.addWidget(QLabel(heading), 0, column)
            if name == "name":
                entry = QComboBox()
                entry.addItems(self.coordinate_point_names)
            else:
                entry = QLineEdit()
                entry.returnPressed.connect(self._save_coordinate_input)
            self.coordinate_inputs[name] = entry
            inputs.addWidget(entry, 1, column)
        inputs.addWidget(QLabel("快速粘贴 X,Y,Z,RX,RY,RZ"), 2, 0)
        self.coordinate_paste_input = QLineEdit()
        self.coordinate_paste_input.textChanged.connect(self._apply_pasted_coordinates)
        self.coordinate_paste_input.returnPressed.connect(self._save_coordinate_input)
        inputs.addWidget(self.coordinate_paste_input, 2, 1, 1, 6)
        editor_layout.addWidget(input_group)
        self.coordinate_table = QTableWidget(len(self.coordinate_point_names), len(COORDINATE_FIELDS))
        self.coordinate_table.setHorizontalHeaderLabels(COORDINATE_HEADINGS)
        self.coordinate_table.verticalHeader().setVisible(False)
        self.coordinate_table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self.coordinate_table.setSelectionMode(QTableWidget.SelectionMode.SingleSelection)
        self.coordinate_table.setMouseTracking(True)
        self.coordinate_table.viewport().setMouseTracking(True)
        self.coordinate_table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.coordinate_table.setItemDelegateForColumn(0, CoordinateNameDelegate(self._copy_coordinate_row, self.coordinate_table))
        for row, point_name in enumerate(self.coordinate_point_names):
            self._set_coordinate_row(row, (point_name, "--", "--", "--", "--", "--", "--"))
        self._load_selected_coordinate_record()
        self._refresh_coordinate_tree()
        self.coordinate_table.itemSelectionChanged.connect(self._load_selected_coordinate)
        self.coordinate_table.itemChanged.connect(self._save_edited_coordinate_cell)
        coordinate_header = self.coordinate_table.horizontalHeader()
        # The left column contains longer labels such as “双层试管架（左臂）”.
        # Keep it wide enough while allowing the six coordinate columns to share
        # the remaining horizontal space.
        coordinate_header.setSectionResizeMode(0, QHeaderView.ResizeMode.Fixed)
        self.coordinate_table.setColumnWidth(0, 260)
        for column in range(1, len(COORDINATE_FIELDS)):
            coordinate_header.setSectionResizeMode(column, QHeaderView.ResizeMode.Stretch)
        editor_layout.addWidget(self.coordinate_table, 1)
        splitter.addWidget(editor_panel)
        splitter.setSizes((420, 860))
        layout.addWidget(splitter, 1)
        self._update_coordinate_record_controls()
        return page

    def _build_roi_page(self) -> QWidget:
        page = QWidget()
        layout = QVBoxLayout(page)
        title = QLabel("试管框选记录")
        title.setStyleSheet("font-size: 24px; font-weight: bold;")
        layout.addWidget(title)
        note = QLabel("新增记录后，分别框选上层 T1-T5 或下层 T6-T10；当前打开的记录会用于运行控制。")
        note.setObjectName("muted")
        layout.addWidget(note)

        exposure_panel = QFrame()
        exposure_panel.setObjectName("card")
        exposure_layout = QHBoxLayout(exposure_panel)
        exposure_layout.setContentsMargins(14, 10, 14, 10)
        exposure_layout.addWidget(QLabel("相机曝光"))
        self.exposure_mode_selector = QComboBox()
        self.exposure_mode_selector.addItem("自动曝光", "auto")
        self.exposure_mode_selector.addItem("手动曝光", "manual")
        self.exposure_mode_selector.currentIndexChanged.connect(self._update_exposure_control_state)
        exposure_layout.addWidget(self.exposure_mode_selector)
        exposure_layout.addWidget(QLabel("曝光值"))
        self.exposure_value_input = QDoubleSpinBox()
        # DirectShow cameras commonly use negative exposure stops. Keep the
        # range broad because UVC drivers do not share one fixed scale.
        self.exposure_value_input.setRange(-20.0, 20.0)
        self.exposure_value_input.setDecimals(1)
        self.exposure_value_input.setSingleStep(0.1)
        self.exposure_value_input.setValue(-6.0)
        self.exposure_value_input.setToolTip("手动曝光值；数值范围由相机驱动决定。")
        exposure_layout.addWidget(self.exposure_value_input)
        self.apply_exposure_button = QPushButton("应用曝光")
        self.apply_exposure_button.clicked.connect(self._apply_camera_exposure)
        exposure_layout.addWidget(self.apply_exposure_button)
        self.exposure_status = QLabel("等待相机连接")
        self.exposure_status.setObjectName("muted")
        exposure_layout.addWidget(self.exposure_status, 1)
        layout.addWidget(exposure_panel)
        self._update_exposure_control_state()

        splitter = QSplitter(Qt.Orientation.Horizontal)
        records_panel = QFrame()
        records_panel.setMinimumWidth(460)
        records_layout = QVBoxLayout(records_panel)
        records_layout.addWidget(QLabel("框选记录"))
        self.roi_tree = QTreeWidget()
        self.roi_tree.setHeaderLabels(("记录 / 试管", "状态"))
        self.roi_tree.setColumnWidth(0, 250)
        self.roi_tree.header().setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        self.roi_tree.itemSelectionChanged.connect(self._select_roi_record_from_tree)
        records_layout.addWidget(self.roi_tree, 1)
        record_controls = QHBoxLayout()
        add_record = QPushButton("新增记录")
        add_record.clicked.connect(self._add_roi_record)
        record_controls.addWidget(add_record)
        delete_record = QPushButton("删除记录")
        delete_record.clicked.connect(self._delete_active_roi_record)
        record_controls.addWidget(delete_record)
        records_layout.addLayout(record_controls)
        splitter.addWidget(records_panel)

        detail_panel = QFrame()
        detail_layout = QVBoxLayout(detail_panel)
        self.roi_detail_title = QLabel("请选择一条框选记录")
        self.roi_detail_title.setObjectName("cardTitle")
        detail_layout.addWidget(self.roi_detail_title)
        layer_previews = QHBoxLayout()
        self.upper_roi_screenshot = self._make_layer_screenshot("上层 T1-T5")
        self.lower_roi_screenshot = self._make_layer_screenshot("下层 T6-T10")
        layer_previews.addWidget(self.upper_roi_screenshot, 1)
        layer_previews.addWidget(self.lower_roi_screenshot, 1)
        detail_layout.addLayout(layer_previews, 1)
        self.roi_status = QLabel()
        self.roi_status.setWordWrap(True)
        detail_layout.addWidget(self.roi_status)
        apply_record = QPushButton("应用此记录到运行")
        apply_record.setObjectName("primaryButton")
        apply_record.clicked.connect(self._apply_selected_roi_record)
        detail_layout.addWidget(apply_record)
        layer_controls = QHBoxLayout()
        for text, callback in (
            ("重新框选上层", lambda: self._select_roi_layer(0)),
            ("重新框选下层", lambda: self._select_roi_layer(5)),
            ("删除上层", lambda: self._delete_roi_layer(0)),
            ("删除下层", lambda: self._delete_roi_layer(5)),
        ):
            button = QPushButton(text)
            button.clicked.connect(callback)
            layer_controls.addWidget(button)
        detail_layout.addLayout(layer_controls)
        splitter.addWidget(detail_panel)
        splitter.setSizes((520, 900))
        layout.addWidget(splitter, 1)
        self._refresh_roi_page()
        return page

    def _make_layer_screenshot(self, title: str) -> QFrame:
        panel = QFrame()
        panel.setObjectName("cameraPreview")
        layout = QVBoxLayout(panel)
        heading = QLabel(title)
        heading.setAlignment(Qt.AlignmentFlag.AlignCenter)
        heading.setStyleSheet("color: #D8E2F2; font-weight: 700;")
        layout.addWidget(heading)
        image = AspectImageLabel("未框选")
        image.setAlignment(Qt.AlignmentFlag.AlignCenter)
        image.setStyleSheet("color: #91A4C1;")
        image.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        layout.addWidget(image, 1)
        if title.startswith("上层"):
            self.upper_roi_image = image
        else:
            self.lower_roi_image = image
        return panel

    def _record_by_id(self, record_id: Optional[str]) -> Optional[dict[str, object]]:
        return next((record for record in self.roi_records if record["id"] == record_id), None)

    def _active_roi_record(self) -> Optional[dict[str, object]]:
        return self._record_by_id(self.active_roi_record_id)

    def _selected_roi_record(self) -> Optional[dict[str, object]]:
        return self._record_by_id(self.selected_roi_record_id)

    @staticmethod
    def _rois_for_record(record: Optional[dict[str, object]]) -> dict[int, tuple[int, int, int, int]]:
        if record is None:
            return {}
        return {int(entry["index"]): tuple(int(value) for value in entry["roi"]) for entry in record["tubes"]}

    def _active_roi_rois(self) -> dict[int, tuple[int, int, int, int]]:
        return self._rois_for_record(self._active_roi_record())

    @staticmethod
    def _panel_rois_for_record(record: Optional[dict[str, object]]) -> dict[int, tuple[float, float, float, float]]:
        if record is None:
            return {}
        panel_rois = {}
        for entry in record["tubes"]:
            try:
                panel_rois[int(entry["index"])] = tuple(float(value) for value in entry["panel_roi"])
            except (KeyError, TypeError, ValueError):
                continue
        return panel_rois

    def _active_roi_panel_rois(self) -> dict[int, tuple[float, float, float, float]]:
        return self._panel_rois_for_record(self._active_roi_record())

    def _save_roi_records(
        self,
        update_screenshot_layer: Optional[int] = None,
        panel: Optional[tuple[int, int, int, int]] = None,
    ) -> None:
        record = self._selected_roi_record()
        if record is not None:
            record["tubes"] = [
                {
                    "index": index,
                    "layer": "upper" if index <= 5 else "lower",
                    "roi": list(roi),
                    **(
                        {"panel_roi": list(self.editing_tube_panel_rois[index])}
                        if index in self.editing_tube_panel_rois
                        else {}
                    ),
                }
                for index, roi in sorted(self.editing_tube_rois.items())
            ]
            if update_screenshot_layer is not None:
                layer_frame = self.latest_layer_frames[update_screenshot_layer]
                if layer_frame is not None:
                    layer_name = "upper" if update_screenshot_layer == 0 else "lower"
                    screenshot = layer_frame.copy()
                    for index, (x, y, width, height) in self.editing_tube_rois.items():
                        if (index <= 5) != (update_screenshot_layer == 0):
                            continue
                        cv2.rectangle(screenshot, (x, y), (x + width, y + height), (0, 255, 0), 2)
                        cv2.putText(screenshot, f"T{index}", (x + 4, y + 20), cv2.FONT_HERSHEY_SIMPLEX, 0.6, (0, 255, 0), 2)
                    if panel is not None:
                        x, y, width, height = panel
                        cv2.rectangle(screenshot, (x, y), (x + width, y + height), (255, 255, 0), 2)
                        cv2.putText(screenshot, "PANEL", (x + 4, y + 20), cv2.FONT_HERSHEY_SIMPLEX, 0.6, (255, 255, 0), 2)
                    filename = f"tube_roi_{record['id']}_{layer_name}.png"
                    TUBE_ROI_CONFIG_PATH.parent.mkdir(parents=True, exist_ok=True)
                    cv2.imwrite(str(TUBE_ROI_CONFIG_PATH.parent / filename), screenshot)
                    record.setdefault("layer_screenshots", {})[layer_name] = filename
                    record.setdefault("layer_frame_sizes", {})[layer_name] = [layer_frame.shape[1], layer_frame.shape[0]]
        if self.selected_roi_record_id == self.active_roi_record_id:
            self.tube_rois = dict(self.editing_tube_rois)
            self.tube_panel_rois = dict(self.editing_tube_panel_rois)
        save_tube_roi_records(self.roi_records, self.active_roi_record_id, TUBE_ROI_CONFIG_PATH)

    def _add_roi_record(self) -> None:
        name, accepted = QInputDialog.getText(self, "新增框选记录", "记录名称")
        name = name.strip()
        if not accepted or not name:
            return
        if any(record["name"] == name for record in self.roi_records):
            QMessageBox.warning(self, "名称重复", "请使用不同的记录名称。")
            return
        record = {
            "id": uuid.uuid4().hex,
            "name": name,
            "tubes": [],
            "frame_size": None,
            "screenshot": None,
            "layer_screenshots": {},
            "layer_frame_sizes": {},
        }
        self.roi_records.append(record)
        self.selected_roi_record_id = str(record["id"])
        self.editing_tube_rois = {}
        self.editing_tube_panel_rois = {}
        self._save_roi_records()
        self._refresh_roi_page()

    def _delete_active_roi_record(self) -> None:
        record = self._selected_roi_record()
        if record is None:
            return
        answer = QMessageBox.question(self, "删除框选记录", f"删除“{record['name']}”及其框选数据？")
        if answer != QMessageBox.StandardButton.Yes:
            return
        screenshot_names = [record.get("screenshot")]
        layer_screenshots = record.get("layer_screenshots", {})
        if isinstance(layer_screenshots, dict):
            screenshot_names.extend(layer_screenshots.values())
        for screenshot_name in screenshot_names:
            if isinstance(screenshot_name, str):
                screenshot_path = TUBE_ROI_CONFIG_PATH.parent / screenshot_name
                if screenshot_path.is_file():
                    screenshot_path.unlink()
        self.roi_records.remove(record)
        if self.active_roi_record_id == record["id"]:
            self.active_roi_record_id = str(self.roi_records[0]["id"]) if self.roi_records else None
        self.selected_roi_record_id = self.active_roi_record_id
        self.tube_rois = self._active_roi_rois()
        self.tube_panel_rois = self._active_roi_panel_rois()
        self.editing_tube_rois = dict(self.tube_rois)
        self.editing_tube_panel_rois = dict(self.tube_panel_rois)
        self._save_roi_records()
        self._refresh_roi_page()

    def _update_current_layer_status(self, _index: int) -> None:
        layer = self.current_layer_selector.currentText()
        self.current_layer_selector.setToolTip(f"当前将框选：{layer}")

    def current_layer_offset(self) -> int:
        """Return the first one-based tube slot of the selected camera layer minus one."""
        return self.current_layer_selector.currentIndex() * 5

    def _select_current_roi_layer(self) -> None:
        self._switch_page(2)
        self._select_roi_layer(self.current_layer_selector.currentIndex() * 5)

    def _select_roi_layer(self, offset: int) -> None:
        if hasattr(self, "current_layer_selector"):
            self.current_layer_selector.setCurrentIndex(offset // 5)
        if self._selected_roi_record() is None:
            QMessageBox.warning(self, "未选择记录", "请先新增或选择一条框选记录。")
            return
        if self.latest_frame is None:
            QMessageBox.warning(self, "没有画面", "等待摄像头画面后再进行框选。")
            return
        selection_frame = self.latest_layer_frames[offset]
        if selection_frame is None:
            QMessageBox.warning(self, "没有该层画面", "请先在工作信息中选择该层，并等待该层的实时相机画面。")
            return
        panel = find_central_backlight_panel(selection_frame)
        if panel is None:
            QMessageBox.warning(self, "未识别到背光板", "请调整画面，确认背光板完整可见后再进行框选。")
            return
        origin = (0, 0)
        try:
            selected = select_tube_rois_in_gui(
                selection_frame,
                1280,
                720,
                maximum_selections=5,
                label_offset=offset,
                origin=origin,
                layer_label="下层试管" if offset == 5 else "上层试管",
                panel=panel,
            )
        except RuntimeError as error:
            QMessageBox.information(self, "框选未保存", str(error))
            return
        if not selected:
            return
        selected.sort(key=lambda roi: roi[0])
        for index in range(offset + 1, offset + 6):
            self.editing_tube_rois.pop(index, None)
            self.editing_tube_panel_rois.pop(index, None)
        for index, roi in enumerate(selected, start=offset + 1):
            self.editing_tube_rois[index] = roi
            self.editing_tube_panel_rois[index] = roi_to_panel_coordinates(roi, panel)
        self._save_roi_records(update_screenshot_layer=offset, panel=panel)
        self._refresh_roi_page()

    def _delete_roi_layer(self, offset: int) -> None:
        for index in range(offset + 1, offset + 6):
            self.editing_tube_rois.pop(index, None)
            self.editing_tube_panel_rois.pop(index, None)
        self._save_roi_records(update_screenshot_layer=offset)
        self._refresh_roi_page()

    def _refresh_roi_page(self) -> None:
        if not hasattr(self, "roi_tree"):
            return
        self.roi_tree.blockSignals(True)
        self.roi_tree.clear()
        selected_item = None
        for record in self.roi_records:
            rois = {int(entry["index"]): entry["roi"] for entry in record["tubes"]}
            item = QTreeWidgetItem([str(record["name"]), f"{len(rois)}/10 已框选"])
            item.setData(0, Qt.ItemDataRole.UserRole, record["id"])
            for index in sorted(rois):
                layer = "上层" if index <= 5 else "下层"
                child = QTreeWidgetItem([f"T{index} ({layer})", ", ".join(map(str, rois[index]))])
                item.addChild(child)
            self.roi_tree.addTopLevelItem(item)
            item.setExpanded(True)
            if record["id"] == self.selected_roi_record_id:
                selected_item = item
        if selected_item is not None:
            self.roi_tree.setCurrentItem(selected_item)
        self.roi_tree.blockSignals(False)
        self._show_selected_roi_record()

    def _select_roi_record_from_tree(self) -> None:
        item = self.roi_tree.currentItem()
        if item is None:
            return
        root = item if item.parent() is None else item.parent()
        record_id = root.data(0, Qt.ItemDataRole.UserRole)
        if record_id == self.selected_roi_record_id:
            return
        self.selected_roi_record_id = str(record_id)
        self.editing_tube_rois = self._rois_for_record(self._selected_roi_record())
        self.editing_tube_panel_rois = self._panel_rois_for_record(self._selected_roi_record())
        self._show_selected_roi_record()

    def _apply_selected_roi_record(self) -> None:
        if self._selected_roi_record() is None:
            return
        self.active_roi_record_id = self.selected_roi_record_id
        self.tube_rois = dict(self.editing_tube_rois)
        self.tube_panel_rois = dict(self.editing_tube_panel_rois)
        self._save_roi_records()
        self._show_selected_roi_record()

    def _show_selected_roi_record(self) -> None:
        record = self._selected_roi_record()
        if record is None:
            self.roi_detail_title.setText("请选择或新增一条框选记录")
            self.roi_status.setText("当前没有保存的框选记录。")
            self._set_layer_preview(self.upper_roi_image, None, {}, range(1, 6))
            self._set_layer_preview(self.lower_roi_image, None, {}, range(6, 11))
            return
        self.roi_detail_title.setText(f"记录：{record['name']}")
        tubes = ", ".join(f"T{index}" for index in sorted(self.editing_tube_rois)) or "尚未框选"
        applied = "是" if record["id"] == self.active_roi_record_id else "否"
        self.roi_status.setText(f"已框选：{tubes}。当前应用于 main.py：{applied}。")
        screenshots = record.get("layer_screenshots", {})
        if not isinstance(screenshots, dict):
            screenshots = {}
        legacy_screenshot = record.get("screenshot")
        upper_image = self._load_layer_screenshot(screenshots.get("upper", legacy_screenshot))
        lower_image = self._load_layer_screenshot(screenshots.get("lower", legacy_screenshot))
        self._set_layer_preview(self.upper_roi_image, upper_image, self.editing_tube_rois, range(1, 6))
        self._set_layer_preview(self.lower_roi_image, lower_image, self.editing_tube_rois, range(6, 11))

    @staticmethod
    def _load_layer_screenshot(filename: object) -> Optional[QImage]:
        if not isinstance(filename, str):
            return None
        path = TUBE_ROI_CONFIG_PATH.parent / filename
        return QImage(str(path)) if path.is_file() else None

    def _set_layer_preview(self, label: AspectImageLabel, image: Optional[QImage], rois: dict[int, tuple[int, int, int, int]], indices: range) -> None:
        layer_rois = [rois[index] for index in indices if index in rois]
        if image is None or not layer_rois:
            label.set_source_image(None)
            label.setText("未框选" if not layer_rois else "暂无截图")
            return
        label.setText("")
        label.set_source_image(image)

    def _set_coordinate_row(self, row: int, values: tuple[str, ...]) -> None:
        for column, value in enumerate(values):
            item = QTableWidgetItem(value)
            item.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
            self.coordinate_table.setItem(row, column, item)

    def _copy_coordinate_row(self, row: int) -> None:
        values = [self.coordinate_table.item(row, column).text() for column in range(1, len(COORDINATE_FIELDS))]
        if any(value in ("", "--") for value in values):
            QMessageBox.warning(self, "坐标未设置", "该点位没有完整坐标，无法复制。")
            return
        try:
            copied_values = [
                format(float(value) * 1000 if column < 3 else float(value), ".12g")
                for column, value in enumerate(values)
            ]
        except ValueError:
            QMessageBox.warning(self, "坐标无效", "该点位包含无效坐标，无法复制。")
            return
        QApplication.clipboard().setText(",".join(copied_values))

    def _show_toast(self, message: str) -> None:
        previous_toast = getattr(self, "_toast_label", None)
        if previous_toast is not None:
            previous_toast.hide()
            previous_toast.deleteLater()
        toast = QLabel(message, self)
        toast.setObjectName("toast")
        toast.adjustSize()
        toast.move((self.width() - toast.width()) // 2, self.height() - toast.height() - 28)
        toast.show()
        toast.raise_()
        self._toast_label = toast
        QTimer.singleShot(2000, lambda: self._hide_toast(toast))

    def _hide_toast(self, toast: QLabel) -> None:
        if getattr(self, "_toast_label", None) is toast:
            self._toast_label = None
        toast.hide()
        toast.deleteLater()

    def _is_reference_coordinate_record(self) -> bool:
        record = self._selected_coordinate_record()
        return record is not None and str(record["id"]) == REFERENCE_COORDINATE_RECORD_ID

    def _update_coordinate_record_controls(self) -> None:
        if not hasattr(self, "coordinate_table"):
            return
        can_edit = self._selected_coordinate_record() is not None and not self._is_reference_coordinate_record()
        self.delete_coordinate_record_button.setEnabled(can_edit)
        self.coordinate_inputs["name"].setEnabled(can_edit)
        for field in COORDINATE_FIELDS[1:]:
            self.coordinate_inputs[field].setReadOnly(not can_edit)
        self.coordinate_paste_input.setReadOnly(not can_edit)
        self.coordinate_table.setEditTriggers(
            QTableWidget.EditTrigger.DoubleClicked
            | QTableWidget.EditTrigger.SelectedClicked
            | QTableWidget.EditTrigger.EditKeyPressed
            if can_edit
            else QTableWidget.EditTrigger.NoEditTriggers
        )

    def _apply_selected_coordinate_record(self) -> None:
        record = self._selected_coordinate_record()
        if record is None:
            QMessageBox.warning(self, "未选择坐标记录", "请先选择一组完整的坐标记录。")
            return
        points = {str(point.get("name")): point for point in record.get("points", []) if isinstance(point, dict)}
        try:
            for point_name in FIXED_POINT_NAMES:
                point = points[point_name]
                [float(point[field]) for field in COORDINATE_FIELDS[1:]]
        except (KeyError, TypeError, ValueError):
            QMessageBox.warning(self, "坐标未完成", "应用前请完整填写 9 个点位的 X、Y、Z、RX、RY、RZ。")
            return
        self.applied_coordinate_record_id = str(record["id"])
        self._write_coordinate_points()
        self._refresh_coordinate_tree()
        QMessageBox.information(self, "坐标已应用", f"已应用“{record['name']}”，机械臂将读取该组坐标。")

    @staticmethod
    def _load_coordinate_records() -> tuple[list[dict[str, object]], Optional[str], Optional[str]]:
        if not COORDINATE_JSON_PATH.is_file():
            return [], None, None
        try:
            payload = json.loads(COORDINATE_JSON_PATH.read_text(encoding="utf-8"))
        except (OSError, ValueError, TypeError):
            return [], None, None
        if isinstance(payload.get("records"), list):
            records = [record for record in payload["records"] if isinstance(record, dict) and record.get("id") and record.get("name")]
            record_ids = {str(record["id"]) for record in records}
            active_id = payload.get("active_record_id")
            selected_id = str(active_id) if str(active_id) in record_ids else (str(records[0]["id"]) if records else None)
            applied_id = payload.get("applied_record_id")
            if str(applied_id) not in record_ids:
                applied_id = REFERENCE_COORDINATE_RECORD_ID if REFERENCE_COORDINATE_RECORD_ID in record_ids else selected_id
            return records, selected_id, str(applied_id) if applied_id else None
        # Convert the former single coordinate set into one named record.
        points = payload.get("points", []) if isinstance(payload, dict) else []
        if not points:
            return [], None, None
        record = {"id": "default", "name": "默认坐标记录", "points": points}
        return [record], "default", "default"

    def _selected_coordinate_record(self) -> Optional[dict[str, object]]:
        return next((record for record in self.coordinate_records if record["id"] == self.selected_coordinate_record_id), None)

    def _refresh_coordinate_tree(self) -> None:
        self.coordinate_tree.blockSignals(True)
        self.coordinate_tree.clear()
        selected_item = None
        for record in self.coordinate_records:
            points = {str(point["name"]): point for point in record.get("points", []) if isinstance(point, dict) and point.get("name")}
            status = "已应用" if record["id"] == self.applied_coordinate_record_id else "已设置"
            item = QTreeWidgetItem([str(record["name"]), f"{len(points)}/{len(FIXED_POINT_NAMES)} {status}"])
            item.setData(0, Qt.ItemDataRole.UserRole, record["id"])
            for point_name in FIXED_POINT_NAMES:
                child = QTreeWidgetItem([point_name, "已设置" if point_name in points else "未设置"])
                item.addChild(child)
            item.setExpanded(True)
            self.coordinate_tree.addTopLevelItem(item)
            if record["id"] == self.selected_coordinate_record_id:
                selected_item = item
        if selected_item is not None:
            self.coordinate_tree.setCurrentItem(selected_item)
        self.coordinate_tree.blockSignals(False)

    def _select_coordinate_record_from_tree(self) -> None:
        item = self.coordinate_tree.currentItem()
        if item is None:
            return
        root = item if item.parent() is None else item.parent()
        record_id = str(root.data(0, Qt.ItemDataRole.UserRole))
        if record_id == self.selected_coordinate_record_id:
            return
        self.selected_coordinate_record_id = record_id
        self._load_selected_coordinate_record()

    def _add_coordinate_record(self) -> None:
        name, accepted = QInputDialog.getText(self, "新增坐标记录", "记录名称")
        name = name.strip()
        if not accepted or not name:
            return
        if any(record["name"] == name for record in self.coordinate_records):
            QMessageBox.warning(self, "名称重复", "请使用不同的记录名称。")
            return
        record = {"id": uuid.uuid4().hex, "name": name, "points": []}
        self.coordinate_records.append(record)
        self.selected_coordinate_record_id = str(record["id"])
        self._load_selected_coordinate_record()
        self._write_coordinate_points()
        self._refresh_coordinate_tree()

    def _delete_selected_coordinate_record(self) -> None:
        record = self._selected_coordinate_record()
        if record is None:
            return
        if self._is_reference_coordinate_record():
            QMessageBox.information(self, "参考坐标受保护", "基础坐标记录仅可应用，不能删除。")
            return
        if record["id"] == self.applied_coordinate_record_id:
            QMessageBox.information(self, "正在应用", "该坐标记录正在被机械臂使用；请先应用另一组坐标后再删除。")
            return
        answer = QMessageBox.question(
            self,
            "删除坐标记录",
            f"删除“{record['name']}”中的 {len(FIXED_POINT_NAMES)} 个点位数据？",
        )
        if answer != QMessageBox.StandardButton.Yes:
            return
        self.coordinate_records.remove(record)
        self.selected_coordinate_record_id = str(self.coordinate_records[0]["id"]) if self.coordinate_records else None
        self._load_selected_coordinate_record()
        self._write_coordinate_points()
        self._refresh_coordinate_tree()

    def _load_selected_coordinate_record(self) -> None:
        record = self._selected_coordinate_record()
        points = {str(point["name"]): point for point in record.get("points", [])} if record else {}
        self.coordinate_table.blockSignals(True)
        try:
            for row, name in enumerate(FIXED_POINT_NAMES):
                point = points.get(name)
                if point is None:
                    self._set_coordinate_row(row, (name, "--", "--", "--", "--", "--", "--"))
                    continue
                try:
                    values = tuple(format(float(point[field]), ".12g") for field in COORDINATE_FIELDS[1:])
                except (KeyError, TypeError, ValueError):
                    values = ("--", "--", "--", "--", "--", "--")
                self._set_coordinate_row(row, (name, *values))
        finally:
            self.coordinate_table.blockSignals(False)
        self._update_coordinate_record_controls()

    def _write_coordinate_points(self) -> None:
        record = self._selected_coordinate_record()
        if record is not None:
            points = []
            for row, name in enumerate(FIXED_POINT_NAMES):
                values = [self.coordinate_table.item(row, column).text() for column in range(1, len(COORDINATE_FIELDS))]
                if any(value in ("", "--") for value in values):
                    continue
                try:
                    numeric_values = [float(value) for value in values]
                except ValueError:
                    continue
                points.append(dict(zip(COORDINATE_FIELDS, (name, *numeric_values))))
            record["points"] = points
        payload = {
            "version": 2,
            "active_record_id": self.selected_coordinate_record_id,
            "applied_record_id": self.applied_coordinate_record_id,
            "units": {"x": "m", "y": "m", "z": "m", "rx": "rad", "ry": "rad", "rz": "rad"},
            "records": self.coordinate_records,
        }
        COORDINATE_JSON_PATH.parent.mkdir(parents=True, exist_ok=True)
        COORDINATE_JSON_PATH.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")

    def _clear_coordinate_inputs(self) -> None:
        if self._is_reference_coordinate_record():
            return
        self.coordinate_inputs["name"].setCurrentIndex(0)
        for field in COORDINATE_FIELDS[1:]:
            self.coordinate_inputs[field].clear()
        self.coordinate_paste_input.clear()

    def _apply_pasted_coordinates(self, text: str) -> None:
        values = [value.strip() for value in text.replace("，", ",").split(",")]
        if len(values) != 6:
            return
        try:
            [float(value) for value in values]
        except ValueError:
            return
        for name, value in zip(COORDINATE_FIELDS[1:], values):
            self.coordinate_inputs[name].setText(value)

    def _save_edited_coordinate_cell(self, item: QTableWidgetItem) -> None:
        if item.column() == 0 or self._selected_coordinate_record() is None:
            return
        if self._is_reference_coordinate_record():
            self._load_selected_coordinate_record()
            self._show_toast("基础坐标记录为只读，不能修改")
            return
        row = item.row()
        values = [
            self.coordinate_table.item(row, column).text().strip()
            for column in range(1, len(COORDINATE_FIELDS))
        ]
        if any(value in ("", "--") for value in values):
            self._load_selected_coordinate_record()
            self._show_toast("请填写完整的 X、Y、Z、RX、RY、RZ 坐标")
            return
        try:
            [float(value) for value in values]
        except ValueError:
            self._load_selected_coordinate_record()
            self._show_toast("坐标必须为有效数字，未保存更改")
            return
        point_name = self.coordinate_table.item(row, 0).text()
        self._write_coordinate_points()
        self._refresh_coordinate_tree()
        self._load_selected_coordinate()
        self._show_toast(f"“{point_name}”坐标已保存")

    def _load_selected_coordinate(self) -> None:
        row = self.coordinate_table.currentRow()
        if row < 0:
            return
        name_item = self.coordinate_table.item(row, 0)
        point_name = str(name_item.data(Qt.ItemDataRole.UserRole) or name_item.text())
        values = [point_name, *[
            self.coordinate_table.item(row, column).text()
            for column in range(1, len(COORDINATE_FIELDS))
        ]]
        self.coordinate_inputs["name"].setCurrentText(values[0])
        for name, value in zip(COORDINATE_FIELDS[1:], values[1:]):
            if name in ("x", "y", "z") and value != "--":
                value = format(float(value) * 1000, ".12g")
            self.coordinate_inputs[name].setText("" if value == "--" else value)

    def _save_coordinate_input(self) -> None:
        if self._selected_coordinate_record() is None:
            QMessageBox.warning(self, "未选择坐标记录", "请先在左侧新增或选择一条坐标记录。")
            return
        if self._is_reference_coordinate_record():
            QMessageBox.information(self, "参考坐标受保护", "基础坐标记录仅可应用，不能修改。")
            return
        name = self.coordinate_inputs["name"].currentText()
        raw_values = [self.coordinate_inputs[field].text().strip() for field in COORDINATE_FIELDS[1:]]
        try:
            position_in_meters = [format(float(value) * 0.001, ".12g") for value in raw_values[:3]]
        except ValueError:
            QMessageBox.warning(self, "坐标无效", "X、Y、Z 必须填写有效的数字（单位：mm）。")
            self.coordinate_inputs["x"].setFocus()
            return
        row = self.coordinate_point_names.index(name)
        self._set_coordinate_row(row, (name, *position_in_meters, *raw_values[3:]))
        self.coordinate_table.selectRow(row)
        self._write_coordinate_points()
        self._refresh_coordinate_tree()
        self._show_toast(f"“{name}”坐标已保存")

    def update_runtime(self, frame, task: str, selection_frame=None, tube_task_info=None) -> None:
        """Refresh the monitoring UI from main.py's detection loop."""
        if tube_task_info is not None:
            for tube_number, sample_label in self.tube_sample_labels.items():
                action_state, reagent, last_reagent = tube_task_info.get(tube_number, ("IDLE", None, None))
                sample_label.setText(f"样本：{last_reagent or ''}")
                state_label = self.tube_state_labels[tube_number]
                self.tube_cards[tube_number].set_running(action_state == "RUNNING")
                if action_state == "RUNNING":
                    state_label.setText(f"状态：正在加{reagent or '试剂'}")
                else:
                    state_label.setText(f"状态：等待加{reagent or '试剂'}")
        self.latest_frame = (selection_frame if selection_frame is not None else frame).copy()
        self.latest_layer_frames[self.current_layer_selector.currentIndex() * 5] = self.latest_frame.copy()
        self.camera_image = _qimage_from_bgr(frame)
        self._render_runtime_image()

    def _render_runtime_image(self) -> None:
        if self.camera_image is not None:
            self.camera_placeholder.hide()
            self.runtime_image_label.show()
            available_size = self.runtime_preview.contentsRect().size()
            if available_size.isEmpty():
                available_size = self.runtime_image_label.size()
            self.runtime_image_label.setPixmap(
                _scaled_pixmap(self.camera_image, available_size)
            )

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        self._render_runtime_image()
        if hasattr(self, "upper_roi_image"):
            self._show_selected_roi_record()

    def pump_events(self) -> None:
        if not self.closed:
            self.app.processEvents()

    def toggle_pause(self) -> None:
        self.scheduling_paused = not self.scheduling_paused
        if not self.scheduling_paused:
            self.scheduling_started = True
            # The selected layer becomes the automatic scheduler's initial
            # camera position.  It is updated programmatically after that.
            self.current_layer_selector.setEnabled(False)
        if self._robot_pause_handler is not None:
            self._robot_pause_handler(self.scheduling_paused)
        self._refresh_run_control()

    def set_robot_pause_handler(self, handler) -> None:
        """Attach the main-process robot pause/resume callback to the UI."""
        self._robot_pause_handler = handler

    def set_active_camera_layer(self, layer_offset: int) -> None:
        """Show the automatic scheduler's active camera layer in the UI."""
        if layer_offset not in (0, 5):
            raise ValueError("layer_offset must be 0 or 5")
        self.current_layer_selector.blockSignals(True)
        self.current_layer_selector.setCurrentIndex(layer_offset // 5)
        self.current_layer_selector.blockSignals(False)
        self._update_current_layer_status(layer_offset // 5)

    def set_camera_exposure_handler(
        self, handler: Callable[[str, Optional[float]], tuple[float, float]]
    ) -> None:
        """Attach the active camera's exposure setter to the ROI page."""
        self._camera_exposure_handler = handler
        self._refresh_camera_exposure()

    def _update_exposure_control_state(self) -> None:
        manual = self.exposure_mode_selector.currentData() == "manual"
        self.exposure_value_input.setEnabled(manual)

    def _refresh_camera_exposure(self) -> None:
        if self._camera_exposure_handler is None:
            return
        auto_exposure, exposure = self._camera_exposure_handler("keep", None)
        self.exposure_value_input.blockSignals(True)
        self.exposure_value_input.setValue(exposure)
        self.exposure_value_input.blockSignals(False)
        self.exposure_mode_selector.setCurrentIndex(0 if auto_exposure >= 0.5 else 1)
        self.exposure_status.setText(f"当前值：{exposure:g}")

    def _apply_camera_exposure(self) -> None:
        if self._camera_exposure_handler is None:
            self.exposure_status.setText("相机尚未连接")
            return
        mode = str(self.exposure_mode_selector.currentData())
        requested_exposure = self.exposure_value_input.value() if mode == "manual" else None
        auto_exposure, exposure = self._camera_exposure_handler(mode, requested_exposure)
        self.exposure_value_input.blockSignals(True)
        self.exposure_value_input.setValue(exposure)
        self.exposure_value_input.blockSignals(False)
        if mode == "manual" and requested_exposure is not None:
            if abs(exposure - requested_exposure) <= 0.11:
                self.exposure_status.setText(
                    f"已应用：曝光 {exposure:g}（自动曝光返回值 {auto_exposure:g}）"
                )
            else:
                self.exposure_status.setText(
                    f"驱动未接受曝光值：请求 {requested_exposure:g}，返回 {exposure:g}"
                )
        else:
            self.exposure_status.setText(f"已切换自动曝光（驱动返回值 {auto_exposure:g}）")

    def _refresh_run_control(self) -> None:
        if self.scheduling_paused:
            self.run_control_button.setText("开始")
            self.mode_label.setText("● 指令已暂停" if self.scheduling_started else "● 等待开始")
            self.mode_label.setStyleSheet(
                "background: #FFF4E5; color: #B45309; border-radius: 12px; "
                "padding: 5px 10px; font-weight: 700;"
            )
        else:
            self.run_control_button.setText("暂停")
            self.mode_label.setText("● 系统运行中")
            self.mode_label.setStyleSheet("")

    def closeEvent(self, event: QCloseEvent) -> None:
        self.closed = True
        event.accept()


def main() -> None:
    app = _application()
    # Running this file directly should open the complete control interface,
    # including the coordinate-settings page, without requiring main.py.
    window = RuntimeGui()
    window.show()
    app.exec()


if __name__ == "__main__":
    main()
