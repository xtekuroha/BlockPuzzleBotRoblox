"""Background workers shared by the compact HUD and diagnostic panel."""

from __future__ import annotations

import threading
import time
from dataclasses import dataclass

from PIL import Image
from PyQt6.QtCore import QThread, pyqtSignal

from .controller import Bot, BotConfig
from .screen_capture import capture_screen
from .solver import SearchResult, solve_with_fallback
from .vision import (
    DEFAULT_CONFIDENCE_THRESHOLD,
    Rect,
    Scene,
    VisionError,
    analyze_image,
    scene_problem,
)


@dataclass(frozen=True, slots=True)
class FrameData:
    image: Image.Image
    origin: tuple[int, int]
    scene: Scene
    capture_ms: float
    vision_ms: float
    capture_source: str


class AnalysisThread(QThread):
    captured = pyqtSignal(object)
    planned = pyqtSignal(object, object)
    failed = pyqtSignal(str)

    def __init__(
        self,
        beam_width: int,
        known_board_rect: Rect | None = None,
        known_frame_size: tuple[int, int] | None = None,
        cached_key: tuple[int, tuple[tuple[tuple[int, int], ...], ...]] | None = None,
        cached_result: SearchResult | None = None,
        confidence_threshold: float = DEFAULT_CONFIDENCE_THRESHOLD,
    ) -> None:
        super().__init__()
        if beam_width < 1:
            raise ValueError("beam_width must be at least 1")
        self.beam_width = beam_width
        self.known_board_rect = known_board_rect
        self.known_frame_size = known_frame_size
        self.cached_key = cached_key
        self.cached_result = cached_result
        self.confidence_threshold = confidence_threshold

    def run(self) -> None:
        try:
            started = time.perf_counter()
            capture = capture_screen()
            captured_at = time.perf_counter()
            reusable_rect = self.known_board_rect if self.known_frame_size == capture.image.size else None
            scene = analyze_image(capture.image, reusable_rect)
            if reusable_rect is not None and scene.board_confidence < self.confidence_threshold:
                scene = analyze_image(capture.image)
            analyzed_at = time.perf_counter()
            frame = FrameData(
                capture.image,
                capture.origin,
                scene,
                (captured_at - started) * 1000,
                (analyzed_at - captured_at) * 1000,
                capture.source,
            )
            if self.isInterruptionRequested():
                return
            self.captured.emit(frame)
            problem = scene_problem(scene, self.confidence_threshold)
            if problem is not None:
                raise VisionError(problem)
            result = self._solve(scene)
            if not self.isInterruptionRequested():
                self.planned.emit(frame, result)
        except Exception as exc:  # noqa: BLE001 - QThread boundary must report unexpected failures.
            if not self.isInterruptionRequested():
                if isinstance(exc, (VisionError, OSError, ValueError)):
                    message = str(exc)
                else:
                    message = f"unexpected analysis failure: {type(exc).__name__}: {exc}"
                self.failed.emit(message)

    def _solve(self, scene: Scene) -> SearchResult | None:
        shapes = tuple(piece.shape for piece in scene.pieces)
        state_key = (scene.board.bits, tuple(shape.cells for shape in shapes))
        if (
            state_key == self.cached_key
            and self.cached_result is not None
            and self.cached_result.beam_width >= self.beam_width
        ):
            return self.cached_result
        return solve_with_fallback(scene.board, shapes, self.beam_width)


class PlayThread(QThread):
    message = pyqtSignal(str)
    failed = pyqtSignal(str)
    state = pyqtSignal(object, object)
    progress = pyqtSignal(str, str)

    def __init__(
        self,
        once: bool,
        beam_width: int,
        cursor_lift: float,
        stop_event: threading.Event,
    ) -> None:
        super().__init__()
        self.once = once
        self.beam_width = beam_width
        self.cursor_lift = cursor_lift
        self.stop_event = stop_event

    def run(self) -> None:
        try:
            Bot(
                BotConfig(
                    execute=True,
                    once=self.once,
                    beam_width=self.beam_width,
                    cursor_lift_cells=self.cursor_lift,
                    logger=self.message.emit,
                    stop_event=self.stop_event,
                    state_callback=self.state.emit,
                    progress_callback=self.progress.emit,
                )
            ).run()
        except Exception as exc:  # noqa: BLE001 - worker boundary converts failures into UI state.
            if not self.stop_event.is_set():
                if isinstance(exc, (VisionError, OSError, RuntimeError, ValueError)):
                    message = str(exc)
                else:
                    message = f"unexpected play failure: {type(exc).__name__}: {exc}"
                self.failed.emit(message)
