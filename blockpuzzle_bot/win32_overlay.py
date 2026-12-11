"""Windows-specific helpers for the always-on-top overlay."""

from __future__ import annotations

import ctypes
import sys
from ctypes import wintypes

from PyQt6.QtWidgets import QWidget


def is_key_pressed(virtual_key: int) -> bool:
    if sys.platform != "win32":
        return False
    return bool(ctypes.windll.user32.GetAsyncKeyState(virtual_key) & 0x8000)


def set_native_input_passthrough(window: QWidget, enabled: bool) -> None:
    """Make a visible HUD transparent to mouse input while the bot drags."""
    if sys.platform != "win32":
        return
    hwnd = int(window.winId())
    user32 = ctypes.windll.user32
    get_style = user32.GetWindowLongPtrW
    set_style = user32.SetWindowLongPtrW
    get_style.argtypes = (wintypes.HWND, ctypes.c_int)
    get_style.restype = ctypes.c_ssize_t
    set_style.argtypes = (wintypes.HWND, ctypes.c_int, ctypes.c_ssize_t)
    set_style.restype = ctypes.c_ssize_t
    style = get_style(hwnd, -20)
    transparent = 0x00000020
    no_activate = 0x08000000
    if enabled:
        style |= transparent | no_activate
    else:
        style &= ~(transparent | no_activate)
    set_style(hwnd, -20, style)
