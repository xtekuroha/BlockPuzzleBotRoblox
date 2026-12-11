"""Board and move inspection widgets shared by the two desktop views."""

from __future__ import annotations

from pathlib import Path

from PyQt6.QtCore import QRectF, Qt, pyqtSignal
from PyQt6.QtGui import QColor, QFont, QPainter, QPen
from PyQt6.QtSvgWidgets import QSvgWidget
from PyQt6.QtWidgets import QHBoxLayout, QLabel, QPushButton, QSizePolicy, QVBoxLayout, QWidget

from .model import BOARD_SIZE, Board, Move, PlacementResult, Shape
from .solver import SearchResult
from .vision import Scene

LOGO_PATH = str(Path(__file__).with_name("logo.svg"))


def coordinate(move: Move) -> str:
    return f"{chr(ord('A') + move.col)}{move.row + 1}"


class AppMark(QSvgWidget):
    def __init__(self) -> None:
        super().__init__(LOGO_PATH)
        self.setFixedSize(32, 32)


class MiniBoard(QWidget):
    """Show the position immediately before the selected move, including earlier clears."""

    def __init__(self, *, compact: bool = True) -> None:
        super().__init__()
        self.scene: Scene | None = None
        self.result: SearchResult | None = None
        self.step = 0
        self.position: Board | None = None
        self.outcome: PlacementResult | None = None
        self.target = 0
        self.compact = compact
        if compact:
            self.setFixedSize(148, 148)
        else:
            self.setMinimumSize(180, 180)
            self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        self.setAccessibleName("Игровое поле")

    def set_state(self, scene: Scene | None, result: SearchResult | None) -> None:
        self.scene = scene
        self.result = result
        self.set_step(self.step if result and self.step < len(result.moves) else 0)

    def set_step(self, step: int) -> None:
        self.step = step
        self.position = self.scene.board if self.scene else None
        self.target = 0
        self.outcome = None
        if self.position is not None and self.result and self.result.moves:
            for move in self.result.moves[:step]:
                self.position = self.position.place(move.shape, move.row, move.col).board
            move = self.result.moves[step]
            self.target = move.shape.mask_at(move.row, move.col)
            self.outcome = self.position.place(move.shape, move.row, move.col)
        self.update()

    def paintEvent(self, _event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        if self.position is None:
            self._draw_capture_guide(painter)
            return
        compact = self.compact
        pad = 2 if compact else 18
        gutter = 16 if compact else 26
        side = min(self.width(), self.height()) - 2 * pad - gutter
        x0 = (self.width() - side + gutter) / 2
        y0 = (self.height() - side + gutter) / 2
        cell = side / BOARD_SIZE
        font = QFont("Consolas")
        font.setPixelSize(10 if compact else 13)
        painter.setFont(font)
        painter.setPen(QColor("#a1b0ae"))
        for index in range(BOARD_SIZE):
            painter.drawText(
                QRectF(x0 + index * cell, y0 - gutter, cell, gutter),
                Qt.AlignmentFlag.AlignCenter,
                chr(ord("A") + index),
            )
            painter.drawText(
                QRectF(x0 - gutter, y0 + index * cell, gutter, cell),
                Qt.AlignmentFlag.AlignCenter,
                str(index + 1),
            )

        gap = 1 if compact else 2
        painter.setPen(Qt.PenStyle.NoPen)
        for row in range(BOARD_SIZE):
            for col in range(BOARD_SIZE):
                bit = 1 << (row * BOARD_SIZE + col)
                rect = QRectF(x0 + col * cell + gap, y0 + row * cell + gap, cell - 2 * gap, cell - 2 * gap)
                if self.target & bit:
                    color = "#6edbc0"
                elif self.position.bits & bit:
                    color = "#acbab7"
                else:
                    color = "#303938"
                painter.setBrush(QColor(color))
                painter.drawRoundedRect(rect, 1.6, 1.6)
                if self.target & bit:
                    # An inset outline also distinguishes the target without relying on hue.
                    inset = max(2, cell * 0.13)
                    painter.save()
                    painter.setBrush(Qt.BrushStyle.NoBrush)
                    painter.setPen(QPen(QColor("#286756"), 1))
                    painter.drawRect(rect.adjusted(inset, inset, -inset, -inset))
                    painter.restore()

    def _draw_capture_guide(self, painter: QPainter) -> None:
        # Show the board and all three tray slots that must fit in the capture.
        painter.translate((self.width() - 112) / 2, (self.height() - 132) / 2)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor("#34413d"))
        for row in range(BOARD_SIZE):
            for col in range(BOARD_SIZE):
                painter.drawRect(9 + col * 12, 8 + row * 12, 10, 10)
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.setPen(QPen(QColor("#586c62"), 1))
        for col in range(3):
            painter.drawRect(10 + col * 34, 109, 24, 14)
        painter.setPen(QPen(QColor("#9ebfae"), 2))
        for x, dx in ((1, 1), (111, -1)):
            for y, dy in ((1, 1), (131, -1)):
                painter.drawLine(x, y, x + dx * 10, y)
                painter.drawLine(x, y, x, y + dy * 10)


