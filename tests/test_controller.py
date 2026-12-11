from __future__ import annotations

import threading

import pytest
from PIL import Image, ImageDraw

from blockpuzzle_bot.aiming import (
    hover_placement,
    hover_placement_from_frames,
    physical_rect,
    piece_source_points,
    target_point,
)
from blockpuzzle_bot.control_errors import AimNotConfirmed, ControlError
from blockpuzzle_bot.controller import Bot, BotConfig
from blockpuzzle_bot.model import Board, Move, Shape
from blockpuzzle_bot.screen_capture import CapturedFrame
from blockpuzzle_bot.vision import DetectedPiece, Rect, Scene, VisionError


class _SceneBot(Bot):
    def __init__(self, scene: Scene, messages: list[str]) -> None:
        super().__init__(BotConfig(execute=False, beam_width=30, logger=messages.append))
        self.scene = scene

    def _capture_scene(self, board_rect=None, expected_frame_size=None):
        return (
            CapturedFrame(Image.new("RGB", (100, 100)), (0, 0), "test"),
            self.scene,
        )


def test_dry_run_accepts_two_remaining_pieces_and_sends_no_input() -> None:
    bounds = Rect(0, 0, 20, 20)
    pieces = (
        DetectedPiece(0, Shape(((0, 0), (0, 1))), bounds, (0, 0), 1.0),
        DetectedPiece(2, Shape(((0, 0),)), bounds, (0, 0), 1.0),
    )
    scene = Scene(Board(), Rect(0, 0, 80, 80), pieces, 1.0)
    messages: list[str] = []
    bot = _SceneBot(scene, messages)

    bot.run()

    assert bot.mouse is None
    assert any("Dry run" in message for message in messages)


def test_stop_event_prevents_a_new_cycle() -> None:
    scene = Scene(Board(), Rect(0, 0, 80, 80), (), 1.0)
    messages: list[str] = []
    stop_event = threading.Event()
    stop_event.set()
    bot = _SceneBot(scene, messages)
    bot.config.stop_event = stop_event

    bot.run()

    assert messages == []


def test_low_confidence_piece_rejects_the_scene() -> None:
    bounds = Rect(0, 0, 20, 20)
    pieces = (DetectedPiece(0, Shape(((0, 0),)), bounds, (0, 0), 0.01),)
    scene = Scene(Board(), Rect(0, 0, 80, 80), pieces, 1.0)
    messages: list[str] = []

    with pytest.raises(VisionError, match="piece detection score"):
        _SceneBot(scene, messages).run()


def test_controller_propagates_capture_loss(monkeypatch: pytest.MonkeyPatch) -> None:
    def fail_capture() -> CapturedFrame:
        raise VisionError("simulated capture loss")

    monkeypatch.setattr("blockpuzzle_bot.controller.capture_screen", fail_capture)
    bot = Bot(BotConfig(execute=False, once=True))

    with pytest.raises(VisionError, match="simulated capture loss"):
        bot.run()


def test_wait_for_board_stops_before_capture() -> None:
    stop_event = threading.Event()
    stop_event.set()
    bot = Bot(BotConfig(stop_event=stop_event))
    board = Board()

    with pytest.raises(ControlError, match="stopped by user"):
        bot._wait_for_board(board, board, Rect(0, 0, 80, 80))


def test_bot_config_rejects_invalid_limits() -> None:
    with pytest.raises(ValueError, match="beam_width"):
        Bot(BotConfig(beam_width=0))
    with pytest.raises(ValueError, match="confidence_threshold"):
        Bot(BotConfig(confidence_threshold=2.0))


def test_hover_placement_finds_visual_offset() -> None:
    shape = Shape(((0, 0), (0, 1), (1, 0), (1, 1)))
    move = Move(0, 5, 6, shape)
    board = Board()
    hover = Board(shape.mask_at(4, 6))

    assert hover_placement(board, hover, move) == (4, 6)


