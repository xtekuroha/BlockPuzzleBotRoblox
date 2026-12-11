"""High-level runtime that coordinates capture, vision, planning and safe input."""

from __future__ import annotations

import threading
import time
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from PIL import Image, ImageChops, ImageStat

from .aiming import (
    expected_after,
    hover_placement_from_frames,
    image_rect,
    physical_rect,
    piece_source_points,
    target_point,
)
from .control_errors import AimNotConfirmed, ControlError, DragNoEffect, PickupFailed
from .model import BOARD_SIZE, Board, Move, Shape
from .mouse import Mouse
from .screen_capture import CapturedFrame, capture_desktop, capture_screen
from .solver import SearchResult, solve_batch, solve_with_fallback
from .vision import (
    DEFAULT_CONFIDENCE_THRESHOLD,
    DetectedPiece,
    Rect,
    Scene,
    VisionError,
    analyze_image,
    read_board,
    scene_problem,
)
from .vision_debug import annotate
from .window_capture import WindowCaptureError, focus_window

DRY_RUN_MESSAGE = "Dry run: no mouse events were sent. Use --execute to play."

_PICKUP_PATCH_HALF_WIDTH = 42
_PICKUP_PATCH_HALF_HEIGHT = 32
_PICKUP_MIN_DELTA = 4.0
_AIM_SAMPLE_DELAY = 0.09
_AIM_CONFIRMATIONS = 2
_AIM_ATTEMPTS = 4
_PIECE_RETURN_SECONDS = 0.18
_JIGGLE_OFFSET_Y = 14
_SOURCE_SETTLE_SECONDS = 0.12
_VERIFY_POLL_SECONDS = 0.12
_SCENE_POLL_SECONDS = 0.10
_LOOP_SETTLE_SECONDS = 0.35
_WATCHDOG_SECONDS = 0.8
_WATCHDOG_LOG_SECONDS = 5.0


@dataclass(slots=True)
class BotConfig:
    execute: bool = False
    once: bool = False
    beam_width: int = 1000
    drag_seconds: float = 0.32
    settle_timeout: float = 2.5
    confidence_threshold: float = DEFAULT_CONFIDENCE_THRESHOLD
    debug_dir: Path | None = None
    logger: Callable[[str], None] = print
    stop_event: threading.Event | None = None
    cursor_lift_cells: float = 1.40
    adaptive_search: bool = True
    state_callback: Callable[[Scene, SearchResult], None] | None = None
    progress_callback: Callable[[str, str], None] | None = None


