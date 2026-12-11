"""DPI-aware Win32 mouse input used by the bot runtime."""

from __future__ import annotations

import ctypes
import time
from ctypes import wintypes

from .control_errors import ControlError

_MOVE_STEP_SECONDS = 0.01
_SOURCE_SETTLE_SECONDS = 0.14
_GRAB_SETTLE_SECONDS = 0.12
_DROP_SETTLE_SECONDS = 0.06


class _MouseInput(ctypes.Structure):
    _fields_ = (
        ("dx", wintypes.LONG),
        ("dy", wintypes.LONG),
        ("mouseData", wintypes.DWORD),
        ("dwFlags", wintypes.DWORD),
        ("time", wintypes.DWORD),
        ("dwExtraInfo", ctypes.c_size_t),
    )


class _InputUnion(ctypes.Union):
    _fields_ = (("mi", _MouseInput),)


class _Input(ctypes.Structure):
    _anonymous_ = ("union",)
    _fields_ = (("type", wintypes.DWORD), ("union", _InputUnion))


class Mouse:
    """Small wrapper around ``SendInput`` for absolute virtual-desktop moves."""

    LEFT_DOWN = 0x0002
    LEFT_UP = 0x0004
    MOVE = 0x0001
    ABSOLUTE = 0x8000
    VIRTUAL_DESK = 0x4000

    def __init__(self) -> None:
        self.user32 = ctypes.windll.user32
        self.user32.SendInput.argtypes = (wintypes.UINT, ctypes.POINTER(_Input), ctypes.c_int)
        self.user32.SendInput.restype = wintypes.UINT

    def _send(self, flags: int, dx: int = 0, dy: int = 0) -> None:
        event = _Input(type=0, mi=_MouseInput(dx, dy, 0, flags, 0, 0))
        sent = self.user32.SendInput(1, ctypes.byref(event), ctypes.sizeof(_Input))
        if sent != 1:
            raise ControlError(f"SendInput failed with Win32 error {ctypes.get_last_error()}")

    def _move_absolute(self, point: tuple[int, int]) -> None:
        left = self.user32.GetSystemMetrics(76)
        top = self.user32.GetSystemMetrics(77)
        width = self.user32.GetSystemMetrics(78)
        height = self.user32.GetSystemMetrics(79)
        x = round((point[0] - left) * 65535 / max(1, width - 1))
        y = round((point[1] - top) * 65535 / max(1, height - 1))
        self._send(self.MOVE | self.ABSOLUTE | self.VIRTUAL_DESK, x, y)

    def position(self) -> tuple[int, int]:
        point = wintypes.POINT()
        if not self.user32.GetCursorPos(ctypes.byref(point)):
            raise ControlError(f"GetCursorPos failed with Win32 error {ctypes.get_last_error()}")
        return point.x, point.y

    def move_to(self, source: tuple[int, int], target: tuple[int, int], duration: float) -> None:
        started = time.monotonic()
        while True:
            progress = min(1.0, (time.monotonic() - started) / max(duration, 0.01))
            eased = progress * progress * (3.0 - 2.0 * progress)
            point = (
                round(source[0] + (target[0] - source[0]) * eased),
                round(source[1] + (target[1] - source[1]) * eased),
            )
            self._move_absolute(point)
            if progress >= 1.0:
                return
            time.sleep(_MOVE_STEP_SECONDS)

    def begin_drag(self, source: tuple[int, int]) -> None:
        self._move_absolute(source)
        time.sleep(_SOURCE_SETTLE_SECONDS)
        self._send(self.LEFT_DOWN)
        time.sleep(_GRAB_SETTLE_SECONDS)

    def end_drag(self) -> None:
        time.sleep(_DROP_SETTLE_SECONDS)
        self._send(self.LEFT_UP)
