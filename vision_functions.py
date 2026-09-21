"""Tube liquid-level controller with coordinated two-arm actions.

Run this script, select one to ten effective tube ROIs, then press Esc.
Press Enter after each dragged ROI to confirm it. The ROIs are sorted from
left to right and mapped to arm_part.line_1 through arm_part.line_5. A tube that stays below the limit for the configured duration
is queued once.  Lines 1--10 belong to the right arm.  Each completed
right-arm action schedules its paired left-arm line (line N -> line N + 10).
Left-arm tasks have higher queue priority.  Because the camera is mounted on
the left arm, image analysis pauses while a left-arm task is moving; the camera
handle and the last detection records remain alive and are reused afterwards.
"""

from __future__ import annotations

import argparse
from collections import deque
import importlib
import json
import math
import queue
import statistics
import threading
import time
import uuid
from pathlib import Path
from typing import Callable, Optional, Tuple, Union

import cv2
import numpy as np
from camera_backend import auto_exposure_setting, capture_backends

MAX_TUBES = 10
COLORS = ((0, 255, 0), (255, 255, 0), (255, 0, 255), (0, 165, 255), (0, 128, 255))
IDLE = "IDLE"
QUEUED = "QUEUED"
RUNNING = "RUNNING"

# Local copies of the OpenCV helpers used by this controller.

Rect = Tuple[int, int, int, int]

NormalizedRect = tuple[float, float, float, float]
TUBE_ROI_CONFIG_PATH = Path("vision_json/tube_rois.json")


class LiquidLevelStabilizer:
    """Turn mostly-correct per-frame fill ratios into a stable time series."""

    def __init__(
        self,
        window_size: int = 7,
        jump_threshold: float = 0.05,
        jump_confirmations: int = 3,
        missing_hold_seconds: float = 0.5,
        jump_cluster_tolerance: float = 0.03,
    ) -> None:
        if window_size < 1 or jump_confirmations < 1:
            raise ValueError("window_size and jump_confirmations must be positive")
        self.window_size = window_size
        self.jump_threshold = jump_threshold
        self.jump_confirmations = jump_confirmations
        self.missing_hold_seconds = missing_hold_seconds
        self.jump_cluster_tolerance = jump_cluster_tolerance
        self._samples: deque[float] = deque(maxlen=window_size)
        self._pending_jump: deque[float] = deque(maxlen=jump_confirmations)
        self.stable_value: Optional[float] = None
        self.last_reliable_at: Optional[float] = None

    def reset(self) -> None:
        """Forget pre-move measurements so a real post-action level is accepted quickly."""
        self._samples.clear()
        self._pending_jump.clear()
        self.stable_value = None
        self.last_reliable_at = None

    def update(
        self, raw_fill_ratio: Optional[float], now: float
    ) -> tuple[Optional[float], bool, str]:
        """Return ``(stable ratio, raw result accepted, decision reason)``."""
        if raw_fill_ratio is None:
            self._pending_jump.clear()
            if (
                self.stable_value is not None
                and self.last_reliable_at is not None
                and now - self.last_reliable_at <= self.missing_hold_seconds
            ):
                return self.stable_value, False, "holding_last_stable"
            return None, False, "unreliable_timeout"

        raw_fill_ratio = max(0.0, min(float(raw_fill_ratio), 1.0))
        self.last_reliable_at = now
        self._samples.append(raw_fill_ratio)
        candidate = float(statistics.median(self._samples))

        if self.stable_value is None:
            self.stable_value = candidate
            return self.stable_value, True, "initialized"

        raw_is_large_jump = abs(raw_fill_ratio - self.stable_value) > self.jump_threshold
        if abs(candidate - self.stable_value) <= self.jump_threshold:
            self._pending_jump.clear()
            self.stable_value = candidate
            if raw_is_large_jump:
                return self.stable_value, False, "median_rejected_outlier"
            return self.stable_value, True, "median_update"

        if (
            self._pending_jump
            and abs(candidate - statistics.median(self._pending_jump))
            > self.jump_cluster_tolerance
        ):
            self._pending_jump.clear()
        self._pending_jump.append(candidate)
        if (
            len(self._pending_jump) >= self.jump_confirmations
            and max(self._pending_jump) - min(self._pending_jump)
            <= self.jump_cluster_tolerance
        ):
            self.stable_value = float(statistics.median(self._pending_jump))
            self._pending_jump.clear()
            return self.stable_value, True, "confirmed_jump"
        return self.stable_value, False, "pending_jump_confirmation"


