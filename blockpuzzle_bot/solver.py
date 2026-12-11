from __future__ import annotations

from dataclasses import dataclass
from functools import cache, lru_cache
from heapq import nlargest
from math import log1p
from time import perf_counter

from .model import BOARD_SIZE, Board, Move, Shape

ROW_MASKS = tuple(0xFF << (row * BOARD_SIZE) for row in range(BOARD_SIZE))
COL_MASKS = tuple(
    sum(1 << (row * BOARD_SIZE + col) for row in range(BOARD_SIZE)) for col in range(BOARD_SIZE)
)
FULL_BOARD_MASK = (1 << (BOARD_SIZE * BOARD_SIZE)) - 1
LEFT_COL_MASK = COL_MASKS[0]
RIGHT_COL_MASK = COL_MASKS[-1]
ROW_TO_COLUMNS = tuple(
    sum(((value >> col) & 1) << (col * BOARD_SIZE) for col in range(BOARD_SIZE)) for value in range(256)
)
DEFAULT_BEAM_WIDTH = 1000
DEEP_BEAM_WIDTH = 4000


@dataclass(frozen=True, slots=True)
class SearchResult:
    moves: tuple[Move, ...]
    final_board: Board
    score: float
    lines_cleared: int
    explored_placements: int
    elapsed_ms: float
    blocked_future_shapes: int
    beam_width: int


@dataclass(frozen=True, slots=True)
class _State:
    bits: int
    remaining: tuple[int, ...]
    moves: tuple[Move, ...]
    lines: int


def _shape(pattern: str) -> Shape:
    rows = pattern.split("/")
    return Shape(
        tuple((row, col) for row, line in enumerate(rows) for col, value in enumerate(line) if value == "#")
    )


# Weighted probe pieces estimate how much freedom remains for future batches.
PROBE_SHAPES: tuple[tuple[Shape, float], ...] = tuple(
    (_shape(pattern), weight)
    for pattern, weight in (
        ("###/###/###", 5.0),
        ("###/###", 3.2),
        ("##/##/##", 3.2),
        ("#####", 2.8),
        ("#/#/#/#/#", 2.8),
        ("##/##", 2.2),
        ("####", 1.6),
        ("#/#/#/#", 1.6),
        ("###/#..", 1.3),
        ("###/..#", 1.3),
        ("#../###", 1.3),
        ("..#/###", 1.3),
        ("##/#./#.", 1.3),
        ("##/.#/.#", 1.3),
        ("#./#./##", 1.3),
        (".#/.#/##", 1.3),
        (".#./###", 1.1),
        ("#./##/#.", 1.1),
        ("###/.#.", 1.1),
        (".#/##/.#", 1.1),
        (".##/##.", 1.0),
        ("##./.##", 1.0),
        ("##/#.", 0.8),
        ("##/.#", 0.8),
        ("#./##", 0.8),
        (".#/##", 0.8),
        ("###", 0.6),
        ("#/#/#", 0.6),
    )
)


@cache
def _placement_options(cells: tuple[tuple[int, int], ...]) -> tuple[tuple[int, int, int], ...]:
    shape = Shape(cells)
    return tuple(
        (row, col, shape.mask_at(row, col))
        for row in range(BOARD_SIZE - shape.height + 1)
        for col in range(BOARD_SIZE - shape.width + 1)
    )


def _place_bits(bits: int, mask: int) -> tuple[int, int]:
    placed = bits | mask
    clear_mask = 0
    lines = 0
    for line_mask in ROW_MASKS:
        if placed & line_mask == line_mask:
            clear_mask |= line_mask
            lines += 1
    for line_mask in COL_MASKS:
        if placed & line_mask == line_mask:
            clear_mask |= line_mask
            lines += 1
    return placed & ~clear_mask, lines


def _empty_components(bits: int) -> tuple[int, int, int]:
    unseen = (~bits) & FULL_BOARD_MASK
    components = 0
    largest = 0
    isolated = 0
    while unseen:
        components += 1
        component = unseen & -unseen
        frontier = component
        while frontier:
            neighbours = (
                (frontier << BOARD_SIZE)
                | (frontier >> BOARD_SIZE)
                | ((frontier & ~RIGHT_COL_MASK) << 1)
                | ((frontier & ~LEFT_COL_MASK) >> 1)
            ) & FULL_BOARD_MASK
            frontier = neighbours & unseen & ~component
            component |= frontier
        size = component.bit_count()
        unseen &= ~component
        largest = max(largest, size)
        if size == 1:
            isolated += 1
    return components, largest, isolated


def _line_transitions(line: int) -> int:
    internal = ((line ^ (line >> 1)) & 0x7F).bit_count()
    return internal + (1 - (line & 1)) + (1 - ((line >> 7) & 1))


def _column_bytes(bits: int) -> tuple[int, ...]:
    transposed = 0
    for row in range(BOARD_SIZE):
        row_byte = (bits >> (row * BOARD_SIZE)) & 0xFF
        transposed |= ROW_TO_COLUMNS[row_byte] << row
    return tuple((transposed >> (col * BOARD_SIZE)) & 0xFF for col in range(BOARD_SIZE))


