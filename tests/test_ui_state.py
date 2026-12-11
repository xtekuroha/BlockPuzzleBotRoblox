from __future__ import annotations

import os
from dataclasses import replace
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PIL import Image

pytest.importorskip("PyQt6")
from PyQt6.QtCore import QSettings
from PyQt6.QtWidgets import QApplication

from blockpuzzle_bot.gui import MainWindow
from blockpuzzle_bot.model import Board, Move, Shape
from blockpuzzle_bot.overlay import OverlayWindow
from blockpuzzle_bot.solver import SearchResult
from blockpuzzle_bot.ui_workers import FrameData
from blockpuzzle_bot.vision import DetectedPiece, Rect, Scene


class _QuietMainWindow(MainWindow):
    def request_analysis(self) -> None:
        pass


class _QuietOverlay(OverlayWindow):
    def request_analysis(self) -> None:
        pass


@pytest.fixture(autouse=True)
def isolate_overlay_position(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    settings = QSettings(str(tmp_path / "overlay.ini"), QSettings.Format.IniFormat)
    monkeypatch.setattr("blockpuzzle_bot.overlay.QSettings", lambda *_args: settings)


@pytest.fixture(scope="module")
def qt_app() -> QApplication:
    return QApplication.instance() or QApplication([])


@pytest.fixture()
def frame_and_result() -> tuple[FrameData, SearchResult]:
    shape = Shape(((0, 0), (0, 1)))
    board = Board()
    placement = board.place(shape, 0, 0)
    piece = DetectedPiece(0, shape, Rect(10, 10, 60, 40), (0, 0), 1.0)
    scene = Scene(board, Rect(0, 0, 80, 80), (piece,), 1.0)
    frame = FrameData(
        Image.new("RGB", (120, 120), (20, 30, 60)),
        (0, 0),
        scene,
        1.0,
        2.0,
        "test fixture",
    )
    result = SearchResult(
        moves=(Move(0, 0, 0, shape),),
        final_board=placement.board,
        score=0.0,
        lines_cleared=0,
        explored_placements=1,
        elapsed_ms=1.0,
        blocked_future_shapes=0,
        beam_width=100,
    )
    return frame, result


def test_main_window_gates_actions_and_clears_failed_plan(
    qt_app: QApplication,
    frame_and_result: tuple[FrameData, SearchResult],
) -> None:
    frame, result = frame_and_result
    window = _QuietMainWindow()
    window.timer.stop()
    window._show_capture(frame)
    window._show_plan(frame, result)

    assert not window.play_once.isEnabled()
    window.mouse_permission.setChecked(True)
    assert window.play_once.isEnabled()

    window._analysis_failed("capture disappeared")

    assert window.last_result is None
    assert not window.play_once.isEnabled()
    assert "План очищен" in window.plan_text.toPlainText()
    window.close()


def test_hud_clears_plan_and_actions_after_failure(
    qt_app: QApplication,
    frame_and_result: tuple[FrameData, SearchResult],
) -> None:
    frame, result = frame_and_result
    window = _QuietOverlay()
    window.analysis_timer.stop()
    window.hotkey_timer.stop()
    window._captured(frame)
    window._planned(frame, result)

    assert not window.once_button.isEnabled()
    window.arm.setChecked(True)
    assert window.once_button.isEnabled()

    window._failed("board disappeared")

    assert window.last_result is None
    assert window.plan_key is None
    assert not window.once_button.isEnabled()
    window.close()


@pytest.mark.parametrize("compact", [True, False], ids=["hud", "panel"])
def test_inspecting_a_later_move_replays_line_clears_and_survives_refresh(
    qt_app: QApplication, frame_and_result: tuple[FrameData, SearchResult], compact: bool
) -> None:
    frame, result = frame_and_result
    piece = frame.scene.pieces[0]
    scene = replace(frame.scene, board=Board(0b11111100), pieces=(piece, replace(piece, slot=2)))
    frame = replace(frame, scene=scene)
    result = replace(result, moves=(Move(0, 0, 0, piece.shape), Move(1, 0, 0, piece.shape)), lines_cleared=1)
    if compact:
        window = _QuietOverlay()
        window.hotkey_timer.stop()
        window.analysis_timer.stop()
        show_plan = window._planned
    else:
        window = _QuietMainWindow()
        window.timer.stop()
        show_plan = window._show_plan
    show_plan(frame, result)
    assert window.board.outcome.cleared_rows == (0,)
    if not compact:
        window.markup.click()
        assert window.canvas.currentWidget() is window.preview
        assert not window.preview.pixmap.isNull()
    window.moves.rows[1].click()
    assert window.board.step == 1
    assert window.board.position == Board()
    assert window.board.outcome.board == result.final_board
    if not compact:
        assert window.canvas.currentWidget() is window.board
    show_plan(frame, result)
    assert window.moves.rows[1].isChecked() and window.board.step == 1
    show_plan(frame, None)
    assert window.moves.isHidden() and window.board.target == 0
    show_plan(frame, result)
    assert window.moves.rows[0].isChecked() and window.board.step == 0
    window.close()
