"""Computer-vision and puzzle-solving toolkit for an 8x8 block puzzle."""

from __future__ import annotations

import ctypes
import sys
from contextlib import suppress

from .model import Board, Move, Shape

__version__ = "0.2.0"
__all__ = ["Board", "Move", "Shape", "__version__", "enable_dpi_awareness"]


def enable_dpi_awareness() -> None:
    """Use one physical-pixel coordinate space for capture and Win32 input."""
    if sys.platform != "win32":
        return
    with suppress(AttributeError, OSError):
        # Per-monitor v2 must be selected before any window is created.
        if ctypes.windll.user32.SetProcessDpiAwarenessContext(ctypes.c_void_p(-4)):
            return
    with suppress(AttributeError, OSError):
        if ctypes.windll.shcore.SetProcessDpiAwareness(2) in (0, -2147024891):
            return
    with suppress(AttributeError, OSError):
        ctypes.windll.user32.SetProcessDPIAware()
