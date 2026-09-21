"""Qt user interface for the tube liquid-level controller."""

from __future__ import annotations

import html
import sys
import threading
import time
import uuid
import json
import math
from datetime import datetime
from pathlib import Path
from typing import Callable, Optional

import cv2
from camera_picker import CameraPicker, CameraStream
from camera_backend import is_auto_exposure, uses_v4l2
from arm_speed_settings import ARM_SPEED_DEFAULTS, read_arm_speeds, save_arm_speeds
from detection_settings import (
    DETECTION_SETTINGS_PATH,
    DISPLAY_BLIND_FALL_DEFAULT_PERCENT_PER_SECOND,
    DISPLAY_CATCH_DOWN_DEFAULT_PERCENT_PER_SECOND,
    DISPLAY_RATE_MAX_PERCENT_PER_SECOND,
    DISPLAY_RATE_MIN_PERCENT_PER_SECOND,
    DISPLAY_WAIT_FALL_DEFAULT_PERCENT_PER_SECOND,
    SECONDARY_ASPIRATION_DEFAULT_ML,
    SECONDARY_ASPIRATION_MAX_ML,
)
from PySide6.QtCore import QEvent, QRect, QRectF, QSize, Qt, QTimer, Signal, QVariantAnimation
from PySide6.QtGui import QBrush, QColor, QCloseEvent, QConicalGradient, QDoubleValidator, QIcon, QImage, QIntValidator, QLinearGradient, QPainter, QPainterPath, QPalette, QPen, QPixmap
from PySide6.QtWidgets import (
    QApplication, QButtonGroup, QComboBox, QDialog, QGroupBox, QHBoxLayout, QLabel,
    QFrame, QLineEdit, QMainWindow, QMessageBox, QPushButton, QScrollArea, QSplitter, QMenu,
    QListWidget, QListWidgetItem, QStackedWidget, QTableWidget, QTableWidgetItem, QToolButton, QVBoxLayout, QWidget,
    QGridLayout, QSizePolicy, QInputDialog, QTreeWidget, QTreeWidgetItem, QHeaderView,
    QDoubleSpinBox, QSpinBox,
    QStyle, QStyledItemDelegate, QStyleOptionViewItem,
)

