from __future__ import annotations

import random
from functools import cache
from itertools import pairwise

import pytest

from blockpuzzle_bot.model import Board, Shape
from blockpuzzle_bot.solver import (
    PROBE_SHAPES,
    SearchResult,
    _column_bytes,
    _empty_components,
    _line_transitions,
    _place_bits,
    future_flexibility,
    solve_batch,
    solve_with_fallback,
)

SHAPES = (
    Shape(((0, 0),)),
    Shape(((0, 0), (0, 1))),
    Shape(((0, 0), (1, 0))),
    Shape(((0, 0), (0, 1), (0, 2))),
    Shape(((0, 0), (0, 1), (1, 0), (1, 1))),
    Shape(((0, 0), (0, 1), (1, 0))),
    Shape(((0, 0), (0, 1), (1, 1), (1, 2), (2, 2))),
)


def _simulate(board: Board, result: SearchResult) -> Board:
    current = board
    cleared = 0
    for move in result.moves:
        assert current.can_place(move.shape, move.row, move.col)
        placement = current.place(move.shape, move.row, move.col)
        cleared += placement.lines_cleared
        current = placement.board
    assert cleared == result.lines_cleared
    return current


def _reference_solution_exists(board: Board, pieces: tuple[Shape, ...]) -> bool:
    @cache
    def visit(bits: int, remaining: tuple[Shape, ...]) -> bool:
        if not remaining:
            return True
        for index, shape in enumerate(remaining):
            rest = remaining[:index] + remaining[index + 1 :]
            for row, col in (
                (row, col) for row in range(8 - shape.height + 1) for col in range(8 - shape.width + 1)
            ):
                mask = shape.mask_at(row, col)
                if bits & mask:
                    continue
                next_bits, _ = _place_bits(bits, mask)
                if visit(next_bits, rest):
                    return True
        return False

    return visit(board.bits, pieces)


def test_finds_plan_for_three_pieces() -> None:
    pieces = (
        Shape(((0, 0), (1, 0), (2, 0))),
        Shape(((0, 0), (0, 1))),
        Shape(((0, 0), (0, 1), (1, 0))),
    )

    result = solve_batch(Board(), pieces, beam_width=100)

    assert result is not None
    assert len(result.moves) == 3
    assert _simulate(Board(), result) == result.final_board


def test_returns_none_when_batch_cannot_be_consumed() -> None:
    matrix = [[1] * 8 for _ in range(8)]
    matrix[0][0] = 0
    board = Board.from_matrix(matrix)

    assert solve_batch(board, (Shape(((0, 0), (0, 1))),), beam_width=100) is None


def test_plan_is_deterministic_and_uses_each_piece_once() -> None:
    board = Board.from_matrix(
        [
            [1, 0, 0, 0, 0, 0, 0, 0],
            [0, 0, 0, 0, 0, 0, 0, 0],
            [0, 0, 1, 1, 0, 0, 0, 0],
            [0, 0, 0, 0, 0, 0, 0, 0],
            [0, 0, 0, 0, 1, 0, 0, 0],
            [0, 0, 0, 0, 0, 0, 0, 0],
            [0, 0, 0, 0, 0, 0, 0, 0],
            [0, 0, 0, 0, 0, 0, 0, 0],
        ]
    )
    pieces = (SHAPES[4], SHAPES[5], SHAPES[1])

    first = solve_batch(board, pieces, beam_width=200)
    second = solve_batch(board, pieces, beam_width=200)

    assert first is not None and second is not None
    assert first.moves == second.moves
    assert sorted(move.piece_index for move in first.moves) == [0, 1, 2]
    assert _simulate(board, first) == first.final_board


def test_empty_batch_returns_the_input_board() -> None:
    board = Board(1 << 9)

    result = solve_batch(board, (), beam_width=17)

    assert result is not None
    assert result.moves == ()
    assert result.final_board == board
    assert result.lines_cleared == 0
    assert result.explored_placements == 0
    assert result.beam_width == 17


