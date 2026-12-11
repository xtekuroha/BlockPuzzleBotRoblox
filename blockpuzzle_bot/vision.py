"""Board and piece recognition for a single Block Puzzle frame."""

from __future__ import annotations

from collections import deque
from collections.abc import Iterable
from dataclasses import dataclass
from math import isfinite

import numpy as np
from PIL import Image

from .model import BOARD_SIZE, Board, Shape

VISIBLE_PIECE_SLOTS = 3
DEFAULT_CONFIDENCE_THRESHOLD = 0.22


class VisionError(RuntimeError):
    """Raised when a frame cannot be interpreted as a valid puzzle scene."""


@dataclass(frozen=True, slots=True)
class Rect:
    left: int
    top: int
    right: int
    bottom: int

    @property
    def width(self) -> int:
        return self.right - self.left

    @property
    def height(self) -> int:
        return self.bottom - self.top

    @property
    def center(self) -> tuple[float, float]:
        return ((self.left + self.right) / 2, (self.top + self.bottom) / 2)


@dataclass(frozen=True, slots=True)
class DetectedPiece:
    slot: int
    shape: Shape
    bounds: Rect
    anchor: tuple[int, int]
    confidence: float

    def source_point(self) -> tuple[int, int]:
        row, col = self.anchor
        x = self.bounds.left + (col + 0.5) * self.bounds.width / self.shape.width
        y = self.bounds.top + (row + 0.5) * self.bounds.height / self.shape.height
        return round(x), round(y)


@dataclass(frozen=True, slots=True)
class Scene:
    board: Board
    board_rect: Rect
    pieces: tuple[DetectedPiece, ...]
    board_confidence: float


def _rgb_array(image: Image.Image) -> np.ndarray:
    if image.width <= 0 or image.height <= 0:
        raise VisionError("screenshot has no pixels")
    return np.asarray(image.convert("RGB"), dtype=np.float32)


def _validate_board_rect(rgb: np.ndarray, rect: Rect) -> None:
    height, width = rgb.shape[:2]
    if rect.width < 32 or rect.height < 32:
        raise VisionError("board rectangle is too small to read")
    if abs(rect.width / rect.height - 1.0) > 0.20:
        raise VisionError("board rectangle is not approximately square")
    if rect.left < 0 or rect.top < 0 or rect.right > width or rect.bottom > height:
        raise VisionError("board rectangle falls outside the screenshot")


def _components(mask: np.ndarray) -> list[tuple[int, int, int, int, int]]:
    height, width = mask.shape
    seen = np.zeros_like(mask, dtype=bool)
    result: list[tuple[int, int, int, int, int]] = []
    for start_y, start_x in zip(*np.nonzero(mask & ~seen), strict=True):
        if seen[start_y, start_x]:
            continue
        queue = deque([(int(start_y), int(start_x))])
        seen[start_y, start_x] = True
        min_x = max_x = int(start_x)
        min_y = max_y = int(start_y)
        area = 0
        while queue:
            y, x = queue.popleft()
            area += 1
            min_x = min(min_x, x)
            max_x = max(max_x, x)
            min_y = min(min_y, y)
            max_y = max(max_y, y)
            for ny, nx in ((y - 1, x), (y + 1, x), (y, x - 1), (y, x + 1)):
                if 0 <= ny < height and 0 <= nx < width and mask[ny, nx] and not seen[ny, nx]:
                    seen[ny, nx] = True
                    queue.append((ny, nx))
        result.append((min_x, min_y, max_x + 1, max_y + 1, area))
    return result


def _locate_board_array(rgb: np.ndarray) -> tuple[Rect, float]:
    height, width = rgb.shape[:2]
    if min(width, height) < 160:
        raise VisionError("screenshot is too small to contain an 8x8 board")

    step = max(2, round(min(width, height) / 420))
    sample = rgb[::step, ::step]
    mask = (
        (sample.max(axis=2) < 172)
        & (sample[:, :, 2] > sample[:, :, 0] + 18)
        & (sample[:, :, 2] > sample[:, :, 1] + 12)
    )
    candidates: list[tuple[float, Rect, float]] = []
    minimum_side = min(width, height) * 0.34
    for left, top, right, bottom, area in _components(mask):
        candidate_width = (right - left) * step
        candidate_height = (bottom - top) * step
        if candidate_width < minimum_side or candidate_height < minimum_side:
            continue
        ratio = candidate_width / max(candidate_height, 1)
        if not 0.80 <= ratio <= 1.20:
            continue
        density = area / ((right - left) * (bottom - top))
        squareness = 1.0 - abs(1.0 - ratio)
        rect = Rect(
            left * step,
            top * step,
            min(right * step, width),
            min(bottom * step, height),
        )
        center_x, center_y = rect.center
        center_penalty = abs(center_x - width / 2) / width + abs(center_y - height * 0.46) / height
        score = candidate_width * candidate_height * density * squareness * max(0.2, 1.0 - center_penalty)
        confidence = min(1.0, density / 0.45) * squareness
        candidates.append((score, rect, confidence))

    if not candidates:
        raise VisionError("8x8 board not found; open Classic mode and make the board visible")

    _, coarse, confidence = max(candidates, key=lambda item: item[0])
    side = round((coarse.width + coarse.height) / 2)
    center_x, center_y = coarse.center
    rect = Rect(
        round(center_x - side / 2),
        round(center_y - side / 2),
        round(center_x + side / 2),
        round(center_y + side / 2),
    )
    if rect.left < 0 or rect.top < 0 or rect.right > width or rect.bottom > height:
        raise VisionError("detected board is clipped by the screenshot edge")
    return rect, confidence