class Bot:
    def __init__(self, config: BotConfig) -> None:
        if config.beam_width < 1:
            raise ValueError("beam_width must be at least 1")
        if config.settle_timeout <= 0:
            raise ValueError("settle_timeout must be positive")
        if config.drag_seconds <= 0:
            raise ValueError("drag_seconds must be positive")
        if not 0.0 <= config.confidence_threshold <= 1.0:
            raise ValueError("confidence_threshold must be between 0 and 1")
        if config.cursor_lift_cells < 0:
            raise ValueError("cursor_lift_cells cannot be negative")
        self.config = config
        self.mouse = Mouse() if config.execute else None
        self.frame_index = 0
        self.aim_offset = (0.0, 0.0)

    def _log(self, message: str) -> None:
        self.config.logger(message)

    def _progress(self, phase: str, detail: str) -> None:
        if self.config.progress_callback is not None:
            self.config.progress_callback(phase, detail)

    def _stopping(self) -> bool:
        return self.config.stop_event is not None and self.config.stop_event.is_set()

    def _capture_scene(
        self,
        board_rect: Rect | None = None,
        expected_frame_size: tuple[int, int] | None = None,
    ) -> tuple[CapturedFrame, Scene]:
        frame = capture_screen()
        image = frame.image
        reusable_rect = board_rect if expected_frame_size == image.size else None
        scene = analyze_image(image, reusable_rect)
        if reusable_rect is not None and scene.board_confidence < self.config.confidence_threshold:
            scene = analyze_image(image)
        if scene.board_confidence < self.config.confidence_threshold:
            raise VisionError(f"board detection score is too low: {scene.board_confidence:.2f}")
        if self.config.debug_dir:
            self.config.debug_dir.mkdir(parents=True, exist_ok=True)
            annotate(image, scene, self.config.debug_dir / f"frame-{self.frame_index:04d}.png")
            self.frame_index += 1
        return frame, scene

    def _wait_for_board(self, before: Board, expected: Board, rect: Rect) -> None:
        deadline = time.monotonic() + self.config.settle_timeout
        consecutive = 0
        observed = Board()
        while time.monotonic() < deadline:
            if self._stopping():
                raise ControlError("stopped by user")
            frame = capture_screen()
            observed, confidence = read_board(frame.image, image_rect(rect, frame.origin))
            if confidence >= self.config.confidence_threshold and observed == expected:
                consecutive += 1
                if consecutive >= 2:
                    self._progress("verified", "Ход подтверждён по двум кадрам")
                    return
            else:
                consecutive = 0
            time.sleep(_VERIFY_POLL_SECONDS)
        if observed == before:
            raise DragNoEffect("drag produced no board change")
        raise ControlError(
            "board did not reach the expected state; stopping safely\n"
            f"expected:\n{expected.render()}\nobserved:\n{observed.render()}"
        )

    def _visual_aim_and_drop(
        self,
        current: Board,
        move: Move,
        source: tuple[int, int],
        nominal_target: tuple[int, int],
        board_rect: Rect,
    ) -> None:
        assert self.mouse is not None
        target = (
            round(nominal_target[0] + self.aim_offset[0]),
            round(nominal_target[1] + self.aim_offset[1]),
        )
        self._log(f"drag: source={source}, nominal={nominal_target}, adjusted={target}")
        self._progress("pickup", f"Беру фигуру {move.piece_index + 1}")
        before_frame = capture_desktop()
        self.mouse.begin_drag(source)
        cursor = source
        released = False
        try:
            jiggle = (source[0], source[1] - _JIGGLE_OFFSET_Y)
            self.mouse.move_to(source, jiggle, 0.12)
            cursor = jiggle
            time.sleep(_SOURCE_SETTLE_SECONDS)
            pickup_frame = capture_desktop()

            def source_patch(frame: CapturedFrame) -> Image.Image:
                local_x = source[0] - frame.origin[0]
                local_y = source[1] - frame.origin[1]
                box = (
                    local_x - _PICKUP_PATCH_HALF_WIDTH,
                    local_y - _PICKUP_PATCH_HALF_HEIGHT,
                    local_x + _PICKUP_PATCH_HALF_WIDTH,
                    local_y + _PICKUP_PATCH_HALF_HEIGHT,
                )
                return frame.image.crop(box).resize((84, 64))

            before_patch = source_patch(before_frame)
            pickup_patch = source_patch(pickup_frame)
            pickup_delta = ImageStat.Stat(
                ImageChops.difference(before_patch, pickup_patch).convert("L")
            ).mean[0]
            self._log(f"pickup visual delta: {pickup_delta:.1f}")
            if pickup_delta < _PICKUP_MIN_DELTA:
                raise PickupFailed("mouse-down was sent, but the source piece did not react")

            confirmed = False
            for _attempt in range(_AIM_ATTEMPTS):
                if self._stopping():
                    raise ControlError("stopped by user before drop")
                self._progress("aiming", f"Проверяю клетку R{move.row + 1} C{move.col + 1}")
                self.mouse.move_to(cursor, target, self.config.drag_seconds)
                cursor = target
                placements: list[tuple[int, int] | None] = []
                for _sample in range(_AIM_CONFIRMATIONS):
                    time.sleep(_AIM_SAMPLE_DELAY)
                    hover_frame = capture_desktop()
                    placements.append(
                        hover_placement_from_frames(
                            current,
                            move,
                            before_frame.image,
                            before_frame.origin,
                            hover_frame.image,
                            hover_frame.origin,
                            board_rect,
                        )
                    )
                if placements[0] == placements[1] == (move.row, move.col):
                    self._log(f"aim confirmed twice at row {move.row + 1}, col {move.col + 1}")
                    confirmed = True
                    break
                placement = placements[0] if placements[0] == placements[1] else None
                if placement is None:
                    raise AimNotConfirmed(
                        "не удалось дважды увидеть фигуру в целевой клетке; "
                        "фигура возвращена в лоток без постановки"
                    )
                hover_row, hover_col = placement
                cell_w = board_rect.width / BOARD_SIZE
                cell_h = board_rect.height / BOARD_SIZE
                correction_x = (move.col - hover_col) * cell_w
                correction_y = (move.row - hover_row) * cell_h
                self.aim_offset = (
                    self.aim_offset[0] + correction_x,
                    self.aim_offset[1] + correction_y,
                )
                target = (round(target[0] + correction_x), round(target[1] + correction_y))
                self._log(
                    f"aim correction: preview row {hover_row + 1}, col {hover_col + 1}; "
                    f"cursor delta=({correction_x:.0f}, {correction_y:.0f})"
                )
            if not confirmed:
                raise AimNotConfirmed(
                    "визуальная коррекция не сошлась за четыре попытки; фигура возвращена в лоток"
                )
            if self._stopping():
                raise ControlError("stopped by user before drop")
            self._progress(
                "dropping",
                f"Отпускаю только после подтверждения R{move.row + 1} C{move.col + 1}",
            )
            self.mouse.end_drag()
            released = True
        except Exception:
            # A held mouse button must be released on every failure path.
            if not released:
                self.mouse.move_to(cursor, source, _PIECE_RETURN_SECONDS)
                self.mouse.end_drag()
            raise

    def _fresh_move_scene(
        self,
        current: Board,
        slot: int,
        shape: Shape,
    ) -> tuple[CapturedFrame, Scene, DetectedPiece]:
        """Focus Roblox and obtain fresh geometry immediately before input."""
        self._progress("verifying", "Сверяю поле и координаты перед кликом")
        try:
            focused = focus_window("Roblox")
            if not focused:
                raise ControlError("Roblox did not become the foreground window; refusing to click")
            self._log("Roblox focus verified")
            time.sleep(_SCENE_POLL_SECONDS)
        except WindowCaptureError as exc:
            raise ControlError(f"cannot focus Roblox safely: {exc}") from exc
        deadline = time.monotonic() + self.config.settle_timeout
        last_board: Board | None = None
        while time.monotonic() < deadline:
            frame, scene = self._capture_scene()
            last_board = scene.board
            piece = next(
                (
                    candidate
                    for candidate in scene.pieces
                    if candidate.slot == slot and candidate.shape == shape
                ),
                None,
            )
            if scene.board == current and piece is not None:
                return frame, scene, piece
            time.sleep(_SCENE_POLL_SECONDS)
        observed = last_board.render() if last_board is not None else "unavailable"
        raise ControlError(
            "scene changed before input; refusing to click\n"
            f"expected:\n{current.render()}\nobserved:\n{observed}"
        )

    @staticmethod
    def describe_plan(scene: Scene, result: SearchResult) -> str:
        lines = [
            f"board score: {scene.board_confidence:.2f}",
            (
                f"search: {result.explored_placements} placements in "
                f"{result.elapsed_ms:.0f} ms with beam {result.beam_width}, "
                f"predicted clears: {result.lines_cleared}, "
                f"future risk: {result.blocked_future_shapes}"
            ),
        ]
        piece_by_index = {index: piece for index, piece in enumerate(scene.pieces)}
        for number, move in enumerate(result.moves, 1):
            detected = piece_by_index[move.piece_index]
            lines.append(
                f"{number}. slot {detected.slot + 1}, {move.shape.compact()} "
                f"-> row {move.row + 1}, col {move.col + 1}"
            )
        return "\n".join(lines)

    def _plan(self, scene: Scene) -> SearchResult | None:
        shapes = tuple(piece.shape for piece in scene.pieces)
        if self.config.adaptive_search:
            return solve_with_fallback(scene.board, shapes, self.config.beam_width)
        return solve_batch(scene.board, shapes, self.config.beam_width)

    def run(self) -> None:
        known_board_rect: Rect | None = None
        known_frame_size: tuple[int, int] | None = None
        last_watchdog_log = 0.0
        while not self._stopping():
            deadline = time.monotonic() + self.config.settle_timeout
            try:
                while True:
                    frame, scene = self._capture_scene(known_board_rect, known_frame_size)
                    known_board_rect = scene.board_rect
                    known_frame_size = frame.image.size
                    if 1 <= len(scene.pieces) <= 3:
                        break
                    if len(scene.pieces) > 3 or time.monotonic() >= deadline or not self.config.execute:
                        raise VisionError(f"expected 1 to 3 pieces, detected {len(scene.pieces)}")
                    time.sleep(_VERIFY_POLL_SECONDS)
            except VisionError as exc:
                if not self.config.execute or self.config.once:
                    raise
                known_board_rect = None
                known_frame_size = None
                now = time.monotonic()
                if now - last_watchdog_log >= _WATCHDOG_LOG_SECONDS:
                    self._log(f"watchdog: {exc}; waiting for a stable Classic board")
                    self._progress("watchdog", "Жду стабильное поле; ввод заблокирован")
                    last_watchdog_log = now
                time.sleep(_WATCHDOG_SECONDS)
                continue

            problem = scene_problem(scene, self.config.confidence_threshold)
            if problem is not None:
                raise VisionError(problem)

            result = self._plan(scene)
            if result is None:
                self._log("No complete plan survived the configured search beam; stopping.")
                return
            if self.config.state_callback is not None:
                self.config.state_callback(scene, result)
            self._log(self.describe_plan(scene, result))
            if not self.config.execute:
                self._log(DRY_RUN_MESSAGE)
                return

            assert self.mouse is not None
            current = scene.board
            for move in result.moves:
                if self._stopping():
                    self._log("Stopped by user.")
                    return
                cursor_x, cursor_y = self.mouse.position()
                if cursor_x <= 2 and cursor_y <= 2:
                    raise ControlError("emergency stop: mouse is in the top-left corner")
                planned_piece = scene.pieces[move.piece_index]
                fresh_frame, fresh_scene, piece = self._fresh_move_scene(
                    current,
                    planned_piece.slot,
                    move.shape,
                )
                fresh_board_rect = physical_rect(fresh_scene.board_rect, fresh_frame.origin)
                target_local = target_point(
                    fresh_scene.board_rect,
                    move,
                    self.config.cursor_lift_cells,
                )
                target = (target_local[0] + fresh_frame.origin[0], target_local[1] + fresh_frame.origin[1])
                expected = expected_after(current, move)
                local_sources = piece_source_points(piece)
                attempts = min(2, len(local_sources))
                for attempt in range(attempts):
                    source_local = local_sources[attempt]
                    source = (
                        source_local[0] + fresh_frame.origin[0],
                        source_local[1] + fresh_frame.origin[1],
                    )
                    try:
                        self._visual_aim_and_drop(
                            current,
                            move,
                            source,
                            target,
                            fresh_board_rect,
                        )
                        self._wait_for_board(current, expected, fresh_board_rect)
                        break
                    except AimNotConfirmed:
                        raise
                    except DragNoEffect:
                        if attempt + 1 >= attempts:
                            raise
                        self._log("confirmed no board change; refreshing geometry before one safe retry")
                        fresh_frame, fresh_scene, piece = self._fresh_move_scene(
                            current,
                            planned_piece.slot,
                            move.shape,
                        )
                        fresh_board_rect = physical_rect(fresh_scene.board_rect, fresh_frame.origin)
                        target_local = target_point(
                            fresh_scene.board_rect,
                            move,
                            self.config.cursor_lift_cells,
                        )
                        target = (
                            target_local[0] + fresh_frame.origin[0],
                            target_local[1] + fresh_frame.origin[1],
                        )
                        local_sources = piece_source_points(piece)
                current = expected
            if self.config.once:
                return
            time.sleep(_LOOP_SETTLE_SECONDS)
