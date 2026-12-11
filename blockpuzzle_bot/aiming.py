"""Pure geometry and visual-confirmation helpers for drag placement."""

from __future__ import annotations

from PIL import Image, ImageChops, ImageStat

from .model import BOARD_SIZE, Board, Move
from .vision import DetectedPiece, Rect, VisionError, read_board

_AIM_PATCH_SIZE = 24
_AIM_MIN_PIXEL_DELTA = 9.0


def target_point(board_rect: Rect, move: Move, cursor_lift_cells: float = 1.40) -> tuple[int, int]:
    """Return the physical pointer target for a board placement."""
    cell_w = board_rect.width / BOARD_SIZE
    cell_h = board_rect.height / BOARD_SIZE
    return (
        round(board_rect.left + (move.col + move.shape.width / 2) * cell_w),
        round(board_rect.top + (move.row + move.shape.height / 2 + cursor_lift_cells) * cell_h),
    )


def expected_after(board: Board, move: Move) -> Board:
    return board.place(move.shape, move.row, move.col).board


def hover_placement(
    board: Board,
    hover_board: Board,
    move: Move,
) -> tuple[int, int] | None:
    """Infer where the game previews the held shape."""
    added = hover_board.bits & ~board.bits
    if added.bit_count() != move.shape.size:
        return None
    for row, col in board.legal_placements(move.shape):
        if move.shape.mask_at(row, col) == added:
            return row, col
    return None


def physical_rect(rect: Rect, origin: tuple[int, int]) -> Rect:
    return Rect(
        rect.left + origin[0],
        rect.top + origin[1],
        rect.right + origin[0],
        rect.bottom + origin[1],
    )


def image_rect(rect: Rect, origin: tuple[int, int]) -> Rect:
    return Rect(
        rect.left - origin[0],
        rect.top - origin[1],
        rect.right - origin[0],
        rect.bottom - origin[1],
    )


def _cell_patch(
    image: Image.Image,
    image_origin: tuple[int, int],
    board_rect: Rect,
    row: int,
    col: int,
) -> Image.Image:
    cell_w = board_rect.width / BOARD_SIZE
    cell_h = board_rect.height / BOARD_SIZE
    left = round(board_rect.left + (col + 0.27) * cell_w - image_origin[0])
    right = round(board_rect.left + (col + 0.73) * cell_w - image_origin[0])
    top = round(board_rect.top + (row + 0.27) * cell_h - image_origin[1])
    bottom = round(board_rect.top + (row + 0.73) * cell_h - image_origin[1])
    if left < 0 or top < 0 or right > image.width or bottom > image.height:
        raise VisionError("physical board rectangle falls outside the desktop capture")
    return image.crop((left, top, right, bottom)).resize((_AIM_PATCH_SIZE, _AIM_PATCH_SIZE)).convert("RGB")


def hover_placement_from_frames(
    board: Board,
    move: Move,
    before_image: Image.Image,
    before_origin: tuple[int, int],
    hover_image: Image.Image,
    hover_origin: tuple[int, int],
    board_rect: Rect,
) -> tuple[int, int] | None:
    """Locate a held piece from two desktop frames instead of pointer math."""
    hover_board, confidence = read_board(hover_image, image_rect(board_rect, hover_origin))
    placement = hover_placement(board, hover_board, move)
    if confidence >= 0.18 and placement is not None:
        return placement

    scores: list[tuple[float, int, int]] = []
    for row in range(BOARD_SIZE):
        for col in range(BOARD_SIZE):
            if board.bits & (1 << (row * BOARD_SIZE + col)):
                continue
            before = _cell_patch(before_image, before_origin, board_rect, row, col)
            hover = _cell_patch(hover_image, hover_origin, board_rect, row, col)
            delta = ImageStat.Stat(ImageChops.difference(before, hover)).mean
            scores.append((sum(delta) / 3.0, row, col))

    if len(scores) < move.shape.size:
        return None
    strongest = sorted(scores, reverse=True)[: move.shape.size]
    if min(score for score, _row, _col in strongest) < _AIM_MIN_PIXEL_DELTA:
        return None

    changed = 0
    for _score, row, col in strongest:
        changed |= 1 << (row * BOARD_SIZE + col)
    for row, col in board.legal_placements(move.shape):
        if move.shape.mask_at(row, col) == changed:
            return row, col
    return None


def piece_source_points(piece: DetectedPiece) -> tuple[tuple[int, int], ...]:
    """Return occupied pickup points ordered from the shape centre outward."""
    center_row = (piece.shape.height - 1) / 2
    center_col = (piece.shape.width - 1) / 2
    cells = sorted(
        piece.shape.cells,
        key=lambda cell: (cell[0] - center_row) ** 2 + (cell[1] - center_col) ** 2,
    )
    return tuple(
        (
            round(piece.bounds.left + (col + 0.5) * piece.bounds.width / piece.shape.width),
            round(piece.bounds.top + (row + 0.5) * piece.bounds.height / piece.shape.height),
        )
        for row, col in cells
    )
