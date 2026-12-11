from __future__ import annotations

from collections.abc import Iterable, Iterator
from dataclasses import dataclass

BOARD_SIZE = 8
BOARD_CELLS = BOARD_SIZE * BOARD_SIZE
FULL_ROW = (1 << BOARD_SIZE) - 1
FULL_BOARD = (1 << BOARD_CELLS) - 1


@dataclass(frozen=True, slots=True)
class Shape:
    """A fixed-orientation polyomino normalized to its top-left cell."""

    cells: tuple[tuple[int, int], ...]

    def __post_init__(self) -> None:
        raw = tuple(self.cells)
        if not raw:
            raise ValueError("a shape must contain at least one cell")
        if len(set(raw)) != len(raw):
            raise ValueError("a shape cannot contain duplicate cells")
        normalized = self.normalize(raw)
        if max(row for row, _ in normalized) >= BOARD_SIZE or max(col for _, col in normalized) >= BOARD_SIZE:
            raise ValueError(f"a shape must fit inside a {BOARD_SIZE}x{BOARD_SIZE} board")
        object.__setattr__(self, "cells", normalized)

    @staticmethod
    def normalize(cells: Iterable[tuple[int, int]]) -> tuple[tuple[int, int], ...]:
        raw = tuple(cells)
        if not raw:
            raise ValueError("a shape must contain at least one cell")
        if any(type(row) is not int or type(col) is not int for row, col in raw):
            raise ValueError("shape coordinates must be integers")
        if len(set(raw)) != len(raw):
            raise ValueError("a shape cannot contain duplicate cells")
        min_row = min(row for row, _ in raw)
        min_col = min(col for _, col in raw)
        return tuple(sorted((row - min_row, col - min_col) for row, col in raw))

    @property
    def height(self) -> int:
        return max(row for row, _ in self.cells) + 1

    @property
    def width(self) -> int:
        return max(col for _, col in self.cells) + 1

    @property
    def size(self) -> int:
        return len(self.cells)

    def mask_at(self, row: int, col: int) -> int:
        if row < 0 or col < 0 or row + self.height > BOARD_SIZE or col + self.width > BOARD_SIZE:
            raise ValueError("shape does not fit at the requested board position")
        mask = 0
        for dr, dc in self.cells:
            mask |= 1 << ((row + dr) * BOARD_SIZE + col + dc)
        return mask

    def compact(self) -> str:
        return "/".join(
            "".join("#" if (row, col) in self.cells else "." for col in range(self.width))
            for row in range(self.height)
        )


@dataclass(frozen=True, slots=True)
class Move:
    piece_index: int
    row: int
    col: int
    shape: Shape


@dataclass(frozen=True, slots=True)
class PlacementResult:
    board: Board
    cleared_rows: tuple[int, ...]
    cleared_cols: tuple[int, ...]

    @property
    def lines_cleared(self) -> int:
        return len(self.cleared_rows) + len(self.cleared_cols)


@dataclass(frozen=True, slots=True)
class Board:
    bits: int = 0

    def __post_init__(self) -> None:
        if type(self.bits) is not int or not 0 <= self.bits <= FULL_BOARD:
            raise ValueError("board bits must be an integer within the 8x8 bitboard range")

    @classmethod
    def from_matrix(cls, matrix: Iterable[Iterable[bool | int]]) -> Board:
        rows = [tuple(row) for row in matrix]
        if len(rows) != BOARD_SIZE or any(len(row) != BOARD_SIZE for row in rows):
            raise ValueError("board must be exactly 8x8")
        bits = 0
        for row, values in enumerate(rows):
            for col, occupied in enumerate(values):
                if occupied not in (False, True, 0, 1):
                    raise ValueError(f"board cell ({row}, {col}) must be boolean or 0/1")
                if occupied:
                    bits |= 1 << (row * BOARD_SIZE + col)
        return cls(bits)

    def to_matrix(self) -> tuple[tuple[bool, ...], ...]:
        return tuple(
            tuple(bool(self.bits & (1 << (row * BOARD_SIZE + col))) for col in range(BOARD_SIZE))
            for row in range(BOARD_SIZE)
        )

    @property
    def occupied(self) -> int:
        return self.bits.bit_count()

    @property
    def empty(self) -> int:
        return BOARD_CELLS - self.occupied

    def can_place(self, shape: Shape, row: int, col: int) -> bool:
        if row < 0 or col < 0 or row + shape.height > BOARD_SIZE or col + shape.width > BOARD_SIZE:
            return False
        return not (self.bits & shape.mask_at(row, col))

    def legal_placements(self, shape: Shape) -> Iterator[tuple[int, int]]:
        for row in range(BOARD_SIZE - shape.height + 1):
            for col in range(BOARD_SIZE - shape.width + 1):
                if self.can_place(shape, row, col):
                    yield row, col

    def place(self, shape: Shape, row: int, col: int) -> PlacementResult:
        if not self.can_place(shape, row, col):
            raise ValueError(f"illegal placement at ({row}, {col})")
        placed = self.bits | shape.mask_at(row, col)
        full_rows = tuple(
            board_row
            for board_row in range(BOARD_SIZE)
            if ((placed >> (board_row * BOARD_SIZE)) & FULL_ROW) == FULL_ROW
        )
        full_cols = tuple(
            board_col
            for board_col in range(BOARD_SIZE)
            if all(placed & (1 << (board_row * BOARD_SIZE + board_col)) for board_row in range(BOARD_SIZE))
        )
        clear_mask = 0
        for row_index in full_rows:
            clear_mask |= FULL_ROW << (row_index * BOARD_SIZE)
        for col_index in full_cols:
            for row_index in range(BOARD_SIZE):
                clear_mask |= 1 << (row_index * BOARD_SIZE + col_index)
        return PlacementResult(Board(placed & ~clear_mask), full_rows, full_cols)

    def render(self) -> str:
        return "\n".join(
            "".join("#" if self.bits & (1 << (row * BOARD_SIZE + col)) else "." for col in range(BOARD_SIZE))
            for row in range(BOARD_SIZE)
        )
