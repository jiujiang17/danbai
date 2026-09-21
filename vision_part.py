"""Backward-compatible entry point. Run main.py for the application."""

from main import main
from vision_functions import (
    LineActionWorker,
    draw_tube,
    load_arm_part_line_functions,
    select_tube_rois,
    write_json,
)


__all__ = [
    "LineActionWorker",
    "draw_tube",
    "load_arm_part_line_functions",
    "main",
    "select_tube_rois",
    "write_json",
]


if __name__ == "__main__":
    main()