class PieceIcon(QWidget):
    def __init__(self) -> None:
        super().__init__()
        self.setFixedSize(28, 28)
        self.setObjectName("pieceIcon")
        self.shape: Shape | None = None

    def paintEvent(self, _event) -> None:
        if self.shape is None:
            return
        painter = QPainter(self)
        unit = min(7, self.width() / max(self.shape.width, self.shape.height))
        left = (self.width() - unit * self.shape.width) / 2
        top = (self.height() - unit * self.shape.height) / 2
        for row, col in self.shape.cells:
            painter.fillRect(
                QRectF(left + col * unit, top + row * unit, unit - 1, unit - 1), self.palette().windowText()
            )


class PlanRow(QPushButton):
    def __init__(self, index: int) -> None:
        super().__init__()
        self.setCheckable(True)
        self.setAutoExclusive(True)
        self.setObjectName("move")
        self.setFixedHeight(38)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        layout = QHBoxLayout(self)
        layout.setContentsMargins(8, 0, 9, 0)
        layout.setSpacing(6)
        self.number = QLabel(str(index + 1))
        self.number.setObjectName("ordinal")
        self.number.setFixedWidth(12)
        self.icon_view = PieceIcon()
        self.slot = QLabel()
        self.target = QLabel()
        self.target.setObjectName("coordinate")
        layout.addWidget(self.number)
        layout.addWidget(self.icon_view)
        layout.addWidget(self.slot, 1)
        layout.addWidget(self.target)
        for widget in (self.number, self.icon_view, self.slot, self.target):
            widget.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)

    def set_move(self, slot: int, move: Move) -> None:
        self.slot.setText(("Левая", "Средняя", "Правая")[slot])
        self.target.setText(coordinate(move))
        self.icon_view.shape = move.shape
        self.icon_view.update()
        description = (
            f"Ход {self.number.text()}. Фигура {slot + 1}, ряд {move.row + 1}, столбец {move.col + 1}"
        )
        self.setAccessibleName(description)
        self.setToolTip(f"{description}\nКоордината указывает на верхний левый угол контура фигуры.")


class MoveList(QWidget):
    selected = pyqtSignal(int)

    def __init__(self) -> None:
        super().__init__()
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(3)
        self.rows = [PlanRow(i) for i in range(3)]
        self.key: tuple[int, tuple[Move, ...]] | None = None
        for i, row in enumerate(self.rows):
            row.clicked.connect(lambda _checked, index=i: self.selected.emit(index))
            layout.addWidget(row)
        self.hide()

    def select_step(self, index: int) -> None:
        self.rows[index].setChecked(True)
        self.selected.emit(index)

    def set_plan(self, scene: Scene | None, result: SearchResult | None) -> None:
        if scene is None or result is None or not result.moves:
            self.key = None
            self.hide()
            self.selected.emit(0)
            return
        key = (scene.board.bits, result.moves)
        for index, row in enumerate(self.rows):
            row.setVisible(index < len(result.moves))
            if index < len(result.moves):
                move = result.moves[index]
                row.set_move(scene.pieces[move.piece_index].slot, move)
        if key != self.key:
            self.select_step(0)
        self.key = key
        self.show()