class LiquidLevelDisplayCalibration:
    """Map detected liquid levels to a per-refill 0%--100% display range.

    The trigger measurement is the display-only 0% point.  The 100% point is
    captured only after the complete right-arm line succeeds, using the median
    of several accepted post-action measurements.  Raw/stabilized ratios used
    by the scheduling trigger never pass through this class.
    """

    def __init__(
        self,
        full_sample_count: int = 5,
        full_capture_timeout_seconds: float = 3.0,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        if full_sample_count < 1:
            raise ValueError("full_sample_count must be positive")
        if full_capture_timeout_seconds <= 0.0:
            raise ValueError("full_capture_timeout_seconds must be positive")
        self.full_sample_count = full_sample_count
        self.full_capture_timeout_seconds = float(full_capture_timeout_seconds)
        self._clock = clock
        self.zero_ratio: Optional[float] = None
        self.full_ratio: Optional[float] = None
        self._awaiting_full = False
        self._full_capture_started_at: Optional[float] = None
        self._full_samples: deque[float] = deque(maxlen=full_sample_count)

    @property
    def awaiting_full(self) -> bool:
        """Whether post-fill samples are still allowed to delay a layer switch."""
        if (
            self._awaiting_full
            and self._full_capture_started_at is not None
            and self._clock() - self._full_capture_started_at
            >= self.full_capture_timeout_seconds
        ):
            # Display calibration must never block physical scheduling forever.
            # If the surface cannot be detected after a refill, abandon this
            # capture and let the camera move to the next layer.
            self._awaiting_full = False
            self._full_capture_started_at = None
            self._full_samples.clear()
        return self._awaiting_full

    @staticmethod
    def _clamp(fill_ratio: float) -> float:
        return max(0.0, min(float(fill_ratio), 1.0))

    def reset(self) -> None:
        self.zero_ratio = None
        self.full_ratio = None
        self._awaiting_full = False
        self._full_capture_started_at = None
        self._full_samples.clear()

    def mark_trigger(self, fill_ratio: Optional[float]) -> None:
        """Record the liquid height that started this refill as display 0%."""
        self.zero_ratio = 0.0 if fill_ratio is None else self._clamp(fill_ratio)
        self._awaiting_full = False
        self._full_capture_started_at = None
        self._full_samples.clear()

    def mark_addition_complete(self) -> None:
        """Start capturing 100% only after the entire right-arm line returns."""
        if self.zero_ratio is None:
            return
        self._awaiting_full = True
        self._full_capture_started_at = self._clock()
        self._full_samples.clear()

    def update(self, fill_ratio: Optional[float], accepted: bool = False) -> Optional[float]:
        """Return the UI ratio without changing the ratio used by the trigger."""
        current_ratio = None if fill_ratio is None else self._clamp(fill_ratio)

        if self.awaiting_full:
            if current_ratio is not None and accepted:
                self._full_samples.append(current_ratio)
                if len(self._full_samples) >= self.full_sample_count:
                    candidate = float(statistics.median(self._full_samples))
                    if self.zero_ratio is not None and candidate > self.zero_ratio:
                        self.full_ratio = candidate
                        self._awaiting_full = False
                        self._full_capture_started_at = None
                        self._full_samples.clear()
                        return 1.0
            return 0.0

        if self.zero_ratio is None:
            return current_ratio
        if self.full_ratio is None or self.full_ratio <= self.zero_ratio:
            return 0.0
        if current_ratio is None:
            return None
        return self._clamp(
            (current_ratio - self.zero_ratio) / (self.full_ratio - self.zero_ratio)
        )


class LiquidLevelDisplayTracker:
    """Rate-limit display-only liquid levels while camera observations are absent.

    The tracker never feeds values back into detection or task scheduling.  Its
    three rates are ratios per second: for example ``0.0002`` means 0.02
    percentage points per second.
    """

    def __init__(
        self,
        blind_fall_rate: float = 0.0002,
        catch_down_rate: float = 0.005,
        wait_fall_rate: float = 0.00005,
        floor_margin: float = 0.001,
        sync_tolerance: float = 0.002,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self._clock = clock
        self.display_ratio: Optional[float] = None
        self._last_updated_at: Optional[float] = None
        self.floor_margin = self._positive(floor_margin, "floor_margin", allow_zero=True)
        self.sync_tolerance = self._positive(sync_tolerance, "sync_tolerance", allow_zero=True)
        self.set_rates(blind_fall_rate, catch_down_rate, wait_fall_rate)

    @staticmethod
    def _positive(value: float, name: str, *, allow_zero: bool = False) -> float:
        parsed = float(value)
        if not math.isfinite(parsed) or parsed < 0.0 or (
            parsed == 0.0 and not allow_zero
        ):
            qualifier = "non-negative" if allow_zero else "positive"
            raise ValueError(f"{name} must be finite and {qualifier}")
        return parsed

    @staticmethod
    def _clamp(ratio: float) -> float:
        return max(0.0, min(float(ratio), 1.0))

    def set_rates(
        self,
        blind_fall_rate: float,
        catch_down_rate: float,
        wait_fall_rate: float,
    ) -> None:
        """Update rates without resetting the current display position."""
        blind = self._positive(blind_fall_rate, "blind_fall_rate")
        catch = self._positive(catch_down_rate, "catch_down_rate")
        wait = self._positive(wait_fall_rate, "wait_fall_rate")
        if not wait < blind < catch:
            raise ValueError("display rates must satisfy wait < blind < catch")
        self.blind_fall_rate = blind
        self.catch_down_rate = catch
        self.wait_fall_rate = wait

    def reset(self, display_ratio: Optional[float] = None) -> None:
        self.display_ratio = (
            None if display_ratio is None else self._clamp(display_ratio)
        )
        self._last_updated_at = None

    def _elapsed(self) -> float:
        now = self._clock()
        if self._last_updated_at is None:
            self._last_updated_at = now
            return 0.0
        elapsed = max(0.0, now - self._last_updated_at)
        self._last_updated_at = now
        return elapsed

    def hold(self) -> Optional[float]:
        """Keep the display fixed while consuming elapsed time."""
        self._elapsed()
        return self.display_ratio

    def predict(self, floor_ratio: float) -> Optional[float]:
        """Descend slowly without reaching the guarded target floor."""
        elapsed = self._elapsed()
        if self.display_ratio is None:
            return None
        guarded_floor = self._clamp(floor_ratio + self.floor_margin)
        self.display_ratio = max(
            guarded_floor,
            self.display_ratio - self.blind_fall_rate * elapsed,
        )
        return self.display_ratio

    def observe(
        self,
        measured_ratio: Optional[float],
        *,
        force_sync: bool = False,
    ) -> Optional[float]:
        """Reconcile the display with a reliable camera measurement.

        A display above reality descends quickly.  A display below reality
        continues descending at the very slow waiting rate until the real level
        catches it.  ``force_sync`` is reserved for a confirmed refill increase.
        """
        elapsed = self._elapsed()
        if measured_ratio is None:
            return self.display_ratio
        measured = self._clamp(measured_ratio)
        if self.display_ratio is None or force_sync:
            self.display_ratio = measured
            return self.display_ratio

        error = measured - self.display_ratio
        if abs(error) <= self.sync_tolerance:
            self.display_ratio = measured
        elif error < 0.0:
            self.display_ratio = max(
                measured,
                self.display_ratio - self.catch_down_rate * elapsed,
            )
        else:
            self.display_ratio = max(
                0.0,
                self.display_ratio - self.wait_fall_rate * elapsed,
            )
        return self.display_ratio


def liquid_level_is_safe(
    fill_ratio: Optional[float],
    limit: float,
    low_timer_active: bool,
    recovery_margin: float = 0.02,
) -> bool:
    """Apply hysteresis only while deciding whether to cancel a low-level timer."""
    if fill_ratio is None:
        return False
    recovery_limit = limit + recovery_margin if low_timer_active else limit
    return fill_ratio >= recovery_limit


def _valid_tube_rois(entries: object) -> dict[int, Rect]:
    """Extract valid one-based tube ROI slots from serialized entries."""
    if not isinstance(entries, list):
        return {}
    rois: dict[int, Rect] = {}
    for entry in entries:
        try:
            index = int(entry["index"])
            roi = tuple(int(value) for value in entry["roi"])
        except (KeyError, TypeError, ValueError):
            continue
        if 1 <= index <= MAX_TUBES and len(roi) == 4 and roi[2] > 0 and roi[3] > 0:
            rois[index] = roi
    return rois


def load_tube_roi_records(path: Path = TUBE_ROI_CONFIG_PATH) -> tuple[Optional[str], list[dict[str, object]]]:
    """Load named ROI records, converting the former single-record format when needed."""
    if not path.is_file():
        return None, []
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError, TypeError):
        return None, []

    if not isinstance(payload, dict):
        return None, []

    if isinstance(payload.get("records"), list):
        records = []
        for raw_record in payload["records"]:
            if not isinstance(raw_record, dict):
                continue
            record_id = str(raw_record.get("id", ""))
            name = str(raw_record.get("name", ""))
            if not record_id or not name:
                continue
            panel_rois: dict[int, NormalizedRect] = {}
            for entry in raw_record.get("tubes", []):
                try:
                    index = int(entry["index"])
                    panel_roi = tuple(float(value) for value in entry["panel_roi"])
                except (KeyError, TypeError, ValueError):
                    continue
                if 1 <= index <= MAX_TUBES and len(panel_roi) == 4 and panel_roi[2] > 0.0 and panel_roi[3] > 0.0:
                    panel_rois[index] = panel_roi
            records.append(
                {
                    "id": record_id,
                    "name": name,
                    "tubes": [
                        {
                            "index": index,
                            "layer": "upper" if index <= 5 else "lower",
                            "roi": list(roi),
                            **({"panel_roi": list(panel_rois[index])} if index in panel_rois else {}),
                        }
                        for index, roi in sorted(_valid_tube_rois(raw_record.get("tubes")).items())
                    ],
                    "frame_size": raw_record.get("frame_size"),
                    "screenshot": raw_record.get("screenshot"),
                    "layer_screenshots": raw_record.get("layer_screenshots", {}),
                    "layer_frame_sizes": raw_record.get("layer_frame_sizes", {}),
                }
            )
        active_id = str(payload.get("active_record_id", "")) or None
        if active_id not in {record["id"] for record in records}:
            active_id = str(records[0]["id"]) if records else None
        return active_id, records

    legacy_rois = _valid_tube_rois(payload.get("tubes")) if isinstance(payload, dict) else {}
    if not legacy_rois:
        return None, []
    return "default", [{
        "id": "default",
        "name": "默认记录",
        "tubes": [
            {"index": index, "layer": "upper" if index <= 5 else "lower", "roi": list(roi)}
            for index, roi in sorted(legacy_rois.items())
        ],
        "frame_size": payload.get("frame_size"),
        "screenshot": None,
        "layer_screenshots": {},
        "layer_frame_sizes": {},
    }]


def save_tube_roi_records(
    records: list[dict[str, object]], active_record_id: Optional[str], path: Path = TUBE_ROI_CONFIG_PATH
) -> None:
    """Persist named ROI records and the record selected for the controller."""
    payload = {"version": 2, "active_record_id": active_record_id, "records": records}
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")


def load_saved_tube_rois(path: Path = TUBE_ROI_CONFIG_PATH) -> dict[int, Rect]:
    """Load the ROI slots from the active named record."""
    active_id, records = load_tube_roi_records(path)
    for record in records:
        if record["id"] == active_id:
            return _valid_tube_rois(record["tubes"])
    return {}


def load_saved_tube_panel_rois(path: Path = TUBE_ROI_CONFIG_PATH) -> dict[int, NormalizedRect]:
    """Load active-record tube rectangles normalized to their backlight panel."""
    active_id, records = load_tube_roi_records(path)
    for record in records:
        if record["id"] != active_id:
            continue
        normalized: dict[int, NormalizedRect] = {}
        for entry in record["tubes"]:
            try:
                index = int(entry["index"])
                roi = tuple(float(value) for value in entry["panel_roi"])
            except (KeyError, TypeError, ValueError):
                continue
            if 1 <= index <= MAX_TUBES and len(roi) == 4 and roi[2] > 0.0 and roi[3] > 0.0:
                normalized[index] = roi
        return normalized
    return {}

def save_tube_rois(
    rois: dict[int, Rect], frame_size: Optional[tuple[int, int]] = None, path: Path = TUBE_ROI_CONFIG_PATH
) -> None:
    """Persist partial upper/lower tube selections as one shared record."""
    tubes = [
        {
            "index": index,
            "layer": "upper" if index <= 5 else "lower",
            "roi": list(rois[index]),
        }
        for index in sorted(rois)
        if 1 <= index <= MAX_TUBES
    ]
    record: dict[str, object] = {"id": uuid.uuid4().hex, "name": "默认记录", "tubes": tubes}
    if frame_size is not None:
        record["frame_size"] = list(frame_size)
    save_tube_roi_records([record], str(record["id"]), path)



def parse_camera_source(value: str) -> Union[int, str]:
    """将纯整数当作本机摄像头索引，其余内容原样作为 RTSP/USB/视频路径传给 OpenCV。"""
    try:
        return int(value)
    except ValueError:
        return value


# 功能：按系统选择后端打开本地相机，或直接打开 URL/文件源。
# 参数：source 为编号或地址；backend_name 为 auto、dshow、msmf、v4l2。
# 返回：成功打开的 cv2.VideoCapture；全部失败时返回最后一个失败对象供调用方报错。

def open_capture(source: Union[int, str], backend_name: str) -> cv2.VideoCapture:
    """打开本地相机；auto 在 Windows 使用 DirectShow，在 Linux 使用 V4L2。"""
    if isinstance(source, str):
        return cv2.VideoCapture(source)

    last_capture: Optional[cv2.VideoCapture] = None
    for backend in capture_backends(backend_name):
        if last_capture is not None:
            last_capture.release()
        capture = cv2.VideoCapture(source, backend)
        if capture.isOpened():
            return capture
        last_capture = capture
    # 返回最后一次失败的对象，使调用方按统一路径给出错误信息。
    return last_capture if last_capture is not None else cv2.VideoCapture()


# 功能：在实时帧中人工框选单根试管有效液位区域。
# 参数：frame 为原图；maximum_width/height 为显示上限。
# 返回：还原到原始分辨率的 Rect；选框无效时抛出 RuntimeError。

def configure_camera_exposure(
    capture: cv2.VideoCapture,
    auto_exposure: str,
    exposure: Optional[float],
    gain: Optional[float],
    backend_name: str = "auto",
) -> None:
    """设置 UVC 相机曝光参数，并打印驱动实际返回值。

    Windows DirectShow 常用 0.75 表示自动曝光、0.25 表示手动曝光；Linux V4L2
    通常使用 3 和 1。不同厂商对曝光数值刻度不完全一致，因此读取回传值仅用于确认
    控制请求是否被驱动接受。通常曝光值越小，画面越暗。
    """
    if auto_exposure in ("manual", "auto"):
        capture.set(
            cv2.CAP_PROP_AUTO_EXPOSURE,
            auto_exposure_setting(auto_exposure, backend_name),
        )

    if exposure is not None:
        capture.set(cv2.CAP_PROP_EXPOSURE, exposure)
    if gain is not None:
        capture.set(cv2.CAP_PROP_GAIN, gain)

    print(
        "相机参数：auto_exposure=%s exposure=%s gain=%s"
        % (
            capture.get(cv2.CAP_PROP_AUTO_EXPOSURE),
            capture.get(cv2.CAP_PROP_EXPOSURE),
            capture.get(cv2.CAP_PROP_GAIN),
        ),
        flush=True,
    )


# 功能：单根试管实时相机或 RTSP 检测入口。
# 参数：从命令行读取源、后端、ROI、曝光、录像、JSON 和板/模板跟踪设置。
# 返回：无；实时显示并按需保存录像和最终 JSON。

def fill_ratio_from_level(
    roi: Rect, level_y: Optional[int], empty_zone_ratio: float = 0.18
) -> Tuple[float, bool]:
    """将液面坐标换算为填充比例，并屏蔽空管时常见的底部边缘误检。

    试管漏空后，管底或固定座常在 ROI 底部产生强水平边缘。若检测结果位于 ROI 最底部的
    ``empty_zone_ratio`` 范围内，将其视为 0% EMPTY，而不是误报为约 10% 到 20% 的液面。
    """
    _, y, _, height = roi
    if level_y is None:
        return 0.0, True
    ratio = float(np.clip((y + height - level_y) / height, 0.0, 1.0))
    if ratio <= empty_zone_ratio:
        return 0.0, True
    return ratio, False


# 功能：解析 --roi 的 "x,y,width,height" 文本。
# 参数：value 为四个逗号分隔的整数。
# 返回：整数 Rect；无效格式或过小尺寸会抛出 argparse.ArgumentTypeError。

def clamp_roi(roi: Rect, shape: Tuple[int, ...]) -> Rect:
    """将 ROI 限制在图像边界内，并保证裁剪结果至少为 2 x 2 像素。

    OpenCV 手工框选、命令行坐标和默认 ROI 都可能出现边界误差。x/y 先被夹到合法起点，
    再把宽高截断为不超出右边和下边的值。这里不负责判断 ROI 是否有实际业务意义。
    """
    x, y, w, h = roi
    image_h, image_w = shape[:2]
    x = max(0, min(x, image_w - 1))
    y = max(0, min(y, image_h - 1))
    w = max(2, min(w, image_w - x))
    h = max(2, min(h, image_h - y))
    return x, y, w, h


# 功能：按比例缩小图像以适应显示窗口，不影响检测原始分辨率。
# 参数：frame 为原图；maximum_width/maximum_height 为显示上限。
# 返回：(显示图, 显示尺寸除以原图尺寸的缩放比例)。

def fit_for_display(frame: np.ndarray, maximum_width: int, maximum_height: int) -> Tuple[np.ndarray, float]:
    """按比例缩小显示图像，并返回“显示尺寸 / 原图尺寸”的缩放因子。

    检测始终在原始分辨率上执行，缩放只用于避免超大图片使 OpenCV 窗口无法完整显示。
    ``cv2.selectROI`` 返回的是显示图的坐标，因此调用方必须除以这里的 ``scale``，还原为
    原图坐标后才能用于检测。函数只缩小、不放大，避免插值造成误导性的显示效果。
    """
    height, width = frame.shape[:2]
    scale = min(1.0, maximum_width / width, maximum_height / height)
    if scale == 1.0:
        return frame, scale
    # INTER_AREA 适合缩小图像，通常比线性插值更能保留整体亮度和轮廓。
    shown = cv2.resize(frame, (round(width * scale), round(height * scale)), interpolation=cv2.INTER_AREA)
    return shown, scale


# 功能：在 ROI 中央宽度内根据亮度梯度和暗带定位液面。
# 参数：frame 为 BGR 图；roi 为试管有效液位 Rect。
# 返回：(全图液面 y 或 None, 0~1 置信度)；会排除管口和管底区域。

def find_liquid_level(frame: np.ndarray, roi: Rect) -> Tuple[Optional[int], float]:
    """返回液面 y 坐标与置信度。

    背光下液面通常是横向亮度突变/暗线。只使用试管中间 60%，避免玻璃左右边缘。
    返回的 y 是相对于整张原图的坐标，不是相对于 ROI 的坐标。置信度范围为 0 到 1；低于
    0.10 时认为峰值与正常背景波动难以区分，返回 ``None`` 表示未找到可靠液面。
    """
    x, y, w, h = roi
    # 转为 float32，防止后续求梯度和相减时在 uint8 范围内溢出或丢失小数。
    gray = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY).astype(np.float32)
    # 丢弃左右各 20%：管壁弧度、玻璃边线和高光通常比液面有更强的亮度变化。
    inner = gray[y:y + h, x + w // 5:x + w * 4 // 5]
    if inner.shape[0] < 10 or inner.shape[1] < 2:
        return None, 0.0

    # 每一行取横向中位数而非均值，可降低气泡、污渍和局部反光对液面判断的影响。
    profile = np.median(inner, axis=1)#axis=1 表示按行中位数，axis=0 表示按列中位数
    # 9 行均值平滑抑制高频噪声，同时保留液面产生的较宽亮度跃迁。
    profile = np.convolve(profile, np.ones(9, dtype=np.float32) / 9.0, mode="same")
    # gradient 对应相邻行亮度的变化绝对值，亮到暗和暗到亮的液面均可被检测。
    gradient = np.abs(np.gradient(profile))
    # 液面也可能是一条暗线；该项仅奖励低于整体中位亮度的行，不惩罚亮液面。
    darkness = np.maximum(0.0, np.median(profile) - profile)
    # 以边缘为主、暗线为辅。0.35 是经验权重，避免暗背景纹理压过真实液面边缘。
    score = gradient + 0.35 * darkness

    # 试管口、底座通常是整幅 ROI 中最强的边缘。排除顶部 20% 和底部 22%，仅在中间
    # 有效区寻找液面，避免将管口误判为高液位、将管底误判为空管附近液面。
    upper_exclusion = max(8, int(h * 0.20))
    lower_exclusion = max(upper_exclusion, int(h * 0.22))
    valid = score[upper_exclusion:h - lower_exclusion]
    if valid.size == 0:
        return None, 0.0
    # 分层液体会形成多条水平界面。此前直接取全局最大峰，较强的下层分界面会覆盖真正的
    # 上液面；这里改为提取可靠的局部峰，并从上到下选择第一条。若顶部候选不可靠，宁可
    # 返回未识别，也绝不回退到更下方的分层界面。
    median_score = float(np.median(valid))
    mad_score = float(np.median(np.abs(valid - median_score)))
    # 同时要求绝对亮度变化和相对背景的突出程度，抑制背光纹理产生的微弱峰。
    candidate_floor = max(1.0, median_score + 2.5 * max(mad_score, 0.20))
    minimum_spacing = max(6, int(h * 0.04))

    candidates: list[tuple[int, float, float]] = []
    for offset in range(1, len(valid) - 1):
        peak_score = float(valid[offset])
        if peak_score < candidate_floor:
            continue
        if peak_score < float(valid[offset - 1]) or peak_score < float(valid[offset + 1]):
            continue

        relative_confidence = float((peak_score / (median_score + 1e-6) - 1.0) / 5.0)
        absolute_confidence = peak_score / 3.0
        confidence = float(np.clip(min(relative_confidence, absolute_confidence), 0.0, 1.0))
        if confidence >= 0.10:
            candidates.append((offset + upper_exclusion, peak_score, confidence))

    if not candidates:
        return None, 0.0

    # 同一条界面经平滑后可能出现相邻多个局部峰；将它们合并，只保留其中最强的一点。
    merged_candidates: list[tuple[int, float, float]] = []
    for candidate in candidates:
        if merged_candidates and candidate[0] - merged_candidates[-1][0] < minimum_spacing:
            if candidate[1] > merged_candidates[-1][1]:
                merged_candidates[-1] = candidate
        else:
            merged_candidates.append(candidate)

    row, _peak_score, confidence = merged_candidates[0]
    return y + row, confidence


# 功能：绘制单图检测的背光板、试管、限位线、液面线和状态文字。
# 参数：frame 为原图；panel/roi 为位置；level_y/confidence 为检测结果；limit 为报警比例。
# 返回：(新的标注图, 填充比例)。

def find_central_backlight_panel(frame: np.ndarray) -> Optional[Rect]:
    """提取中间白色背光板的紧贴轮廓及其外接矩形，不合并板外亮区。

    与图片版通用 ``find_panel`` 的区别在于：这里不做会扩大轮廓的形态学闭运算。闭运算会将
    悬在板前的竖直试管和两侧反光连到白板，造成矩形向下或向两侧越界。当前函数使用较高的
    动态亮度阈值，仅保留中间、宽而扁且面积足够大的高亮连通域；其 bounding box 直接来自
    连通域像素，所以边界紧贴实际白色板面。
    """
    gray = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
    # 轻度平滑减少压缩噪声，但不使用形态学扩张/闭运算，避免改变真实白板轮廓。
    blurred = cv2.GaussianBlur(gray, (5, 5), 0)
    otsu_threshold, _ = cv2.threshold(
        blurred, 0, 255, cv2.THRESH_BINARY + cv2.THRESH_OTSU
    )
    # 150 排除大多数灰色试管和环境；Otsu+20 在更亮的画面中进一步收紧白板边缘。
    threshold = max(90, int(otsu_threshold) + 20)
    _, mask = cv2.threshold(blurred, threshold, 255, cv2.THRESH_BINARY)
    _, _, stats, centroids = cv2.connectedComponentsWithStats(mask, connectivity=8)

    image_h, image_w = gray.shape
    candidates: list[tuple[float, Rect]] = []
    for stat, centroid in zip(stats[1:], centroids[1:]):
        x, y, width, height, area = (int(value) for value in stat)
        aspect_ratio = width / max(height, 1)
        center_x, center_y = centroid
        rectangularity = area / max(width * height, 1)
        # 白色背光板在画面中间且明显宽于高；这些条件会排除顶部灯带、左右试管和底部容器。
        if width < image_w * 0.30 or height < image_h * 0.12:
            continue
        if not 1.5 <= aspect_ratio <= 8.0:
            continue
        if not image_w * 0.20 <= center_x <= image_w * 0.80:
            continue
        if not image_h * 0.30 <= center_y <= image_h * 0.90:
            continue
        # A backlight panel remains a dense, broad bright rectangle even when
        # tubes partly occlude it. Isolated glare is usually sparse or has no
        # sustained contrast against its immediate surroundings.
        if rectangularity < 0.22:
            continue

        margin = max(8, min(width, height) // 8)
        outer_x = max(0, x - margin)
        outer_y = max(0, y - margin)
        outer_right = min(image_w, x + width + margin)
        outer_bottom = min(image_h, y + height + margin)
        outer = gray[outer_y:outer_bottom, outer_x:outer_right]
        ring_mask = np.ones(outer.shape, dtype=bool)
        ring_mask[y - outer_y:y - outer_y + height, x - outer_x:x - outer_x + width] = False
        if not ring_mask.any():
            continue
        panel_mean = float(np.mean(gray[y:y + height, x:x + width]))
        ring_mean = float(np.mean(outer[ring_mask]))
        local_contrast = panel_mean - ring_mean
        if local_contrast < 16.0:
            continue
        # Area alone makes a large reflection win. Score full rectangular,
        # locally bright panels higher while retaining the central-position bias.
        center_penalty = abs(center_x - image_w / 2.0) * height
        score = area * rectangularity * (1.0 + min(local_contrast, 100.0) / 100.0)
        candidates.append((score - 0.15 * center_penalty, (x, y, width, height)))

    return max(candidates, default=(0.0, None), key=lambda item: item[0])[1]


# 功能：求试管 ROI 与背光板的有效交集，防止标注和计算落在板外。
# 参数：roi 为试管框；panel 为板框；frame_shape 为图像尺寸。
# 返回：板内 Rect；交集过小时抛出 RuntimeError。

def roi_to_panel_coordinates(roi: Rect, panel: Rect) -> NormalizedRect:
    """将试管 ROI 表示为相对背光板的比例坐标。

    例如 x 比例为 ``(roi_x - panel_x) / panel_width``。背光板移动、缩放后，只要试管相对
    背光板的位置不变，就能通过该比例重新计算试管的新位置。这是视频跟踪的几何预测步骤。
    """
    roi_x, roi_y, roi_w, roi_h = roi
    panel_x, panel_y, panel_w, panel_h = panel
    return (
        (roi_x - panel_x) / panel_w,
        (roi_y - panel_y) / panel_h,
        roi_w / panel_w,
        roi_h / panel_h,
    )


# 功能：根据当前背光板和预存比例恢复试管的预期绝对位置。
# 参数：relative_roi 为归一化试管框；panel 为当前板框。
# 返回：当前帧中的 Rect，并保证最小可检测尺寸。

def roi_from_panel_coordinates(relative_roi: NormalizedRect, panel: Rect) -> Rect:
    """由背光板当前坐标和相对比例坐标计算试管 ROI 的预测位置。"""
    relative_x, relative_y, relative_w, relative_h = relative_roi
    panel_x, panel_y, panel_w, panel_h = panel
    return (
        round(panel_x + relative_x * panel_w),
        round(panel_y + relative_y * panel_h),
        max(4, round(relative_w * panel_w)),
        max(8, round(relative_h * panel_h)),
    )


# 功能：对连续帧矩形做指数平滑，减小轮廓定位抖动。
# 参数：previous 为上一帧框；current 为当前框；alpha 为当前框权重，通常在 0~1。
# 返回：四个坐标均已四舍五入的平滑 Rect。



# 功能：在首帧中选择一到四个试管 ROI，并按从左到右顺序编号。
# 参数：frame 为原始首帧；maximum_width/height 为选择窗口显示上限。
# 返回：长度为 1~4 的 Rect 列表；没有确认任何试管时抛出 RuntimeError。
def select_tube_rois(frame: np.ndarray, maximum_width: int, maximum_height: int) -> list[Rect]:
    shown, scale = fit_for_display(frame, maximum_width, maximum_height)
    window_name = "蛋白纯化实验:Drag ROI, Enter confirm, Esc start"
    selected: list[tuple[int, int, int, int]] = []
    drag_start: Optional[tuple[int, int]] = None
    drag_end: Optional[tuple[int, int]] = None
    pending: Optional[tuple[int, int, int, int]] = None

    def on_mouse(event: int, x: int, y: int, _: int, __: object) -> None:
        nonlocal drag_start, drag_end, pending
        if event == cv2.EVENT_LBUTTONDOWN and len(selected) < MAX_TUBES:
            drag_start = (x, y)
            drag_end = (x, y)
        elif event == cv2.EVENT_MOUSEMOVE and drag_start is not None:
            drag_end = (x, y)
        elif event == cv2.EVENT_LBUTTONUP and drag_start is not None:
            drag_end = (x, y)
            left, right = sorted((drag_start[0], drag_end[0]))
            top, bottom = sorted((drag_start[1], drag_end[1]))
            if right - left >= 4 and bottom - top >= 8:
                pending = (left, top, right - left, bottom - top)
            drag_start = None
            drag_end = None

    cv2.namedWindow(window_name, cv2.WINDOW_NORMAL)
    cv2.setMouseCallback(window_name, on_mouse)
    while True:
        canvas = shown.copy()
        for index, (x, y, width, height) in enumerate(selected):
            color = COLORS[index]
            cv2.rectangle(canvas, (x, y), (x + width, y + height), color, 2)
            cv2.putText(canvas, "T%d" % (index + 1), (x + 3, y + 18), cv2.FONT_HERSHEY_SCRIPT_SIMPLEX, 0.5, color, 2)
        if pending is not None:
            x, y, width, height = pending
            cv2.rectangle(canvas, (x, y), (x + width, y + height), (255, 255, 255), 1)
            cv2.putText(canvas, "Enter confirm", (x + 3, y + 18), cv2.FONT_HERSHEY_SCRIPT_SIMPLEX, 0.45, (255, 255, 255), 1)
        if drag_start is not None and drag_end is not None:
            cv2.rectangle(canvas, drag_start, drag_end, (255, 255, 255), 1)

        cv2.putText(canvas, "Drag ROI, Enter confirm, ESC start", (12, 28), cv2.FONT_HERSHEY_SCRIPT_SIMPLEX, 0.55, (0, 255, 255), 2)
        cv2.putText(canvas, "Selected: %d / %d  Z undo  R reset" % (len(selected), MAX_TUBES), (12, 54), cv2.FONT_HERSHEY_SCRIPT_SIMPLEX, 0.55, (0, 255, 255), 2)
        cv2.imshow(window_name, canvas)

        key = cv2.waitKey(20) & 0xFF
        if key in (13, 32) and pending is not None and len(selected) < MAX_TUBES:
            selected.append(pending)
            pending = None
        if key == 27 and selected:
            break
        if key in (ord("z"), 8, 127):
            if pending is not None:
                pending = None
            elif selected:
                selected.pop()
        if key in (ord("r"), ord("R")):
            selected.clear()
            pending = None
        if key in (ord("q"),):
            cv2.destroyWindow(window_name)
            raise RuntimeError("已取消试管框选。")

    cv2.destroyWindow(window_name)
    if not selected:
        raise RuntimeError("至少需要确认 1 根试管后才能按 Esc 开始。")
    # 保留按 Enter 确认的框选顺序：第一个确认的框是 T1 / line_1。
    rois = [tuple(int(round(value / scale)) for value in roi) for roi in selected]
    return rois


# 功能：安全加载 arm_part.py 中的 line_1 到 line_20，并延后机械臂断开操作。
# 参数：无；arm_part.py 必须位于工程目录，且 Robotic_Arm SDK 必须可导入。
# 返回：(arm_part 模块, 二十个可调用 line 函数元组)；加载失败时抛出异常。
def load_arm_part_line_functions() -> tuple[object, tuple[Callable[[], None], ...]]:
    from Robotic_Arm.rm_robot_interface import RoboticArm

    original_delete = RoboticArm.rm_delete_robot_arm

    def defer_delete(_: object) -> None:
        """Keep arm_part.py's module-level cleanup from closing the live connection."""

    RoboticArm.rm_delete_robot_arm = defer_delete
    try:
        arm_part_module = importlib.import_module("arm_part")
    finally:
        RoboticArm.rm_delete_robot_arm = original_delete

    actions = tuple(getattr(arm_part_module, "line_%d" % index) for index in range(1, 21))
    if not all(callable(action) for action in actions):
        raise RuntimeError("arm_part.py 必须定义可调用的 line_1 至 line_20。")
    return arm_part_module, actions


def load_virtual_line_functions() -> tuple[Callable[[], None], ...]:
    """Return no-op line actions for camera-only and UI testing."""

    def make_action(line_number: int) -> Callable[[], None]:
        def action() -> None:
            print("virtual line_%d completed" % line_number, flush=True)

        return action

    return tuple(make_action(index) for index in range(1, 21))


class LineActionWorker:
    """Single worker that runs a paired left-arm then right-arm task."""

    # 功能：初始化串行动作队列并启动后台工作线程。
    # 参数：actions 按已选试管编号顺序保存 line_1 到 line_20 的前 N 个函数。
    # 返回：无；对象创建后线程立即等待队列任务。
    def __init__(
        self,
        actions: tuple[Callable[[], None], ...],
        start_paused: bool = False,
        pause_callback: Optional[Callable[[bool], None]] = None,
        task_detail_provider: Optional[Callable[[int], Optional[str]]] = None,
        completion_callback: Optional[Callable[[int, Optional[str]], None]] = None,
        left_arm_queue_delay_provider: Optional[Callable[[], float]] = None,
    ) -> None:
        if len(actions) != 20:
            raise ValueError("actions must contain line_1 through line_20")
        self._actions = actions
        self._queue: queue.PriorityQueue[tuple[int, int, Optional[int]]] = queue.PriorityQueue()
        self._lock = threading.Lock()
        self._states = [IDLE] * 20
        self._errors: list[Optional[str]] = [None] * 20
        self._task_details: list[Optional[str]] = [None] * 20
        self._last_completed_details: list[Optional[str]] = [None] * 20
        self._task_detail_provider = task_detail_provider
        self._completion_callback = completion_callback
        self._left_arm_queue_delay_provider = left_arm_queue_delay_provider
        self._queued_at: list[Optional[float]] = [None] * 20
        # A tube task is a left-arm line (11--20) followed by its matching
        # right-arm line (1--10).  Keep exactly one such pair in flight so a
        # layer switch never has to wait for a backlog of other tubes.
        self._active_pair: Optional[int] = None
        self._cancelled_pairs: set[int] = set()
        self._sequence = 0
        self._running_line: Optional[int] = None
        self._execution_allowed = threading.Event()
        self._closing = threading.Event()
        self._paused = start_paused
        self._pause_callback = pause_callback
        if not start_paused:
            self._execution_allowed.set()
        self._thread = threading.Thread(target=self._run, name="line-action-worker", daemon=True)
        self._thread.start()

    def set_paused(self, paused: bool) -> None:
        """Pause or resume dispatching queued robot line commands.

        Queued lines remain queued while paused, so camera detection can keep
        adding work without sending another command to either arm.
        """
        with self._lock:
            changed = self._paused != paused
            self._paused = paused
        if paused:
            self._execution_allowed.clear()
        if changed and self._pause_callback is not None:
            self._pause_callback(paused)
        if not paused:
            self._execution_allowed.set()

    def paused(self) -> bool:
        with self._lock:
            return self._paused

    # 功能：将一根试管对应的 line 动作放入串行队列。
    # 参数：tube_index 是 0~3 的内部试管索引。
    # 返回：成功入队返回 True；该管已排队或执行中时返回 False。
    def enqueue(self, tube_index: int) -> bool:
        """Queue the paired left-arm then right-arm task for a tube index."""
        return self.enqueue_line(tube_index + 1)

    def enqueue_line(self, line_number: int) -> bool:
        """Queue the left-arm action paired with a one-based right-arm line."""
        if not 1 <= line_number <= 10:
            raise ValueError("line_number must be between 1 and 10")
        with self._lock:
            if self._active_pair is not None:
                return False
            self._active_pair = line_number
        queued = self._enqueue_line(line_number + 10)
        if not queued:
            self._finish_active_pair(line_number)
        return queued

    def pair_active(self) -> bool:
        """Whether a left-arm/right-arm tube task is queued or executing."""
        with self._lock:
            return self._active_pair is not None

    def _finish_active_pair(self, line_number: int) -> None:
        with self._lock:
            if self._active_pair == line_number:
                self._active_pair = None
            self._cancelled_pairs.discard(line_number)

    def clear_queued_tasks(self) -> Optional[int]:
        """Discard queued tube actions without resuming or issuing arm commands.

        A motion already handed to a robot controller cannot be safely stopped
        here.  Its paired follow-up action is cancelled, so Reset never causes
        another queued arm action to begin.
        """
        with self._lock:
            active_pair = self._active_pair
            if active_pair is not None:
                self._cancelled_pairs.add(active_pair)
            for index, state in enumerate(self._states):
                if state == QUEUED:
                    self._states[index] = IDLE
                    self._task_details[index] = None
                    self._errors[index] = None
                    self._queued_at[index] = None
            if self._running_line is None and active_pair is not None:
                self._active_pair = None
                self._cancelled_pairs.discard(active_pair)
            return self._running_line

    def _enqueue_line(self, line_number: int) -> bool:
        if not 1 <= line_number <= 20:
            raise ValueError("line_number must be between 1 and 20")
        index = line_number - 1
        detail = self._task_detail_for(line_number)
        with self._lock:
            if self._states[index] != IDLE:
                return False
            self._states[index] = QUEUED
            self._errors[index] = None
            self._task_details[index] = detail
            self._queued_at[index] = time.monotonic()
            sequence = self._sequence
            self._sequence += 1
        # A completed left-arm action queues its paired right-arm action with
        # higher priority, so each pair is always executed left then right.
        priority = 1 if line_number > 10 else 0
        self._queue.put((priority, sequence, line_number))
        return True

    # 功能：读取指定试管的机械臂任务状态和最近错误。
    # 参数：tube_index 是 0~3 的内部试管索引。
    # 返回：(IDLE/QUEUED/RUNNING 状态字符串, 错误文本或 None)。
    def state(self, tube_index: int) -> tuple[str, Optional[str]]:
        with self._lock:
            return self._states[tube_index], self._errors[tube_index]

    def task_info(self, tube_index: int) -> tuple[str, Optional[str], Optional[str], Optional[str]]:
        """Return state, error, queued/running detail, and last completed detail."""
        with self._lock:
            return (
                self._states[tube_index],
                self._errors[tube_index],
                self._task_details[tube_index],
                self._last_completed_details[tube_index],
            )

    def next_task_detail(self, tube_index: int) -> Optional[str]:
        """Return the detail that would be assigned to this tube's next task."""
        return self._task_detail_for(tube_index + 1)

    def _task_detail_for(self, line_number: int) -> Optional[str]:
        if self._task_detail_provider is None:
            return None
        try:
            return self._task_detail_provider(line_number)
        except (KeyError, TypeError, ValueError):
            return None

    def camera_paused(self) -> bool:
        """Whether the left arm is currently moving the camera."""
        with self._lock:
            return self._running_line is not None and self._running_line > 10

    def _left_arm_queue_delay_seconds(self) -> float:
        """Read the current left-arm queue delay without letting UI errors stop work."""
        if self._left_arm_queue_delay_provider is None:
            return 0.0
        try:
            return max(0.0, float(self._left_arm_queue_delay_provider()))
        except (TypeError, ValueError):
            return 0.0

    def _wait_for_left_arm_delay(self, line_index: int) -> bool:
        """Wait from queue time until a left-arm command may be dispatched.

        The task remains QUEUED while waiting.  Polling in short intervals lets
        Pause/Reset discard it promptly, without ever issuing an arm command.
        """
        while not self._closing.is_set():
            with self._lock:
                if self._states[line_index] != QUEUED:
                    return False
                queued_at = self._queued_at[line_index]
            if queued_at is None:
                return False
            remaining = queued_at + self._left_arm_queue_delay_seconds() - time.monotonic()
            if remaining <= 0.0:
                return True
            self._closing.wait(min(remaining, 0.05))
        return False

    # 功能：串行执行队列中的阻塞 line 函数，仅由后台线程调用。
    # 参数：无；任务从内部 Queue 取出。
    # 返回：无；每个任务结束后将对应试管状态恢复为 IDLE。
    def _run(self) -> None:
        while True:
            _, _, line_number = self._queue.get()
            if line_number is None:
                return
            line_index = line_number - 1
            cancelled = False

            # Left-arm lines carry the camera.  Their configurable wait starts
            # when the task entered the queue, before the command is dispatched.
            if line_number > 10 and not self._wait_for_left_arm_delay(line_index):
                continue

            # Keep the queued task intact until the UI allows robot commands
            # to be dispatched again.  The vision loop continues separately.
            while True:
                self._execution_allowed.wait()
                if self._closing.is_set():
                    return
                with self._lock:
                    # A pause can occur between Event.wait() returning and
                    # this task being marked RUNNING.  Re-checking here keeps
                    # that task queued instead of starting it after Pause.
                    if self._paused:
                        continue
                    if self._states[line_index] != QUEUED:
                        cancelled = True
                        break
                    self._states[line_index] = RUNNING
                    self._queued_at[line_index] = None
                    self._running_line = line_number
                    break
            if cancelled:
                continue
            print("开始执行 line_%d。" % line_number, flush=True)
            succeeded = False
            completed_detail: Optional[str] = None
            try:
                self._actions[line_index]()
                succeeded = True
            except Exception as error:  # Keep video detection alive if a robot command fails.
                with self._lock:
                    self._errors[line_index] = "%s: %s" % (type(error).__name__, error)
                print("line_%d 执行失败：%s" % (line_number, error), flush=True)
            finally:
                with self._lock:
                    if succeeded:
                        completed_detail = self._task_details[line_index]
                        self._last_completed_details[line_index] = completed_detail
                    self._task_details[line_index] = None
                    self._states[line_index] = IDLE
                    self._running_line = None
                print("line_%d 执行结束。" % line_number, flush=True)

            if succeeded and line_number <= 10 and self._completion_callback is not None:
                try:
                    self._completion_callback(line_number, completed_detail)
                except Exception as error:
                    print("line_%d 完成记录失败：%s" % (line_number, error), flush=True)

            if succeeded and line_number > 10:
                right_line_number = line_number - 10
                with self._lock:
                    pair_cancelled = right_line_number in self._cancelled_pairs
                if pair_cancelled:
                    self._finish_active_pair(right_line_number)
                elif self._enqueue_line(right_line_number):
                    print(
                        "line_%d 已成功完成，已加入对应 line_%d。"
                        % (line_number, right_line_number),
                        flush=True,
                    )
                else:
                    self._finish_active_pair(right_line_number)
            elif line_number > 10:
                self._finish_active_pair(line_number - 10)
            else:
                # Whether the right-arm step succeeds or fails, this paired
                # tube task has finished and another tube may be considered.
                self._finish_active_pair(line_number)

    # 功能：等待已开始的动作安全结束并停止后台线程。
    # 参数：无。
    # 返回：无；不会强制中断正在执行的机械臂动作。
    def close(self) -> None:
        self._closing.set()
        # Wake a worker which is waiting behind the Pause gate.  _run checks
        # _closing before it can dispatch a queued robot action.
        self._execution_allowed.set()
        with self._lock:
            sequence = self._sequence
            self._sequence += 1
        self._queue.put((-1, sequence, None))
        self._thread.join()


# 功能：绘制一根试管的状态，并生成对应 JSON 检测记录。
# 参数：frame 会被原地绘制；roi 为当前管框；last_record 为冻结时保留的数据；其余参数描述当前动作和液面结果。
# 返回：该试管的最新或冻结检测记录字典。
def draw_tube(
    frame: np.ndarray,
    tube_index: int,
    roi: Rect,
    limit: float,
    action_state: str,
    action_error: Optional[str],
    last_record: Optional[dict[str, object]],
    level_y: Optional[int] = None,
    confidence: float = 0.0,
    fill_ratio: Optional[float] = None,
) -> dict[str, object]:
    x, y, width, height = roi
    color = COLORS[tube_index % len(COLORS)]
    cv2.rectangle(frame, (x, y), (x + width, y + height), color, 2)
    limit_y = y + int(height * (1.0 - limit))
    cv2.line(frame, (x, limit_y), (x + width, limit_y), (0, 0, 255), 2)
    cv2.putText(frame, "%.0f%%" % (limit * 100), (x + 3, limit_y - 5), cv2.FONT_HERSHEY_SIMPLEX, 0.42, (0, 0, 255), 1)

    if action_state == RUNNING:
        record = dict(last_record or {})
        record.update(
            {
                "tube_index": tube_index + 1,
                "roi": list(roi),
                "recognition_paused": True,
                "action_state": action_state,
                "action_error": action_error,
            }
        )
        label = "T%d %s" % (tube_index + 1, action_state)
        cv2.putText(frame, label, (x + 3, y + 20), cv2.FONT_HERSHEY_SIMPLEX, 0.45, color, 2)
        return record

    if level_y is not None:
        level_y = max(y, min(level_y, y + height))
        cv2.line(frame, (x, level_y), (x + width, level_y), color, 2)

    state = "NO LEVEL" if fill_ratio is None else ("LOW" if fill_ratio < limit else "OK")
    label = "T%d %s" % (tube_index + 1, "--" if fill_ratio is None else "%.1f%%" % (fill_ratio * 100))
    cv2.putText(frame, label, (x + 3, y + 20), cv2.FONT_HERSHEY_SIMPLEX, 0.45, color, 2)
    cv2.putText(frame, state, (x + 3, y + 39), cv2.FONT_HERSHEY_SIMPLEX, 0.42, color, 2)
    return {
        "tube_index": tube_index + 1,
        "roi": list(roi),
        "liquid_y": level_y,
        "fill_ratio": fill_ratio,
        "confidence": confidence,
        "recognition_paused": False,
        "action_state": action_state,
        "action_error": action_error,
        "limit_reached": bool(fill_ratio is not None and fill_ratio >= limit),
    }


# 功能：将当前控制状态写入 JSON，便于上位机读取和故障追溯。
# 参数：path 为 JSON 路径；summary 为可序列化的完整运行状态字典。
# 返回：无；未传 path 时不写入文件。
def write_json(path: Optional[str], summary: dict[str, object]) -> None:
    if not path:
        return
    output = Path(path)
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")


# 功能：四根试管液面检测和 line_1~line_4 串行控制的命令行入口。
# 参数：从命令行读取相机、曝光、报警比例、持续时间、ROI 选择、显示、录像和 JSON 设置。
# 返回：无；实时显示检测结果，退出时安全等待动作完成并断开机械臂连接。
