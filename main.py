"""Application entry point for the tube liquid-level controller."""

from __future__ import annotations

import argparse
import queue
import threading
import time
from pathlib import Path
from typing import Optional

import cv2

from vision_functions import (
    IDLE,
    LiquidLevelDisplayCalibration,
    LiquidLevelDisplayTracker,
    LiquidLevelStabilizer,
    LineActionWorker,
    clamp_roi,
    configure_camera_exposure,
    draw_tube,
    fill_ratio_from_level,
    find_central_backlight_panel,
    find_liquid_level,
    fit_for_display,
    load_saved_tube_rois,
    load_saved_tube_panel_rois,
    load_arm_part_line_functions,
    load_virtual_line_functions,
    liquid_level_is_safe,
    open_capture,
    parse_camera_source,
    roi_from_panel_coordinates,
    roi_to_panel_coordinates,
    write_json,
)

def main() -> None:
    parser = argparse.ArgumentParser(description="Four-tube liquid-level controller")
    parser.add_argument("source", nargs="?", default="0", help="camera index or RTSP URL")
    parser.add_argument("--backend", choices=("auto", "dshow", "msmf", "v4l2"), default="auto",
                        help="camera backend: auto selects DirectShow on Windows, V4L2 on Linux")
    parser.add_argument("--limit", type=float, help="low-level threshold; overrides the saved GUI value")
    parser.add_argument("--duration", type=float, help="continuous low-level duration; overrides the saved GUI value")
    parser.add_argument(
        "--min-confidence",
        type=float,
        default=0.20,
        help="minimum liquid-level confidence required to trigger, default 0.20",
    )
    parser.add_argument("--empty-zone", type=float, default=0.18, help="bottom ratio treated as empty")
    parser.add_argument("--auto-exposure", choices=("keep", "auto", "manual"), default="keep")
    parser.add_argument("--exposure", type=float)
    parser.add_argument("--gain", type=float)
    parser.add_argument("--warmup-frames", type=int, default=90, help="number of frames to read before starting detection")
    parser.add_argument("--record", help="annotated MP4 output")
    parser.add_argument("--json", dest="json_path", default="output/four_tube_line_control.json")
    parser.add_argument("--fps", type=float, default=30.0)
    parser.add_argument("--display-width", type=int, default=1280)
    parser.add_argument("--display-height", type=int, default=720)
    parser.add_argument(
        "--gui",
        action=argparse.BooleanOptionalAction,
        default=True,
        help="use the Qt runtime UI for ROI selection and live monitoring (default; use --no-gui for command-line mode)",
    )
    parser.add_argument(
        "--arm-mode",
        choices=("real", "virtual"),
        default="real",
        help="robot action mode: real hardware (default) or virtual no-op actions",
    )
    args = parser.parse_args()

    limit_from_cli = args.limit is not None
    duration_from_cli = args.duration is not None
    if args.limit is None:
        args.limit = 0.30
    if args.duration is None:
        args.duration = 1.0

    if not 0.0 < args.limit < 1.0:
        parser.error("--limit must be between 0 and 1")
    if args.duration <= 0.0 or args.fps <= 0.0 or args.warmup_frames < 0:
        parser.error("--duration and --fps must be positive; --warmup-frames cannot be negative")
    if not 0.0 <= args.min_confidence <= 1.0:
        parser.error("--min-confidence must be between 0 and 1")
    if not 0.0 <= args.empty_zone < 1.0:
        parser.error("--empty-zone must be between 0 and 1")

    runtime_gui = None
    if args.gui:
        # Import lazily so the command-line mode does not require Qt at runtime.
        from gui import RuntimeGui

        runtime_gui = RuntimeGui(camera_backend=args.backend, camera_source=args.source)
        runtime_gui.camera_capture.warmup_frames = args.warmup_frames
        runtime_gui.set_detection_preview_parameters(
            args.min_confidence, args.empty_zone
        )
        capture = runtime_gui.camera_capture
    else:
        capture = open_capture(parse_camera_source(args.source), args.backend)
        if not capture.isOpened():
            capture.release()
            raise RuntimeError("无法打开视频源：%s" % args.source)
        configure_camera_exposure(
            capture, args.auto_exposure, args.exposure, args.gain, args.backend
        )
        for _ in range(args.warmup_frames):
            ok, _ = capture.read()
            if not ok:
                capture.release()
                raise RuntimeError("相机预热阶段读取失败")

    # Manual point movement is a robot concern, not a camera concern.  Bind
    # these callbacks as soon as the GUI exists and connect the real arms only
    # when a manual or automatic action first needs them.
    arm_part_module = None
    all_actions = None
    worker = None
    robot_load_lock = threading.Lock()

    def ensure_real_robot_runtime():
        nonlocal arm_part_module, all_actions
        with robot_load_lock:
            if arm_part_module is None:
                arm_part_module, all_actions = load_arm_part_line_functions()
        return arm_part_module, all_actions

    def release_robot_arms() -> None:
        """Release robot connections that were opened by manual or automatic use."""
        if arm_part_module is None:
            return
        released: set[int] = set()
        for attribute in ("arm_right", "arm_left", "arm"):
            robot_arm = getattr(arm_part_module, attribute, None)
            if robot_arm is None or id(robot_arm) in released:
                continue
            released.add(id(robot_arm))
            robot_arm.rm_delete_robot_arm()

    if runtime_gui is not None and args.arm_mode == "real":
        def run_manual_robot_action(method_name: str, point_name: str, values: list[float]):
            if worker is not None and worker.pair_active():
                raise RuntimeError("仍有试管任务正在执行或等待执行，请等待其完成后再运行点位。")
            module, _ = ensure_real_robot_runtime()
            # Automatic dispatch remains paused, but a confirmed manual point
            # must be allowed through arm_part.py's per-command pause gate.
            module.set_robot_command_paused(False)
            try:
                return getattr(module, method_name)(point_name, values)
            finally:
                module.set_robot_command_paused(runtime_gui.scheduling_paused)

        def run_manual_coordinate_point(point_name: str, pose: list[float]):
            return run_manual_robot_action("run_ui_coordinate_point", point_name, pose)

        def run_manual_joint_point(point_name: str, joints: list[float]):
            return run_manual_robot_action("run_ui_joint_point", point_name, joints)

        runtime_gui.set_manual_point_run_handler(run_manual_coordinate_point)
        runtime_gui.set_manual_joint_run_handler(run_manual_joint_point)

    def wait_for_camera():
        """Keep the window usable while disconnected or opening a camera."""
        while runtime_gui is not None and not runtime_gui.closed:
            runtime_gui.pump_events()
            ok, available_frame = capture.read()
            if ok and available_frame is not None:
                return available_frame
            time.sleep(0.02)
        return None

    if runtime_gui is not None:
        runtime_gui.pump_events()
        runtime_gui.choose_camera()
        frame = wait_for_camera()
        if frame is None:
            capture.release()
            release_robot_arms()
            return
        configure_camera_exposure(
            capture, args.auto_exposure, args.exposure, args.gain, args.backend
        )
    else:
        ok, frame = capture.read()
        if not ok or frame is None:
            capture.release()
            raise RuntimeError("无法读取首帧")

    saved_rois = load_saved_tube_rois()
    saved_panel_rois = load_saved_tube_panel_rois()
    if runtime_gui is not None:
        if duration_from_cli:
            runtime_gui.set_low_level_duration(args.duration)
        if limit_from_cli:
            runtime_gui.set_liquid_level_limit(args.limit)
        def update_camera_exposure(
            auto_exposure: str, exposure: Optional[float]
        ) -> tuple[float, float]:
            configure_camera_exposure(
                capture, auto_exposure, exposure, None, args.backend
            )
            return (
                float(capture.get(cv2.CAP_PROP_AUTO_EXPOSURE)),
                float(capture.get(cv2.CAP_PROP_EXPOSURE)),
            )

        runtime_gui.set_camera_exposure_handler(update_camera_exposure)
        runtime_gui.update_runtime(frame, "请选择或确认已保存的试管框选记录")
        if not saved_rois:
            runtime_gui._switch_page(0)
            runtime_gui.update_runtime(
                frame,
                "请从主摄像头右上角的“设置 → 试管框选”完成框选",
            )
            while not runtime_gui.closed and not runtime_gui.tube_rois:
                runtime_gui.pump_events()
                ok, next_frame = capture.read()
                if not ok or next_frame is None:
                    next_frame = wait_for_camera()
                    if next_frame is None:
                        break
                frame = next_frame
                runtime_gui.update_runtime(frame, "请在试管框选页完成上层或下层框选")
            if runtime_gui.closed:
                capture.release()
                release_robot_arms()
                return
            saved_rois = dict(runtime_gui.tube_rois)
            saved_panel_rois = dict(runtime_gui.tube_panel_rois)
    if not saved_rois:
        capture.release()
        parser.error("no saved tube ROI record; start the GUI and configure it in the Tube ROI page")

    active_layer_offset = runtime_gui.current_layer_offset() if runtime_gui is not None else 0
    # In GUI mode the first camera pose is selected by the operator.  Do not
    # identify the panel on a pre-start frame; recognition begins only after
    # the left arm has reached that layer's lighting pose.
    initial_panel = find_central_backlight_panel(frame) if runtime_gui is None else None
    line_numbers = [
        line_number
        for line_number in sorted(saved_rois)
        if active_layer_offset < line_number <= active_layer_offset + 5
    ]
    selected_rois = [
        clamp_roi(
            roi_from_panel_coordinates(saved_panel_rois[line_number], initial_panel)
            if initial_panel is not None and line_number in saved_panel_rois
            else saved_rois[line_number],
            frame.shape,
        )
        for line_number in line_numbers
    ]
    relative_rois = [saved_panel_rois[line_number] for line_number in line_numbers] if all(
        line_number in saved_panel_rois for line_number in line_numbers
    ) else ([roi_to_panel_coordinates(roi, initial_panel) for roi in selected_rois] if initial_panel is not None else None)
    rois = selected_rois
    if runtime_gui is not None:
        print("等待开始：相机将先移动到所选照射位，再开始图像识别。", flush=True)
    elif initial_panel is None:
        print("首帧未识别到背光板：已保存四根试管框，等待后续画面捕获背光板。", flush=True)
    else:
        print("首帧背光板已识别，四根试管已完成相对板标定。", flush=True)

    if args.arm_mode == "virtual":
        all_actions = load_virtual_line_functions()
        print("Virtual arm mode enabled: robot and Modbus hardware will not be accessed.", flush=True)
    else:
        arm_part_module, all_actions = ensure_real_robot_runtime()

    def refresh_frame_after_camera_move() -> None:
        """Discard stale pre-move frames before running vision at a new camera pose."""
        nonlocal frame
        if runtime_gui is not None:
            capture.discard_pending_frames()
            frame = wait_for_camera()
            if frame is None:
                raise RuntimeError("相机移动后等待画面时窗口已关闭")
            return
        for _ in range(3):
            ok, next_frame = capture.read()
            if not ok or next_frame is None:
                raise RuntimeError("相机移动到照射位后无法读取画面")
            frame = next_frame

    # The GUI controls the worker's dispatch gate.  For a real arm it also
    # closes arm_part.py's per-command gate, so pausing during a multi-step task
    # prevents the next motion/Modbus instruction from being sent.
    start_paused = runtime_gui is not None and runtime_gui.scheduling_paused
    if arm_part_module is not None:
        arm_part_module.set_robot_command_paused(start_paused)

    def on_worker_pause_changed(paused: bool) -> None:
        if arm_part_module is not None:
            arm_part_module.set_robot_command_paused(paused)

    completed_right_lines: queue.SimpleQueue[int] = queue.SimpleQueue()

    def on_right_action_completed(line_number: int, reagent_name: Optional[str]) -> None:
        # A right-arm line returns only after all of its 4 ml / remainder
        # dispensing rounds have finished.  Queue the display calibration
        # before releasing the pair so a pending layer switch cannot skip the
        # post-addition liquid-level measurement.
        completed_right_lines.put(line_number)
        if runtime_gui is not None:
            runtime_gui.record_reagent_addition(line_number, reagent_name)

    worker = LineActionWorker(
        all_actions,
        start_paused=start_paused,
        pause_callback=on_worker_pause_changed,
        task_detail_provider=arm_part_module.next_bottle_reagent if arm_part_module is not None else None,
        completion_callback=on_right_action_completed,
        left_arm_queue_delay_provider=(
            lambda: runtime_gui.left_arm_queue_delay_seconds
        ) if runtime_gui is not None else None,
    )
    if runtime_gui is not None:
        runtime_gui.set_robot_pause_handler(worker.set_paused)
    print(
        "已选择 %d 根试管，并按从左到右映射到 line_1 至 line_%d；液位不足时先执行对应左臂线，再执行右臂线。"
        % (len(rois), len(rois)),
        flush=True,
    )

    writer: Optional[cv2.VideoWriter] = None
    if args.record:
        output = Path(args.record)
        output.parent.mkdir(parents=True, exist_ok=True)
        writer = cv2.VideoWriter(
            str(output),
            cv2.VideoWriter_fourcc(*"mp4v"),
            args.fps,
            (frame.shape[1], frame.shape[0]),
        )
        if not writer.isOpened():
            worker.close()
            release_robot_arms()
            capture.release()
            raise RuntimeError("无法创建录像文件：%s" % output)

    low_started: dict[int, Optional[float]] = {line_number: None for line_number in line_numbers}
    last_frame_shape = frame.shape
    triggered_while_low = {line_number: False for line_number in line_numbers}
    last_records: dict[int, Optional[dict[str, object]]] = {line_number: None for line_number in line_numbers}
    level_stabilizers = {
        line_number: LiquidLevelStabilizer() for line_number in saved_rois
    }
    display_calibrations = {
        line_number: LiquidLevelDisplayCalibration() for line_number in saved_rois
    }

    def make_display_tracker() -> LiquidLevelDisplayTracker:
        if runtime_gui is None:
            return LiquidLevelDisplayTracker()
        return LiquidLevelDisplayTracker(
            blind_fall_rate=(
                runtime_gui.display_blind_fall_percent_per_second / 100.0
            ),
            catch_down_rate=(
                runtime_gui.display_catch_down_percent_per_second / 100.0
            ),
            wait_fall_rate=(
                runtime_gui.display_wait_fall_percent_per_second / 100.0
            ),
        )

    display_trackers = {
        line_number: make_display_tracker() for line_number in saved_rois
    }

    def refresh_display_tracker_rates() -> None:
        """Apply live GUI rate changes without resetting displayed levels."""
        if runtime_gui is None:
            return
        for tracker in display_trackers.values():
            tracker.set_rates(
                runtime_gui.display_blind_fall_percent_per_second / 100.0,
                runtime_gui.display_catch_down_percent_per_second / 100.0,
                runtime_gui.display_wait_fall_percent_per_second / 100.0,
            )

    def consume_completed_right_actions() -> None:
        """Start full-height capture for every successfully completed right line."""
        while True:
            try:
                completed_line = completed_right_lines.get_nowait()
            except queue.Empty:
                return
            calibration = display_calibrations.get(completed_line)
            if calibration is not None:
                calibration.mark_addition_complete()

    def post_fill_capture_pending() -> bool:
        """Keep the camera on this layer until its completed refill is measured."""
        consume_completed_right_actions()
        return any(
            display_calibrations[line_number].awaiting_full
            for line_number in line_numbers
            if line_number in display_calibrations
        )

    frame_index = 0
    camera_pause_started: Optional[float] = None
    layer_entered_at = time.monotonic()
    last_layer_task_at = layer_entered_at
    layer_switch_pending = False
    camera_layer_positioned = runtime_gui is None
    # Keep a separate round-robin cursor for each camera layer.  Returning to
    # the upper layer after T1 must continue from T2, not restart from T1.
    next_task_cursors = {0: 0, 5: 0}

    if runtime_gui is not None:
        def reset_runtime_schedule() -> None:
            """Clear detection state so the next Start repositions the camera."""
            nonlocal active_layer_offset, line_numbers, rois, relative_rois
            nonlocal low_started, triggered_while_low, last_records
            nonlocal level_stabilizers, display_calibrations, display_trackers
            nonlocal camera_layer_positioned, layer_entered_at, last_layer_task_at
            nonlocal layer_switch_pending, next_task_cursors
            worker.clear_queued_tasks()
            active_layer_offset = runtime_gui.current_layer_offset()
            line_numbers = [
                line_number
                for line_number in sorted(saved_rois)
                if active_layer_offset < line_number <= active_layer_offset + 5
            ]
            if not line_numbers:
                raise RuntimeError("当前框选层没有试管区域，请先框选后再 Reset。")
            rois = [clamp_roi(saved_rois[line_number], last_frame_shape) for line_number in line_numbers]
            relative_rois = [saved_panel_rois[line_number] for line_number in line_numbers] if all(
                line_number in saved_panel_rois for line_number in line_numbers
            ) else None
            low_started = {line_number: None for line_number in line_numbers}
            triggered_while_low = {line_number: False for line_number in line_numbers}
            last_records = {line_number: None for line_number in line_numbers}
            level_stabilizers = {
                line_number: LiquidLevelStabilizer() for line_number in saved_rois
            }
            display_calibrations = {
                line_number: LiquidLevelDisplayCalibration() for line_number in saved_rois
            }
            display_trackers = {
                line_number: make_display_tracker() for line_number in saved_rois
            }
            camera_layer_positioned = False
            layer_entered_at = time.monotonic()
            last_layer_task_at = layer_entered_at
            layer_switch_pending = False
            next_task_cursors = {0: 0, 5: 0}

        runtime_gui.set_run_reset_handler(reset_runtime_schedule)
        runtime_gui._camera_switch_guard = lambda: (
            "机械臂任务尚未结束，请等待任务结束后再切换。" if worker.pair_active()
            else "当前启用了录像，请结束程序后重新选择相机，避免录像尺寸不一致。" if writer is not None
            else None
        )

        def on_camera_changed() -> None:
            nonlocal frame, last_frame_shape
            ok, selected_frame = capture.read()
            if ok and selected_frame is not None:
                frame = selected_frame
                last_frame_shape = selected_frame.shape
            reset_runtime_schedule()

        runtime_gui._camera_changed_handler = on_camera_changed
        runtime_gui.camera_external_updates = True
        runtime_gui.camera_runtime_ready = True

    try:
        while frame is not None:
            now = time.monotonic()
            consume_completed_right_actions()
            refresh_display_tracker_rates()
            liquid_level_limit = runtime_gui.liquid_level_limit if runtime_gui is not None else args.limit
            automatic_layer_control = (
                runtime_gui is not None
                and runtime_gui.scheduling_started
                and not runtime_gui.scheduling_paused
            )
            if automatic_layer_control:
                if not camera_layer_positioned:
                    if arm_part_module is not None:
                        arm_part_module.move_camera_to_tube_layer(active_layer_offset)
                        refresh_frame_after_camera_move()
                    camera_layer_positioned = True
                    layer_entered_at = now
                    last_layer_task_at = now
                    print(
                        "相机已进入 %s 照射位。"
                        % ("上层 T1-T5" if active_layer_offset == 0 else "下层 T6-T10"),
                        flush=True,
                    )
                if runtime_gui.layer_run_mode == "dual":
                    # The 10-second timer is an idle timer, not a task-duration
                    # timer.  A long left/right pair must not immediately cause a
                    # layer change when it completes.
                    if worker.pair_active():
                        last_layer_task_at = now
                    if (
                        now - layer_entered_at >= runtime_gui.layer_switch_duration_seconds
                        or now - last_layer_task_at >= 10.0
                    ):
                        layer_switch_pending = True
                    # Never move the camera in the middle of a left/right tube pair.
                    if (
                        layer_switch_pending
                        and not worker.pair_active()
                        and not post_fill_capture_pending()
                    ):
                        next_layer_offset = 5 if active_layer_offset == 0 else 0
                        next_line_numbers = [
                            line_number
                            for line_number in sorted(saved_rois)
                            if next_layer_offset < line_number <= next_layer_offset + 5
                        ]
                        if next_line_numbers:
                            if arm_part_module is not None:
                                arm_part_module.move_camera_to_tube_layer(next_layer_offset)
                                refresh_frame_after_camera_move()
                            active_layer_offset = next_layer_offset
                            runtime_gui.set_active_camera_layer(active_layer_offset)
                            line_numbers = next_line_numbers
                            rois = [
                                clamp_roi(saved_rois[line_number], frame.shape)
                                for line_number in line_numbers
                            ]
                            relative_rois = [saved_panel_rois[line_number] for line_number in line_numbers] if all(
                                line_number in saved_panel_rois for line_number in line_numbers
                            ) else None
                            low_started = {line_number: None for line_number in line_numbers}
                            triggered_while_low = {line_number: False for line_number in line_numbers}
                            last_records = {line_number: None for line_number in line_numbers}
                            layer_entered_at = now
                            last_layer_task_at = now
                            layer_switch_pending = False
                            print(
                                "相机已切换至 %s 照射位。"
                                % ("上层 T1-T5" if active_layer_offset == 0 else "下层 T6-T10"),
                                flush=True,
                            )
                else:
                    # Single-layer mode must never accumulate an old pending
                    # switch that would prevent newly detected tasks queuing.
                    layer_switch_pending = False
            vision_ready = runtime_gui is None or (
                runtime_gui.scheduling_started and camera_layer_positioned
            )
            camera_paused = worker.camera_paused()
            if camera_paused:
                if camera_pause_started is None:
                    camera_pause_started = now
                    print("左臂动作中：已暂停影像识别，保留相机连接和历史识别结果。", flush=True)
                detected_panel = None
            elif not vision_ready:
                detected_panel = None
            else:
                if camera_pause_started is not None:
                    paused_seconds = now - camera_pause_started
                    low_started = {
                        line_number: None if started is None else started + paused_seconds
                        for line_number, started in low_started.items()
                    }
                    camera_pause_started = None
                    print("左臂动作完成：已恢复影像识别。", flush=True)
                detected_panel = find_central_backlight_panel(frame)
            result = frame.copy()
            if camera_paused:
                cv2.putText(
                    result,
                    "LEFT ARM MOVING: IMAGE ANALYSIS PAUSED",
                    (12, 28),
                    cv2.FONT_HERSHEY_SIMPLEX,
                    0.6,
                    (0, 0, 255),
                    2,
                )
            elif not vision_ready:
                cv2.putText(
                    result,
                    "WAITING TO MOVE CAMERA TO SELECTED LAYER",
                    (12, 28),
                    cv2.FONT_HERSHEY_SIMPLEX,
                    0.6,
                    (0, 255, 255),
                    2,
                )
            elif detected_panel is not None:
                if relative_rois is None:
                    # The first usable panel may arrive after manual ROI
                    # selection while exposure is still settling.
                    relative_rois = [roi_to_panel_coordinates(roi, detected_panel) for roi in rois]
                    print("背光板已捕获，四根试管开始按相对板坐标跟踪。", flush=True)
                rois = [
                    clamp_roi(roi_from_panel_coordinates(relative_roi, detected_panel), frame.shape)
                    for relative_roi in relative_rois
                ]
                panel_x, panel_y, panel_w, panel_h = detected_panel
                cv2.rectangle(result, (panel_x, panel_y), (panel_x + panel_w, panel_y + panel_h), (255, 255, 0), 2)
                cv2.putText(result, "PANEL", (panel_x + 4, max(22, panel_y - 8)), cv2.FONT_HERSHEY_SIMPLEX, 0.55, (255, 255, 0), 2)
            else:
                cv2.putText(
                    result,
                    "WAITING FOR BACKLIGHT PANEL: TUBE DETECTION PAUSED",
                    (12, 28),
                    cv2.FONT_HERSHEY_SIMPLEX,
                    0.6,
                    (0, 255, 255),
                    2,
                )

            current_records: list[dict[str, object]] = []
            task_candidates: list[int] = []
            measured_display_ratios: dict[int, Optional[float]] = {}
            force_display_sync_lines: set[int] = set()
            for line_number, roi in zip(line_numbers, rois):
                tube_index = line_number - 1
                action_state, action_error = worker.state(tube_index)
                if not vision_ready:
                    record = dict(last_records[line_number] or {})
                    record.update(
                        {
                            "tube_index": tube_index + 1,
                            "roi": list(roi),
                            "recognition_paused": True,
                            "action_state": "WAITING FOR CAMERA POSITION",
                            "action_error": None,
                            "panel_detected": None,
                        }
                    )
                    current_records.append(record)
                    continue
                if camera_paused:
                    # Do not run any image algorithm while the camera-mounted left arm moves.
                    # Keep the last result for JSON/UI state, but do not draw its
                    # ROI, level, or status overlays while recognition is paused.
                    # The preview must contain only the pause prompt.
                    record = dict(last_records[line_number] or {})
                    record.update(
                        {
                            "tube_index": tube_index + 1,
                            "roi": list(roi),
                            "recognition_paused": True,
                            "action_state": "CAMERA PAUSED",
                            "action_error": None,
                        }
                    )
                    record["panel_detected"] = None
                    current_records.append(record)
                    continue
                if detected_panel is None:
                    # Tube ROIs are meaningful only relative to a detected
                    # backlight panel.  Never fall back to the stale/static
                    # image coordinates when that panel is absent.
                    low_started[line_number] = None
                    triggered_while_low[line_number] = False
                    record = dict(last_records[line_number] or {})
                    record.update(
                        {
                            "tube_index": tube_index + 1,
                            "roi": list(roi),
                            "recognition_paused": True,
                            "action_state": "WAITING FOR BACKLIGHT PANEL",
                            "action_error": None,
                            "panel_detected": False,
                        }
                    )
                    current_records.append(record)
                    continue
                if action_state != IDLE:
                    # 本轮触发已进入队列或正在执行。动作完成后恢复识别时，
                    # 允许 LOW/NO LEVEL 从零重新计时并再次入队。
                    low_started[line_number] = None
                    triggered_while_low[line_number] = False
                    level_stabilizers[line_number].reset()
                    record = draw_tube(
                        result,
                        tube_index,
                        roi,
                        liquid_level_limit,
                        action_state,
                        action_error,
                        last_records[line_number],
                    )
                    record["panel_detected"] = detected_panel is not None
                    current_records.append(record)
                    continue

                level_y, confidence = find_liquid_level(frame, roi)
                raw_fill_ratio, _ = fill_ratio_from_level(roi, level_y, args.empty_zone)
                reliable = confidence >= args.min_confidence
                fill_ratio, result_accepted, stabilization_reason = level_stabilizers[
                    line_number
                ].update(raw_fill_ratio if reliable else None, now)
                stable_level_y = (
                    roi[1] + roi[3] - round(fill_ratio * roi[3])
                    if fill_ratio is not None
                    else None
                )
                record = draw_tube(
                    result,
                    tube_index,
                    roi,
                    liquid_level_limit,
                    action_state,
                    action_error,
                        last_records[line_number],
                    level_y=stable_level_y,
                    confidence=confidence,
                    fill_ratio=fill_ratio,
                )
                record.update(
                    {
                        "raw_liquid_y": level_y,
                        "raw_fill_ratio": raw_fill_ratio if level_y is not None else None,
                        "raw_reliable": reliable,
                        "stable_fill_ratio": fill_ratio,
                        "result_accepted": result_accepted,
                        "stabilization_reason": stabilization_reason,
                    }
                )
                calibration = display_calibrations[line_number]
                awaiting_full_before_update = calibration.awaiting_full
                display_fill_ratio = calibration.update(
                    fill_ratio, accepted=result_accepted
                )
                measured_display_ratios[line_number] = display_fill_ratio
                if (
                    awaiting_full_before_update
                    and not calibration.awaiting_full
                    and calibration.full_ratio is not None
                    and display_fill_ratio == 1.0
                ):
                    force_display_sync_lines.add(line_number)
                record.update(
                    {
                        "display_fill_ratio": display_fill_ratio,
                        "display_zero_ratio": display_calibrations[line_number].zero_ratio,
                        "display_full_ratio": display_calibrations[line_number].full_ratio,
                        "display_full_capture_pending": display_calibrations[line_number].awaiting_full,
                    }
                )
                record["panel_detected"] = detected_panel is not None
                current_records.append(record)
                last_records[line_number] = record

                # “等待开始”和手动暂停期间只保留实时画面，不累计低液位时长，
                # 也不创建机械臂任务。按下“开始”后，当前选中层才会重新开始计时。
                if runtime_gui is not None and runtime_gui.scheduling_paused:
                    low_started[line_number] = None
                    triggered_while_low[line_number] = False
                    continue

                # Once a layer is due to switch, finish the one active pair
                # but do not create another task at this illumination position.
                if layer_switch_pending:
                    low_started[line_number] = None
                    triggered_while_low[line_number] = False
                    continue

                # 只有可靠检测到液面且高度达到 limit，才算安全状态。
                # LOW 与 NO LEVEL 都计入未达到 limit 的持续时间。
                if liquid_level_is_safe(
                    fill_ratio,
                    liquid_level_limit,
                    low_started[line_number] is not None,
                ):
                    low_started[line_number] = None
                    triggered_while_low[line_number] = False
                elif not triggered_while_low[line_number]:
                    if low_started[line_number] is None:
                        low_started[line_number] = now
                    elif now - low_started[line_number] >= (
                        runtime_gui.low_level_duration_seconds if runtime_gui is not None else args.duration
                    ):
                        task_candidates.append(line_number)

            # Only one left/right tube pair is active at a time.  Choose the
            # next eligible tube in round-robin order, rather than always
            # taking the leftmost T1/T6 candidate after a pair completes.
            if task_candidates and not worker.pair_active() and not layer_switch_pending:
                candidate_set = set(task_candidates)
                candidate_line = next(
                    (
                        line_numbers[(next_task_cursors[active_layer_offset] + offset) % len(line_numbers)]
                        for offset in range(len(line_numbers))
                        if line_numbers[(next_task_cursors[active_layer_offset] + offset) % len(line_numbers)] in candidate_set
                    ),
                    None,
                )
                if candidate_line is not None and worker.enqueue_line(candidate_line):
                    candidate_record = current_records[line_numbers.index(candidate_line)]
                    trigger_fill_ratio = candidate_record.get("stable_fill_ratio")
                    if not isinstance(trigger_fill_ratio, (int, float)):
                        trigger_fill_ratio = None
                    calibration = display_calibrations[candidate_line]
                    calibration.mark_trigger(trigger_fill_ratio)
                    measured_display_ratios[candidate_line] = calibration.update(
                        trigger_fill_ratio
                    )
                    candidate_record.update(
                        {
                            "display_fill_ratio": measured_display_ratios[candidate_line],
                            "display_zero_ratio": calibration.zero_ratio,
                            "display_full_ratio": calibration.full_ratio,
                            "display_full_capture_pending": calibration.awaiting_full,
                        }
                    )
                    triggered_while_low[candidate_line] = True
                    low_started[candidate_line] = None
                    last_layer_task_at = now
                    next_task_cursors[active_layer_offset] = (
                        line_numbers.index(candidate_line) + 1
                    ) % len(line_numbers)
                    print(
                        "T%d 持续 %.1f 秒未检测到液面达到 limit，已加入 line_%d → line_%d 动作队列。"
                        % (
                            candidate_line,
                            runtime_gui.low_level_duration_seconds if runtime_gui is not None else args.duration,
                            candidate_line + 10,
                            candidate_line,
                        ),
                        flush=True,
                    )

            records_by_line = dict(zip(line_numbers, current_records))
            tracked_display_ratios: dict[int, Optional[float]] = {}
            prediction_enabled = runtime_gui is None or (
                runtime_gui.scheduling_started
                and not runtime_gui.scheduling_paused
            )
            for tracked_line, tracker in display_trackers.items():
                record = records_by_line.get(tracked_line)
                if tracked_line in measured_display_ratios:
                    display_ratio = tracker.observe(
                        measured_display_ratios[tracked_line],
                        force_sync=tracked_line in force_display_sync_lines,
                    )
                elif prediction_enabled and (
                    tracked_line not in records_by_line or camera_paused
                ):
                    calibration = display_calibrations[tracked_line]
                    # Before the first refill the UI still shows the raw ratio,
                    # so the configured raw threshold is its display floor.
                    # Once a refill calibration exists, display 0% is the
                    # per-cycle target and becomes the guarded floor.
                    display_floor = (
                        0.0
                        if calibration.zero_ratio is not None
                        else liquid_level_limit
                    )
                    display_ratio = tracker.predict(display_floor)
                else:
                    # The camera is present but recognition is intentionally
                    # held for an active right-arm task or missing panel.  Do
                    # not invent a descent for that different condition.
                    display_ratio = tracker.hold()
                tracked_display_ratios[tracked_line] = display_ratio
                if record is not None:
                    record["display_fill_ratio"] = display_ratio

            summary = {
                "source": args.source,
                "arm_mode": args.arm_mode,
                "frame_index": frame_index,
                "limit_ratio": liquid_level_limit,
                "low_duration_seconds": runtime_gui.low_level_duration_seconds if runtime_gui is not None else args.duration,
                "left_arm_queue_delay_seconds": (
                    runtime_gui.left_arm_queue_delay_seconds if runtime_gui is not None else 0.0
                ),
                "min_confidence": args.min_confidence,
                "panel": list(detected_panel) if detected_panel is not None else None,
                "tube_lines": line_numbers,
                "normalized_tube_rois": [list(roi) for roi in relative_rois] if relative_rois is not None else None,
                "tubes": current_records,
            }
            write_json(args.json_path, summary)

            if writer is not None:
                writer.write(result)
            if runtime_gui is not None:
                states = ", ".join(
                    "T%d %s" % (line_number, record.get("action_state", "IDLE"))
                    for line_number, record in zip(line_numbers, current_records)
                )
                task = "New tasks paused" if runtime_gui.scheduling_paused else states
                tube_task_info = {}
                for line_number in sorted(saved_rois):
                    # Each displayed tube is processed as a pair: line_11~20
                    # moves its tube with the left arm, then line_1~10 adds
                    # reagent with the right arm.  Keep the same card animated
                    # for either half of that pair.
                    right_state, _right_error, current_reagent, last_reagent = worker.task_info(line_number - 1)
                    left_state, _left_error, _left_reagent, _left_completed = worker.task_info(line_number + 9)
                    action_state = left_state if left_state != IDLE else right_state
                    next_reagent = current_reagent or worker.next_task_detail(line_number - 1)
                    record = records_by_line.get(line_number, {})
                    fill_ratio = record.get("fill_ratio")
                    display_fill_ratio = tracked_display_ratios.get(line_number)
                    if display_fill_ratio is None:
                        display_fill_ratio = record.get("display_fill_ratio", fill_ratio)
                    if not isinstance(display_fill_ratio, (int, float)) and not record:
                        # An unobserved tube without any display history keeps
                        # its existing waiting text instead of being overwritten.
                        continue
                    if isinstance(display_fill_ratio, (int, float)):
                        liquid_level = "%.1f%%" % (display_fill_ratio * 100)
                    elif record.get("action_state") == "WAITING FOR BACKLIGHT PANEL":
                        liquid_level = "等待背光板"
                    elif record.get("recognition_paused"):
                        liquid_level = "识别暂停"
                    else:
                        liquid_level = "未识别"
                    tube_task_info[line_number] = (
                        action_state,
                        next_reagent,
                        last_reagent,
                        liquid_level,
                        display_fill_ratio if isinstance(display_fill_ratio, (int, float)) else None,
                    )
                runtime_gui.update_runtime(result, task, frame, tube_task_info)
                runtime_gui.pump_events()
                if runtime_gui.closed:
                    break
                selected_layer_offset = runtime_gui.current_layer_offset()
                if (
                    runtime_gui.tube_rois != saved_rois
                    or runtime_gui.tube_panel_rois != saved_panel_rois
                    or (
                        not runtime_gui.scheduling_started
                        and selected_layer_offset != active_layer_offset
                    )
                ):
                    roi_configuration_changed = (
                        runtime_gui.tube_rois != saved_rois
                        or runtime_gui.tube_panel_rois != saved_panel_rois
                    )
                    saved_rois = dict(runtime_gui.tube_rois)
                    saved_panel_rois = dict(runtime_gui.tube_panel_rois)
                    active_layer_offset = selected_layer_offset
                    line_numbers = [
                        line_number
                        for line_number in sorted(saved_rois)
                        if active_layer_offset < line_number <= active_layer_offset + 5
                    ]
                    rois = [
                        clamp_roi(
                            roi_from_panel_coordinates(saved_panel_rois[line_number], detected_panel)
                            if detected_panel is not None and line_number in saved_panel_rois
                            else saved_rois[line_number],
                            frame.shape,
                        )
                        for line_number in line_numbers
                    ]
                    relative_rois = [saved_panel_rois[line_number] for line_number in line_numbers] if all(
                        line_number in saved_panel_rois for line_number in line_numbers
                    ) else None
                    low_started = {line_number: low_started.get(line_number) for line_number in line_numbers}
                    triggered_while_low = {
                        line_number: triggered_while_low.get(line_number, False) for line_number in line_numbers
                    }
                    last_records = {line_number: last_records.get(line_number) for line_number in line_numbers}
                    if roi_configuration_changed:
                        level_stabilizers = {
                            line_number: LiquidLevelStabilizer()
                            for line_number in saved_rois
                        }
                        display_calibrations = {
                            line_number: LiquidLevelDisplayCalibration()
                            for line_number in saved_rois
                        }
                        display_trackers = {
                            line_number: make_display_tracker()
                            for line_number in saved_rois
                        }
            else:
                shown, _ = fit_for_display(result, args.display_width, args.display_height)
                cv2.imshow("Four tube line controller", shown)
                key = cv2.waitKey(1) & 0xFF
                if key in (27, ord("q")):
                    break

            ok, frame = capture.read()
            if not ok or frame is None:
                if runtime_gui is None:
                    frame = None
                else:
                    # Stop dispatch on loss of video, but keep configuration and
                    # camera selection available instead of closing the GUI.
                    worker.set_paused(True)
                    runtime_gui.scheduling_paused = True
                    runtime_gui._refresh_run_control()
                    low_started = {line_number: None for line_number in line_numbers}
                    frame = wait_for_camera()
            if frame is not None:
                last_frame_shape = frame.shape
            frame_index += 1
    finally:
        capture.release()
        if writer is not None:
            writer.release()
        cv2.destroyAllWindows()
        worker.close()
        release_robot_arms()


if __name__ == "__main__":
    main()