@lru_cache(maxsize=100_000)
def _quick_board_value(bits: int) -> float:
    board = Board(bits)
    components, largest, isolated = _empty_components(bits)
    row_bytes = tuple((bits >> (row * BOARD_SIZE)) & 0xFF for row in range(BOARD_SIZE))
    col_bytes = _column_bytes(bits)
    row_counts = tuple(line.bit_count() for line in row_bytes)
    col_counts = tuple(line.bit_count() for line in col_bytes)
    transitions = sum(_line_transitions(line) for line in (*row_bytes, *col_bytes))

    # Full lines are rewarded; cavities, isolated cells and ragged edges are penalized.
    concentration = sum(count * count for count in (*row_counts, *col_counts))
    return (
        board.empty * 7.0
        + largest * 1.2
        - max(0, components - 1) * 18.0
        - isolated * 32.0
        - transitions * 2.2
        + concentration * 0.55
    )


@lru_cache(maxsize=100_000)
def future_flexibility(bits: int) -> tuple[float, int]:
    future_fit = 0.0
    blocked = 0
    for shape, weight in PROBE_SHAPES:
        count = sum(1 for _, _, mask in _placement_options(shape.cells) if not bits & mask)
        future_fit += weight * log1p(count)
        if count == 0:
            blocked += 1
            future_fit -= weight * 2.0
    return future_fit, blocked


@lru_cache(maxsize=100_000)
def evaluate_board(bits: int) -> float:
    future_fit, _ = future_flexibility(bits)
    return _quick_board_value(bits) + future_fit * 7.0


def _partial_priority(state: _State) -> float:
    # Immediate clears lead; the cheap board shape keeps strategic partial states alive.
    return state.lines * 320.0 + _quick_board_value(state.bits)


def solve_batch(
    board: Board,
    pieces: tuple[Shape, ...],
    beam_width: int = DEFAULT_BEAM_WIDTH,
) -> SearchResult | None:
    """Find an ordering that places every visible piece.

    The search enumerates legal placements and piece orders, deduplicates states with
    the same board and remaining shape multiset, and applies a deterministic beam at
    each depth. A larger beam explores more states. With beam pruning a returned
    ``None`` means no plan survived that beam, not a proof that the batch is impossible.
    """
    if beam_width < 1:
        raise ValueError("beam_width must be at least 1")
    if any(not isinstance(piece, Shape) for piece in pieces):
        raise TypeError("pieces must contain Shape instances")

    started = perf_counter()
    if not pieces:
        _, blocked = future_flexibility(board.bits)
        return SearchResult(
            moves=(),
            final_board=board,
            score=evaluate_board(board.bits),
            lines_cleared=0,
            explored_placements=0,
            elapsed_ms=(perf_counter() - started) * 1000,
            blocked_future_shapes=blocked,
            beam_width=beam_width,
        )

    states = [_State(board.bits, tuple(range(len(pieces))), (), 0)]
    explored = 0
    for depth in range(len(pieces)):
        next_by_key: dict[
            tuple[int, tuple[tuple[tuple[int, int], ...], ...]],
            _State,
        ] = {}
        for state in states:
            seen_shapes: set[Shape] = set()
            for piece_index in state.remaining:
                shape = pieces[piece_index]
                if shape in seen_shapes:
                    continue
                seen_shapes.add(shape)
                remaining = tuple(index for index in state.remaining if index != piece_index)
                remaining_key = tuple(sorted(pieces[index].cells for index in remaining))
                for row, col, mask in _placement_options(shape.cells):
                    if state.bits & mask:
                        continue
                    explored += 1
                    next_bits, cleared_lines = _place_bits(state.bits, mask)
                    candidate = _State(
                        next_bits,
                        remaining,
                        (*state.moves, Move(piece_index, row, col, shape)),
                        state.lines + cleared_lines,
                    )
                    key = (candidate.bits, remaining_key)
                    previous = next_by_key.get(key)
                    if previous is None or candidate.lines > previous.lines:
                        next_by_key[key] = candidate
        if not next_by_key:
            return None
        states = list(next_by_key.values())
        if depth < len(pieces) - 1 and len(states) > beam_width:
            states.sort(key=_partial_priority, reverse=True)
            states = states[:beam_width]

    # The last depth can produce more states than the beam; evaluate the strongest
    # quick-score finalists before paying for future-shape fitness.
    finalists = nlargest(
        min(beam_width, len(states)),
        states,
        key=lambda state: state.lines * 320.0 + _quick_board_value(state.bits),
    )
    best = max(
        finalists,
        key=lambda state: state.lines * 320.0 + evaluate_board(state.bits),
    )
    best_board = Board(best.bits)
    score = best.lines * 320.0 + evaluate_board(best.bits)
    _, blocked = future_flexibility(best.bits)
    return SearchResult(
        moves=best.moves,
        final_board=best_board,
        score=score,
        lines_cleared=best.lines,
        explored_placements=explored,
        elapsed_ms=(perf_counter() - started) * 1000,
        blocked_future_shapes=blocked,
        beam_width=beam_width,
    )


def solve_with_fallback(
    board: Board,
    pieces: tuple[Shape, ...],
    beam_width: int = DEFAULT_BEAM_WIDTH,
    deep_beam_width: int = DEEP_BEAM_WIDTH,
) -> SearchResult | None:
    """Solve once, then retry with a wider beam when the result is missing or risky."""
    if beam_width < 1 or deep_beam_width < 1:
        raise ValueError("beam widths must be at least 1")
    result = solve_batch(board, pieces, beam_width)
    needs_retry = result is None or board.occupied >= 32 or result.blocked_future_shapes > 0
    if needs_retry and beam_width < deep_beam_width:
        return solve_batch(board, pieces, deep_beam_width)
    return result