def test_beam_width_must_be_positive() -> None:
    with pytest.raises(ValueError, match="at least 1"):
        solve_batch(Board(), (SHAPES[0],), beam_width=0)
    with pytest.raises(ValueError, match="at least 1"):
        solve_with_fallback(Board(), (SHAPES[0],), beam_width=10, deep_beam_width=0)


def test_wider_fallback_retries_a_missing_narrow_result(monkeypatch: pytest.MonkeyPatch) -> None:
    board = Board()
    pieces = (SHAPES[0],)
    sentinel = SearchResult((), board, 0.0, 0, 0, 0.0, 0, 40)
    calls: list[int] = []

    def fake_solve(current: Board, current_pieces: tuple[Shape, ...], beam_width: int) -> SearchResult:
        assert current == board
        assert current_pieces == pieces
        calls.append(beam_width)
        return None if beam_width == 10 else sentinel

    monkeypatch.setattr("blockpuzzle_bot.solver.solve_batch", fake_solve)
    result = solve_with_fallback(board, pieces, beam_width=10, deep_beam_width=40)

    assert result is sentinel
    assert calls == [10, 40]


def test_fallback_retries_when_the_first_plan_is_risky(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    board = Board()
    pieces = (SHAPES[0],)
    risky = SearchResult((), board, 0.0, 0, 1, 0.0, 3, 10)
    safer = SearchResult((), board, 0.0, 0, 1, 0.0, 0, 40)
    calls: list[int] = []

    def fake_solve(
        current: Board,
        current_pieces: tuple[Shape, ...],
        beam_width: int,
    ) -> SearchResult:
        calls.append(beam_width)
        return risky if beam_width == 10 else safer

    monkeypatch.setattr("blockpuzzle_bot.solver.solve_batch", fake_solve)

    assert solve_with_fallback(board, pieces, 10, 40) is safer
    assert calls == [10, 40]


def test_narrow_and_wide_search_agree_on_small_exact_cases() -> None:
    rng = random.Random(1234)
    for _case in range(12):
        bits = 0
        for cell in rng.sample(range(64), rng.randrange(0, 12)):
            bits |= 1 << cell
        board = Board(bits)
        pieces = tuple(rng.choice(SHAPES) for _ in range(2))
        expected = _reference_solution_exists(board, pieces)
        result = solve_batch(board, pieces, beam_width=2_000)
        assert (result is not None) is expected
        if result is not None:
            assert _simulate(board, result) == result.final_board


def test_bitboard_components_match_reference() -> None:
    rng = random.Random(42)
    for _ in range(100):
        bits = rng.getrandbits(64)
        empty = {(row, col) for row in range(8) for col in range(8) if not bits & (1 << (row * 8 + col))}
        sizes = []
        while empty:
            stack = [empty.pop()]
            size = 0
            while stack:
                row, col = stack.pop()
                size += 1
                for cell in (
                    (row - 1, col),
                    (row + 1, col),
                    (row, col - 1),
                    (row, col + 1),
                ):
                    if cell in empty:
                        empty.remove(cell)
                        stack.append(cell)
            sizes.append(size)
        expected = (len(sizes), max(sizes, default=0), sum(size == 1 for size in sizes))
        assert _empty_components(bits) == expected


def test_bit_transitions_match_reference() -> None:
    for line in range(256):
        values = [1, *((line >> index) & 1 for index in range(8)), 1]
        expected = sum(left != right for left, right in pairwise(values))
        assert _line_transitions(line) == expected


def test_fast_column_transpose() -> None:
    rng = random.Random(7)
    for _ in range(100):
        bits = rng.getrandbits(64)
        expected = tuple(sum(((bits >> (row * 8 + col)) & 1) << row for row in range(8)) for col in range(8))
        assert _column_bytes(bits) == expected


def test_full_board_blocks_all_probe_shapes() -> None:
    _, blocked = future_flexibility((1 << 64) - 1)
    assert blocked == len(PROBE_SHAPES)
