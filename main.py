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
    RUNNING,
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
    parser.add_argument("--warmup-frames", type=int, default=45)
    parser.add_argument("--record", help="annotated MP4 output")
    parser.add_argument("--json", dest="json_path", default="output/four_tube_line_control.json")
    parser.add_argument("--fps", type=float, default=30.0)
    parser.add_argument("--display-width", type=int, default=1280)
    parser.add_argument("--display-height", type=int, default=720)
    parser.add_argument(
        "--gui",
        action="store_true",
        help="use the Qt runtime UI for ROI selection and live monitoring",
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
        parser.error("no saved tube ROI record; start with --gui and configure it in the Tube ROI page")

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
    arm_pause_requested = False

    def set_real_arm_paused(paused: bool) -> None:
        """Pause/resume both physical arms using the vendor SDK trajectory API."""
        nonlocal arm_pause_requested
        if xiao_module is None:
            return
        if paused:
            # Close the Python-side gate before sending the SDK pause command.
            xiao_module.set_robot_command_paused(True)
        if not paused and not arm_pause_requested:
            xiao_module.set_robot_command_paused(False)
            return
        command_name = "rm_set_arm_pause" if paused else "rm_set_arm_continue"
        for arm_name, arm_controller in (("右臂", xiao_module.arm), ("左臂", xiao_module.arm_left)):
            try:
                result = getattr(arm_controller, command_name)()
            except Exception as error:
                print(f"{arm_name}{'暂停' if paused else '继续'}指令发送失败：{error}", flush=True)
                continue
            if result != 0:
                print(f"{arm_name}{'暂停' if paused else '继续'}指令返回状态：{result}", flush=True)
        arm_pause_requested = paused
        if not paused:
            # Resume the controller first, then allow xiao.py to send the
            # next queued motion or serial command.
            xiao_module.set_robot_command_paused(False)

    worker = LineActionWorker(
        all_actions,
        start_paused=runtime_gui is not None and runtime_gui.scheduling_paused,
        pause_callback=set_real_arm_paused,
    )
    if runtime_gui is not None:
        if xiao_module is not None:
            xiao_module.set_robot_command_paused(True)
        runtime_gui.set_robot_pause_handler(worker.set_paused)
    print(
        "已选择 %d 根试管，并按从左到右映射到 line_1 至 line_%d；每条右臂线每成功 1 次即触发对应左臂线。"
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
            if xiao_module is not None:
                xiao_module.arm.rm_delete_robot_arm()
            capture.release()
            raise RuntimeError("无法创建录像文件：%s" % output)

    low_started: dict[int, Optional[float]] = {line_number: None for line_number in line_numbers}
    triggered_while_low = {line_number: False for line_number in line_numbers}
    last_records: dict[int, Optional[dict[str, object]]] = {line_number: None for line_number in line_numbers}
    frame_index = 0
    camera_pause_started: Optional[float] = None

    try:
        while frame is not None:
            now = time.monotonic()
            if runtime_gui is not None:
                # Pausing in the UI freezes robot command dispatch only.
                # Vision detection and low-level task creation remain active.
                worker.set_paused(runtime_gui.scheduling_paused)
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
            for line_number, roi in zip(line_numbers, rois):
                tube_index = line_number - 1
                action_state, action_error = worker.state(tube_index)
                if camera_paused:
                    # Do not run any image algorithm while the camera-mounted left arm moves.
                    # last_records is intentionally retained as the camera's detection memory.
                    record = draw_tube(
                        result,
                        tube_index,
                        roi,
                        args.limit,
                        "CAMERA PAUSED",
                        None,
                        last_records[line_number],
                    )
                    record["panel_detected"] = None
                    current_records.append(record)
                    continue
                if action_state == RUNNING:
                    # Only a line that is actively executing freezes this
                    # tube's recognition.  Queued lines continue updating
                    # their liquid level while robot dispatch is paused.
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

                # 只有可靠检测到液面且高度达到 limit，才算安全状态。
                # LOW 与 NO LEVEL 都计入未达到 limit 的持续时间。
                if fill_ratio is not None and fill_ratio >= args.limit:
                    low_started[line_number] = None
                    triggered_while_low[line_number] = False
                elif not triggered_while_low[line_number]:
                    if low_started[line_number] is None:
                        low_started[line_number] = now
                    elif now - low_started[line_number] >= args.duration:
                        if worker.enqueue_line(line_number):
                            triggered_while_low[line_number] = True
                            low_started[line_number] = None
                            print(
                                "T%d 持续 %.1f 秒未检测到液面达到 limit，已加入 line_%d 动作队列。"
                                % (tube_index + 1, args.duration, tube_index + 1),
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
                    "T%d %s" % (index + 1, record.get("action_state", "IDLE"))
                    for index, record in enumerate(current_records)
                )
                if runtime_gui.scheduling_paused:
                    task = (
                        "机械臂指令已暂停；液位检测与任务入队继续"
                        if not runtime_gui.scheduling_started
                        else "机械臂指令已暂停；任务继续加入队列"
                    )
                else:
                    task = states
                runtime_gui.update_runtime(result, task, frame)
                runtime_gui.pump_events()
                if runtime_gui.closed:
                    break
                selected_layer_offset = runtime_gui.current_layer_offset()
                if (
                    runtime_gui.tube_rois != saved_rois
                    or runtime_gui.tube_panel_rois != saved_panel_rois
                    or selected_layer_offset != active_layer_offset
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
        if xiao_module is not None:
            xiao_module.arm.rm_delete_robot_arm()


if __name__ == "__main__":
    main()

