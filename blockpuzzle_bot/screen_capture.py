"""Capture the Roblox window or the virtual desktop."""

from __future__ import annotations

import ctypes
from dataclasses import dataclass

from PIL import Image, ImageGrab

from .vision import VisionError
from .window_capture import WindowCaptureError, capture_window


@dataclass(frozen=True, slots=True)
class CapturedFrame:
    image: Image.Image
    origin: tuple[int, int]
    source: str


def capture_desktop() -> CapturedFrame:
    """Capture physical desktop pixels, including transient drag overlays."""
    try:
        user32 = ctypes.windll.user32
        origin = (user32.GetSystemMetrics(76), user32.GetSystemMetrics(77))
        image = ImageGrab.grab(all_screens=True).convert("RGB")
    except (AttributeError, OSError, RuntimeError) as exc:
        raise VisionError(f"desktop capture failed: {exc}") from exc
    return CapturedFrame(image, origin, "desktop")


def capture_screen(target_title: str = "Roblox") -> CapturedFrame:
    """Prefer direct window capture, falling back to the virtual desktop."""
    try:
        frame = capture_window(target_title)
    except WindowCaptureError as exc:
        desktop = capture_desktop()
        return CapturedFrame(desktop.image, desktop.origin, f"desktop fallback: {exc}")
    return CapturedFrame(frame.image, frame.origin, f"window: {frame.title}")