def _board_border_confidence(rgb: np.ndarray, rect: Rect) -> float:
    """Measure whether the supplied rectangle is framed like the game board."""
    band = max(2, round(min(rect.width, rect.height) * 0.008))
    inset = max(8, round(min(rect.width, rect.height) * 0.06))
    top = rect.top + band
    bottom = rect.bottom - band
    left = rect.left + band
    right = rect.right - band
    if bottom <= top or right <= left:
        return 0.0
    edge = np.concatenate(
        (
            rgb[rect.top : top, left:right].reshape(-1, 3),
            rgb[bottom : rect.bottom, left:right].reshape(-1, 3),
            rgb[top:bottom, rect.left : left].reshape(-1, 3),
            rgb[top:bottom, right : rect.right].reshape(-1, 3),
        )
    )
    interior = rgb[top + inset : bottom - inset, left + inset : right - inset]
    if interior.size == 0:
        return 0.0
    contrast = float(np.abs(edge.mean(axis=0) - interior.mean(axis=(0, 1))).mean())
    return min(1.0, max(0.0, (contrast - 4.0) / 20.0))


def _read_board_array(rgb: np.ndarray, rect: Rect) -> tuple[Board, float]:
    _validate_board_rect(rgb, rect)
    image_height, image_width = rgb.shape[:2]
    cell_w = rect.width / BOARD_SIZE
    cell_h = rect.height / BOARD_SIZE
    scores: list[float] = []
    matrix: list[list[bool]] = []
    for row in range(BOARD_SIZE):
        values: list[bool] = []
        for col in range(BOARD_SIZE):
            x0 = round(rect.left + (col + 0.32) * cell_w)
            x1 = round(rect.left + (col + 0.68) * cell_w)
            y0 = round(rect.top + (row + 0.32) * cell_h)
            y1 = round(rect.top + (row + 0.68) * cell_h)
            if x0 < 0 or y0 < 0 or x1 > image_width or y1 > image_height or x1 <= x0 or y1 <= y0:
                raise VisionError("board cell sample falls outside the screenshot")
            patch = rgb[y0:y1, x0:x1]
            score = float(np.median(patch, axis=(0, 1)).max())
            scores.append(score)
            values.append(score >= 125.0)
        matrix.append(values)
    margins = [abs(score - 125.0) for score in scores]
    threshold_confidence = min(1.0, float(np.percentile(margins, 20)) / 35.0)
    confidence = min(threshold_confidence, _board_border_confidence(rgb, rect))
    return Board.from_matrix(matrix), confidence


