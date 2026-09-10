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
