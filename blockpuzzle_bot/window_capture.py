from __future__ import annotations

import ctypes
import sys
import time
from ctypes import wintypes
from dataclasses import dataclass

from PIL import Image, ImageStat


class WindowCaptureError(RuntimeError):
    """Raised when the target window cannot be located or captured."""


@dataclass(frozen=True, slots=True)
class WindowFrame:
    image: Image.Image
    origin: tuple[int, int]
    title: str


class _BitmapInfoHeader(ctypes.Structure):
    _fields_ = (
        ("biSize", wintypes.DWORD),
        ("biWidth", wintypes.LONG),
        ("biHeight", wintypes.LONG),
        ("biPlanes", wintypes.WORD),
        ("biBitCount", wintypes.WORD),
        ("biCompression", wintypes.DWORD),
        ("biSizeImage", wintypes.DWORD),
        ("biXPelsPerMeter", wintypes.LONG),
        ("biYPelsPerMeter", wintypes.LONG),
        ("biClrUsed", wintypes.DWORD),
        ("biClrImportant", wintypes.DWORD),
    )


class _BitmapInfo(ctypes.Structure):
    _fields_ = (("bmiHeader", _BitmapInfoHeader), ("bmiColors", wintypes.DWORD * 3))


def _title_match_rank(title: str, title_fragment: str) -> int:
    """Prefer exact and prefix title matches over incidental substring matches."""
    normalized_title = title.strip().casefold()
    normalized_fragment = title_fragment.strip().casefold()
    if not normalized_fragment:
        return 0
    if normalized_title == normalized_fragment:
        return 3
    prefix_markers = (
        normalized_fragment + " ",
        normalized_fragment + " -",
        normalized_fragment + " |",
    )
    if normalized_title.startswith(prefix_markers):
        return 2
    if normalized_fragment in normalized_title:
        return 1
    return 0


def _find_window(title_fragment: str) -> tuple[int, str, bool]:
    if sys.platform != "win32":
        raise WindowCaptureError("window capture is only available on Windows")
    user32 = ctypes.windll.user32
    matches: list[tuple[int, int, str, bool, int]] = []
    callback_type = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)

    @callback_type
    def callback(hwnd, _lparam):
        if not user32.IsWindowVisible(hwnd):
            return True
        length = user32.GetWindowTextLengthW(hwnd)
        if length <= 0:
            return True
        buffer = ctypes.create_unicode_buffer(length + 1)
        user32.GetWindowTextW(hwnd, buffer, length + 1)
        title = buffer.value
        match_rank = _title_match_rank(title, title_fragment)
        if match_rank == 0:
            return True
        if user32.IsIconic(hwnd):
            matches.append((0, int(hwnd), title, True, match_rank))
            return True
        rect = wintypes.RECT()
        if user32.GetWindowRect(hwnd, ctypes.byref(rect)):
            width = rect.right - rect.left
            height = rect.bottom - rect.top
            on_screen = rect.left > -30_000 and rect.top > -30_000
            if width >= 400 and height >= 400 and on_screen:
                matches.append((width * height, int(hwnd), title, False, match_rank))
        return True

    user32.EnumWindows(callback, 0)
    if not matches:
        raise WindowCaptureError(f'window containing "{title_fragment}" was not found')
    _, hwnd, title, minimized, _match_rank = max(
        matches,
        key=lambda item: (item[4], item[0], item[1]),
    )
    return hwnd, title, minimized


def focus_window(title_fragment: str = "Roblox") -> bool:
    """Restore and focus the target window before sending real mouse input."""
    hwnd, _title, _minimized = _find_window(title_fragment)
    user32 = ctypes.windll.user32
    if user32.IsIconic(hwnd):
        user32.ShowWindow(hwnd, 9)  # SW_RESTORE
    for _ in range(8):
        user32.BringWindowToTop(hwnd)
        user32.SetForegroundWindow(hwnd)
        user32.SetActiveWindow(hwnd)
        if int(user32.GetForegroundWindow()) == hwnd:
            return True
        time.sleep(0.025)
    return False