from vision_functions import (
    IDLE,
    LiquidLevelStabilizer,
    TUBE_ROI_CONFIG_PATH,
    clamp_roi,
    draw_tube,
    fill_ratio_from_level,
    find_central_backlight_panel,
    find_liquid_level,
    configure_camera_exposure,
    load_tube_roi_records,
    open_capture,
    parse_camera_source,
    roi_from_panel_coordinates,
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
JOINT_FIELDS = ("name", "j1", "j2", "j3", "j4", "j5", "j6")
JOINT_HEADINGS = ("点位名称", "J1", "J2", "J3", "J4", "J5", "J6")
RIGHT_ARM_POINT_NAMES = frozenset(("枪头盘", "试剂瓶盘", "双层试管架（右臂）", "垃圾桶"))
REFERENCE_COORDINATE_RECORD_ID = "base_coordinates"
ROI_COLORS = (Qt.GlobalColor.green, Qt.GlobalColor.cyan, Qt.GlobalColor.magenta, Qt.GlobalColor.yellow)
COORDINATE_JSON_PATH = Path("points_json/coordinate_points.json")
COORDINATE_ARCHIVE_DIRECTORY = COORDINATE_JSON_PATH.parent / "archives"
COORDINATE_HISTORY_PATH = COORDINATE_JSON_PATH.parent / "coordinate_history.json"
REAGENT_CONFIG_PATH = Path(__file__).resolve().parent / "vision_json" / "reagents.json"
FIXED_CAMERA_ROI_CONFIG_PATH = Path(__file__).resolve().parent / "vision_json" / "fixed_camera_rois.json"
REAGENT_ADDITION_HISTORY_PATH = Path(__file__).resolve().parent / "log" / "reagent_addition_history.json"
TUBE_SHELL_PATH = Path(__file__).resolve().parent / "assets" / "generated_tube_shell.png"
LIQUID_SURFACE_SPRITE_PATH = Path(__file__).resolve().parent / "assets" / "generated_liquid_surface_sprite.png"
REAGENT_POSITIONS = ((0, 0), (0, 1), (0, 2), (1, 0), (1, 1), (1, 2), (1, 3))

APP_STYLE = """
QMainWindow { background: #F4F7FB; }
QWidget { color: #1E293B; font-family: "Microsoft YaHei UI", "Segoe UI", sans-serif; font-size: 14px; }
QFrame#header, QFrame#card, QFrame#tubeItem { background: #FFFFFF; border: 1px solid #E5EAF1; border-radius: 12px; }
QFrame#cameraPreview { background: #172033; border: 1px solid #273653; border-radius: 10px; }
QLabel#eyebrow { color: #64748B; font-size: 12px; font-weight: 600; }
QLabel#pageTitle { color: #10233F; font-size: 24px; font-weight: 700; }
QLabel#cardTitle { color: #172B4D; font-size: 16px; font-weight: 700; }
QLabel#muted, QLabel#tubeState { color: #718096; }
QFrame#tubeItem QLabel#muted { color: #475569; font-weight: 500; }
QFrame#tubeItem QLabel#tubeState { color: #334155; font-weight: 600; }
QLabel#statusPill { background: #E8F7EF; color: #16834B; border-radius: 12px; padding: 5px 10px; font-weight: 700; }
QLabel#cameraHint { color: #D8E2F2; font-size: 16px; font-weight: 700; }
QLabel#cameraSubHint { color: #91A4C1; }
QLabel#toast { background: #172B4D; color: white; border-radius: 18px; padding: 8px 16px; font-weight: 600; }
QPushButton#navButton { background: transparent; border: none; border-radius: 8px; color: #53657D; padding: 10px 16px; font-weight: 600; }
QPushButton#navButton:hover { background: #EAF1FA; color: #2563EB; }
QPushButton#navButton:checked { background: #E8F0FF; color: #2563EB; }
QPushButton#primaryButton { background: #2563EB; border: none; border-radius: 8px; color: white; padding: 9px 16px; font-weight: 700; }
QPushButton#primaryButton:hover { background: #1D4ED8; }
QPushButton#dataModeButton { background: #E8F0FF; border: none; border-radius: 8px; color: #2563EB; padding: 9px 20px; font-weight: 700; }
QPushButton#dataModeButton:checked { background: #2563EB; color: white; }
QToolButton#recordLockButton { border: 1px solid #BFDBFE; border-radius: 6px; padding: 1px; font-size: 15px; }
QToolButton#recordLockButton:hover { border-color: #2563EB; background: #DBEAFE; }
QToolButton#recordArchiveButton { background: #F8FAFC; border: 1px solid #CBD5E1; border-radius: 6px; color: #334155; padding: 1px 5px; font-size: 12px; font-weight: 700; }
QToolButton#recordArchiveButton:hover { border-color: #2563EB; background: #DBEAFE; color: #1D4ED8; }
QToolButton#recordHistoryButton { background: #F8FAFC; border: 1px solid #CBD5E1; border-radius: 6px; color: #334155; padding: 1px 5px; font-size: 12px; font-weight: 700; }
QToolButton#recordHistoryButton:hover { border-color: #7C3AED; background: #F5F3FF; color: #6D28D9; }
QFrame#tubeItem:hover { border: 1px solid #93B4F8; background: #F7FAFF; }
QLabel#tubeNumber { color: #2563EB; font-weight: 700; }
QFrame#reagentRack { background: #EEF4FF; border: 1px solid #C9D9F4; border-radius: 18px; }
QFrame#reagentSlot { background: #FFFFFF; border: 2px solid #93B4F8; border-radius: 42px; }
QFrame#reagentSlot:hover { background: #F7FAFF; border-color: #2563EB; }
QFrame#reagentUnavailable { background: #E5EAF1; border: 2px dashed #B8C4D3; border-radius: 42px; }
QLabel#reagentPosition { color: #64748B; font-size: 12px; font-weight: 700; }
QLabel#reagentSlotTitle { color: #2563EB; font-size: 15px; font-weight: 700; }
QLabel#reagentUnavailableText { color: #94A3B8; font-weight: 600; }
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


def _cover_scaled_pixmap(image: QImage, size) -> QPixmap:
    """Scale an image to fill ``size`` while preserving its aspect ratio."""
    if size.isEmpty():
        return QPixmap()
    scaled = QPixmap.fromImage(image).scaled(
        size,
        Qt.AspectRatioMode.KeepAspectRatioByExpanding,
        Qt.TransformationMode.SmoothTransformation,
    )
    x = max(0, (scaled.width() - size.width()) // 2)
    y = max(0, (scaled.height() - size.height()) // 2)
    return scaled.copy(x, y, size.width(), size.height())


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
        gradient.setColorAt(0.24, QColor("#74AED5"))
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


class LiquidTubeIndicator(QWidget):
    """Reference-styled tube shell with a continuously animated water surface."""

    SURFACE_FRAME_COUNT = 4
    SURFACE_FRAME_INTERVAL_MS = 50
    _tube_shell: Optional[QPixmap] = None
    _water_sprite: Optional[QPixmap] = None

    def __init__(self, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self.set_display_size(54, 94)
        self._display_ratio = 0.0
        self._target_ratio: Optional[float] = None
        self._animation = QVariantAnimation(self)
        self._animation.setDuration(320)
        self._animation.valueChanged.connect(self._set_animated_ratio)
        self._surface_frame = 0
        self._surface_timer = QTimer(self)
        self._surface_timer.setInterval(self.SURFACE_FRAME_INTERVAL_MS)
        self._surface_timer.timeout.connect(self._advance_surface_frame)
        self._surface_timer.start()

    def set_display_size(self, width: int, height: int) -> None:
        """Resize the indicator while preserving its reference proportions."""
        self.setFixedSize(width, height)

    def set_fill_ratio(self, ratio: Optional[float]) -> None:
        """Animate the drawn fill height to the latest reliable measurement."""
        if not isinstance(ratio, (int, float)):
            self._target_ratio = None
            self._animation.stop()
            self.update()
            return
        target = max(0.0, min(1.0, float(ratio)))
        if self._target_ratio is not None and abs(target - self._target_ratio) < 0.000001:
            return
        self._target_ratio = target
        self._animation.stop()
        # Rate-limited prediction arrives as very small, frequent steps.  Apply
        # those directly so the old 0.2% dead band cannot turn a slow descent
        # into occasional visible jumps.  Large changes, such as a confirmed
        # refill to 100%, retain the existing 320 ms transition.
        if abs(target - self._display_ratio) < 0.01:
            self._display_ratio = target
            self.update()
            return
        self._animation.setStartValue(self._display_ratio)
        self._animation.setEndValue(target)
        self._animation.start()

    def _set_animated_ratio(self, value) -> None:
        self._display_ratio = float(value)
        self.update()

    def _advance_surface_frame(self) -> None:
        self._surface_frame = (self._surface_frame + 1) % self.SURFACE_FRAME_COUNT
        self.update()

    @classmethod
    def _reference_shell(cls) -> QPixmap:
        """Load the generated transparent glass tube shell."""
        if cls._tube_shell is not None:
            return cls._tube_shell
        image = QImage(str(TUBE_SHELL_PATH))
        if image.isNull():
            cls._tube_shell = QPixmap()
            return cls._tube_shell
        cls._tube_shell = QPixmap.fromImage(image)
        return cls._tube_shell

    @classmethod
    def _generated_water_sprite(cls) -> QPixmap:
        """Load the generated four-frame transparent liquid-surface sprite."""
        if cls._water_sprite is None:
            cls._water_sprite = QPixmap(str(LIQUID_SURFACE_SPRITE_PATH))
        return cls._water_sprite

    def paintEvent(self, _event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        shell = self._reference_shell()
        shell_rect = QRectF(0, 0, self.width(), self.height())
        scale_x = self.width() / 54.0
        scale_y = self.height() / 94.0
        side = 16.0 * scale_x
        tube_top = 20.0 * scale_y
        tube_bottom = self.height() - 15.0 * scale_y
        rounded_bottom = self.height() - 8.0 * scale_y
        # This inner path follows the straight body and U-shaped base in the
        # supplied shell image.  Water is clipped so it never appears outside.
        inner_path = QPainterPath()
        inner_path.moveTo(side, tube_top)
        inner_path.lineTo(side, tube_bottom)
        inner_path.quadTo(side, rounded_bottom, self.width() / 2.0, rounded_bottom)
        inner_path.quadTo(self.width() - side, rounded_bottom, self.width() - side, tube_bottom)
        inner_path.lineTo(self.width() - side, tube_top)

        if self._target_ratio is not None:
            liquid_bottom = self.height() - 10.0 * scale_y
            liquid_top = liquid_bottom - (self.height() - 30.0 * scale_y) * self._display_ratio
            liquid_rect = QRectF(side, liquid_top, self.width() - 2.0 * side, liquid_bottom - liquid_top)
            water = self._generated_water_sprite()
            painter.save()
            painter.setClipPath(inner_path)
            if not water.isNull():
                frame_width = water.width() // self.SURFACE_FRAME_COUNT
                source = QRect(
                    frame_width * self._surface_frame,
                    int(water.height() * 0.37),
                    frame_width,
                    int(water.height() * 0.30),
                )
                painter.drawPixmap(liquid_rect, water, source)
            else:
                painter.fillRect(liquid_rect, QColor("#7DD3FC"))
            painter.restore()

        if not shell.isNull():
            painter.drawPixmap(shell_rect, shell, QRectF(shell.rect()))

        if self._target_ratio is None:
            painter.setPen(QColor("#94A3B8"))
            painter.drawText(
                QRect(0, round(30 * scale_y), self.width(), max(1, round(24 * scale_y))),
                Qt.AlignmentFlag.AlignCenter,
                "···",
            )


COPY_ICON_PATH = Path(__file__).resolve().parent / "assets" / "copy.svg"


def _copy_icon() -> QIcon:
    """Load the copy symbol from SVG so it remains sharp when scaled."""
    return QIcon(str(COPY_ICON_PATH))


class CoordinateNameDelegate(QStyledItemDelegate):
    """Draw the point name, copy icon, and optional robot-run icon in one cell."""

    def __init__(self, copy_row, parent: Optional[QWidget] = None, run_row=None) -> None:
        super().__init__(parent)
        self._copy_row = copy_row
        self._run_row = run_row
        self._icon = _copy_icon()

    @staticmethod
    def _button_rect(cell_rect: QRect) -> QRect:
        button_size = 28
        return QRect(cell_rect.left() + 8, cell_rect.center().y() - button_size // 2, button_size, button_size)

    @classmethod
    def _icon_rect(cls, cell_rect: QRect) -> QRect:
        return cls._button_rect(cell_rect).adjusted(6, 6, -6, -6)

    @classmethod
    def _run_button_rect(cls, cell_rect: QRect) -> QRect:
        return cls._button_rect(cell_rect).translated(34, 0)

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
        text_left = button_rect.width() + 20
        if self._run_row is not None:
            run_rect = self._run_button_rect(option.rect)
            painter.save()
            painter.setRenderHint(QPainter.RenderHint.Antialiasing)
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor("#DCFCE7") if is_highlighted else QColor("#ECFDF5"))
            painter.drawRoundedRect(run_rect, 7, 7)
            painter.setPen(QColor("#15803D"))
            painter.drawText(run_rect, Qt.AlignmentFlag.AlignCenter, "▶")
            painter.restore()
            text_left = run_rect.right() - option.rect.left() + 12
        text_rect = option.rect.adjusted(text_left, 0, 6, 0)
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
        if (
            self._run_row is not None
            and event.type() in (QEvent.Type.MouseButtonPress, QEvent.Type.MouseButtonRelease)
            and event.button() == Qt.MouseButton.LeftButton
            and self._run_button_rect(option.rect).contains(event.position().toPoint())
        ):
            if event.type() == QEvent.Type.MouseButtonRelease:
                self._run_row(index.row())
            return True
        return super().editorEvent(event, model, option, index)


class CommitTimelineDelegate(QStyledItemDelegate):
    """Render history entries as a compact Git-like vertical timeline."""

    _LINE_X = 21

    def sizeHint(self, option, index) -> QSize:
        return QSize(250, 52)

    def paint(self, painter: QPainter, option: QStyleOptionViewItem, index) -> None:
        row_rect = option.rect
        selected = bool(option.state & QStyle.StateFlag.State_Selected)
        painter.save()
        painter.fillRect(row_rect, QColor("#37373D") if selected else QColor("#1E1E1E"))
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setPen(QPen(QColor("#4EA1FF"), 2))
        painter.drawLine(self._LINE_X, row_rect.top(), self._LINE_X, row_rect.bottom())
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor("#4EA1FF"))
        painter.drawEllipse(self._LINE_X - 6, row_rect.center().y() - 6, 12, 12)
        painter.setPen(QPen(QColor("#1E1E1E"), 2))
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.drawEllipse(self._LINE_X - 6, row_rect.center().y() - 6, 12, 12)
        text_rect = row_rect.adjusted(40, 6, -8, -4)
        title_font = painter.font()
        title_font.setBold(True)
        painter.setFont(title_font)
        painter.setPen(QColor("#F3F4F6"))
        painter.drawText(text_rect, Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignTop, str(index.data()))
        subtitle_font = painter.font()
        subtitle_font.setBold(False)
        subtitle_font.setPointSize(max(8, subtitle_font.pointSize() - 2))
        painter.setFont(subtitle_font)
        painter.setPen(QColor("#A1A1AA"))
        subtitle = str(index.data(Qt.ItemDataRole.UserRole + 1) or "")
        painter.drawText(text_rect.adjusted(0, 24, 0, 0), Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignTop, subtitle)
        painter.restore()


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
        self.capture = open_capture(parse_camera_source(source), "auto")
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

    manual_point_move_finished = Signal(str, str)
    reagent_addition_completed = Signal(int, str)

    def __init__(self, camera_backend: str = "auto", camera_source: str = "0") -> None:
        self.app = _application()
        self.app.setStyleSheet(APP_STYLE)
        super().__init__()
        self.setWindowTitle("蛋白纯化实验运行中")
        self.resize(1280, 720)
        self.setMinimumSize(960, 600)
        self.closed = False
        self.camera_source = camera_source
        self.camera_external_updates = False
        self.camera_runtime_ready = False
        self._camera_switch_guard = None
        self._camera_changed_handler = None
        self._camera_picker_open = False
        self._tube_layout_mode: Optional[str] = None
        self._tube_layout_resize_timer = QTimer(self)
        self._tube_layout_resize_timer.setSingleShot(True)
        self._tube_layout_resize_timer.setInterval(20)
        self._tube_layout_resize_timer.timeout.connect(self._update_tube_layout)
        # The GUI starts with robot command dispatch paused.  main.py keeps
        # vision detection and task enqueueing active while this is paused.
        self.scheduling_paused = True
        self.scheduling_started = False
        self.layer_run_mode = "dual"
        self.layer_switch_duration_seconds = 60.0
        self.low_level_duration_seconds = 1.0
        self.left_arm_queue_delay_seconds = 0.0
        self.liquid_level_limit = 0.30
        self.display_blind_fall_percent_per_second = (
            DISPLAY_BLIND_FALL_DEFAULT_PERCENT_PER_SECOND
        )
        self.display_catch_down_percent_per_second = (
            DISPLAY_CATCH_DOWN_DEFAULT_PERCENT_PER_SECOND
        )
        self.display_wait_fall_percent_per_second = (
            DISPLAY_WAIT_FALL_DEFAULT_PERCENT_PER_SECOND
        )
        self.secondary_aspiration_ml = SECONDARY_ASPIRATION_DEFAULT_ML
        self._load_detection_settings()
        self._robot_pause_handler = None
        self._run_reset_handler = None
        self._manual_point_run_handler: Optional[Callable[[str, list[float]], object]] = None
        self._manual_joint_run_handler: Optional[Callable[[str, list[float]], object]] = None
        self._point_move_running = False
        self._camera_exposure_handler: Optional[Callable[[str, Optional[float]], tuple[float, float]]] = None
        self.camera_backend = camera_backend
        self.camera_image: Optional[QImage] = None
        self.latest_frame = None
        self.latest_layer_frames = {0: None, 5: None}
        self.detection_preview_min_confidence = 0.20
        self.detection_preview_empty_zone_ratio = 0.18
        self.layer_detection_images: dict[int, Optional[QImage]] = {0: None, 5: None}
        self.layer_detection_image_labels: dict[int, QLabel] = {}
        self.layer_detection_status_labels: dict[int, QLabel] = {}
        self.layer_detection_settings_buttons: dict[int, QToolButton] = {}
        self.layer_detection_captures: dict[int, CameraStream] = {}
        (
            self.layer_detection_rois,
            self.layer_detection_panel_rois,
        ) = self._load_fixed_camera_rois()
        self.layer_detection_stabilizers = {
            line_number: LiquidLevelStabilizer() for line_number in range(1, 11)
        }
        self.reagent_addition_rounds: dict[int, list[str]] = {tube: [] for tube in range(1, 11)}
        self.reagent_addition_snapshots = self._load_reagent_addition_snapshots()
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
        self.camera_capture = CameraStream(backend=camera_backend)
        self.layer_detection_captures = {
            0: CameraStream(backend=camera_backend),
            5: CameraStream(backend=camera_backend),
        }
        self.camera_timer = QTimer(self)
        self.camera_timer.timeout.connect(self._refresh_camera_preview)
        self.camera_timer.start(50)
        self.manual_point_move_finished.connect(self._finish_manual_point_move)
        self.reagent_addition_completed.connect(self._record_reagent_addition_on_ui)
        self.show()

    @staticmethod
    def _load_fixed_camera_rois() -> tuple[
        dict[int, dict[int, tuple[int, int, int, int]]],
        dict[int, dict[int, tuple[float, float, float, float]]],
    ]:
        rois: dict[int, dict[int, tuple[int, int, int, int]]] = {0: {}, 5: {}}
        panel_rois: dict[int, dict[int, tuple[float, float, float, float]]] = {
            0: {}, 5: {}
        }
        if not FIXED_CAMERA_ROI_CONFIG_PATH.is_file():
            return rois, panel_rois
        try:
            payload = json.loads(
                FIXED_CAMERA_ROI_CONFIG_PATH.read_text(encoding="utf-8")
            )
            layers = payload.get("layers", {})
            for layer_offset in (0, 5):
                for entry in layers.get(str(layer_offset), []):
                    index = int(entry["index"])
                    roi = tuple(int(value) for value in entry["roi"])
                    panel_roi = tuple(float(value) for value in entry["panel_roi"])
                    if (
                        layer_offset < index <= layer_offset + 5
                        and len(roi) == 4
                        and len(panel_roi) == 4
                        and roi[2] > 0
                        and roi[3] > 0
                        and panel_roi[2] > 0.0
                        and panel_roi[3] > 0.0
                    ):
                        rois[layer_offset][index] = roi
                        panel_rois[layer_offset][index] = panel_roi
        except (OSError, KeyError, TypeError, ValueError):
            return {0: {}, 5: {}}, {0: {}, 5: {}}
        return rois, panel_rois

    def _save_fixed_camera_rois(self) -> bool:
        layers = {}
        for layer_offset in (0, 5):
            layers[str(layer_offset)] = [
                {
                    "index": index,
                    "roi": list(roi),
                    "panel_roi": list(
                        self.layer_detection_panel_rois[layer_offset][index]
                    ),
                }
                for index, roi in sorted(
                    self.layer_detection_rois[layer_offset].items()
                )
                if index in self.layer_detection_panel_rois[layer_offset]
            ]
        try:
            FIXED_CAMERA_ROI_CONFIG_PATH.parent.mkdir(parents=True, exist_ok=True)
            FIXED_CAMERA_ROI_CONFIG_PATH.write_text(
                json.dumps({"version": 1, "layers": layers}, ensure_ascii=False, indent=2),
                encoding="utf-8",
            )
        except OSError as error:
            QMessageBox.warning(self, "保存失败", f"无法保存固定摄像头框选：\n{error}")
            return False
        return True

    def choose_camera(self) -> None:
        if self._camera_picker_open or self.closed:
            return
        if self.camera_runtime_ready and (not self.scheduling_paused or self.scheduling_started):
            QMessageBox.warning(self, "无法切换相机", "请先暂停并 Reset，再切换相机。")
            return
        reason = self._camera_switch_guard() if self._camera_switch_guard else None
        if reason:
            QMessageBox.warning(self, "无法切换相机", reason)
            return
        if self.tube_rois and QMessageBox.question(
            self, "确认保留框选", "切换相机后将保留已有试管框选，请检查新视角下的区域是否正确。是否继续？",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        ) != QMessageBox.StandardButton.Yes:
            return
        self._camera_picker_open = True
        try:
            source = self.camera_capture.source
            picker = CameraPicker(
                self.camera_capture,
                source_hint=self.camera_source if source is None else source,
                parent=self,
            )
            accepted = picker.exec() == QDialog.DialogCode.Accepted
            picker.deleteLater()
            if accepted:
                self.camera_source = str(self.camera_capture.source)
                self.latest_layer_frames = {0: None, 5: None}
                if self._camera_changed_handler:
                    self._camera_changed_handler()
                self._refresh_camera_exposure()
        finally:
            self._camera_picker_open = False
        self._refresh_camera_preview()

    def choose_layer_detection_camera(self, layer_offset: int) -> None:
        """Choose an independent camera used only for layer detection preview."""
        if layer_offset not in self.layer_detection_captures:
            raise ValueError("layer_offset must be 0 or 5")
        if self._camera_picker_open or self.closed:
            return
        self._camera_picker_open = True
        stream = self.layer_detection_captures[layer_offset]
        try:
            source_hint = layer_offset // 5 + 1 if stream.source is None else stream.source
            picker = CameraPicker(stream, source_hint=str(source_hint), parent=self)
            accepted = picker.exec() == QDialog.DialogCode.Accepted
            picker.deleteLater()
            if accepted:
                for line_number in range(layer_offset + 1, layer_offset + 6):
                    self.layer_detection_stabilizers[line_number].reset()
        finally:
            self._camera_picker_open = False
        self._refresh_layer_detection_previews(force=True)

    def select_camera_tube_rois(self, layer_offset: Optional[int]) -> None:
        """Directly frame tubes on the camera whose settings menu was used."""
        if layer_offset is None:
            self._ensure_active_roi_record()
            self._select_roi_layer(self.current_layer_offset())
            return
        if layer_offset not in (0, 5):
            raise ValueError("layer_offset must be 0 or 5")
        stream = self.layer_detection_captures[layer_offset]
        selection_frame, status = stream.snapshot()
        if selection_frame is None:
            QMessageBox.warning(self, "没有画面", f"{status}，连接后再进行框选。")
            return
        panel = find_central_backlight_panel(selection_frame)
        if panel is None:
            QMessageBox.warning(
                self,
                "未识别到背光板",
                "请调整当前固定摄像头，确认背光板完整可见后再进行框选。",
            )
            return
        try:
            selected = select_tube_rois_in_gui(
                selection_frame,
                1280,
                720,
                maximum_selections=5,
                label_offset=layer_offset,
                layer_label="第二层试管" if layer_offset == 5 else "第一层试管",
                panel=panel,
            )
        except RuntimeError as error:
            QMessageBox.information(self, "框选未保存", str(error))
            return
        if not selected:
            return
        selected.sort(key=lambda roi: roi[0])
        fixed_rois: dict[int, tuple[int, int, int, int]] = {}
        fixed_panel_rois: dict[int, tuple[float, float, float, float]] = {}
        for index, roi in enumerate(selected, start=layer_offset + 1):
            fixed_rois[index] = roi
            fixed_panel_rois[index] = roi_to_panel_coordinates(roi, panel)
        self.layer_detection_rois[layer_offset] = fixed_rois
        self.layer_detection_panel_rois[layer_offset] = fixed_panel_rois
        if self._save_fixed_camera_rois():
            for line_number in range(layer_offset + 1, layer_offset + 6):
                self.layer_detection_stabilizers[line_number].reset()
            self._refresh_layer_detection_previews(force=True)

    def _ensure_active_roi_record(self) -> None:
        """Keep direct main-camera framing usable without the removed ROI page."""
        record = self._active_roi_record()
        if record is None:
            record_id = uuid.uuid4().hex
            record = {
                "id": record_id,
                "name": "默认记录",
                "tubes": [],
                "frame_size": None,
                "screenshot": None,
                "layer_screenshots": {},
                "layer_frame_sizes": {},
            }
            self.roi_records.append(record)
            self.active_roi_record_id = record_id
        self.selected_roi_record_id = self.active_roi_record_id
        self.editing_tube_rois = self._rois_for_record(record)
        self.editing_tube_panel_rois = self._panel_rois_for_record(record)

    def _refresh_camera_preview(self) -> None:
        if self.closed or self._camera_picker_open:
            return
        frame, status = self.camera_capture.snapshot()
        self.camera_source_status.setText(status)
        if frame is None:
            self.camera_image = None
            self.latest_frame = None
            self.latest_layer_frames = {0: None, 5: None}
            self.runtime_image_label.clear()
            self.runtime_image_label.hide()
            self.camera_placeholder.show()
            self.image_label.setText(status)
        elif not self.camera_external_updates:
            self.update_runtime(frame, status)
        self._refresh_layer_detection_previews()

    def set_detection_preview_parameters(
        self, min_confidence: float, empty_zone_ratio: float
    ) -> None:
        """Use the main detector's confidence and empty-zone settings in previews."""
        self.detection_preview_min_confidence = float(min_confidence)
        self.detection_preview_empty_zone_ratio = float(empty_zone_ratio)

    def _annotate_layer_detection_frame(
        self, frame, layer_offset: int
    ):
        """Run the normal detector for preview only; never enqueue robot work."""
        result = frame.copy()
        line_numbers = [
            line_number
            for line_number in sorted(self.layer_detection_rois[layer_offset])
            if layer_offset < line_number <= layer_offset + 5
        ]
        layer_text = "LAYER 1 / T1-T5" if layer_offset == 0 else "LAYER 2 / T6-T10"
        cv2.putText(
            result, layer_text, (12, 26), cv2.FONT_HERSHEY_SIMPLEX,
            0.62, (0, 255, 255), 2,
        )
        if not line_numbers:
            cv2.putText(
                result, "NO SAVED TUBE ROI", (12, 54), cv2.FONT_HERSHEY_SIMPLEX,
                0.52, (0, 0, 255), 2,
            )
            return result

        panel = find_central_backlight_panel(frame)
        if panel is None:
            for line_number in line_numbers:
                self.layer_detection_stabilizers[line_number].reset()
            cv2.putText(
                result, "WAITING FOR BACKLIGHT PANEL", (12, 54),
                cv2.FONT_HERSHEY_SIMPLEX, 0.52, (0, 0, 255), 2,
            )
            return result

        panel_x, panel_y, panel_width, panel_height = panel
        cv2.rectangle(
            result,
            (panel_x, panel_y),
            (panel_x + panel_width, panel_y + panel_height),
            (255, 255, 0),
            2,
        )
        now = time.monotonic()
        for line_number in line_numbers:
            if line_number in self.layer_detection_panel_rois[layer_offset]:
                roi = roi_from_panel_coordinates(
                    self.layer_detection_panel_rois[layer_offset][line_number], panel
                )
            else:
                roi = self.layer_detection_rois[layer_offset][line_number]
            roi = clamp_roi(roi, frame.shape)
            raw_level_y, confidence = find_liquid_level(frame, roi)
            raw_fill_ratio, _empty = fill_ratio_from_level(
                roi, raw_level_y, self.detection_preview_empty_zone_ratio
            )
            reliable = (
                raw_level_y is not None
                and confidence >= self.detection_preview_min_confidence
            )
            stable_fill_ratio, _accepted, _reason = self.layer_detection_stabilizers[
                line_number
            ].update(raw_fill_ratio if reliable else None, now)
            stable_level_y = (
                roi[1] + roi[3] - round(stable_fill_ratio * roi[3])
                if stable_fill_ratio is not None
                else None
            )
            draw_tube(
                result,
                line_number - 1,
                roi,
                self.liquid_level_limit,
                IDLE,
                None,
                None,
                level_y=stable_level_y,
                confidence=confidence,
                fill_ratio=stable_fill_ratio,
            )
        return result

    def _refresh_layer_detection_previews(self, force: bool = False) -> None:
        """Display raw auxiliary frames on every 50 ms GUI timer tick."""
        for layer_offset, stream in self.layer_detection_captures.items():
            frame, status = stream.snapshot()
            status_label = self.layer_detection_status_labels.get(layer_offset)
            image_label = self.layer_detection_image_labels.get(layer_offset)
            if status_label is not None:
                status_label.setText(status)
            if image_label is None:
                continue
            if frame is None:
                self.layer_detection_images[layer_offset] = None
                image_label.clear()
                image_label.setText(status)
                continue
            self.layer_detection_images[layer_offset] = _qimage_from_bgr(frame)
            self._render_layer_detection_image(layer_offset)

    def _render_layer_detection_image(self, layer_offset: int) -> None:
        image = self.layer_detection_images.get(layer_offset)
        label = self.layer_detection_image_labels.get(layer_offset)
        if image is None or label is None:
            return
        label.setText("")
        # Show the complete camera frame.  Filling the label by expanding the
        # image crops a different amount whenever the three preview widgets
        # have slightly different aspect ratios.
        label.setPixmap(_scaled_pixmap(image, label.contentsRect().size()))

    def open_camera_exposure_settings(self, layer_offset: Optional[int]) -> None:
        """Open an exposure editor for the selected one of the three cameras."""
        if layer_offset is None:
            title = "主摄像头曝光设置"
            stream = self.camera_capture
            handler = self._camera_exposure_handler
        else:
            if layer_offset not in self.layer_detection_captures:
                raise ValueError("layer_offset must be 0 or 5")
            title = "第一层摄像头曝光设置" if layer_offset == 0 else "第二层摄像头曝光设置"
            stream = self.layer_detection_captures[layer_offset]
            handler = None

        dialog = QDialog(self)
        dialog.setWindowTitle(title)
        dialog.setMinimumWidth(420)
        layout = QVBoxLayout(dialog)
        mode_row = QHBoxLayout()
        mode_row.addWidget(QLabel("曝光模式"))
        mode_selector = QComboBox()
        mode_selector.addItem("自动曝光", "auto")
        mode_selector.addItem("手动曝光", "manual")
        mode_row.addWidget(mode_selector, 1)
        layout.addLayout(mode_row)

        value_row = QHBoxLayout()
        value_row.addWidget(QLabel("曝光值"))
        exposure_input = QDoubleSpinBox()
        if uses_v4l2(self.camera_backend):
            exposure_input.setRange(1.0, 100000.0)
            exposure_input.setDecimals(0)
            exposure_input.setSingleStep(1.0)
        else:
            exposure_input.setRange(-20.0, 20.0)
            exposure_input.setDecimals(1)
            exposure_input.setSingleStep(0.1)
        value_row.addWidget(exposure_input, 1)
        layout.addLayout(value_row)
        status_label = QLabel()
        status_label.setObjectName("muted")
        status_label.setWordWrap(True)
        layout.addWidget(status_label)

        def read_values() -> tuple[float, float]:
            if handler is not None:
                return handler("keep", None)
            return (
                float(stream.get(cv2.CAP_PROP_AUTO_EXPOSURE)),
                float(stream.get(cv2.CAP_PROP_EXPOSURE)),
            )

        def show_values(auto_exposure: float, exposure: float) -> None:
            mode_selector.setCurrentIndex(
                0 if is_auto_exposure(auto_exposure, self.camera_backend) else 1
            )
            if math.isfinite(exposure):
                if exposure < exposure_input.minimum():
                    exposure_input.setMinimum(exposure)
                if exposure > exposure_input.maximum():
                    exposure_input.setMaximum(exposure)
                exposure_input.setValue(exposure)
            status_label.setText(f"当前曝光值：{exposure:g}")

        def apply_exposure() -> None:
            mode = str(mode_selector.currentData())
            requested = exposure_input.value() if mode == "manual" else None
            if handler is not None:
                auto_exposure, exposure = handler(mode, requested)
            else:
                configure_camera_exposure(
                    stream, mode, requested, None, self.camera_backend
                )
                auto_exposure, exposure = read_values()
            show_values(auto_exposure, exposure)
            status_label.setText(
                f"已应用：{'自动曝光' if mode == 'auto' else f'曝光 {exposure:g}'}"
            )

        mode_selector.currentIndexChanged.connect(
            lambda: exposure_input.setEnabled(mode_selector.currentData() == "manual")
        )
        buttons = QHBoxLayout()
        buttons.addStretch()
        close_button = QPushButton("关闭")
        close_button.clicked.connect(dialog.accept)
        buttons.addWidget(close_button)
        apply_button = QPushButton("应用")
        apply_button.setObjectName("primaryButton")
        apply_button.clicked.connect(apply_exposure)
        buttons.addWidget(apply_button)
        layout.addLayout(buttons)

        frame, camera_status = stream.snapshot()
        if frame is None:
            status_label.setText(camera_status)
            apply_button.setEnabled(False)
            mode_selector.setEnabled(False)
            exposure_input.setEnabled(False)
        else:
            show_values(*read_values())
            exposure_input.setEnabled(mode_selector.currentData() == "manual")
        dialog.exec()

    def _load_detection_settings(self) -> None:
        """Restore the last successfully applied detection values, if present."""
        if not DETECTION_SETTINGS_PATH.is_file():
            return
        try:
            payload = json.loads(DETECTION_SETTINGS_PATH.read_text(encoding="utf-8"))
            limit = float(payload.get("liquid_level_limit", self.liquid_level_limit))
            layer_seconds = float(payload.get("layer_switch_duration_seconds", self.layer_switch_duration_seconds))
            low_seconds = float(payload.get("low_level_duration_seconds", self.low_level_duration_seconds))
            left_arm_delay = float(payload.get("left_arm_queue_delay_seconds", self.left_arm_queue_delay_seconds))
            blind_fall_rate = float(payload.get(
                "display_blind_fall_percent_per_second",
                self.display_blind_fall_percent_per_second,
            ))
            catch_down_rate = float(payload.get(
                "display_catch_down_percent_per_second",
                self.display_catch_down_percent_per_second,
            ))
            wait_fall_rate = float(payload.get(
                "display_wait_fall_percent_per_second",
                self.display_wait_fall_percent_per_second,
            ))
            secondary_aspiration_ml = payload.get("secondary_aspiration_ml", self.secondary_aspiration_ml)
            if 0.01 <= limit <= 0.99:
                self.liquid_level_limit = limit
            if 1.0 <= layer_seconds <= 3600.0:
                self.layer_switch_duration_seconds = layer_seconds
            if 0.1 <= low_seconds <= 3600.0:
                self.low_level_duration_seconds = low_seconds
            if 0.0 <= left_arm_delay <= 3600.0:
                self.left_arm_queue_delay_seconds = left_arm_delay
            if (
                DISPLAY_RATE_MIN_PERCENT_PER_SECOND
                <= wait_fall_rate
                < blind_fall_rate
                < catch_down_rate
                <= DISPLAY_RATE_MAX_PERCENT_PER_SECOND
            ):
                self.display_blind_fall_percent_per_second = blind_fall_rate
                self.display_catch_down_percent_per_second = catch_down_rate
                self.display_wait_fall_percent_per_second = wait_fall_rate
            if (
                type(secondary_aspiration_ml) is int
                and 1 <= secondary_aspiration_ml <= SECONDARY_ASPIRATION_MAX_ML
            ):
                self.secondary_aspiration_ml = secondary_aspiration_ml
        except (OSError, TypeError, ValueError):
            # A malformed local preferences file must never prevent the
            # monitoring UI from starting with its safe defaults.
            return

    def _save_detection_settings(self) -> None:
        try:
            existing = json.loads(DETECTION_SETTINGS_PATH.read_text(encoding="utf-8"))
            payload = existing if isinstance(existing, dict) else {}
        except (OSError, TypeError, ValueError):
            payload = {}
        payload.update({
            "version": 2,
            "liquid_level_limit": self.liquid_level_limit,
            "layer_switch_duration_seconds": self.layer_switch_duration_seconds,
            "low_level_duration_seconds": self.low_level_duration_seconds,
            "left_arm_queue_delay_seconds": self.left_arm_queue_delay_seconds,
            "display_blind_fall_percent_per_second": self.display_blind_fall_percent_per_second,
            "display_catch_down_percent_per_second": self.display_catch_down_percent_per_second,
            "display_wait_fall_percent_per_second": self.display_wait_fall_percent_per_second,
            "secondary_aspiration_ml": self.secondary_aspiration_ml,
        })
        try:
            DETECTION_SETTINGS_PATH.parent.mkdir(parents=True, exist_ok=True)
            temporary_path = DETECTION_SETTINGS_PATH.with_name(
                DETECTION_SETTINGS_PATH.name + ".tmp"
            )
            temporary_path.write_text(
                json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8"
            )
            temporary_path.replace(DETECTION_SETTINGS_PATH)
        except OSError as error:
            QMessageBox.warning(self, "保存失败", f"无法保存检测设置：\n{error}")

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
        reagent_button = QPushButton("试剂信息")
        reagent_button.setObjectName("navButton")
        reagent_button.setCheckable(True)
        reagent_button.clicked.connect(lambda: self._switch_page(2))
        navigation.addWidget(reagent_button)
        detection_button = QPushButton("检测设置")
        detection_button.setObjectName("navButton")
        detection_button.setCheckable(True)
        detection_button.clicked.connect(lambda: self._switch_page(3))
        navigation.addWidget(detection_button)
        self.navigation_buttons = (work_button, coordinates_button, reagent_button, detection_button)
        navigation.addStretch()
        layout.addLayout(navigation)
        self.monitor_page = self._build_monitor_page()
        self.coordinate_page = self._build_coordinate_page()
        # Keep the legacy editor object alive for ROI record compatibility and
        # existing exposure state, but do not expose it in the navigation.
        self.roi_page = self._build_roi_page()
        self.pages.addWidget(self.monitor_page)
        self.pages.addWidget(self.coordinate_page)
        self.reagent_page = self._build_reagent_page()
        self.pages.addWidget(self.reagent_page)
        self.detection_page = self._build_detection_settings_page()
        self.pages.addWidget(self.detection_page)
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
        layout.setSpacing(0)
        self.monitor_splitter = QSplitter(Qt.Orientation.Horizontal)
        self.monitor_splitter.setChildrenCollapsible(False)
        self.monitor_splitter.setHandleWidth(8)
        self.monitor_splitter.splitterMoved.connect(
            lambda _position, _index: self._tube_layout_resize_timer.start()
        )

        camera_group = QFrame()
        camera_group.setObjectName("card")
        camera_group.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        self.primary_camera_group = camera_group
        camera_layout = QVBoxLayout(camera_group)
        camera_layout.setContentsMargins(10, 8, 10, 8)
        camera_layout.setSpacing(5)
        camera_title_row = QHBoxLayout()
        camera_title = QLabel("主液位检测 · 实时画面")
        camera_title.setObjectName("cardTitle")
        self.primary_camera_title = camera_title
        camera_title_row.addWidget(camera_title)
        camera_title_row.addStretch()
        self.choose_camera_button = QPushButton("选择相机")
        self.choose_camera_button.clicked.connect(self.choose_camera)
        camera_title_row.addWidget(self.choose_camera_button)
        self.primary_settings_button = self._make_camera_settings_button(None)
        camera_title_row.addWidget(self.primary_settings_button)
        camera_layout.addLayout(camera_title_row)

        self.runtime_preview = QFrame()
        self.runtime_preview.setObjectName("cameraPreview")
        self.runtime_preview.setMinimumHeight(70)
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
        camera_footer = QVBoxLayout()
        camera_footer.setSpacing(5)
        self.camera_source_status = QLabel("相机未连接")
        self.camera_source_status.setWordWrap(True)
        self.camera_source_status.setObjectName("cameraSubHint")
        camera_footer.addWidget(self.camera_source_status)
        camera_layout.addLayout(camera_footer)

        self.current_layer_selector = QComboBox()
        self.current_layer_selector.addItems(("上层 T1-T5", "下层 T6-T10"))
        if self.tube_rois and not any(index <= 5 for index in self.tube_rois):
            self.current_layer_selector.setCurrentIndex(1)
        self.current_layer_selector.currentIndexChanged.connect(self._update_current_layer_status)
        self.layer_run_mode_group = QButtonGroup(self)
        self.single_layer_mode_button = QPushButton("单层运行")
        self.dual_layer_mode_button = QPushButton("双层运行")
        for mode_id, button in enumerate((self.single_layer_mode_button, self.dual_layer_mode_button)):
            button.setObjectName("dataModeButton")
            button.setCheckable(True)
            self.layer_run_mode_group.addButton(button, mode_id)
        self.dual_layer_mode_button.setChecked(True)
        self.layer_run_mode_group.idClicked.connect(self._set_layer_run_mode)

        self.camera_column = QWidget()
        self.camera_column.setMinimumWidth(300)
        self.camera_column_layout = QGridLayout(self.camera_column)
        self.camera_column_layout.setContentsMargins(0, 0, 6, 0)
        self.camera_column_layout.setHorizontalSpacing(8)
        self.camera_column_layout.setVerticalSpacing(8)
        # The main liquid-level camera spans the full first row.  The two
        # fixed layer cameras share the second row as equal auxiliary views.
        self.camera_column_layout.addWidget(camera_group, 0, 0, 1, 2)
        self.camera_column_layout.addWidget(
            self._make_layer_detection_preview(0, "第一层画面 · T1–T5"), 1, 0
        )
        self.camera_column_layout.addWidget(
            self._make_layer_detection_preview(5, "第二层画面 · T6–T10"), 1, 1
        )
        self.camera_column_layout.setRowStretch(0, 2)
        self.camera_column_layout.setRowStretch(1, 1)
        self.camera_column_layout.setColumnStretch(0, 1)
        self.camera_column_layout.setColumnStretch(1, 1)
        self.monitor_splitter.addWidget(self.camera_column)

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
        self.reset_run_button = QPushButton("Reset")
        self.reset_run_button.clicked.connect(self._reset_runtime_run)
        task_header.addWidget(self.reset_run_button)
        task_layout.addLayout(task_header)
        task_note = QLabel("液位状态与任务调度会随检测画面更新")
        task_note.setObjectName("muted")
        task_layout.addWidget(task_note)

        task_options_row = QHBoxLayout()
        task_options_row.setSpacing(8)
        task_options_row.addWidget(QLabel("工作层"))
        task_options_row.addWidget(self.current_layer_selector)
        task_options_row.addSpacing(8)
        task_options_row.addWidget(QLabel("运行模式"))
        task_options_row.addWidget(self.single_layer_mode_button)
        task_options_row.addWidget(self.dual_layer_mode_button)
        task_options_row.addStretch()
        task_layout.addLayout(task_options_row)

        self.tube_grid_container = QWidget()
        self.tube_grid_container.setStyleSheet("background: transparent;")
        self.tube_grid_container.setSizePolicy(
            QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Expanding
        )
        self.tubes_grid = QGridLayout(self.tube_grid_container)
        self.tubes_grid.setContentsMargins(0, 0, 0, 0)
        self.tubes_grid.setHorizontalSpacing(10)
        self.tubes_grid.setVerticalSpacing(10)
        self.tube_scroll_area = QScrollArea()
        self.tube_scroll_area.setFrameShape(QFrame.Shape.NoFrame)
        self.tube_scroll_area.setWidgetResizable(True)
        self.tube_scroll_area.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.tube_scroll_area.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        self.tube_scroll_area.setWidget(self.tube_grid_container)
        self.tube_info_group = task_group
        self.tube_cards: dict[int, RunningTubeCard] = {}
        self.tube_card_layouts: dict[int, QHBoxLayout] = {}
        self.tube_level_indicators: dict[int, LiquidTubeIndicator] = {}
        self.tube_number_labels: dict[int, QLabel] = {}
        self.tube_level_labels: dict[int, QLabel] = {}
        self.tube_sample_labels: dict[int, QLabel] = {}
        self.tube_state_labels: dict[int, QLabel] = {}
        for index in range(10):
            tube_item = RunningTubeCard()
            tube_item.setObjectName("tubeItem")
            tube_item.setMinimumHeight(112)
            tube_item.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
            tube_layout = QHBoxLayout(tube_item)
            tube_layout.setContentsMargins(10, 8, 10, 8)
            tube_layout.setSpacing(8)
            level_indicator = LiquidTubeIndicator(tube_item)
            tube_layout.addWidget(level_indicator, 0, Qt.AlignmentFlag.AlignVCenter)
            text_layout = QVBoxLayout()
            text_layout.setSpacing(2)
            text_layout.setAlignment(Qt.AlignmentFlag.AlignVCenter)
            tube_number = QLabel(f"试管 {index + 1:02d}")
            tube_number.setObjectName("tubeNumber")
            text_layout.addWidget(tube_number)
            tube_level = QLabel("液面：等待检测")
            tube_level.setObjectName("muted")
            tube_level.setWordWrap(True)
            tube_level.setMinimumWidth(0)
            tube_level.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
            text_layout.addWidget(tube_level)
            tube_info = QLabel("样本：")
            tube_info.setObjectName("muted")
            tube_info.setWordWrap(True)
            tube_info.setMinimumWidth(0)
            tube_info.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
            text_layout.addWidget(tube_info)
            tube_state = QLabel("状态：等待加试剂")
            tube_state.setObjectName("tubeState")
            tube_state.setWordWrap(True)
            tube_state.setMinimumWidth(0)
            tube_state.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
            text_layout.addWidget(tube_state)
            tube_layout.addLayout(text_layout, 1)
            self.tube_card_layouts[index + 1] = tube_layout
            self.tube_number_labels[index + 1] = tube_number
            self.tube_level_labels[index + 1] = tube_level
            self.tube_level_indicators[index + 1] = level_indicator
            self.tube_sample_labels[index + 1] = tube_info
            self.tube_state_labels[index + 1] = tube_state
            self.tube_cards[index + 1] = tube_item
            self.tubes_grid.addWidget(tube_item, index // 5, index % 5)
        task_layout.addWidget(self.tube_scroll_area, 1)
        task_footer = QLabel("提示：实时更新每个试管的液位与任务状态。")
        task_footer.setObjectName("muted")
        task_layout.addWidget(task_footer)
        task_group.setMinimumWidth(480)
        self.monitor_splitter.addWidget(task_group)
        self.monitor_splitter.setStretchFactor(0, 2)
        self.monitor_splitter.setStretchFactor(1, 5)
        self.monitor_splitter.setSizes((380, 900))
        layout.addWidget(self.monitor_splitter, 1)
        self._tube_layout_resize_timer.start()
        return page

    def _make_layer_detection_preview(self, layer_offset: int, title: str) -> QFrame:
        panel = QFrame()
        panel.setObjectName("cameraPreview")
        panel.setMinimumHeight(100)
        panel.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        panel_layout = QVBoxLayout(panel)
        panel_layout.setContentsMargins(10, 8, 10, 8)
        panel_layout.setSpacing(5)

        header = QHBoxLayout()
        heading = QLabel(title)
        heading.setStyleSheet("color: #D8E2F2; font-weight: 700;")
        header.addWidget(heading)
        header.addStretch()
        choose_button = QPushButton("选择相机")
        choose_button.clicked.connect(
            lambda _checked=False, offset=layer_offset: self.choose_layer_detection_camera(offset)
        )
        header.addWidget(choose_button)
        settings_button = self._make_camera_settings_button(layer_offset)
        header.addWidget(settings_button)
        panel_layout.addLayout(header)

        image_label = QLabel("相机未连接")
        image_label.setObjectName("cameraSubHint")
        image_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        image_label.setMinimumSize(1, 45)
        image_label.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        panel_layout.addWidget(image_label, 1)
        status_label = QLabel("相机未连接")
        status_label.setObjectName("cameraSubHint")
        status_label.setWordWrap(True)
        panel_layout.addWidget(status_label)
        self.layer_detection_image_labels[layer_offset] = image_label
        self.layer_detection_status_labels[layer_offset] = status_label
        self.layer_detection_settings_buttons[layer_offset] = settings_button
        return panel

    def _make_camera_settings_button(
        self, layer_offset: Optional[int]
    ) -> QToolButton:
        button = QToolButton()
        button.setText("设置")
        button.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        menu = QMenu(button)
        menu.addAction(
            "曝光设置",
            lambda _checked=False, offset=layer_offset: self.open_camera_exposure_settings(offset),
        )
        if layer_offset is None:
            menu.addAction(
                "试管框选",
                lambda _checked=False, offset=layer_offset: self.select_camera_tube_rois(offset),
            )
        button.setMenu(menu)
        return button

    @staticmethod
    def _tube_mode_for_width(width: int) -> str:
        if width >= 1100:
            return "wide"
        if width >= 800:
            return "standard"
        return "compact"

    @staticmethod
    def _set_label_pixel_size(label: QLabel, pixel_size: int) -> None:
        font = label.font()
        font.setPixelSize(pixel_size)
        label.setFont(font)
        # A widget-local font size takes precedence over APP_STYLE's global
        # QWidget size while retaining the role-specific colors and weights.
        label.setStyleSheet(f"font-size: {pixel_size}px;")

    def _update_tube_layout(self) -> None:
        if not hasattr(self, "tube_info_group"):
            return
        self._apply_tube_layout_mode(
            self._tube_mode_for_width(self.tube_info_group.contentsRect().width())
        )

    def _apply_tube_layout_mode(self, mode: str) -> None:
        if mode == self._tube_layout_mode:
            return
        configurations = {
            "wide": {
                "columns": 4, "indicator": (64, 112), "card_height": 132,
                "number_font": 17, "text_font": 14, "margins": (12, 10, 12, 10),
                "card_spacing": 10, "grid_spacing": 12,
            },
            "standard": {
                "columns": 4, "indicator": (54, 94), "card_height": 112,
                "number_font": 15, "text_font": 13, "margins": (10, 8, 10, 8),
                "card_spacing": 8, "grid_spacing": 10,
            },
            "compact": {
                "columns": 3, "indicator": (44, 77), "card_height": 96,
                "number_font": 13, "text_font": 12, "margins": (8, 6, 8, 6),
                "card_spacing": 6, "grid_spacing": 8,
            },
        }
        if mode not in configurations:
            raise ValueError("tube layout mode must be wide, standard, or compact")
        configuration = configurations[mode]
        columns = configuration["columns"]

        while self.tubes_grid.count():
            self.tubes_grid.takeAt(0)
        for column in range(5):
            self.tubes_grid.setColumnStretch(column, 1 if column < columns else 0)
        self.tubes_grid.setHorizontalSpacing(configuration["grid_spacing"])
        self.tubes_grid.setVerticalSpacing(configuration["grid_spacing"])

        for offset, tube_number in enumerate(sorted(self.tube_cards)):
            card = self.tube_cards[tube_number]
            card.setMinimumHeight(configuration["card_height"])
            card.setMaximumHeight(16777215)
            layout = self.tube_card_layouts[tube_number]
            layout.setContentsMargins(*configuration["margins"])
            layout.setSpacing(configuration["card_spacing"])
            self.tube_level_indicators[tube_number].set_display_size(
                *configuration["indicator"]
            )
            self._set_label_pixel_size(
                self.tube_number_labels[tube_number], configuration["number_font"]
            )
            for label in (
                self.tube_level_labels[tube_number],
                self.tube_sample_labels[tube_number],
                self.tube_state_labels[tube_number],
            ):
                self._set_label_pixel_size(label, configuration["text_font"])
            self.tubes_grid.addWidget(card, offset // columns, offset % columns)
        rows = (len(self.tube_cards) + columns - 1) // columns
        for row in range(4):
            self.tubes_grid.setRowStretch(row, 1 if row < rows else 0)
        required_height = (
            rows * configuration["card_height"]
            + max(0, rows - 1) * configuration["grid_spacing"]
        )
        self.tube_grid_container.setMinimumHeight(required_height)
        self.tube_grid_container.updateGeometry()
        self.tubes_grid.invalidate()
        self._tube_layout_mode = mode

    def _build_detection_settings_page(self) -> QWidget:
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(4, 4, 4, 4)
        title = QLabel("检测设置")
        title.setStyleSheet("font-size: 24px; font-weight: bold;")
        layout.addWidget(title)
        note = QLabel("配置相机在每层的观测时长，以及低液位或未识别到液面后触发加试剂任务的等待时长。")
        note.setObjectName("muted")
        note.setWordWrap(True)
        layout.addWidget(note)

        settings_card = QFrame()
        settings_card.setObjectName("card")
        settings_layout = QVBoxLayout(settings_card)
        settings_layout.setContentsMargins(24, 22, 24, 22)
        settings_layout.setSpacing(18)

        liquid_limit_row = QHBoxLayout()
        liquid_limit_row.addWidget(QLabel("液面设置阈值（--limit）"))
        self.liquid_level_limit_input = QLineEdit(f"{self.liquid_level_limit:g}")
        self.liquid_level_limit_input.setValidator(QDoubleValidator(0.01, 0.99, 2, self))
        self.liquid_level_limit_input.setFixedWidth(92)
        self.liquid_level_limit_input.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.liquid_level_limit_input.setToolTip("液面填充比例阈值，范围为 0.01 到 0.99；低于该值会按低液位逻辑计时")
        self.liquid_level_limit_input.returnPressed.connect(self._apply_liquid_level_limit)
        liquid_limit_row.addWidget(self.liquid_level_limit_input)
        liquid_limit_row.addWidget(QLabel("比例（0–1）"))
        apply_limit_button = QPushButton("确定")
        apply_limit_button.clicked.connect(self._apply_liquid_level_limit)
        liquid_limit_row.addWidget(apply_limit_button)
        liquid_limit_row.addWidget(QLabel("低于阈值时按低液位处理"))
        liquid_limit_row.addStretch()
        settings_layout.addLayout(liquid_limit_row)

        layer_duration_row = QHBoxLayout()
        layer_duration_row.addWidget(QLabel("当前层观测时长"))
        self.layer_switch_duration_input = QLineEdit(str(int(self.layer_switch_duration_seconds)))
        self.layer_switch_duration_input.setValidator(QIntValidator(1, 3600, self))
        self.layer_switch_duration_input.setFixedWidth(92)
        self.layer_switch_duration_input.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.layer_switch_duration_input.setToolTip("达到时长后，等待当前试管整套动作完成再切换照射位")
        self.layer_switch_duration_input.returnPressed.connect(self._apply_layer_switch_duration)
        layer_duration_row.addWidget(self.layer_switch_duration_input)
        layer_duration_row.addWidget(QLabel("秒"))
        apply_duration_button = QPushButton("确定")
        apply_duration_button.clicked.connect(self._apply_layer_switch_duration)
        layer_duration_row.addWidget(apply_duration_button)
        layer_duration_row.addWidget(QLabel("到时后等当前动作完成再切层"))
        layer_duration_row.addStretch()
        settings_layout.addLayout(layer_duration_row)

        low_level_duration_row = QHBoxLayout()
        low_level_duration_row.addWidget(QLabel("低液位触发时长"))
        self.low_level_duration_input = QLineEdit(f"{self.low_level_duration_seconds:g}")
        self.low_level_duration_input.setValidator(QDoubleValidator(0.1, 3600.0, 2, self))
        self.low_level_duration_input.setFixedWidth(92)
        self.low_level_duration_input.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.low_level_duration_input.setToolTip("LOW 或 NO LEVEL 连续达到此时长后，才加入试管任务队列")
        self.low_level_duration_input.returnPressed.connect(self._apply_low_level_duration)
        low_level_duration_row.addWidget(self.low_level_duration_input)
        low_level_duration_row.addWidget(QLabel("秒"))
        apply_low_duration_button = QPushButton("确定")
        apply_low_duration_button.clicked.connect(self._apply_low_level_duration)
        low_level_duration_row.addWidget(apply_low_duration_button)
        low_level_duration_row.addWidget(QLabel("LOW / NO LEVEL 持续到时才触发任务"))
        low_level_duration_row.addStretch()
        settings_layout.addLayout(low_level_duration_row)

        left_arm_delay_row = QHBoxLayout()
        left_arm_delay_row.addWidget(QLabel("左臂入队等待"))
        self.left_arm_queue_delay_input = QLineEdit(f"{self.left_arm_queue_delay_seconds:g}")
        self.left_arm_queue_delay_input.setValidator(QDoubleValidator(0.0, 3600.0, 2, self))
        self.left_arm_queue_delay_input.setFixedWidth(92)
        self.left_arm_queue_delay_input.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.left_arm_queue_delay_input.setToolTip("左臂任务加入队列后等待的秒数；0 表示立即执行")
        self.left_arm_queue_delay_input.returnPressed.connect(self._apply_left_arm_queue_delay)
        left_arm_delay_row.addWidget(self.left_arm_queue_delay_input)
        left_arm_delay_row.addWidget(QLabel("秒"))
        apply_left_arm_delay_button = QPushButton("确定")
        apply_left_arm_delay_button.clicked.connect(self._apply_left_arm_queue_delay)
        left_arm_delay_row.addWidget(apply_left_arm_delay_button)
        left_arm_delay_row.addWidget(QLabel("加入队列后到时才发送左臂动作"))
        left_arm_delay_row.addStretch()
        settings_layout.addLayout(left_arm_delay_row)

        prediction_title = QLabel("无摄像头观测时的液面显示速度（百分点/秒）")
        prediction_title.setStyleSheet("font-weight: 700;")
        settings_layout.addWidget(prediction_title)

        def add_prediction_rate_row(
            label_text: str,
            value: float,
            tooltip: str,
        ) -> QLineEdit:
            row = QHBoxLayout()
            row.addWidget(QLabel(label_text))
            value_input = QLineEdit(f"{value:g}")
            value_input.setValidator(QDoubleValidator(
                DISPLAY_RATE_MIN_PERCENT_PER_SECOND,
                DISPLAY_RATE_MAX_PERCENT_PER_SECOND,
                3,
                self,
            ))
            value_input.setFixedWidth(92)
            value_input.setAlignment(Qt.AlignmentFlag.AlignCenter)
            value_input.setToolTip(tooltip)
            value_input.returnPressed.connect(self._apply_display_prediction_rates)
            row.addWidget(value_input)
            row.addWidget(QLabel("%/秒"))
            apply_button = QPushButton("确定")
            apply_button.clicked.connect(self._apply_display_prediction_rates)
            row.addWidget(apply_button)
            row.addWidget(QLabel(tooltip))
            row.addStretch()
            settings_layout.addLayout(row)
            return value_input

        self.display_blind_fall_rate_input = add_prediction_rate_row(
            "无观测缓降速度",
            self.display_blind_fall_percent_per_second,
            "相机离开该层后，显示液面缓慢下降且不越过目标液面",
        )
        self.display_catch_down_rate_input = add_prediction_rate_row(
            "高于真实液面追赶速度",
            self.display_catch_down_percent_per_second,
            "摄像头回来后，显示值高于真实值时向下追赶",
        )
        self.display_wait_fall_rate_input = add_prediction_rate_row(
            "低于真实液面等待速度",
            self.display_wait_fall_percent_per_second,
            "显示值低于真实值时极慢下降，等待真实液面追上",
        )

        aspiration_row = QHBoxLayout()
        aspiration_row.addWidget(QLabel("右臂目标加液量"))
        self.secondary_aspiration_selector = QComboBox()
        self.secondary_aspiration_selector.addItems(
            [f"{volume} ml" for volume in range(1, SECONDARY_ASPIRATION_MAX_ML + 1)]
        )
        self.secondary_aspiration_selector.setCurrentIndex(self.secondary_aspiration_ml - 1)
        self.secondary_aspiration_selector.setFixedWidth(92)
        self.secondary_aspiration_selector.setToolTip(
            "选择 1～10 ml；单轮最多吸取 4 ml，超过 4 ml 会自动分轮完成"
        )
        self.secondary_aspiration_selector.currentIndexChanged.connect(self._apply_secondary_aspiration_ml)
        aspiration_row.addWidget(self.secondary_aspiration_selector)
        aspiration_row.addWidget(QLabel("保存后从下一条右臂线路生效"))
        aspiration_row.addStretch()
        settings_layout.addLayout(aspiration_row)

        speed_group = QGroupBox("机械臂运动速度")
        speed_layout = QGridLayout(speed_group)
        speed_error = None
        try:
            speeds = read_arm_speeds()
        except (OSError, ValueError) as error:
            speeds = ARM_SPEED_DEFAULTS
            speed_error = str(error)
        self.arm_speed_inputs = {}
        for index, (key, label) in enumerate((
            ("LEFT_ARM_L_SPEED", "左臂 L 速度（直线）"),
            ("LEFT_ARM_J_SPEED", "左臂 J 速度（关节）"),
            ("RIGHT_ARM_L_SPEED", "右臂 L 速度（直线）"),
            ("RIGHT_ARM_J_SPEED", "右臂 J 速度（关节）"),
        )):
            entry = QSpinBox()
            entry.setRange(1, 100)
            entry.setSuffix(" %")
            entry.setValue(speeds[key])
            entry.setMinimumWidth(110)
            entry.setMinimumHeight(32)
            self.arm_speed_inputs[key] = entry
            row, column = divmod(index, 2)
            speed_layout.addWidget(QLabel(label), row, column * 2)
            speed_layout.addWidget(entry, row, column * 2 + 1)
        self.save_arm_speeds_button = QPushButton("保存机械臂速度")
        self.save_arm_speeds_button.clicked.connect(self._save_arm_speeds)
        speed_layout.addWidget(self.save_arm_speeds_button, 2, 0)
        self.arm_speed_status = QLabel(
            f"读取速度配置失败，当前显示默认值：{speed_error}" if speed_error else
            "保存后从下一条线路生效；正在执行的线路保持本次速度。"
        )
        self.arm_speed_status.setWordWrap(True)
        speed_layout.addWidget(self.arm_speed_status, 2, 1, 1, 3)
        settings_layout.addWidget(speed_group)
        settings_layout.addStretch()

        settings_scroll = QScrollArea()
        settings_scroll.setFrameShape(QFrame.Shape.NoFrame)
        settings_scroll.setWidgetResizable(True)
        settings_scroll.setHorizontalScrollBarPolicy(
            Qt.ScrollBarPolicy.ScrollBarAlwaysOff
        )
        settings_card.setMinimumHeight(settings_card.sizeHint().height())
        settings_scroll.setWidget(settings_card)
        layout.addWidget(settings_scroll, 1)
        return page

    def _save_arm_speeds(self) -> None:
        for entry in self.arm_speed_inputs.values():
            entry.interpretText()
        values = {key: entry.value() for key, entry in self.arm_speed_inputs.items()}
        try:
            save_arm_speeds(values)
        except (OSError, ValueError) as error:
            QMessageBox.warning(self, "保存失败", f"无法保存机械臂速度：\n{error}")
            return
        self.arm_speed_status.setText("机械臂速度已保存，从下一条线路生效，无需重启。")
        self._show_toast("机械臂速度已保存，从下一条线路生效")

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
        self.coordinate_tree.setColumnWidth(0, 220)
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
        mode_layout = QHBoxLayout()
        mode_layout.addWidget(QLabel("数据类型"))
        self.coordinate_data_mode_group = QButtonGroup(self)
        self.pose_data_button = QPushButton("位姿数据")
        self.joint_data_button = QPushButton("关节数据")
        for index, button in enumerate((self.pose_data_button, self.joint_data_button)):
            button.setObjectName("dataModeButton")
            button.setCheckable(True)
            self.coordinate_data_mode_group.addButton(button, index)
            mode_layout.addWidget(button)
        self.pose_data_button.setChecked(True)
        mode_layout.addStretch()
        editor_layout.addLayout(mode_layout)

        self.coordinate_data_stack = QStackedWidget()
        self.coordinate_data_stack.addWidget(self._build_pose_data_page())
        self.coordinate_data_stack.addWidget(self._build_joint_data_page())
        self.coordinate_data_mode_group.idClicked.connect(self.coordinate_data_stack.setCurrentIndex)
        editor_layout.addWidget(self.coordinate_data_stack, 1)
        splitter.addWidget(editor_panel)
        splitter.setSizes((420, 860))
        layout.addWidget(splitter, 1)
        self._load_selected_coordinate_record()
        self._refresh_coordinate_tree()
        self._update_coordinate_record_controls()
        return page

    def _build_pose_data_page(self) -> QWidget:
        page = QWidget()
        editor_layout = QVBoxLayout(page)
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
        inputs.addWidget(self.coordinate_paste_input, 2, 1, 1, 5)
        self.coordinate_save_button = QPushButton("保存位姿数据")
        self.coordinate_save_button.setObjectName("primaryButton")
        self.coordinate_save_button.clicked.connect(self._save_coordinate_input)
        inputs.addWidget(self.coordinate_save_button, 2, 6)
        editor_layout.addWidget(input_group)
        self.coordinate_table = QTableWidget(len(self.coordinate_point_names), len(COORDINATE_FIELDS))
        self.coordinate_table.setHorizontalHeaderLabels(COORDINATE_HEADINGS)
        self.coordinate_table.verticalHeader().setVisible(False)
        self.coordinate_table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self.coordinate_table.setSelectionMode(QTableWidget.SelectionMode.SingleSelection)
        self.coordinate_table.setMouseTracking(True)
        self.coordinate_table.viewport().setMouseTracking(True)
        self.coordinate_table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.coordinate_table.setItemDelegateForColumn(
            0,
            CoordinateNameDelegate(self._copy_coordinate_row, self.coordinate_table, self._run_coordinate_row),
        )
        for row, point_name in enumerate(self.coordinate_point_names):
            self._set_coordinate_row(row, (point_name, "--", "--", "--", "--", "--", "--"))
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
        return page

    def _build_joint_data_page(self) -> QWidget:
        page = QWidget()
        editor_layout = QVBoxLayout(page)
        input_group = QGroupBox("关节输入")
        inputs = QGridLayout(input_group)
        self.joint_inputs: dict[str, QLineEdit | QComboBox] = {}
        for column, (name, heading) in enumerate(zip(JOINT_FIELDS, JOINT_HEADINGS)):
            inputs.addWidget(QLabel(heading), 0, column)
            if name == "name":
                entry = QComboBox()
                entry.addItems(self.coordinate_point_names)
            else:
                entry = QLineEdit()
                entry.returnPressed.connect(self._save_joint_input)
            self.joint_inputs[name] = entry
            inputs.addWidget(entry, 1, column)
        inputs.addWidget(QLabel("快速粘贴 J1,J2,J3,J4,J5,J6"), 2, 0)
        self.joint_paste_input = QLineEdit()
        self.joint_paste_input.textChanged.connect(self._apply_pasted_joints)
        self.joint_paste_input.returnPressed.connect(self._save_joint_input)
        inputs.addWidget(self.joint_paste_input, 2, 1, 1, 5)
        self.joint_save_button = QPushButton("保存关节数据")
        self.joint_save_button.setObjectName("primaryButton")
        self.joint_save_button.clicked.connect(self._save_joint_input)
        inputs.addWidget(self.joint_save_button, 2, 6)
        editor_layout.addWidget(input_group)

        self.joint_table = QTableWidget(len(self.coordinate_point_names), len(JOINT_FIELDS))
        self.joint_table.setHorizontalHeaderLabels(JOINT_HEADINGS)
        self.joint_table.verticalHeader().setVisible(False)
        self.joint_table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self.joint_table.setSelectionMode(QTableWidget.SelectionMode.SingleSelection)
        self.joint_table.setMouseTracking(True)
        self.joint_table.viewport().setMouseTracking(True)
        self.joint_table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.joint_table.setItemDelegateForColumn(
            0,
            CoordinateNameDelegate(self._copy_joint_row, self.joint_table, self._run_joint_row),
        )
        for row, point_name in enumerate(self.coordinate_point_names):
            self._set_joint_row(row, (point_name, "--", "--", "--", "--", "--", "--"))
        self.joint_table.itemSelectionChanged.connect(self._load_selected_joint)
        self.joint_table.itemChanged.connect(self._save_edited_joint_cell)
        joint_header = self.joint_table.horizontalHeader()
        joint_header.setSectionResizeMode(0, QHeaderView.ResizeMode.Fixed)
        self.joint_table.setColumnWidth(0, 260)
        for column in range(1, len(JOINT_FIELDS)):
            joint_header.setSectionResizeMode(column, QHeaderView.ResizeMode.Stretch)
        editor_layout.addWidget(self.joint_table, 1)
        return page

    @staticmethod
    def _load_reagent_names() -> dict[tuple[int, int], str]:
        """Load the seven usable bottle labels, preserving safe defaults."""
        names = {
            position: f"{index}号试剂"
            for index, position in enumerate(REAGENT_POSITIONS, start=1)
        }
        if not REAGENT_CONFIG_PATH.is_file():
            return names
        try:
            payload = json.loads(REAGENT_CONFIG_PATH.read_text(encoding="utf-8"))
            entries = payload.get("reagents", [])
            for entry in entries:
                position = tuple(entry.get("position", ()))
                if position in names:
                    names[position] = str(entry.get("name", "")).strip()
        except (OSError, TypeError, ValueError):
            pass
        return names

    def _reagent_display_name(self, reagent: str | None) -> str:
        """Resolve a numbered bottle label to its configured reagent name."""
        if not reagent:
            return ""
        reagent_text = str(reagent).strip()
        suffix = "号试剂"
        if not reagent_text.endswith(suffix):
            return reagent_text

        index_text = reagent_text[:-len(suffix)]
        if not index_text.isdecimal():
            return reagent_text
        reagent_index = int(index_text)
        if not 1 <= reagent_index <= len(REAGENT_POSITIONS):
            return reagent_text

        position = REAGENT_POSITIONS[reagent_index - 1]
        name_input = getattr(self, "reagent_name_inputs", {}).get(position)
        if name_input is not None:
            configured_name = name_input.text().strip()
        else:
            configured_name = self._load_reagent_names().get(position, "").strip()
        return configured_name or reagent_text

    def _sample_label_text(self, reagent: str | None) -> str:
        """Build the sample label with only the reagent name highlighted."""
        reagent_name = self._reagent_display_name(reagent)
        if not reagent_name:
            return "样本："
        safe_name = html.escape(reagent_name)
        return f'样本：<span style="color:#16A34A;">{safe_name}</span>'

    def _save_reagent_names(self) -> None:
        entries = [
            {
                "position": list(position),
                "name": self.reagent_name_inputs[position].text().strip(),
            }
            for position in REAGENT_POSITIONS
        ]
        try:
            REAGENT_CONFIG_PATH.parent.mkdir(parents=True, exist_ok=True)
            REAGENT_CONFIG_PATH.write_text(
                json.dumps({"version": 1, "reagents": entries}, ensure_ascii=False, indent=2),
                encoding="utf-8",
            )
        except OSError as error:
            QMessageBox.warning(self, "保存失败", f"无法保存试剂信息：\n{error}")
            return
        self._show_toast("试剂信息已保存，将用于后续任务显示")

    def _build_reagent_page(self) -> QWidget:
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(4, 4, 4, 4)
        title = QLabel("试剂信息")
        title.setStyleSheet("font-size: 24px; font-weight: bold;")
        layout.addWidget(title)
        note = QLabel("试剂瓶架按 board_to_real_bottle(i, j) 映射；左下角为 (0, 0)。填写后保存，任务卡片将显示对应试剂名称。")
        note.setObjectName("muted")
        note.setWordWrap(True)
        layout.addWidget(note)

        rack = QFrame()
        rack.setObjectName("reagentRack")
        rack_layout = QGridLayout(rack)
        rack_layout.setContentsMargins(24, 20, 24, 18)
        rack_layout.setHorizontalSpacing(18)
        rack_layout.setVerticalSpacing(10)
        self.reagent_name_inputs: dict[tuple[int, int], QLineEdit] = {}
        reagent_names = self._load_reagent_names()
        for display_row, j in enumerate((3, 2, 1, 0)):
            for i in range(2):
                position = (i, j)
                slot = QFrame()
                slot.setFixedHeight(86)
                slot.setMinimumWidth(190)
                slot_layout = QVBoxLayout(slot)
                slot_layout.setContentsMargins(14, 8, 14, 8)
                slot_layout.setSpacing(2)
                if position not in REAGENT_POSITIONS:
                    slot.setObjectName("reagentUnavailable")
                    label = QLabel("预留瓶位")
                    label.setObjectName("reagentUnavailableText")
                    label.setAlignment(Qt.AlignmentFlag.AlignCenter)
                    slot_layout.addStretch()
                    slot_layout.addWidget(label)
                    unavailable_note = QLabel("不参与取液")
                    unavailable_note.setObjectName("reagentPosition")
                    unavailable_note.setAlignment(Qt.AlignmentFlag.AlignCenter)
                    slot_layout.addWidget(unavailable_note)
                    slot_layout.addStretch()
                else:
                    slot.setObjectName("reagentSlot")
                    heading = QLabel(f"试剂 {REAGENT_POSITIONS.index(position) + 1:02d}")
                    heading.setObjectName("reagentSlotTitle")
                    slot_layout.addWidget(heading)
                    name_input = QLineEdit(reagent_names[position])
                    name_input.setPlaceholderText("填写试剂名称")
                    name_input.setClearButtonEnabled(True)
                    name_input.editingFinished.connect(self._save_reagent_names)
                    self.reagent_name_inputs[position] = name_input
                    slot_layout.addWidget(name_input)
                rack_layout.addWidget(slot, display_row, i)
        save_button = QPushButton("保存试剂信息")
        save_button.setObjectName("primaryButton")
        save_button.clicked.connect(self._save_reagent_names)
        rack_layout.addWidget(save_button, 4, 0, 1, 2, Qt.AlignmentFlag.AlignHCenter)
        content = QHBoxLayout()
        content.setSpacing(16)
        content.addWidget(rack, 1)
        content.addWidget(self._build_reagent_addition_history_panel(), 1)
        layout.addLayout(content, 1)
        return page

    @staticmethod
    def _load_reagent_addition_snapshots() -> list[dict[str, object]]:
        if not REAGENT_ADDITION_HISTORY_PATH.is_file():
            return []
        try:
            payload = json.loads(REAGENT_ADDITION_HISTORY_PATH.read_text(encoding="utf-8"))
            snapshots = payload.get("snapshots", [])
            return [snapshot for snapshot in snapshots if isinstance(snapshot, dict) and snapshot.get("id")]
        except (OSError, TypeError, ValueError):
            return []

    def _build_reagent_addition_history_panel(self) -> QFrame:
        panel = QFrame()
        panel.setObjectName("card")
        panel_layout = QVBoxLayout(panel)
        panel_layout.setContentsMargins(20, 18, 20, 20)
        title_row = QHBoxLayout()
        title = QLabel("机械臂加试剂记录")
        title.setObjectName("cardTitle")
        title_row.addWidget(title)
        title_row.addStretch()
        self.delete_reagent_addition_snapshot_button = QPushButton("删除记录")
        self.delete_reagent_addition_snapshot_button.setEnabled(False)
        self.delete_reagent_addition_snapshot_button.clicked.connect(self._delete_selected_reagent_addition_snapshot)
        title_row.addWidget(self.delete_reagent_addition_snapshot_button)
        save_button = QPushButton("保存记录")
        save_button.setObjectName("primaryButton")
        save_button.clicked.connect(self._save_reagent_addition_snapshot)
        title_row.addWidget(save_button)
        panel_layout.addLayout(title_row)
        note = QLabel("任务完成后自动累计；7 种试剂全部加完才算 1 轮，未满一轮会显示当前轮次及已加到的试剂号。")
        note.setObjectName("muted")
        note.setWordWrap(True)
        panel_layout.addWidget(note)

        body = QHBoxLayout()
        self.reagent_addition_snapshot_list = QListWidget()
        self.reagent_addition_snapshot_list.setMinimumWidth(185)
        self.reagent_addition_snapshot_list.itemSelectionChanged.connect(self._show_selected_reagent_addition_snapshot)
        body.addWidget(self.reagent_addition_snapshot_list, 1)

        detail = QFrame()
        detail_layout = QVBoxLayout(detail)
        detail_layout.setContentsMargins(4, 0, 0, 0)
        self.reagent_addition_detail_title = QLabel("当前未存档记录")
        self.reagent_addition_detail_title.setObjectName("cardTitle")
        detail_layout.addWidget(self.reagent_addition_detail_title)
        self.reagent_addition_detail_note = QLabel("点击左侧记录可查看当时保存的完整明细。")
        self.reagent_addition_detail_note.setObjectName("muted")
        detail_layout.addWidget(self.reagent_addition_detail_note)
        self.reagent_addition_detail_table = QTableWidget(10, 3)
        self.reagent_addition_detail_table.setHorizontalHeaderLabels(("试管", "加液进度", "已加试剂"))
        self.reagent_addition_detail_table.verticalHeader().setVisible(False)
        self.reagent_addition_detail_table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.reagent_addition_detail_table.setSelectionMode(QTableWidget.SelectionMode.NoSelection)
        header = self.reagent_addition_detail_table.horizontalHeader()
        header.setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
        header.setSectionResizeMode(1, QHeaderView.ResizeMode.ResizeToContents)
        header.setSectionResizeMode(2, QHeaderView.ResizeMode.Stretch)
        detail_layout.addWidget(self.reagent_addition_detail_table, 1)
        body.addWidget(detail, 2)
        panel_layout.addLayout(body, 1)
        self._refresh_reagent_addition_history(select_current=True)
        return panel

    def record_reagent_addition(self, tube_number: int, reagent_name: Optional[str]) -> None:
        """Thread-safe entry point invoked after a right-arm reagent action succeeds."""
        self.reagent_addition_completed.emit(tube_number, reagent_name or "未命名试剂")

    def _record_reagent_addition_on_ui(self, tube_number: int, reagent_name: str) -> None:
        if not 1 <= tube_number <= 10:
            return
        self.reagent_addition_rounds[tube_number].append(reagent_name)
        self._refresh_reagent_addition_history(select_current=True)

    def _save_reagent_addition_snapshot(self) -> None:
        default_name = f"加试剂记录_{datetime.now().strftime('%Y%m%d_%H%M%S')}"
        name, accepted = QInputDialog.getText(self, "保存加试剂记录", "记录名称", text=default_name)
        name = name.strip()
        if not accepted or not name:
            return
        snapshot = {
            "id": uuid.uuid4().hex,
            "name": name,
            "saved_at": datetime.now().isoformat(timespec="seconds"),
            "tubes": {str(tube): list(rounds) for tube, rounds in self.reagent_addition_rounds.items()},
        }
        self.reagent_addition_snapshots.append(snapshot)
        try:
            REAGENT_ADDITION_HISTORY_PATH.parent.mkdir(parents=True, exist_ok=True)
            REAGENT_ADDITION_HISTORY_PATH.write_text(
                json.dumps({"version": 1, "snapshots": self.reagent_addition_snapshots}, ensure_ascii=False, indent=2),
                encoding="utf-8",
            )
        except OSError as error:
            self.reagent_addition_snapshots.pop()
            QMessageBox.warning(self, "保存失败", f"无法保存加试剂记录：\n{error}")
            return
        self._refresh_reagent_addition_history(selected_snapshot_id=str(snapshot["id"]))
        self._show_toast(f"已保存加试剂记录：{name}")

    def _delete_selected_reagent_addition_snapshot(self) -> None:
        item = self.reagent_addition_snapshot_list.currentItem()
        snapshot_id = item.data(Qt.ItemDataRole.UserRole) if item is not None else None
        if not snapshot_id:
            return
        snapshot_index = next(
            (index for index, entry in enumerate(self.reagent_addition_snapshots) if str(entry["id"]) == str(snapshot_id)),
            None,
        )
        if snapshot_index is None:
            return
        snapshot = self.reagent_addition_snapshots[snapshot_index]
        answer = QMessageBox.question(
            self,
            "删除加试剂记录",
            f"确定删除“{snapshot.get('name', '未命名记录')}”吗？\n此操作不会影响当前未存档记录。",
        )
        if answer != QMessageBox.StandardButton.Yes:
            return
        deleted_snapshot = self.reagent_addition_snapshots.pop(snapshot_index)
        try:
            REAGENT_ADDITION_HISTORY_PATH.parent.mkdir(parents=True, exist_ok=True)
            REAGENT_ADDITION_HISTORY_PATH.write_text(
                json.dumps({"version": 1, "snapshots": self.reagent_addition_snapshots}, ensure_ascii=False, indent=2),
                encoding="utf-8",
            )
        except OSError as error:
            self.reagent_addition_snapshots.insert(snapshot_index, deleted_snapshot)
            QMessageBox.warning(self, "删除失败", f"无法更新加试剂记录：\n{error}")
            return
        self._refresh_reagent_addition_history(select_current=True)
        self._show_toast("已删除加试剂记录")

    def _refresh_reagent_addition_history(
        self,
        select_current: bool = False,
        selected_snapshot_id: Optional[str] = None,
    ) -> None:
        if not hasattr(self, "reagent_addition_snapshot_list"):
            return
        self.reagent_addition_snapshot_list.blockSignals(True)
        self.reagent_addition_snapshot_list.clear()
        current = QListWidgetItem("当前未存档记录")
        current.setData(Qt.ItemDataRole.UserRole, None)
        self.reagent_addition_snapshot_list.addItem(current)
        selected_row = 0
        for row, snapshot in enumerate(reversed(self.reagent_addition_snapshots), start=1):
            item = QListWidgetItem(str(snapshot.get("name", "未命名记录")))
            item.setToolTip(str(snapshot.get("saved_at", "")))
            item.setData(Qt.ItemDataRole.UserRole, str(snapshot["id"]))
            self.reagent_addition_snapshot_list.addItem(item)
            if str(snapshot["id"]) == selected_snapshot_id:
                selected_row = row
        self.reagent_addition_snapshot_list.setCurrentRow(selected_row if not select_current else 0)
        self.reagent_addition_snapshot_list.blockSignals(False)
        self._show_selected_reagent_addition_snapshot()

    def _show_selected_reagent_addition_snapshot(self) -> None:
        item = self.reagent_addition_snapshot_list.currentItem()
        snapshot_id = item.data(Qt.ItemDataRole.UserRole) if item is not None else None
        snapshot = next(
            (entry for entry in self.reagent_addition_snapshots if str(entry["id"]) == str(snapshot_id)),
            None,
        ) if snapshot_id else None
        if snapshot is None:
            rounds = self.reagent_addition_rounds
            self.reagent_addition_detail_title.setText("当前未存档记录")
            self.reagent_addition_detail_note.setText("实时累计；点击“保存记录”可命名并保留此十管快照。")
        else:
            raw_tubes = snapshot.get("tubes", {})
            rounds = {
                tube: [str(value) for value in raw_tubes.get(str(tube), [])]
                for tube in range(1, 11)
            }
            self.reagent_addition_detail_title.setText(str(snapshot.get("name", "未命名记录")))
            self.reagent_addition_detail_note.setText(f"保存时间：{snapshot.get('saved_at', '')}")
        self.delete_reagent_addition_snapshot_button.setEnabled(snapshot is not None)
        for row, tube in enumerate(range(1, 11)):
            tube_rounds = rounds.get(tube, [])
            values = (
                f"试管 {tube:02d}",
                self._format_reagent_round_progress(tube_rounds),
                self._format_reagent_history(tube_rounds),
            )
            for column, value in enumerate(values):
                cell = QTableWidgetItem(value)
                cell.setTextAlignment(Qt.AlignmentFlag.AlignCenter if column < 2 else Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
                self.reagent_addition_detail_table.setItem(row, column, cell)

    @staticmethod
    def _format_reagent_round_progress(reagents: list[str]) -> str:
        """Seven successful additions constitute one complete reagent round."""
        total = len(reagents)
        if total == 0:
            return "未开始"
        completed_rounds, reagent_number = divmod(total, 7)
        if reagent_number == 0:
            return f"已完成 {completed_rounds} 轮"
        return f"第 {completed_rounds + 1} 轮 · {reagent_number} 号试剂"

    @staticmethod
    def _format_reagent_history(reagents: list[str]) -> str:
        if not reagents:
            return "--"
        return "、".join(
            f"{index % 7 + 1}号：{name}"
            for index, name in enumerate(reagents)
        )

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
        if uses_v4l2(self.camera_backend):
            # V4L2 exposes the driver's positive exposure_absolute value,
            # which is commonly much larger than DirectShow exposure stops.
            self.exposure_value_input.setRange(1.0, 100000.0)
            self.exposure_value_input.setDecimals(0)
            self.exposure_value_input.setSingleStep(1.0)
            self.exposure_value_input.setValue(156.0)
            self.exposure_value_input.setToolTip(
                "Linux V4L2 原生曝光值（通常为整数、每单位 100 微秒）；"
                "实际范围由相机驱动决定。"
            )
        else:
            self.exposure_value_input.setRange(-20.0, 20.0)
            self.exposure_value_input.setDecimals(1)
            self.exposure_value_input.setSingleStep(0.1)
            self.exposure_value_input.setValue(-6.0)
            self.exposure_value_input.setToolTip(
                "手动曝光值；数值范围由相机驱动决定。"
            )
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
        self.select_camera_tube_rois(None)

    def _select_roi_layer(self, offset: int) -> None:
        if hasattr(self, "current_layer_selector"):
            self.current_layer_selector.setCurrentIndex(offset // 5)
        if self._selected_roi_record() is None:
            self._ensure_active_roi_record()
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

    def _run_coordinate_row(self, row: int) -> None:
        """Run the selected Cartesian pose on the arm assigned to this point."""
        if self._manual_point_run_handler is None:
            QMessageBox.warning(self, "运行不可用", "机械臂运行接口尚未初始化。请通过 main.py 的 real 模式启动。")
            return
        if not self.scheduling_paused:
            QMessageBox.warning(self, "请先暂停", "请先点击“暂停”，确认自动任务已停止后再手动运行点位。")
            return
        if self._point_move_running:
            self._show_toast("已有点位正在运行，请等待机械臂到达后再操作")
            return
        name_item = self.coordinate_table.item(row, 0)
        point_name = str(name_item.data(Qt.ItemDataRole.UserRole) or name_item.text())
        raw_values = [self.coordinate_table.item(row, column).text().strip() for column in range(1, len(COORDINATE_FIELDS))]
        if any(value in ("", "--") for value in raw_values):
            QMessageBox.warning(self, "坐标未设置", f"“{point_name}”没有完整位姿，不能运行。")
            return
        try:
            pose = [float(value) for value in raw_values]
        except ValueError:
            QMessageBox.warning(self, "坐标无效", f"“{point_name}”包含无效位姿，不能运行。")
            return
        arm_name = "右臂" if point_name in RIGHT_ARM_POINT_NAMES else "左臂"
        answer = QMessageBox.question(
            self,
            "确认运行点位",
            f"将控制{arm_name}移动到“{point_name}”。\n请确认机械臂周围无人、无障碍物后继续。",
        )
        if answer != QMessageBox.StandardButton.Yes:
            return
        self._point_move_running = True
        self.mode_label.setText(f"● {arm_name}运行：{point_name}")
        self._show_toast(f"{arm_name}开始运行“{point_name}”")

        def run_point() -> None:
            try:
                self._manual_point_run_handler(point_name, pose)
            except Exception as error:  # Keep SDK/network errors inside the worker thread.
                self.manual_point_move_finished.emit(point_name, str(error))
            else:
                self.manual_point_move_finished.emit(point_name, "")

        threading.Thread(target=run_point, name="manual-point-run", daemon=True).start()

    def _run_joint_row(self, row: int) -> None:
        """Run the selected joint pose on the arm assigned to this point."""
        if self._manual_joint_run_handler is None:
            QMessageBox.warning(self, "运行不可用", "机械臂运行接口尚未初始化。请通过 main.py 的 real 模式启动。")
            return
        if not self.scheduling_paused:
            QMessageBox.warning(self, "请先暂停", "请先点击“暂停”，确认自动任务已停止后再手动运行关节点位。")
            return
        if self._point_move_running:
            self._show_toast("已有点位正在运行，请等待机械臂到达后再操作")
            return
        name_item = self.joint_table.item(row, 0)
        point_name = str(name_item.data(Qt.ItemDataRole.UserRole) or name_item.text())
        raw_values = [self.joint_table.item(row, column).text().strip() for column in range(1, len(JOINT_FIELDS))]
        if any(value in ("", "--") for value in raw_values):
            QMessageBox.warning(self, "关节数据未设置", f"“{point_name}”没有完整关节数据，不能运行。")
            return
        try:
            joints = [float(value) for value in raw_values]
        except ValueError:
            QMessageBox.warning(self, "关节数据无效", f"“{point_name}”包含无效关节数据，不能运行。")
            return
        arm_name = "右臂" if point_name in RIGHT_ARM_POINT_NAMES else "左臂"
        answer = QMessageBox.question(
            self,
            "确认运行关节点位",
            f"将控制{arm_name}按 J1–J6 移动到“{point_name}”。\n请确认机械臂周围无人、无障碍物后继续。",
        )
        if answer != QMessageBox.StandardButton.Yes:
            return
        self._point_move_running = True
        self.mode_label.setText(f"● {arm_name}运行：{point_name}")
        self._show_toast(f"{arm_name}开始运行“{point_name}”")

        def run_joint() -> None:
            try:
                self._manual_joint_run_handler(point_name, joints)
            except Exception as error:  # Keep SDK/network errors inside the worker thread.
                self.manual_point_move_finished.emit(point_name, str(error))
            else:
                self.manual_point_move_finished.emit(point_name, "")

        threading.Thread(target=run_joint, name="manual-joint-run", daemon=True).start()

    def _finish_manual_point_move(self, point_name: str, error: str) -> None:
        self._point_move_running = False
        if error:
            self.mode_label.setText("● 点位运行失败")
            QMessageBox.warning(self, "点位运行失败", f"“{point_name}”未能完成运行：\n{error}")
            return
        self.mode_label.setText(f"● 已到达：{point_name}")
        self._show_toast(f"已到达“{point_name}”")

    def _set_joint_row(self, row: int, values: tuple[str, ...]) -> None:
        for column, value in enumerate(values):
            item = QTableWidgetItem(value)
            item.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
            self.joint_table.setItem(row, column, item)

    def _copy_joint_row(self, row: int) -> None:
        values = [self.joint_table.item(row, column).text() for column in range(1, len(JOINT_FIELDS))]
        if any(value in ("", "--") for value in values):
            QMessageBox.warning(self, "关节数据未设置", "该点位没有完整关节数据，无法复制。")
            return
        try:
            copied_values = [format(float(value), ".12g") for value in values]
        except ValueError:
            QMessageBox.warning(self, "关节数据无效", "该点位包含无效关节数据，无法复制。")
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

    def _is_selected_coordinate_record_locked(self) -> bool:
        record = self._selected_coordinate_record()
        return record is not None and bool(record.get("locked", False))

    def _toggle_coordinate_record_lock(self, record_id: str) -> None:
        record = next((item for item in self.coordinate_records if str(item["id"]) == record_id), None)
        if record is None:
            return
        self.selected_coordinate_record_id = record_id
        record["locked"] = not bool(record.get("locked", False))
        self._load_selected_coordinate_record()
        self._write_coordinate_points()
        self._refresh_coordinate_tree()
        state = "已锁定，不能编辑" if record["locked"] else "已解锁，可以编辑"
        self._show_toast(f"“{record['name']}”{state}")

    def _archive_coordinate_record(self, record_id: str) -> None:
        """Write a non-destructive timestamped backup for one coordinate record."""
        record = next((item for item in self.coordinate_records if str(item["id"]) == record_id), None)
        if record is None:
            return
        default_name = f"{record['name']}_{datetime.now().strftime('%Y%m%d_%H%M%S')}"
        archive_name, accepted = QInputDialog.getText(self, "存档坐标记录", "存档名称", text=default_name)
        archive_name = archive_name.strip()
        if not accepted or not archive_name:
            return
        safe_name = "".join(
            "_" if character in '<>:"/\\|?*' else character
            for character in archive_name
        ).strip(" ._") or "坐标记录"
        timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        archive_path = COORDINATE_ARCHIVE_DIRECTORY / f"{safe_name}_{timestamp}_{uuid.uuid4().hex[:6]}.json"
        payload = {
            "version": 1,
            "archived_at": datetime.now().isoformat(timespec="seconds"),
            "archive_name": archive_name,
            "source_record_id": record["id"],
            "source_record_name": record["name"],
            "units": {"x": "m", "y": "m", "z": "m", "rx": "rad", "ry": "rad", "rz": "rad"},
            "record": record,
        }
        try:
            COORDINATE_ARCHIVE_DIRECTORY.mkdir(parents=True, exist_ok=True)
            archive_path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
        except OSError as error:
            QMessageBox.warning(self, "存档失败", f"无法保存“{record['name']}”的存档：\n{error}")
            return
        self._commit_coordinate_record(record, f"存档：{archive_name}", archived=True)
        self._show_toast(f"已存档：{archive_name}")

    @staticmethod
    def _load_coordinate_history() -> list[dict[str, object]]:
        if not COORDINATE_HISTORY_PATH.is_file():
            return []
        try:
            payload = json.loads(COORDINATE_HISTORY_PATH.read_text(encoding="utf-8"))
        except (OSError, TypeError, ValueError):
            return []
        commits = payload.get("commits", []) if isinstance(payload, dict) else []
        return [commit for commit in commits if isinstance(commit, dict)]

    @staticmethod
    def _write_coordinate_history(commits: list[dict[str, object]]) -> None:
        payload = {"version": 1, "commits": commits}
        COORDINATE_HISTORY_PATH.parent.mkdir(parents=True, exist_ok=True)
        COORDINATE_HISTORY_PATH.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")

    def _ensure_coordinate_history(self) -> None:
        """History is deliberately created only when the user archives a record."""
        return

    @staticmethod
    def _make_coordinate_commit(record: dict[str, object], message: str) -> dict[str, object]:
        # JSON round-trip creates an immutable-at-save-time snapshot rather
        # than retaining a reference to the live record dictionary.
        snapshot = json.loads(json.dumps(record, ensure_ascii=False))
        return {
            "id": uuid.uuid4().hex,
            "record_id": record["id"],
            "record_name": record["name"],
            "created_at": datetime.now().isoformat(timespec="seconds"),
            "message": message,
            "snapshot": snapshot,
        }

    def _commit_coordinate_record(
        self,
        record: Optional[dict[str, object]],
        message: str,
        archived: bool = False,
    ) -> None:
        if record is None or not archived:
            return
        commits = self._load_coordinate_history()
        commit = self._make_coordinate_commit(record, message)
        commit["archived"] = archived
        commits.append(commit)
        try:
            self._write_coordinate_history(commits)
        except OSError as error:
            QMessageBox.warning(self, "提交历史保存失败", f"坐标已保存，但提交历史未写入：\n{error}")

    def _restore_coordinate_record_commit(self, record_id: str, commit: dict[str, object]) -> bool:
        """Restore the pose and joint data from one selected immutable commit."""
        record = next((item for item in self.coordinate_records if str(item["id"]) == record_id), None)
        if record is None:
            return False
        if bool(record.get("locked", False)):
            QMessageBox.information(self, "记录已锁定", "请先点击开锁图标，再应用历史 Commit。")
            return False
        snapshot = commit.get("snapshot", {})
        if not isinstance(snapshot, dict):
            QMessageBox.warning(self, "Commit 无效", "该 Commit 不包含可恢复的数据快照。")
            return False
        answer = QMessageBox.question(
            self,
            "应用历史 Commit",
            f"将“{record['name']}”恢复到 Commit {str(commit.get('id', ''))[:8]} 的数据。\n"
            "当前数据会先自动保存为“恢复前快照”。",
        )
        if answer != QMessageBox.StandardButton.Yes:
            return False
        self.selected_coordinate_record_id = record_id
        self._commit_coordinate_record(record, "恢复前快照")
        record["points"] = json.loads(json.dumps(snapshot.get("points", []), ensure_ascii=False))
        record["joint_points"] = json.loads(json.dumps(snapshot.get("joint_points", []), ensure_ascii=False))
        self._load_selected_coordinate_record()
        self._write_coordinate_points()
        self._commit_coordinate_record(
            record,
            f"恢复 Commit {str(commit.get('id', ''))[:8]}：{commit.get('message', '')}",
        )
        self._refresh_coordinate_tree()
        self._show_toast(f"已恢复 Commit {str(commit.get('id', ''))[:8]}")
        return True

    def _show_coordinate_record_history(self, record_id: str) -> None:
        record = next((item for item in self.coordinate_records if str(item["id"]) == record_id), None)
        if record is None:
            return
        commits = [
            commit for commit in self._load_coordinate_history()
            if str(commit.get("record_id")) == record_id and bool(commit.get("archived", False))
        ]
        commits.reverse()
        dialog = QDialog(self)
        dialog.setWindowTitle(f"提交历史：{record['name']}")
        dialog.resize(860, 560)
        layout = QVBoxLayout(dialog)
        title = QLabel(f"{record['name']} · 提交历史")
        title.setStyleSheet("font-size: 18px; font-weight: 700;")
        layout.addWidget(title)
        layout.addWidget(QLabel("左侧时间线为每一次提交；选中节点可查看该版本的完整快照。"))
        splitter = QSplitter(Qt.Orientation.Horizontal)
        timeline = QListWidget()
        timeline.setItemDelegate(CommitTimelineDelegate(timeline))
        timeline.setStyleSheet(
            "QListWidget { background: #1E1E1E; border: none; color: #F3F4F6; }"
            "QListWidget::item { border: none; }"
        )
        for row, commit in enumerate(commits):
            item = QListWidgetItem(str(commit.get("message", "未命名提交")))
            item.setData(Qt.ItemDataRole.UserRole, row)
            item.setData(
                Qt.ItemDataRole.UserRole + 1,
                f"{commit.get('created_at', '')}  ·  {str(commit.get('id', ''))[:8]}",
            )
            timeline.addItem(item)
        preview = QWidget()
        preview_layout = QVBoxLayout(preview)
        preview_layout.setContentsMargins(10, 8, 10, 8)
        snapshot_title = QLabel("选择一条提交以查看数据快照")
        snapshot_title.setStyleSheet("font-size: 16px; font-weight: 700;")
        preview_layout.addWidget(snapshot_title)
        mode_layout = QHBoxLayout()
        mode_layout.addWidget(QLabel("数据类型"))
        mode_group = QButtonGroup(preview)
        pose_button = QPushButton("位姿数据")
        joint_button = QPushButton("关节数据")
        for index, button in enumerate((pose_button, joint_button)):
            button.setObjectName("dataModeButton")
            button.setCheckable(True)
            mode_group.addButton(button, index)
            mode_layout.addWidget(button)
        pose_button.setChecked(True)
        mode_layout.addStretch()
        preview_layout.addLayout(mode_layout)
        snapshot_stack = QStackedWidget()

        def make_snapshot_table(headings: tuple[str, ...]) -> QTableWidget:
            table = QTableWidget(len(FIXED_POINT_NAMES), len(headings))
            table.setHorizontalHeaderLabels(headings)
            table.verticalHeader().setVisible(False)
            table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
            table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
            header = table.horizontalHeader()
            header.setSectionResizeMode(0, QHeaderView.ResizeMode.Fixed)
            table.setColumnWidth(0, 190)
            for column in range(1, len(headings)):
                header.setSectionResizeMode(column, QHeaderView.ResizeMode.Stretch)
            return table

        snapshot_pose_table = make_snapshot_table(COORDINATE_HEADINGS)
        snapshot_joint_table = make_snapshot_table(JOINT_HEADINGS)
        snapshot_stack.addWidget(snapshot_pose_table)
        snapshot_stack.addWidget(snapshot_joint_table)
        mode_group.idClicked.connect(snapshot_stack.setCurrentIndex)
        preview_layout.addWidget(snapshot_stack, 1)
        apply_commit_button = QPushButton("应用此 Commit")
        apply_commit_button.setObjectName("primaryButton")
        apply_commit_button.setEnabled(False)
        preview_layout.addWidget(apply_commit_button)

        def populate_snapshot_table(table: QTableWidget, fields: tuple[str, ...], raw_points: object) -> None:
            points = {
                str(point.get("name")): point
                for point in raw_points if isinstance(point, dict) and point.get("name")
            } if isinstance(raw_points, list) else {}
            table.blockSignals(True)
            try:
                for row, name in enumerate(FIXED_POINT_NAMES):
                    values = [name]
                    point = points.get(name)
                    for field in fields[1:]:
                        try:
                            values.append(format(float(point[field]), ".12g") if point is not None else "--")
                        except (KeyError, TypeError, ValueError):
                            values.append("--")
                    for column, value in enumerate(values):
                        item = QTableWidgetItem(value)
                        item.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
                        table.setItem(row, column, item)
            finally:
                table.blockSignals(False)

        def show_snapshot() -> None:
            item = timeline.currentItem()
            row = int(item.data(Qt.ItemDataRole.UserRole)) if item is not None else -1
            if row < 0:
                return
            commit = commits[row]
            snapshot = commit.get("snapshot", {})
            snapshot = snapshot if isinstance(snapshot, dict) else {}
            snapshot_title.setText(
                f"{commit.get('message', '数据快照')} · {commit.get('created_at', '')}"
            )
            populate_snapshot_table(snapshot_pose_table, COORDINATE_FIELDS, snapshot.get("points", []))
            populate_snapshot_table(snapshot_joint_table, JOINT_FIELDS, snapshot.get("joint_points", []))
            apply_commit_button.setEnabled(not bool(record.get("locked", False)))

        def apply_selected_commit() -> None:
            item = timeline.currentItem()
            row = int(item.data(Qt.ItemDataRole.UserRole)) if item is not None else -1
            if row >= 0 and self._restore_coordinate_record_commit(record_id, commits[row]):
                dialog.accept()

        timeline.itemSelectionChanged.connect(show_snapshot)
        apply_commit_button.clicked.connect(apply_selected_commit)
        splitter.addWidget(timeline)
        splitter.addWidget(preview)
        splitter.setSizes((310, 510))
        layout.addWidget(splitter, 1)
        close_button = QPushButton("关闭")
        close_button.clicked.connect(dialog.accept)
        layout.addWidget(close_button)
        if commits:
            timeline.setCurrentRow(0)
        dialog.exec()

    def _update_coordinate_record_controls(self) -> None:
        if not hasattr(self, "coordinate_table"):
            return
        record = self._selected_coordinate_record()
        can_edit = record is not None and not self._is_selected_coordinate_record_locked()
        self.delete_coordinate_record_button.setEnabled(
            can_edit and not self._is_reference_coordinate_record()
        )
        self.coordinate_inputs["name"].setEnabled(can_edit)
        for field in COORDINATE_FIELDS[1:]:
            self.coordinate_inputs[field].setReadOnly(not can_edit)
        self.coordinate_paste_input.setReadOnly(not can_edit)
        self.coordinate_save_button.setEnabled(can_edit)
        self.coordinate_table.setEditTriggers(
            QTableWidget.EditTrigger.DoubleClicked
            | QTableWidget.EditTrigger.SelectedClicked
            | QTableWidget.EditTrigger.EditKeyPressed
            if can_edit
            else QTableWidget.EditTrigger.NoEditTriggers
        )
        self.joint_inputs["name"].setEnabled(can_edit)
        for field in JOINT_FIELDS[1:]:
            self.joint_inputs[field].setReadOnly(not can_edit)
        self.joint_paste_input.setReadOnly(not can_edit)
        self.joint_save_button.setEnabled(can_edit)
        self.joint_table.setEditTriggers(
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
            for record in records:
                record.setdefault("locked", True)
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
        record = {"id": "default", "name": "默认坐标记录", "points": points, "locked": True}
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
            item = QTreeWidgetItem([str(record["name"]), ""])
            item.setData(0, Qt.ItemDataRole.UserRole, record["id"])
            for point_name in FIXED_POINT_NAMES:
                child = QTreeWidgetItem([point_name, "已设置" if point_name in points else "未设置"])
                item.addChild(child)
            item.setExpanded(True)
            self.coordinate_tree.addTopLevelItem(item)
            self.coordinate_tree.setItemWidget(
                item,
                1,
                self._coordinate_record_status_widget(record, len(points), status),
            )
            if record["id"] == self.selected_coordinate_record_id:
                selected_item = item
        if selected_item is not None:
            self.coordinate_tree.setCurrentItem(selected_item)
        self.coordinate_tree.blockSignals(False)

    def _coordinate_record_status_widget(self, record: dict[str, object], point_count: int, status: str) -> QWidget:
        """Build the status text and its compact open/closed lock control."""
        widget = QWidget(self.coordinate_tree)
        layout = QHBoxLayout(widget)
        layout.setContentsMargins(4, 0, 4, 0)
        layout.setSpacing(5)
        label = QLabel(f"{point_count}/{len(FIXED_POINT_NAMES)} {status}")
        layout.addWidget(label)
        archive_button = QToolButton()
        archive_button.setObjectName("recordArchiveButton")
        archive_button.setText("存档")
        archive_button.setToolTip("将这条记录备份为独立存档文件")
        archive_button.setFixedHeight(28)
        history_button = QToolButton()
        history_button.setObjectName("recordHistoryButton")
        history_button.setText("历史")
        history_button.setToolTip("查看这条记录的提交历史")
        history_button.setFixedHeight(28)
        lock_button = QToolButton()
        lock_button.setObjectName("recordLockButton")
        locked = bool(record.get("locked", False))
        lock_button.setText("🔒" if locked else "🔓")
        lock_button.setToolTip("点击解锁当前记录" if locked else "点击锁定当前记录")
        lock_button.setFixedSize(28, 28)
        lock_button.setStyleSheet(
            "background: #FEF2F2; color: #B91C1C;" if locked else "background: #EFF6FF; color: #1D4ED8;"
        )
        record_id = str(record["id"])
        archive_button.clicked.connect(lambda _checked=False, item_id=record_id: self._archive_coordinate_record(item_id))
        history_button.clicked.connect(lambda _checked=False, item_id=record_id: self._show_coordinate_record_history(item_id))
        lock_button.clicked.connect(lambda _checked=False, item_id=record_id: self._toggle_coordinate_record_lock(item_id))
        layout.addWidget(archive_button)
        layout.addWidget(history_button)
        layout.addWidget(lock_button)
        layout.addStretch()
        return widget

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
        record = {"id": uuid.uuid4().hex, "name": name, "points": [], "locked": True}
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
            QMessageBox.information(self, "基础记录受保护", "基础坐标记录可以编辑，但不能删除。")
            return
        if self._is_selected_coordinate_record_locked():
            QMessageBox.information(self, "记录已锁定", "请先解锁当前记录后再删除。")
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
        self._load_selected_joint_record()
        self._update_coordinate_record_controls()

    def _load_selected_joint_record(self) -> None:
        record = self._selected_coordinate_record()
        joints = {str(point["name"]): point for point in record.get("joint_points", [])} if record else {}
        self.joint_table.blockSignals(True)
        try:
            for row, name in enumerate(FIXED_POINT_NAMES):
                point = joints.get(name)
                if point is None:
                    self._set_joint_row(row, (name, "--", "--", "--", "--", "--", "--"))
                    continue
                try:
                    values = tuple(format(float(point[field]), ".12g") for field in JOINT_FIELDS[1:])
                except (KeyError, TypeError, ValueError):
                    values = ("--", "--", "--", "--", "--", "--")
                self._set_joint_row(row, (name, *values))
        finally:
            self.joint_table.blockSignals(False)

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
            joint_points = []
            for row, name in enumerate(FIXED_POINT_NAMES):
                values = [self.joint_table.item(row, column).text() for column in range(1, len(JOINT_FIELDS))]
                if any(value in ("", "--") for value in values):
                    continue
                try:
                    numeric_values = [float(value) for value in values]
                except ValueError:
                    continue
                joint_points.append(dict(zip(JOINT_FIELDS, (name, *numeric_values))))
            record["joint_points"] = joint_points
        payload = {
            "version": 3,
            "active_record_id": self.selected_coordinate_record_id,
            "applied_record_id": self.applied_coordinate_record_id,
            "units": {"x": "m", "y": "m", "z": "m", "rx": "rad", "ry": "rad", "rz": "rad"},
            "records": self.coordinate_records,
        }
        COORDINATE_JSON_PATH.parent.mkdir(parents=True, exist_ok=True)
        COORDINATE_JSON_PATH.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")

    def _clear_coordinate_inputs(self) -> None:
        if self._is_selected_coordinate_record_locked():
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
        if self._is_selected_coordinate_record_locked():
            self._load_selected_coordinate_record()
            self._show_toast("当前坐标记录已锁定，不能修改")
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
        self._commit_coordinate_record(self._selected_coordinate_record(), f"修改位姿表格：{point_name}")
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
        if self._is_selected_coordinate_record_locked():
            QMessageBox.information(self, "记录已锁定", "请先解锁当前记录后再修改。")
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
        # Fill the complete row as one update.  Otherwise the first changed
        # cell would trigger the table validator while the other five cells
        # still contain "--", and the validator would restore the old row.
        self.coordinate_table.blockSignals(True)
        try:
            self._set_coordinate_row(row, (name, *position_in_meters, *raw_values[3:]))
        finally:
            self.coordinate_table.blockSignals(False)
        self.coordinate_table.selectRow(row)
        self._write_coordinate_points()
        self._commit_coordinate_record(self._selected_coordinate_record(), f"保存位姿数据：{name}")
        self._refresh_coordinate_tree()
        self._show_toast(f"“{name}”坐标已保存")

    def _apply_pasted_joints(self, text: str) -> None:
        values = [value.strip() for value in text.replace("，", ",").split(",")]
        if len(values) != 6:
            return
        try:
            [float(value) for value in values]
        except ValueError:
            return
        for name, value in zip(JOINT_FIELDS[1:], values):
            self.joint_inputs[name].setText(value)

    def _save_edited_joint_cell(self, item: QTableWidgetItem) -> None:
        if item.column() == 0 or self._selected_coordinate_record() is None:
            return
        if self._is_selected_coordinate_record_locked():
            self._load_selected_coordinate_record()
            self._show_toast("当前坐标记录已锁定，不能修改")
            return
        row = item.row()
        values = [
            self.joint_table.item(row, column).text().strip()
            for column in range(1, len(JOINT_FIELDS))
        ]
        if any(value in ("", "--") for value in values):
            self._load_selected_coordinate_record()
            self._show_toast("请填写完整的 J1、J2、J3、J4、J5、J6 关节数据")
            return
        try:
            [float(value) for value in values]
        except ValueError:
            self._load_selected_coordinate_record()
            self._show_toast("关节数据必须为有效数字，未保存更改")
            return
        point_name = self.joint_table.item(row, 0).text()
        self._write_coordinate_points()
        self._commit_coordinate_record(self._selected_coordinate_record(), f"修改关节表格：{point_name}")
        self._load_selected_joint()
        self._show_toast(f"“{point_name}”关节数据已保存")

    def _load_selected_joint(self) -> None:
        row = self.joint_table.currentRow()
        if row < 0:
            return
        name_item = self.joint_table.item(row, 0)
        point_name = str(name_item.data(Qt.ItemDataRole.UserRole) or name_item.text())
        self.joint_inputs["name"].setCurrentText(point_name)
        for name, column in zip(JOINT_FIELDS[1:], range(1, len(JOINT_FIELDS))):
            value = self.joint_table.item(row, column).text()
            self.joint_inputs[name].setText("" if value == "--" else value)

    def _save_joint_input(self) -> None:
        if self._selected_coordinate_record() is None:
            QMessageBox.warning(self, "未选择坐标记录", "请先在左侧新增或选择一条坐标记录。")
            return
        if self._is_selected_coordinate_record_locked():
            QMessageBox.information(self, "记录已锁定", "请先解锁当前记录后再修改。")
            return
        name = self.joint_inputs["name"].currentText()
        values = [self.joint_inputs[field].text().strip() for field in JOINT_FIELDS[1:]]
        try:
            [float(value) for value in values]
        except ValueError:
            QMessageBox.warning(self, "关节数据无效", "J1 至 J6 必须全部填写有效数字。")
            self.joint_inputs["j1"].setFocus()
            return
        row = self.coordinate_point_names.index(name)
        self.joint_table.blockSignals(True)
        try:
            self._set_joint_row(row, (name, *values))
        finally:
            self.joint_table.blockSignals(False)
        self.joint_table.selectRow(row)
        self._write_coordinate_points()
        self._commit_coordinate_record(self._selected_coordinate_record(), f"保存关节数据：{name}")
        self._show_toast(f"“{name}”关节数据已保存")

    def update_runtime(self, frame, task: str, selection_frame=None, tube_task_info=None) -> None:
        """Refresh the monitoring UI from main.py's detection loop."""
        if tube_task_info is not None:
            # main.py only sends the five tubes visible on the active camera
            # layer.  Leave the other layer untouched so its last detection
            # and task information stays visible until that layer is active
            # again.
            for tube_number, item in tube_task_info.items():
                sample_label = self.tube_sample_labels.get(tube_number)
                if sample_label is None:
                    continue
                action_state, reagent, last_reagent, liquid_level = item[:4]
                fill_ratio = item[4] if len(item) > 4 else None
                self.tube_level_labels[tube_number].setText(f"液面：{liquid_level or '未识别'}")
                self.tube_level_indicators[tube_number].set_fill_ratio(fill_ratio)
                sample_label.setText(self._sample_label_text(last_reagent))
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
            # Scale against the QLabel itself rather than the surrounding
            # frame; the frame's layout margins otherwise make the pixmap
            # larger than the label and silently crop its edges.
            available_size = self.runtime_image_label.contentsRect().size()
            self.runtime_image_label.setPixmap(
                _scaled_pixmap(self.camera_image, available_size)
            )

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        self._render_runtime_image()
        for layer_offset in self.layer_detection_images:
            self._render_layer_detection_image(layer_offset)
        if hasattr(self, "_tube_layout_resize_timer"):
            self._tube_layout_resize_timer.start()
        if hasattr(self, "upper_roi_image"):
            self._show_selected_roi_record()

    def pump_events(self) -> None:
        if not self.closed:
            self.app.processEvents()

    def toggle_pause(self) -> None:
        if self._point_move_running:
            QMessageBox.warning(self, "手动运行中", "请等待手动点位运行完成后再启动自动任务。")
            return
        if (
            self.scheduling_paused
            and self.layer_run_mode == "dual"
            and not self._has_both_tube_layers()
        ):
            QMessageBox.warning(self, "双层运行不可用", "双层运行需要上层和下层都至少完成一个试管框选。")
            return
        self.scheduling_paused = not self.scheduling_paused
        if not self.scheduling_paused:
            self.scheduling_started = True
            # The selected layer becomes the automatic scheduler's initial
            # camera position.  It is updated programmatically after that.
            self.current_layer_selector.setEnabled(False)
            for button in self.layer_run_mode_group.buttons():
                button.setEnabled(False)
        if self._robot_pause_handler is not None:
            self._robot_pause_handler(self.scheduling_paused)
        self._refresh_run_control()

    def set_robot_pause_handler(self, handler) -> None:
        """Attach the main-process robot pause/resume callback to the UI."""
        self._robot_pause_handler = handler

    def set_run_reset_handler(self, handler) -> None:
        """Attach the main-process callback that clears the current run state."""
        self._run_reset_handler = handler

    def _reset_runtime_run(self) -> None:
        if not self.scheduling_paused:
            QMessageBox.warning(self, "请先暂停", "请先暂停运行，再 Reset 清除尚未执行的队列任务。")
            return
        if self._run_reset_handler is None:
            QMessageBox.warning(self, "Reset 不可用", "运行调度尚未初始化，请稍后再试。")
            return
        answer = QMessageBox.question(
            self,
            "确认 Reset",
            "确认重置本轮检测与调度状态？\n尚未执行的机械臂队列任务会被清除，不会为 Reset 自动发送新动作。",
        )
        if answer != QMessageBox.StandardButton.Yes:
            return
        try:
            self._run_reset_handler()
        except RuntimeError as error:
            QMessageBox.warning(self, "Reset 失败", str(error))
            return

        self._finish_runtime_reset()
        self._show_toast("已 Reset；请重新选择运行模式和初始层后开始")

    def _finish_runtime_reset(self) -> None:
        self.scheduling_started = False
        self.current_layer_selector.setEnabled(True)
        for button in self.layer_run_mode_group.buttons():
            button.setEnabled(True)
        self._refresh_run_control()
        self.reset_run_button.setEnabled(True)

    def set_manual_point_run_handler(self, handler: Callable[[str, list[float]], object]) -> None:
        """Attach the real-arm callback used by the coordinate-table run icons."""
        self._manual_point_run_handler = handler

    def set_manual_joint_run_handler(self, handler: Callable[[str, list[float]], object]) -> None:
        """Attach the real-arm callback used by the joint-table run icons."""
        self._manual_joint_run_handler = handler

    def _apply_layer_switch_duration(self) -> None:
        """Apply the keyboard-entered automatic camera-layer dwell threshold."""
        try:
            seconds = int(self.layer_switch_duration_input.text())
        except ValueError:
            seconds = 0
        if not 1 <= seconds <= 3600:
            self._show_toast("观测时长请输入 1 到 3600 秒")
            self.layer_switch_duration_input.setFocus()
            return
        self.layer_switch_duration_seconds = float(seconds)
        self._save_detection_settings()
        self._show_toast(f"当前层观测时长已设为 {seconds} 秒")

    def set_low_level_duration(self, seconds: float) -> None:
        """Set the initial low-level trigger duration from main.py arguments."""
        self.low_level_duration_seconds = float(seconds)
        self.low_level_duration_input.setText(f"{seconds:g}")
        self._save_detection_settings()

    def set_liquid_level_limit(self, limit: float) -> None:
        """Set the initial --limit value supplied by main.py."""
        self.liquid_level_limit = float(limit)
        self.liquid_level_limit_input.setText(f"{limit:g}")
        self._save_detection_settings()

    def _apply_liquid_level_limit(self) -> None:
        """Apply the liquid fill-ratio threshold used by the detection loop."""
        try:
            limit = float(self.liquid_level_limit_input.text())
        except ValueError:
            limit = 0.0
        if not 0.01 <= limit <= 0.99:
            self._show_toast("液面阈值请输入 0.01 到 0.99")
            self.liquid_level_limit_input.setFocus()
            return
        self.liquid_level_limit = limit
        self._save_detection_settings()
        self._show_toast(f"液面阈值已设为 {limit:g}")

    def _apply_low_level_duration(self) -> None:
        """Apply the keyboard-entered LOW/NO LEVEL trigger duration."""
        try:
            seconds = float(self.low_level_duration_input.text())
        except ValueError:
            seconds = 0.0
        if not 0.1 <= seconds <= 3600.0:
            self._show_toast("低液位触发时长请输入 0.1 到 3600 秒")
            self.low_level_duration_input.setFocus()
            return
        self.low_level_duration_seconds = seconds
        self._save_detection_settings()
        self._show_toast(f"低液位触发时长已设为 {seconds:g} 秒")

    def _apply_left_arm_queue_delay(self) -> None:
        """Apply the delay between left-arm queueing and command dispatch."""
        try:
            seconds = float(self.left_arm_queue_delay_input.text())
        except ValueError:
            seconds = -1.0
        if not 0.0 <= seconds <= 3600.0:
            self._show_toast("左臂入队等待请输入 0 到 3600 秒")
            self.left_arm_queue_delay_input.setFocus()
            return
        self.left_arm_queue_delay_seconds = seconds
        self._save_detection_settings()
        self._show_toast(f"左臂入队等待已设为 {seconds:g} 秒")

    def _apply_display_prediction_rates(self) -> None:
        """Validate and persist the three display-only descent speeds."""
        try:
            blind = float(self.display_blind_fall_rate_input.text())
            catch = float(self.display_catch_down_rate_input.text())
            wait = float(self.display_wait_fall_rate_input.text())
        except ValueError:
            blind = catch = wait = 0.0
        if not (
            DISPLAY_RATE_MIN_PERCENT_PER_SECOND
            <= wait
            < blind
            < catch
            <= DISPLAY_RATE_MAX_PERCENT_PER_SECOND
        ):
            self._show_toast("显示速度需满足：等待速度 < 缓降速度 < 追赶速度（0.001～10）")
            return
        self.display_blind_fall_percent_per_second = blind
        self.display_catch_down_percent_per_second = catch
        self.display_wait_fall_percent_per_second = wait
        self._save_detection_settings()
        self._show_toast("液面显示预测速度已保存")

    def _apply_secondary_aspiration_ml(self, index: int) -> None:
        """Persist the number of 1 ml aspiration commands for the next right-arm line."""
        self.secondary_aspiration_ml = index + 1
        self._save_detection_settings()
        self._show_toast(f"右臂目标加液量已设为 {self.secondary_aspiration_ml} ml")

    def _set_layer_run_mode(self, mode_id: int) -> None:
        self.layer_run_mode = "single" if mode_id == 0 else "dual"

    def _has_both_tube_layers(self) -> bool:
        return (
            any(1 <= tube_number <= 5 for tube_number in self.tube_rois)
            and any(6 <= tube_number <= 10 for tube_number in self.tube_rois)
        )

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
        self._show_exposure_value(exposure)
        self.exposure_mode_selector.setCurrentIndex(
            0 if is_auto_exposure(auto_exposure, self.camera_backend) else 1
        )
        self.exposure_status.setText(f"当前值：{exposure:g}")

    def _show_exposure_value(self, exposure: float) -> None:
        """Show a driver value without silently clamping it to the UI range."""
        if not math.isfinite(exposure):
            return
        if exposure < self.exposure_value_input.minimum():
            self.exposure_value_input.setMinimum(exposure)
        if exposure > self.exposure_value_input.maximum():
            self.exposure_value_input.setMaximum(exposure)
        self.exposure_value_input.blockSignals(True)
        self.exposure_value_input.setValue(exposure)
        self.exposure_value_input.blockSignals(False)

    def _apply_camera_exposure(self) -> None:
        if self._camera_exposure_handler is None:
            self.exposure_status.setText("相机尚未连接")
            return
        mode = str(self.exposure_mode_selector.currentData())
        requested_exposure = self.exposure_value_input.value() if mode == "manual" else None
        auto_exposure, exposure = self._camera_exposure_handler(mode, requested_exposure)
        self._show_exposure_value(exposure)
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
        self.reset_run_button.setEnabled(self.scheduling_paused)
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
        self.camera_timer.stop()
        self.camera_capture.release()
        for stream in self.layer_detection_captures.values():
            stream.release()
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
