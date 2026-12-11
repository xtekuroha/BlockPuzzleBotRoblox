"""Diagnostic rendering for screenshots and the developer control panel."""

from __future__ import annotations

from pathlib import Path
from typing import TYPE_CHECKING

from PIL import Image, ImageDraw

from .model import BOARD_SIZE
from .vision import Scene

if TYPE_CHECKING:
    from .solver import SearchResult


def render_overlay(
    image: Image.Image,
    scene: Scene,
    result: SearchResult | None = None,
    cursor_lift_cells: float = 1.40,
) -> Image.Image:
    """Render what the detector and planner believe about a frame."""
    output = image.copy().convert("RGBA")
    layer = Image.new("RGBA", output.size, (0, 0, 0, 0))
    draw = ImageDraw.Draw(layer)
    rect = scene.board_rect
    draw.rectangle((rect.left, rect.top, rect.right, rect.bottom), outline=(0, 245, 255, 255), width=4)
    cell_w, cell_h = rect.width / BOARD_SIZE, rect.height / BOARD_SIZE

    for row, values in enumerate(scene.board.to_matrix()):
        for col, occupied in enumerate(values):
            if not occupied:
                continue
            draw.rectangle(
                (
                    rect.left + col * cell_w + 4,
                    rect.top + row * cell_h + 4,
                    rect.left + (col + 1) * cell_w - 4,
                    rect.top + (row + 1) * cell_h - 4,
                ),
                fill=(20, 255, 125, 62),
                outline=(20, 255, 125, 210),
                width=2,
            )

    for index in range(1, BOARD_SIZE):
        x = rect.left + index * cell_w
        y = rect.top + index * cell_h
        draw.line((x, rect.top, x, rect.bottom), fill=(0, 245, 255, 185), width=1)
        draw.line((rect.left, y, rect.right, y), fill=(0, 245, 255, 185), width=1)

    for piece in scene.pieces:
        bounds = piece.bounds
        draw.rectangle(
            (bounds.left, bounds.top, bounds.right, bounds.bottom), outline=(255, 235, 0, 255), width=3
        )
        label = f"S{piece.slot + 1} {piece.shape.compact()} {piece.confidence:.2f}"
        text_y = max(0, bounds.top - 18)
        text_bbox = draw.textbbox((0, 0), label)
        text_width = text_bbox[2] - text_bbox[0]
        text_height = text_bbox[3] - text_bbox[1]
        label_left = max(0, bounds.left - 2)
        draw.rectangle(
            (
                label_left,
                text_y - 1,
                label_left + text_width + 10,
                text_y + text_height + 3,
            ),
            fill=(10, 16, 38, 220),
        )
        draw.text((label_left + 4, text_y), label, fill=(255, 245, 40, 255))

    if result is not None:
        _draw_plan(draw, scene, result, cell_w, cell_h, cursor_lift_cells)

    status = f"BOARD {scene.board_confidence:.2f} | CELLS {scene.board.occupied} | PIECES {len(scene.pieces)}"
    status_y = max(0, rect.top - 27)
    draw.rounded_rectangle(
        (rect.left, status_y, rect.left + 260, status_y + 22), radius=5, fill=(8, 14, 35, 225)
    )
    draw.text((rect.left + 7, status_y + 4), status, fill=(100, 255, 235, 255))
    return Image.alpha_composite(output, layer).convert("RGB")


def _draw_plan(
    draw,
    scene: Scene,
    result: SearchResult,
    cell_w: float,
    cell_h: float,
    cursor_lift_cells: float,
) -> None:
    rect = scene.board_rect
    colors = ((255, 94, 94, 150), (255, 190, 30, 150), (170, 80, 255, 150))
    unit = min(cell_w, cell_h)
    inset = max(1.0, min(7.0, unit * 0.10))
    outline_width = max(1, round(unit * 0.055))
    for step, move in enumerate(result.moves, 1):
        color = colors[(step - 1) % len(colors)]
        for dr, dc in move.shape.cells:
            left = rect.left + (move.col + dc) * cell_w + inset
            top = rect.top + (move.row + dr) * cell_h + inset
            right = rect.left + (move.col + dc + 1) * cell_w - inset
            bottom = rect.top + (move.row + dr + 1) * cell_h - inset
            if right <= left or bottom <= top:
                continue
            draw.rectangle(
                (left, top, right, bottom),
                fill=color,
                outline=(*color[:3], 255),
                width=outline_width,
            )
        piece = scene.pieces[move.piece_index]
        source_x, source_y = piece.source_point()
        shape_center_x = rect.left + (move.col + move.shape.width / 2) * cell_w
        shape_center_y = rect.top + (move.row + move.shape.height / 2) * cell_h
        cursor_x = shape_center_x
        cursor_y = shape_center_y + cursor_lift_cells * cell_h
        draw.line((source_x, source_y, cursor_x, cursor_y), fill=(*color[:3], 230), width=3)
        radius = max(3, round(unit * 0.16))
        draw.ellipse(
            (
                shape_center_x - radius,
                shape_center_y - radius,
                shape_center_x + radius,
                shape_center_y + radius,
            ),
            fill=(*color[:3], 245),
        )
        text_offset_y = max(3, round(unit * 0.10))
        draw.text((shape_center_x - 3, shape_center_y - text_offset_y), str(step), fill=(255, 255, 255, 255))
        cursor_size = max(3, round(unit * 0.20))
        draw.rectangle(
            (cursor_x - cursor_size, cursor_y - cursor_size, cursor_x + cursor_size, cursor_y + cursor_size),
            outline=(255, 45, 45, 255),
            width=4,
        )


def annotate(
    image: Image.Image,
    scene: Scene,
    path: str | Path,
    result: SearchResult | None = None,
    cursor_lift_cells: float = 1.40,
) -> None:
    render_overlay(image, scene, result, cursor_lift_cells).save(path)