def _piece_from_slot_array(rgb: np.ndarray, board_rect: Rect, slot: int) -> DetectedPiece | None:
    image_height, image_width = rgb.shape[:2]
    cell = (board_rect.width + board_rect.height) / (2 * BOARD_SIZE)
    center_x = board_rect.left + board_rect.width * (0.10 + slot * 0.40)
    center_y = board_rect.bottom + cell * 1.50
    half = cell * 0.76
    crop_rect = Rect(
        round(center_x - half),
        round(center_y - half),
        round(center_x + half),
        round(center_y + half),
    )
    if (
        crop_rect.width <= 0
        or crop_rect.height <= 0
        or crop_rect.left < 0
        or crop_rect.top < 0
        or crop_rect.right > image_width
        or crop_rect.bottom > image_height
    ):
        return None
    crop = rgb[crop_rect.top : crop_rect.bottom, crop_rect.left : crop_rect.right]
    h, w, _ = crop.shape
    border = max(4, round(min(h, w) * 0.10))
    border_pixels = np.concatenate(
        (
            crop[:border].reshape(-1, 3),
            crop[-border:].reshape(-1, 3),
            crop[:, :border].reshape(-1, 3),
            crop[:, -border:].reshape(-1, 3),
        )
    )
    background = np.median(border_pixels, axis=0)
    distance = np.linalg.norm(crop - background, axis=2)
    mask = distance > 34.0

    xs = np.flatnonzero(mask.sum(axis=0) >= max(3, round(h * 0.035)))
    ys = np.flatnonzero(mask.sum(axis=1) >= max(3, round(w * 0.035)))
    if len(xs) == 0 or len(ys) == 0:
        return None
    left, right = int(xs[0]), int(xs[-1] + 1)
    top, bottom = int(ys[0]), int(ys[-1] + 1)
    bbox_w, bbox_h = right - left, bottom - top

    component_shape, component_confidence = _shape_from_color_components(
        crop[top:bottom, left:right],
        distance[top:bottom, left:right],
    )
    preview_pitch = cell * 0.285
    cols = max(1, min(5, round(bbox_w / preview_pitch)))
    rows = max(1, min(5, round(bbox_h / preview_pitch)))
    if cols * rows > 25 or bbox_w < preview_pitch * 0.55 or bbox_h < preview_pitch * 0.55:
        return None

    occupied, cell_scores = _shape_from_grid(distance, left, top, bbox_w, bbox_h, rows, cols)
    if not occupied:
        return None
    shape = component_shape or Shape(tuple(occupied))
    margins = [abs(score - 0.28) for score in cell_scores]
    confidence = component_confidence if component_shape is not None else min(1.0, min(margins) / 0.24)
    bounds = Rect(
        crop_rect.left + left,
        crop_rect.top + top,
        crop_rect.left + right,
        crop_rect.top + bottom,
    )
    center = ((shape.height - 1) / 2, (shape.width - 1) / 2)
    anchor = min(
        shape.cells,
        key=lambda rc: (rc[0] - center[0]) ** 2 + (rc[1] - center[1]) ** 2,
    )
    return DetectedPiece(slot, shape, bounds, anchor, confidence)


