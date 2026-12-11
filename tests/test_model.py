from __future__ import annotations

import pytest

from blockpuzzle_bot.model import BOARD_SIZE, Board, Shape


def test_row_is_cleared_after_placement() -> None:
    board = Board.from_matrix([[1, 1, 1, 1, 1, 1, 1, 0], *([[0] * BOARD_SIZE] * 7)])

    result = board.place(Shape(((0, 0),)), 0, 7)

    assert result.cleared_rows == (0,)
    assert result.cleared_cols == ()
    assert result.lines_cleared == 1
    assert result.board.bits == 0


def test_row_and_column_clear_together() -> None:
    matrix = [[0] * BOARD_SIZE for _ in range(BOARD_SIZE)]
    for col in range(7):
        matrix[3][col] = 1
    for row in range(BOARD_SIZE):
        if row != 3:
            matrix[row][7] = 1

    result = Board.from_matrix(matrix).place(Shape(((0, 0),)), 3, 7)

    assert result.cleared_rows == (3,)
    assert result.cleared_cols == (7,)
    assert result.lines_cleared == 2
    assert result.board.bits == 0


def test_multiple_rows_can_clear_in_one_placement() -> None:
    matrix = [[0] * BOARD_SIZE for _ in range(BOARD_SIZE)]
    for row in (0, 1):
        for col in range(7):
            matrix[row][col] = 1

    result = Board.from_matrix(matrix).place(Shape(((0, 0), (1, 0))), 0, 7)

    assert result.cleared_rows == (0, 1)
    assert result.board.bits == 0


def test_two_columns_can_clear_in_one_placement() -> None:
    matrix = [[0] * BOARD_SIZE for _ in range(BOARD_SIZE)]
    for col in (0, 1):
        for row in range(BOARD_SIZE - 1):
            matrix[row][col] = 1

    result = Board.from_matrix(matrix).place(Shape(((0, 0), (0, 1))), 7, 0)

    assert result.cleared_rows == ()
    assert result.cleared_cols == (0, 1)
    assert result.board.bits == 0


def test_shape_is_normalized() -> None:
    shape = Shape(((4, 7), (5, 7), (5, 8)))

    assert shape.cells == ((0, 0), (1, 0), (1, 1))
    assert shape.width == 2
    assert shape.height == 2
    assert shape.compact() == "#./##"


def test_occupied_cells_block_placement() -> None:
    row = [1, 0, *([0] * (BOARD_SIZE - 2))]
    board = Board.from_matrix([row, *([[0] * BOARD_SIZE] * (BOARD_SIZE - 1))])

    assert not board.can_place(Shape(((0, 0), (0, 1))), 0, 0)
    with pytest.raises(ValueError, match="illegal placement"):
        board.place(Shape(((0, 0), (0, 1))), 0, 0)


def test_boundary_and_legal_placement_generation() -> None:
    assert not Board().can_place(Shape(((0, 0), (0, 1))), 0, 7)
    assert not Board().can_place(Shape(((0, 0),)), -1, 0)
    assert len(list(Board().legal_placements(Shape(((0, 0),))))) == 64
    assert len(list(Board().legal_placements(Shape(((0, 0), (0, 1), (1, 0), (1, 1)))))) == 49


def test_board_matrix_round_trip() -> None:
    matrix = tuple(
        tuple((row * BOARD_SIZE + col) % 3 == 0 for col in range(BOARD_SIZE)) for row in range(BOARD_SIZE)
    )
    board = Board.from_matrix(matrix)

    assert board.to_matrix() == matrix


@pytest.mark.parametrize("bits", [-1, 1 << (BOARD_SIZE * BOARD_SIZE)])
def test_board_rejects_out_of_range_bits(bits: int) -> None:
    with pytest.raises(ValueError, match="bitboard range"):
        Board(bits)


def test_board_rejects_non_binary_matrix_values() -> None:
    matrix = [[0] * BOARD_SIZE for _ in range(BOARD_SIZE)]
    matrix[2][3] = 2

    with pytest.raises(ValueError, match=r"\(2, 3\)"):
        Board.from_matrix(matrix)


def test_board_rejects_wrong_dimensions() -> None:
    with pytest.raises(ValueError, match="8x8"):
        Board.from_matrix([[0] * BOARD_SIZE])
    with pytest.raises(ValueError, match="8x8"):
        Board.from_matrix([[0] * (BOARD_SIZE - 1) for _ in range(BOARD_SIZE)])


def test_shape_rejects_empty_duplicate_or_oversized_data() -> None:
    with pytest.raises(ValueError, match="at least one cell"):
        Shape(())
    with pytest.raises(ValueError, match="duplicate"):
        Shape(((0, 0), (0, 0)))
    with pytest.raises(ValueError, match="fit inside"):
        Shape(tuple((0, col) for col in range(BOARD_SIZE + 1)))


def test_shape_accepts_a_coordinate_iterator() -> None:
    shape = Shape(cell for cell in ((2, 3), (2, 4), (3, 3)))

    assert shape.cells == ((0, 0), (0, 1), (1, 0))


def test_shape_mask_rejects_out_of_bounds_positions() -> None:
    with pytest.raises(ValueError, match="does not fit"):
        Shape(((0, 0), (0, 1))).mask_at(0, 7)
