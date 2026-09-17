"""Platform-aware OpenCV camera backends shared by GUI and CLI capture."""

import sys

import cv2


def camera_backend(name="auto"):
    """Resolve one backend so scanning and selection use consistent indexes."""
    if name == "auto":
        if sys.platform == "win32":
            return cv2.CAP_DSHOW
        if sys.platform.startswith("linux"):
            return cv2.CAP_V4L2
        return cv2.CAP_ANY
    return {"dshow": cv2.CAP_DSHOW, "msmf": cv2.CAP_MSMF,
            "v4l2": cv2.CAP_V4L2}[name]


def capture_backends(name="auto"):
    """CLI may fall back; the thumbnail picker deliberately uses just one API."""
    preferred = camera_backend(name)
    if sys.platform == "win32" and name in ("auto", "dshow", "msmf"):
        candidates = (preferred, cv2.CAP_DSHOW, cv2.CAP_MSMF, cv2.CAP_ANY)
    else:
        candidates = (preferred, cv2.CAP_ANY)
    return tuple(dict.fromkeys(candidates))


def uses_v4l2(name="auto"):
    """Return whether camera controls use Linux V4L2 semantics."""
    return camera_backend(name) == cv2.CAP_V4L2


def auto_exposure_setting(mode, backend_name="auto"):
    """Translate an application exposure mode to the selected backend value."""
    if mode not in ("auto", "manual"):
        raise ValueError("exposure mode must be 'auto' or 'manual'")
    if uses_v4l2(backend_name):
        # V4L2_CID_EXPOSURE_AUTO uses 1 for manual and commonly 3 for the
        # camera-controlled aperture-priority mode exposed by UVC webcams.
        return 3.0 if mode == "auto" else 1.0
    # DirectShow and OpenCV's other normalized backends use these fractions.
    return 0.75 if mode == "auto" else 0.25


def is_auto_exposure(value, backend_name="auto"):
    """Interpret CAP_PROP_AUTO_EXPOSURE using the selected backend."""
    if uses_v4l2(backend_name):
        return int(round(value)) != 1
    return value >= 0.5