def capture_window(title_fragment: str = "Roblox") -> WindowFrame:
    """Capture a named window even when another normal window overlaps it."""
    hwnd, title, minimized = _find_window(title_fragment)
    if minimized:
        raise WindowCaptureError("target window is minimized; restore it before analysis")

    user32 = ctypes.windll.user32
    gdi32 = ctypes.windll.gdi32

    user32.GetWindowDC.argtypes = (wintypes.HWND,)
    user32.GetWindowDC.restype = wintypes.HDC
    gdi32.CreateCompatibleDC.argtypes = (wintypes.HDC,)
    gdi32.CreateCompatibleDC.restype = wintypes.HDC
    gdi32.CreateCompatibleBitmap.argtypes = (wintypes.HDC, ctypes.c_int, ctypes.c_int)
    gdi32.CreateCompatibleBitmap.restype = wintypes.HBITMAP
    gdi32.SelectObject.argtypes = (wintypes.HDC, wintypes.HGDIOBJ)
    gdi32.SelectObject.restype = wintypes.HGDIOBJ
    user32.PrintWindow.argtypes = (wintypes.HWND, wintypes.HDC, wintypes.UINT)
    user32.PrintWindow.restype = wintypes.BOOL
    user32.ReleaseDC.argtypes = (wintypes.HWND, wintypes.HDC)
    user32.ReleaseDC.restype = ctypes.c_int
    gdi32.GetDIBits.argtypes = (
        wintypes.HDC,
        wintypes.HBITMAP,
        wintypes.UINT,
        wintypes.UINT,
        ctypes.c_void_p,
        ctypes.POINTER(_BitmapInfo),
        wintypes.UINT,
    )
    gdi32.GetDIBits.restype = ctypes.c_int
    gdi32.DeleteObject.argtypes = (wintypes.HGDIOBJ,)
    gdi32.DeleteObject.restype = wintypes.BOOL
    gdi32.DeleteDC.argtypes = (wintypes.HDC,)
    gdi32.DeleteDC.restype = wintypes.BOOL

    rect = wintypes.RECT()
    if not user32.GetWindowRect(hwnd, ctypes.byref(rect)):
        raise WindowCaptureError("GetWindowRect failed")
    width = rect.right - rect.left
    height = rect.bottom - rect.top
    if width <= 0 or height <= 0:
        raise WindowCaptureError("target window has invalid dimensions")

    window_dc = user32.GetWindowDC(hwnd)
    if not window_dc:
        raise WindowCaptureError("GetWindowDC failed")
    memory_dc = None
    bitmap = None
    try:
        memory_dc = gdi32.CreateCompatibleDC(window_dc)
        if not memory_dc:
            raise WindowCaptureError("CreateCompatibleDC failed")
        bitmap = gdi32.CreateCompatibleBitmap(window_dc, width, height)
        if not bitmap:
            raise WindowCaptureError("CreateCompatibleBitmap failed")
        previous = gdi32.SelectObject(memory_dc, bitmap)
        try:
            # PW_RENDERFULLCONTENT asks DWM for the window surface rather than desktop overlap.
            if not user32.PrintWindow(hwnd, memory_dc, 0x00000002):
                raise WindowCaptureError("PrintWindow failed")
            info = _BitmapInfo()
            info.bmiHeader.biSize = ctypes.sizeof(_BitmapInfoHeader)
            info.bmiHeader.biWidth = width
            info.bmiHeader.biHeight = -height
            info.bmiHeader.biPlanes = 1
            info.bmiHeader.biBitCount = 32
            info.bmiHeader.biCompression = 0
            buffer = ctypes.create_string_buffer(width * height * 4)
            rows = gdi32.GetDIBits(memory_dc, bitmap, 0, height, buffer, ctypes.byref(info), 0)
            if rows != height:
                raise WindowCaptureError("GetDIBits returned an incomplete frame")
            image = Image.frombuffer("RGB", (width, height), buffer, "raw", "BGRX", 0, 1).copy()
            if max(ImageStat.Stat(image.resize((32, 32))).var) < 2.0:
                raise WindowCaptureError("captured window is blank")
            return WindowFrame(image, (rect.left, rect.top), title)
        finally:
            if previous:
                gdi32.SelectObject(memory_dc, previous)
    finally:
        if bitmap:
            gdi32.DeleteObject(bitmap)
        if memory_dc:
            gdi32.DeleteDC(memory_dc)
        user32.ReleaseDC(hwnd, window_dc)