def _shape_from_color_components(
    region: np.ndarray,
    region_distance: np.ndarray,
) -> tuple[Shape | None, float]:
    saturation = region.max(axis=2) - region.min(axis=2)
    valid_body = (region_distance > 27.0) & (saturation > 35.0)
    if int(valid_body.sum()) < 20:
        return None, 0.0
    raw_pixels = region[valid_body]
    quantized = (raw_pixels // 24).astype(np.int16)
    colors, counts = np.unique(quantized, axis=0, return_counts=True)
    dominant = colors[int(np.argmax(counts))]
    dominant_pixels = raw_pixels[np.all(quantized == dominant, axis=1)]
    body_color = np.median(dominant_pixels, axis=0)
    body_mask = (np.linalg.norm(region - body_color, axis=2) < 48.0) & (saturation > 30.0)
    raw_components = _components(body_mask)
    if not raw_components:
        return None, 0.0
    largest_area = max(item[4] for item in raw_components)
    cells = [
        item
        for item in raw_components
        if item[4] >= max(18, largest_area * 0.32)
        and item[2] - item[0] >= 4
        and item[3] - item[1] >= 4
        and 0.48 <= (item[2] - item[0]) / (item[3] - item[1]) <= 2.1
    ]
    if not 1 <= len(cells) <= 9:
        return None, 0.0
    median_size = float(np.median([(x1 - x0 + y1 - y0) / 2 for x0, y0, x1, y1, _ in cells]))
    x_groups = _cluster(sorted((x0 + x1) / 2 for x0, _, x1, _, _ in cells), median_size)
    y_groups = _cluster(sorted((y0 + y1) / 2 for _, y0, _, y1, _ in cells), median_size)
    if not 1 <= len(x_groups) <= 5 or not 1 <= len(y_groups) <= 5:
        return None, 0.0
    shape_cells = []
    for x0, y0, x1, y1, _ in cells:
        center_x = (x0 + x1) / 2
        center_y = (y0 + y1) / 2
        col = min(range(len(x_groups)), key=lambda index: abs(x_groups[index] - center_x))
        row = min(range(len(y_groups)), key=lambda index: abs(y_groups[index] - center_y))
        shape_cells.append((row, col))
    if len(set(shape_cells)) != len(cells):
        return None, 0.0
    try:
        shape = Shape(tuple(shape_cells))
    except ValueError:
        return None, 0.0
    return shape, min(1.0, 0.55 + len(shape_cells) * 0.09)


def _cluster(values: Iterable[float], median_size: float) -> list[float]:
    groups: list[list[float]] = []
    for value in values:
        if not groups or value - float(np.mean(groups[-1])) > median_size * 0.55:
            groups.append([value])
        else:
            groups[-1].append(value)
    return [float(np.mean(group)) for group in groups]


def _shape_from_grid(
    distance: np.ndarray,
    left: int,
    top: int,
    bbox_w: int,
    bbox_h: int,
    rows: int,
    cols: int,
) -> tuple[list[tuple[int, int]], list[float]]:
    occupied: list[tuple[int, int]] = []
    scores: list[float] = []
    for row in range(rows):
        for col in range(cols):
            logical_left = left + col * bbox_w / cols
            logical_right = left + (col + 1) * bbox_w / cols
            logical_top = top + row * bbox_h / rows
            logical_bottom = top + (row + 1) * bbox_h / rows
            x0 = round(logical_left * 0.70 + logical_right * 0.30)
            x1 = round(logical_left * 0.30 + logical_right * 0.70)
            y0 = round(logical_top * 0.70 + logical_bottom * 0.30)
            y1 = round(logical_top * 0.30 + logical_bottom * 0.70)
            score = float(np.mean(distance[y0:y1, x0:x1] > 27.0))
            scores.append(score)
            if score > 0.28:
                occupied.append((row, col))
    return occupied, scores


def locate_board(image: Image.Image) -> tuple[Rect, float]:
    """Locate the square game board in a screenshot."""
    return _locate_board_array(_rgb_array(image))


def read_board(image: Image.Image, rect: Rect) -> tuple[Board, float]:
    """Read the 8x8 occupancy grid inside a known board rectangle."""
    return _read_board_array(_rgb_array(image), rect)


def detect_pieces(image: Image.Image, board_rect: Rect) -> tuple[DetectedPiece, ...]:
    """Detect the visible pieces in the three tray slots below the board."""
    rgb = _rgb_array(image)
    _validate_board_rect(rgb, board_rect)
    return tuple(
        piece
        for slot in range(VISIBLE_PIECE_SLOTS)
        if (piece := _piece_from_slot_array(rgb, board_rect, slot)) is not None
    )


def analyze_image(image: Image.Image, board_rect: Rect | None = None) -> Scene:
    """Run board location, occupancy detection and piece detection on one frame."""
    rgb = _rgb_array(image)
    if board_rect is None:
        located_rect, locate_confidence = _locate_board_array(rgb)
    else:
        located_rect, locate_confidence = board_rect, 1.0
    board, read_confidence = _read_board_array(rgb, located_rect)
    pieces = tuple(
        piece
        for slot in range(VISIBLE_PIECE_SLOTS)
        if (piece := _piece_from_slot_array(rgb, located_rect, slot)) is not None
    )
    return Scene(board, located_rect, pieces, min(locate_confidence, read_confidence))


def scene_problem(
    scene: Scene,
    board_confidence_threshold: float = DEFAULT_CONFIDENCE_THRESHOLD,
    piece_confidence_threshold: float = DEFAULT_CONFIDENCE_THRESHOLD,
) -> str | None:
    """Return a concise reason when a scene is not safe to use, otherwise ``None``."""
    if not 0.0 <= board_confidence_threshold <= 1.0:
        raise ValueError("board confidence threshold must be between 0 and 1")
    if not 0.0 <= piece_confidence_threshold <= 1.0:
        raise ValueError("piece confidence threshold must be between 0 and 1")
    if not isfinite(scene.board_confidence) or not 0.0 <= scene.board_confidence <= 1.0:
        return f"board detection score is invalid ({scene.board_confidence!r})"
    if scene.board_confidence < board_confidence_threshold:
        return f"board detection score is too low ({scene.board_confidence:.2f})"
    if not 1 <= len(scene.pieces) <= VISIBLE_PIECE_SLOTS:
        return f"expected 1 to {VISIBLE_PIECE_SLOTS} visible pieces, found {len(scene.pieces)}"
    slots = [piece.slot for piece in scene.pieces]
    if len(set(slots)) != len(slots) or any(not 0 <= slot < VISIBLE_PIECE_SLOTS for slot in slots):
        return f"piece slots are invalid ({slots})"
    invalid = [
        piece
        for piece in scene.pieces
        if not isfinite(piece.confidence) or not 0.0 <= piece.confidence <= 1.0
    ]
    if invalid:
        scores = ", ".join(f"slot {piece.slot + 1}: {piece.confidence!r}" for piece in invalid)
        return f"piece detection score is invalid ({scores})"
    low_confident = [piece for piece in scene.pieces if piece.confidence < piece_confidence_threshold]
    if low_confident:
        scores = ", ".join(f"slot {piece.slot + 1}: {piece.confidence:.2f}" for piece in low_confident)
        return f"piece detection score is too low ({scores})"
    return None
