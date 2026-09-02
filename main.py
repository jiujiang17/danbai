"""Application entry point for the tube liquid-level controller."""

from __future__ import annotations

import argparse
import time
from pathlib import Path
from typing import Optional

import cv2

from vision_functions import (
    IDLE,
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
    load_xiao_line_functions,
    load_virtual_line_functions,
    open_capture,
    parse_camera_source,
    roi_from_panel_coordinates,
    roi_to_panel_coordinates,
    write_json,
)

def main() -> None:
    parser = argparse.ArgumentParser(description="Four-tube liquid-level controller")
    parser.add_argument("source", nargs="?", default="0", help="camera index or RTSP URL")
    parser.add_argument("--backend", choices=("auto", "dshow", "msmf"), default="dshow")
    parser.add_argument("--limit", type=float, default=0.30, help="low-level threshold, default 0.30")
    parser.add_argument("--duration", type=float, default=1.0, help="continuous low-level duration in seconds")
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

    if not 0.0 < args.limit < 1.0:
        parser.error("--limit must be between 0 and 1")
    if args.duration <= 0.0 or args.fps <= 0.0 or args.warmup_frames < 0:
        parser.error("--duration and --fps must be positive; --warmup-frames cannot be negative")
    if not 0.0 <= args.min_confidence <= 1.0:
        parser.error("--min-confidence must be between 0 and 1")
    if not 0.0 <= args.empty_zone < 1.0:
        parser.error("--empty-zone must be between 0 and 1")

    capture = open_capture(parse_camera_source(args.source), args.backend)
    if not capture.isOpened():
        raise RuntimeError("无法打开视频源：%s" % args.source)
    configure_camera_exposure(capture, args.auto_exposure, args.exposure, args.gain)

    for _ in range(args.warmup_frames):
        ok, _ = capture.read()
        if not ok:
            capture.release()
            raise RuntimeError("相机预热阶段读取失败")
    ok, frame = capture.read()
    if not ok or frame is None:
        capture.release()
        raise RuntimeError("无法读取首帧")

    saved_rois = load_saved_tube_rois()
    saved_panel_rois = load_saved_tube_panel_rois()
    runtime_gui = None
    if args.gui:
        # Import lazily so the command-line mode does not require Qt at runtime.
        from gui import RuntimeGui

        runtime_gui = RuntimeGui()
        def update_camera_exposure(
            auto_exposure: str, exposure: Optional[float]
        ) -> tuple[float, float]:
            configure_camera_exposure(capture, auto_exposure, exposure, None)
            return (
                float(capture.get(cv2.CAP_PROP_AUTO_EXPOSURE)),
                float(capture.get(cv2.CAP_PROP_EXPOSURE)),
            )

        runtime_gui.set_camera_exposure_handler(update_camera_exposure)
        runtime_gui.update_runtime(frame, "请选择或确认已保存的试管框选记录")
        if not saved_rois:
            runtime_gui._switch_page(2)
            while not runtime_gui.closed and not runtime_gui.tube_rois:
                runtime_gui.pump_events()
                ok, next_frame = capture.read()
                if not ok or next_frame is None:
                    capture.release()
                    raise RuntimeError("等待试管框选时无法读取摄像头画面")
                frame = next_frame
                runtime_gui.update_runtime(frame, "请在试管框选页完成上层或下层框选")
            if runtime_gui.closed:
                capture.release()
                return
            saved_rois = dict(runtime_gui.tube_rois)
            saved_panel_rois = dict(runtime_gui.tube_panel_rois)
    if not saved_rois:
        capture.release()
        parser.error("no saved tube ROI record; start the GUI and configure it in the Tube ROI page")

    active_layer_offset = runtime_gui.current_layer_offset() if runtime_gui is not None else 0
    initial_panel = find_central_backlight_panel(frame)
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
    if initial_panel is None:
        print("首帧未识别到背光板：已保存四根试管框，等待后续画面捕获背光板。", flush=True)
    else:
        print("首帧背光板已识别，四根试管已完成相对板标定。", flush=True)

    xiao_module = None
    if args.arm_mode == "virtual":
        all_actions = load_virtual_line_functions()
        print("Virtual arm mode enabled: robot and Modbus hardware will not be accessed.", flush=True)
    else:
        xiao_module, all_actions = load_xiao_line_functions()

    def release_robot_arms() -> None:
        """Release the robot connections exposed by the current xiao.py module."""
        if xiao_module is None:
            return
        released: set[int] = set()
        for attribute in ("arm_right", "arm_left", "arm"):
            robot_arm = getattr(xiao_module, attribute, None)
            if robot_arm is None or id(robot_arm) in released:
                continue
            released.add(id(robot_arm))
            robot_arm.rm_delete_robot_arm()

    # The GUI controls the worker's dispatch gate.  For a real arm it also
    # closes xiao.py's per-command gate, so pausing during a multi-step task
    # prevents the next motion/Modbus instruction from being sent.
    start_paused = runtime_gui is not None and runtime_gui.scheduling_paused
    if xiao_module is not None:
        xiao_module.set_robot_command_paused(start_paused)

    def on_worker_pause_changed(paused: bool) -> None:
        if xiao_module is not None:
            xiao_module.set_robot_command_paused(paused)

    worker = LineActionWorker(
        all_actions,
        start_paused=start_paused,
        pause_callback=on_worker_pause_changed,
        task_detail_provider=xiao_module.next_bottle_reagent if xiao_module is not None else None,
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
    triggered_while_low = {line_number: False for line_number in line_numbers}
    last_records: dict[int, Optional[dict[str, object]]] = {line_number: None for line_number in line_numbers}
    frame_index = 0
    camera_pause_started: Optional[float] = None
    layer_entered_at = time.monotonic()
    last_layer_task_at = layer_entered_at
    layer_switch_pending = False
    camera_layer_positioned = runtime_gui is None
    # Keep a separate round-robin cursor for each camera layer.  Returning to
    # the upper layer after T1 must continue from T2, not restart from T1.
    next_task_cursors = {0: 0, 5: 0}

    try:
        while frame is not None:
            now = time.monotonic()
            automatic_layer_control = (
                runtime_gui is not None
                and runtime_gui.scheduling_started
                and not runtime_gui.scheduling_paused
            )
            if automatic_layer_control:
                if not camera_layer_positioned:
                    if xiao_module is not None:
                        xiao_module.move_camera_to_tube_layer(active_layer_offset)
                    camera_layer_positioned = True
                    layer_entered_at = now
                    last_layer_task_at = now
                    print(
                        "相机已进入 %s 照射位。"
                        % ("上层 T1-T5" if active_layer_offset == 0 else "下层 T6-T10"),
                        flush=True,
                    )
                # The 10-second timer is an idle timer, not a task-duration
                # timer.  A long left/right pair must not immediately cause a
                # layer change when it completes.
                if worker.pair_active():
                    last_layer_task_at = now
                if now - layer_entered_at >= 60.0 or now - last_layer_task_at >= 10.0:
                    layer_switch_pending = True
                # Never move the camera in the middle of a left/right tube pair.
                if layer_switch_pending and not worker.pair_active():
                    next_layer_offset = 5 if active_layer_offset == 0 else 0
                    next_line_numbers = [
                        line_number
                        for line_number in sorted(saved_rois)
                        if next_layer_offset < line_number <= next_layer_offset + 5
                    ]
                    if next_line_numbers:
                        if xiao_module is not None:
                            xiao_module.move_camera_to_tube_layer(next_layer_offset)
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
            camera_paused = worker.camera_paused()
            if camera_paused:
                if camera_pause_started is None:
                    camera_pause_started = now
                    print("左臂动作中：已暂停影像识别，保留相机连接和历史识别结果。", flush=True)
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
                    "PANEL NOT FOUND: static ROI mode",
                    (12, 28),
                    cv2.FONT_HERSHEY_SIMPLEX,
                    0.6,
                    (0, 255, 255),
                    2,
                )

            current_records: list[dict[str, object]] = []
            task_candidates: list[int] = []
            for line_number, roi in zip(line_numbers, rois):
                tube_index = line_number - 1
                action_state, action_error = worker.state(tube_index)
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
                if action_state != IDLE:
                    # 本轮触发已进入队列或正在执行。动作完成后恢复识别时，
                    # 允许 LOW/NO LEVEL 从零重新计时并再次入队。
                    low_started[line_number] = None
                    triggered_while_low[line_number] = False
                    record = draw_tube(
                        result,
                        tube_index,
                        roi,
                        args.limit,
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
                fill_ratio = raw_fill_ratio if reliable else None
                record = draw_tube(
                    result,
                    tube_index,
                    roi,
                    args.limit,
                    action_state,
                    action_error,
                        last_records[line_number],
                    level_y=level_y if reliable else None,
                    confidence=confidence,
                    fill_ratio=fill_ratio,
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
                if fill_ratio is not None and fill_ratio >= args.limit:
                    low_started[line_number] = None
                    triggered_while_low[line_number] = False
                elif not triggered_while_low[line_number]:
                    if low_started[line_number] is None:
                        low_started[line_number] = now
                    elif now - low_started[line_number] >= args.duration:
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
                    triggered_while_low[candidate_line] = True
                    low_started[candidate_line] = None
                    last_layer_task_at = now
                    next_task_cursors[active_layer_offset] = (
                        line_numbers.index(candidate_line) + 1
                    ) % len(line_numbers)
                    print(
                        "T%d 持续 %.1f 秒未检测到液面达到 limit，已加入 line_%d → line_%d 动作队列。"
                        % (candidate_line, args.duration, candidate_line + 10, candidate_line),
                        flush=True,
                    )

            summary = {
                "source": args.source,
                "arm_mode": args.arm_mode,
                "frame_index": frame_index,
                "limit_ratio": args.limit,
                "low_duration_seconds": args.duration,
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
                for line_number in line_numbers:
                    # Each displayed tube is processed as a pair: line_11~20
                    # moves its tube with the left arm, then line_1~10 adds
                    # reagent with the right arm.  Keep the same card animated
                    # for either half of that pair.
                    right_state, _right_error, current_reagent, last_reagent = worker.task_info(line_number - 1)
                    left_state, _left_error, _left_reagent, _left_completed = worker.task_info(line_number + 9)
                    action_state = left_state if left_state != IDLE else right_state
                    next_reagent = current_reagent or worker.next_task_detail(line_number - 1)
                    tube_task_info[line_number] = (action_state, next_reagent, last_reagent)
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
            else:
                shown, _ = fit_for_display(result, args.display_width, args.display_height)
                cv2.imshow("Four tube line controller", shown)
                key = cv2.waitKey(1) & 0xFF
                if key in (27, ord("q")):
                    break

            ok, frame = capture.read()
            if not ok:
                frame = None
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

