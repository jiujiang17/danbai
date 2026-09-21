"""Shared access to detection settings that are needed outside the GUI."""

import json
from pathlib import Path


DETECTION_SETTINGS_PATH = Path(__file__).resolve().parent / "vision_json" / "detection_settings.json"
SECONDARY_ASPIRATION_DEFAULT_ML = 3
SECONDARY_ASPIRATION_MAX_ML = 10
DISPLAY_BLIND_FALL_DEFAULT_PERCENT_PER_SECOND = 0.02
DISPLAY_CATCH_DOWN_DEFAULT_PERCENT_PER_SECOND = 0.5
DISPLAY_WAIT_FALL_DEFAULT_PERCENT_PER_SECOND = 0.005
DISPLAY_RATE_MIN_PERCENT_PER_SECOND = 0.001
DISPLAY_RATE_MAX_PERCENT_PER_SECOND = 10.0


def read_secondary_aspiration_ml() -> int:
    """Return the configured target liquid volume, falling back safely to 3 ml."""
    try:
        payload = json.loads(DETECTION_SETTINGS_PATH.read_text(encoding="utf-8"))
        volume_ml = payload.get("secondary_aspiration_ml", SECONDARY_ASPIRATION_DEFAULT_ML)
    except (OSError, json.JSONDecodeError, TypeError):
        return SECONDARY_ASPIRATION_DEFAULT_ML
    if type(volume_ml) is int and 1 <= volume_ml <= SECONDARY_ASPIRATION_MAX_ML:
        return volume_ml
    return SECONDARY_ASPIRATION_DEFAULT_ML
