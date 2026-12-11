from pathlib import Path

import pytest
from PIL import Image

from blockpuzzle_bot.model import Board, Shape
from blockpuzzle_bot.vision import (
    DetectedPiece,
    Rect,
    Scene,
    VisionError,
    analyze_image,
    detect_pieces,
    locate_board,
    read_board,
    scene_problem,
)

FIXTURES = Path(__file__).parent / "fixtures"


def analyze_fixture(name: str) -> Scene:
    with Image.open(FIXTURES / name) as image:
        return analyze_image(image.convert("RGB"))


@pytest.mark.parametrize(
    ("name", "occupied", "shapes"),
    [
        ("empty-board.png", 0, ["#./##/#.", ".##/##.", "#/#/#/#/#"]),
        ("after-clear.png", 19, ["#/#/#/#/#", "#/#/#", "##"]),
        ("dpi-125-board.png", 18, ["####", "##/##", "##"]),
        ("mid-game.png", 13, ["#/#/#", "##/##/##", "###/..#/..#"]),
    ],
)
def test_saved_frames_regression(name: str, occupied: int, shapes: list[str]) -> None:
    scene = analyze_fixture(name)

    assert scene.board.occupied == occupied
    assert [piece.shape.compact() for piece in scene.pieces] == shapes
    assert scene.board_confidence >= 0.9
    assert scene_problem(scene) is None
    assert [piece.slot for piece in scene.pieces] == [0, 1, 2]


def test_detected_bounds_stay_inside_the_frame() -> None:
    with Image.open(FIXTURES / "mid-game.png") as image:
        rgb = image.convert("RGB")
        scene = analyze_image(rgb)
        pieces = detect_pieces(rgb, scene.board_rect)

    assert pieces == scene.pieces
    for piece in scene.pieces:
        assert 0 <= piece.bounds.left < piece.bounds.right <= rgb.width
        assert 0 <= piece.bounds.top < piece.bounds.bottom <= rgb.height


def test_uniform_rectangle_has_no_board_border_confidence() -> None:
    image = Image.new("RGB", (400, 400), (20, 25, 60))

    board, confidence = read_board(image, Rect(0, 0, 399, 399))

    assert board == Board()
    assert confidence < 0.1


def test_wrong_cached_rectangle_is_not_trusted_as_a_board() -> None:
    with Image.open(FIXTURES / "mid-game.png") as image:
        rgb = image.convert("RGB")
        scene = analyze_image(rgb, Rect(0, 0, 160, 160))

    assert scene.board_confidence < 0.22
    problem = scene_problem(scene)
    assert problem is not None
    assert "board detection score" in problem


@pytest.mark.parametrize(
    "rect",
    [
        Rect(-1, 0, 400, 400),
        Rect(0, 0, 0, 400),
        Rect(0, 0, 400, 200),
    ],
)
def test_read_board_rejects_invalid_geometry(rect: Rect) -> None:
    with pytest.raises(VisionError):
        read_board(Image.new("RGB", (400, 400), "black"), rect)


def test_detection_rejects_a_blank_frame() -> None:
    with pytest.raises(VisionError, match="board not found"):
        analyze_image(Image.new("RGB", (800, 600), "black"))


def test_detection_rejects_noise_without_a_board() -> None:
    noise = Image.effect_noise((800, 600), 80).convert("RGB")

    with pytest.raises(VisionError, match="board not found"):
        analyze_image(noise)


def test_locate_board_rejects_a_frame_that_is_too_small() -> None:
    with pytest.raises(VisionError, match="too small"):
        locate_board(Image.new("RGB", (80, 80), "black"))


def test_scene_validation_rejects_low_piece_scores() -> None:
    bounds = Rect(0, 0, 10, 10)
    pieces = (
        DetectedPiece(0, Shape(((0, 0),)), bounds, (0, 0), 0.9),
        DetectedPiece(1, Shape(((0, 0), (0, 1))), bounds, (0, 0), 0.05),
    )
    scene = Scene(Board(), Rect(0, 0, 80, 80), pieces, 0.95)

    problem = scene_problem(scene, piece_confidence_threshold=0.22)

    assert problem is not None
    assert "slot 2" in problem


def test_scene_validation_rejects_non_finite_scores() -> None:
    board = Board()
    rect = Rect(0, 0, 80, 80)
    bad_board = Scene(board, rect, (), float("nan"))
    assert "invalid" in (scene_problem(bad_board) or "")

    piece = DetectedPiece(0, Shape(((0, 0),)), rect, (0, 0), float("inf"))
    bad_piece = Scene(board, rect, (piece,), 1.0)
    assert "invalid" in (scene_problem(bad_piece) or "")


def test_scene_validation_rejects_duplicate_or_out_of_range_slots() -> None:
    board = Board()
    rect = Rect(0, 0, 80, 80)
    duplicate = (
        DetectedPiece(0, Shape(((0, 0),)), rect, (0, 0), 1.0),
        DetectedPiece(0, Shape(((0, 0),)), rect, (0, 0), 1.0),
    )
    assert "slots are invalid" in (scene_problem(Scene(board, rect, duplicate, 1.0)) or "")

    out_of_range = (DetectedPiece(9, Shape(((0, 0),)), rect, (0, 0), 1.0),)
    assert "slots are invalid" in (scene_problem(Scene(board, rect, out_of_range, 1.0)) or "")


def test_scene_validation_rejects_missing_or_excess_pieces() -> None:
    board = Board()
    rect = Rect(0, 0, 80, 80)
    assert "found 0" in (scene_problem(Scene(board, rect, (), 1.0)) or "")
    many = tuple(DetectedPiece(index, Shape(((0, 0),)), rect, (0, 0), 1.0) for index in range(4))
    assert "found 4" in (scene_problem(Scene(board, rect, many, 1.0)) or "")