def test_target_uses_shape_center_and_cursor_lift() -> None:
    shape = Shape(((0, 0), (0, 1), (1, 0), (1, 1)))
    move = Move(0, 6, 6, shape)

    assert target_point(Rect(0, 0, 800, 800), move, 1.5) == (700, 850)


def test_hover_frame_difference_confirms_exact_shape() -> None:
    before = Image.new("RGB", (800, 800), (35, 45, 80))
    hover = before.copy()
    draw = ImageDraw.Draw(hover)
    shape = Shape(((0, 0), (0, 1), (1, 0)))
    move = Move(0, 4, 5, shape)
    for row, col in ((4, 5), (4, 6), (5, 5)):
        draw.rectangle(
            (col * 100 + 27, row * 100 + 27, col * 100 + 73, row * 100 + 73),
            fill=(220, 80, 90),
        )

    assert hover_placement_from_frames(
        Board(),
        move,
        before,
        (0, 0),
        hover,
        (0, 0),
        Rect(0, 0, 800, 800),
    ) == (4, 5)


def test_hover_frame_difference_rejects_wrong_target() -> None:
    before = Image.new("RGB", (800, 800), (35, 45, 80))
    hover = before.copy()
    draw = ImageDraw.Draw(hover)
    shape = Shape(((0, 0), (0, 1)))
    move = Move(0, 4, 5, shape)
    draw.rectangle((327, 427, 373, 473), fill=(220, 80, 90))
    draw.rectangle((427, 427, 473, 473), fill=(220, 80, 90))

    assert hover_placement_from_frames(
        Board(),
        move,
        before,
        (0, 0),
        hover,
        (0, 0),
        Rect(0, 0, 800, 800),
    ) == (4, 3)


def test_physical_rect_applies_capture_origin() -> None:
    assert physical_rect(Rect(10, 20, 90, 100), (300, 200)) == Rect(310, 220, 390, 300)


def test_pickup_candidates_are_always_occupied_cells() -> None:
    shape = Shape(((0, 0), (1, 0), (1, 1)))
    piece = DetectedPiece(0, shape, Rect(100, 100, 160, 160), (1, 0), 1.0)

    points = piece_source_points(piece)

    assert len(points) == shape.size
    assert (145, 115) not in points


def test_unconfirmed_aim_returns_piece_before_mouse_up(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    class FakeMouse:
        def __init__(self) -> None:
            self.current = (0, 0)
            self.released_at: list[tuple[int, int]] = []

        def begin_drag(self, source) -> None:
            self.current = source

        def move_to(self, _source, target, _duration) -> None:
            self.current = target

        def end_drag(self) -> None:
            self.released_at.append(self.current)

    before = Image.new("RGB", (800, 1000), (35, 45, 80))
    draw = ImageDraw.Draw(before)
    draw.rectangle((70, 870, 130, 930), fill=(220, 80, 90))
    pickup = Image.new("RGB", before.size, (35, 45, 80))
    hover1 = pickup.copy()
    hover2 = pickup.copy()
    frames = iter(
        (
            CapturedFrame(before, (0, 0), "test"),
            CapturedFrame(pickup, (0, 0), "test"),
            CapturedFrame(hover1, (0, 0), "test"),
            CapturedFrame(hover2, (0, 0), "test"),
        )
    )
    bot = Bot(BotConfig(execute=False, drag_seconds=0.01, logger=lambda _message: None))
    bot.mouse = FakeMouse()
    move = Move(0, 2, 2, Shape(((0, 0), (0, 1))))
    monkeypatch.setattr(
        "blockpuzzle_bot.controller.capture_desktop",
        lambda: next(frames),
    )

    with pytest.raises(AimNotConfirmed):
        bot._visual_aim_and_drop(
            Board(),
            move,
            (100, 900),
            (300, 440),
            Rect(0, 0, 800, 800),
        )

    assert bot.mouse.released_at == [(100, 900)]
