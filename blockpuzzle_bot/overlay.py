from __future__ import annotations

import sys
import threading
from typing import ClassVar

from PyQt6.QtCore import QPoint, QRect, QSettings, Qt, QTimer
from PyQt6.QtGui import QIcon, QMouseEvent
from PyQt6.QtWidgets import (
    QApplication,
    QCheckBox,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLayout,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from . import enable_dpi_awareness
from .hud_widgets import LOGO_PATH, AppMark, MiniBoard, MoveList
from .solver import SearchResult
from .ui_style import HUD_STYLESHEET
from .ui_workers import AnalysisThread, FrameData, PlayThread
from .vision import Scene
from .win32_overlay import is_key_pressed, set_native_input_passthrough


class OverlayWindow(QWidget):
    HOTKEYS: ClassVar[dict[int, int]] = {
        1: 0x76,  # F7
        2: 0x77,  # F8
        3: 0x78,  # F9
        4: 0x79,  # F10
        5: 0x7B,  # F12
    }

    def __init__(self) -> None:
        super().__init__()
        self.setWindowTitle("Block Puzzle")
        self.setWindowIcon(QIcon(LOGO_PATH))
        self.setWindowFlags(
            Qt.WindowType.FramelessWindowHint | Qt.WindowType.WindowStaysOnTopHint | Qt.WindowType.Tool
        )
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)

        self.analysis_thread: AnalysisThread | None = None
        self.play_thread: PlayThread | None = None
        self.stop_event: threading.Event | None = None
        self.last_frame: FrameData | None = None
        self.last_result: SearchResult | None = None
        self.plan_key: tuple[int, tuple[tuple[tuple[int, int], ...], ...]] | None = None
        self.drag_origin: QPoint | None = None
        self.collapsed = False
        self.input_passthrough = False
        self.closing = False
        self.settings = QSettings("BlockPuzzleBot", "Overlay")
        self.hotkey_down = {hotkey_id: False for hotkey_id in self.HOTKEYS}

        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSizeConstraint(QLayout.SizeConstraint.SetFixedSize)
        self.surface = QFrame()
        self.surface.setObjectName("surface")
        self.surface.setFixedWidth(422)
        outer.addWidget(self.surface)
        root = QVBoxLayout(self.surface)
        root.setContentsMargins(14, 11, 14, 12)
        root.setSpacing(10)

        header = QHBoxLayout()
        header.setSpacing(7)
        header.addWidget(AppMark())
        title = QLabel("Block Puzzle")
        title.setObjectName("title")
        header.addWidget(title)
        header.addStretch(1)
        self.mode = QLabel("Наблюдение")
        self.mode.setObjectName("mode")
        header.addWidget(self.mode)
        self.collapse_button = QPushButton("−")
        self.collapse_button.setObjectName("windowButton")
        self.collapse_button.setToolTip("Свернуть до заголовка")
        self.collapse_button.setAccessibleName("Свернуть до заголовка")
        self.collapse_button.clicked.connect(self.toggle_collapsed)
        header.addWidget(self.collapse_button)
        hide_button = QPushButton("Скрыть")
        hide_button.setObjectName("quietButton")
        hide_button.setAccessibleName("Скрыть оверлей")
        hide_button.setToolTip("Скрыть оверлей (F7). Нажмите F7, чтобы вернуть его.")
        hide_button.clicked.connect(self.hide)
        header.addWidget(hide_button)
        close_button = QPushButton("×")
        close_button.setObjectName("windowButton")
        close_button.setAccessibleName("Закрыть оверлей")
        close_button.setToolTip("Закрыть оверлей")
        close_button.clicked.connect(self.close)
        header.addWidget(close_button)
        root.addLayout(header)

        self.content = QWidget()
        body = QVBoxLayout(self.content)
        body.setContentsMargins(0, 0, 0, 0)
        body.setSpacing(7)
        work = QHBoxLayout()
        work.setSpacing(13)
        self.board = MiniBoard()
        work.addWidget(self.board, 0, Qt.AlignmentFlag.AlignTop)
        details = QVBoxLayout()
        details.setSpacing(4)
        self.state = QLabel("Поиск поля")
        self.state.setObjectName("state")
        self.state.setWordWrap(True)
        details.addWidget(self.state)
        self.moves = MoveList()
        self.moves.selected.connect(self.board.set_step)
        details.addWidget(self.moves)
        self.hint = QLabel("Откройте поле Classic в Roblox.")
        self.hint.setObjectName("hint")
        self.hint.setWordWrap(True)
        self.hint.setTextFormat(Qt.TextFormat.PlainText)
        details.addWidget(self.hint)
        details.addStretch()
        work.addLayout(details, 1)
        body.addLayout(work)
        info = QHBoxLayout()
        self.metrics = QLabel()
        self.metrics.setObjectName("metrics")
        info.addWidget(self.metrics, 1)
        self.refresh = QPushButton("Обновить · F8")
        self.refresh.setObjectName("quietButton")
        self.refresh.clicked.connect(self.request_analysis)
        info.addWidget(self.refresh)
        body.addLayout(info)
        root.addWidget(self.content)

        self.action_panel = QFrame()
        self.action_panel.setObjectName("actions")
        action_layout = QHBoxLayout(self.action_panel)
        action_layout.setContentsMargins(0, 10, 0, 0)
        action_layout.setSpacing(6)
        self.arm = QCheckBox("Управление мышью")
        self.arm.setToolTip("Разрешить боту перемещать курсор при запуске плана")
        self.arm.toggled.connect(self._arm_changed)
        action_layout.addWidget(self.arm, 1)
        self.once_button = QPushButton("Выполнить · F9")
        self.once_button.setObjectName("primary")
        self.once_button.setEnabled(False)
        self.once_button.clicked.connect(lambda: self.start_play(True))
        action_layout.addWidget(self.once_button)
        self.auto_button = QPushButton("Авто · F10")
        self.auto_button.setEnabled(False)
        self.auto_button.clicked.connect(lambda: self.start_play(False))
        action_layout.addWidget(self.auto_button)
        self.stop_button = QPushButton("Стоп · F12")
        self.stop_button.setObjectName("stop")
        self.stop_button.clicked.connect(self.stop_play)
        self.stop_button.hide()
        action_layout.addWidget(self.stop_button)
        root.addWidget(self.action_panel)

        self.setStyleSheet(HUD_STYLESHEET)

        self.analysis_timer = QTimer(self)
        self.analysis_timer.setInterval(600)
        self.analysis_timer.timeout.connect(self.request_analysis)
        self.analysis_timer.start()
        self.hotkey_timer = QTimer(self)
        self.hotkey_timer.setInterval(60)
        self.hotkey_timer.timeout.connect(self._poll_hotkeys)
        self.hotkey_timer.start()
        QTimer.singleShot(120, self.request_analysis)
        QTimer.singleShot(0, self._restore_position)

    @staticmethod
    def _key(scene: Scene) -> tuple[int, tuple[tuple[tuple[int, int], ...], ...]]:
        return (
            scene.board.bits,
            tuple(piece.shape.cells for piece in scene.pieces),
        )

    def _has_current_plan(self) -> bool:
        return (
            self.last_frame is not None
            and self.last_result is not None
            and self.plan_key == self._key(self.last_frame.scene)
        )

    def _set_plan_available(self, available: bool) -> None:
        can_start = available and self.arm.isChecked() and self.play_thread is None
        self.once_button.setEnabled(can_start)
        self.auto_button.setEnabled(can_start)

    def _restore_position(self) -> None:
        saved = self.settings.value("position")
        if isinstance(saved, QPoint):
            screen = QApplication.screenAt(saved) or QApplication.primaryScreen()
            if screen is None:
                return
            geometry = screen.availableGeometry()
            x = min(max(saved.x(), geometry.left()), geometry.right() - self.width())
            y = min(max(saved.y(), geometry.top()), geometry.bottom() - self.height())
            self.move(x, y)
            return
        screen = QApplication.primaryScreen()
        if screen is None:
            return
        available = screen.availableGeometry()
        self.adjustSize()
        self.move(available.right() - self.width() - 16, available.top() + 56)

    def _set_mode(self, live: bool) -> None:
        if live:
            self.mode.setText("Бот играет · F12 стоп")
        else:
            self.mode.setText("Ввод разрешён" if self.arm.isChecked() else "Наблюдение")

    def _arm_changed(self, armed: bool) -> None:
        self._set_plan_available(self._has_current_plan())
        if not armed and self.play_thread is not None:
            self.stop_play()
        self._set_mode(self.play_thread is not None)

    def request_analysis(self) -> None:
        if self.closing or self.analysis_thread is not None or self.play_thread is not None:
            return
        known_rect = self.last_frame.scene.board_rect if self.last_frame is not None else None
        known_size = self.last_frame.image.size if self.last_frame is not None else None
        cached_key = None
        if self.last_frame is not None:
            cached_key = self._key(self.last_frame.scene)
        worker = AnalysisThread(
            beam_width=1000,
            known_board_rect=known_rect,
            known_frame_size=known_size,
            cached_key=cached_key,
            cached_result=self.last_result,
        )
        self.analysis_thread = worker
        worker.captured.connect(self._captured)
        worker.planned.connect(self._planned)
        worker.failed.connect(self._failed)
        worker.finished.connect(self._analysis_finished)
        worker.start()

    def _captured(self, frame: FrameData) -> None:
        if self.play_thread is not None:
            return
        self.last_frame = frame
        if self._has_current_plan():
            return
        self.last_result = None
        self.plan_key = None
        self._set_plan_available(False)
        self.board.set_state(frame.scene, None)
        self.moves.set_plan(None, None)
        self.state.setText("Расчёт ходов")
        self.hint.setText("Проверяю размещения фигур.")
        self.hint.show()
        self.metrics.setText(f"Занято {frame.scene.board.occupied} из 64 клеток")
        self.metrics.setToolTip(frame.capture_source)

    def _planned(self, frame: FrameData, result: SearchResult | None) -> None:
        if self.play_thread is not None:
            return
        self.last_frame = frame
        self.last_result = result
        self.board.set_state(frame.scene, result)
        self.moves.set_plan(frame.scene, result)
        if result is None:
            self.plan_key = None
            self.state.setText("Нет полного плана")
            self.hint.setText("Поиск не нашёл места для всех видимых фигур.")
            self.hint.show()
            self.metrics.setText(f"Распознавание {frame.vision_ms:.0f} мс")
            self._set_plan_available(False)
            return
        self.plan_key = self._key(frame.scene)
        self.state.setText("Порядок ходов")
        self.hint.hide()
        self.hint.setToolTip("")
        self.metrics.setText(f"На кадре {frame.scene.board.occupied}/64  ·  Поиск {result.elapsed_ms:.0f} мс")
        self.metrics.setToolTip(
            f"{frame.capture_source}\nЗахват {frame.capture_ms:.0f} мс, "
            f"распознавание {frame.vision_ms:.0f} мс\n"
            f"Ширина луча {result.beam_width}, заблокированных форм {result.blocked_future_shapes}"
        )
        self._set_plan_available(True)

    def _failed(self, message: str) -> None:
        if self.play_thread is not None:
            return
        self.last_result = None
        self.plan_key = None
        self.board.set_state(None, None)
        self.moves.set_plan(None, None)
        self.state.setText("Поле не распознано")
        self.hint.setText("Покажите поле Classic и лоток с фигурами целиком.")
        self.hint.show()
        self.hint.setToolTip(message)
        self.metrics.setText("Ввод заблокирован")
        self.metrics.setToolTip(message)
        self._set_plan_available(False)

    def _analysis_finished(self) -> None:
        self.analysis_thread = None

    def _avoid_game_area(self) -> None:
        if self.last_frame is None:
            return
        rect = self.last_frame.scene.board_rect
        origin = self.last_frame.origin
        cell = (rect.width + rect.height) / 16
        game_area = QRect(
            round(rect.left + origin[0] - cell * 0.4),
            round(rect.top + origin[1] - cell * 0.5),
            round(rect.width + cell * 0.8),
            round(rect.height + cell * 3.4),
        )
        if not self.frameGeometry().intersects(game_area):
            return
        screen = QApplication.screenAt(game_area.center()) or QApplication.primaryScreen()
        if screen is None:
            return
        available = screen.availableGeometry()
        left_x = available.left() + 16
        right_x = available.right() - self.width() - 16
        target_x = (
            left_x if game_area.left() - available.left() > available.right() - game_area.right() else right_x
        )
        self.move(target_x, max(available.top() + 40, game_area.top()))

    def _set_input_passthrough(self, enabled: bool) -> None:
        self.input_passthrough = enabled
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, enabled)
        set_native_input_passthrough(self, enabled)

    def start_play(self, once: bool) -> None:
        if self.play_thread is not None:
            return
        if not self.arm.isChecked():
            self.hint.show()
            self.hint.setText("Разрешите управление мышью.")
            return
        if not self._has_current_plan():
            self.hint.show()
            self.hint.setText("Дождитесь расчёта ходов.")
            return
        self.analysis_timer.stop()
        self._avoid_game_area()
        self.stop_event = threading.Event()
        worker = PlayThread(once, 1000, 1.40, self.stop_event)
        self.play_thread = worker
        worker.message.connect(self._play_message)
        worker.failed.connect(self._play_failed)
        worker.state.connect(self._bot_state)
        worker.progress.connect(self._bot_progress)
        worker.finished.connect(self._play_finished)
        self._set_mode(True)
        self.state.setText("Проверяю состояние игры")
        self.hint.setText("Для остановки нажмите F12.")
        self.hint.show()
        self.refresh.setEnabled(False)
        self.once_button.hide()
        self.auto_button.hide()
        self.stop_button.show()
        self._set_input_passthrough(True)
        worker.start()

    def _bot_state(self, scene: Scene, result: SearchResult) -> None:
        self.last_result = result
        self.plan_key = self._key(scene)
        self.board.set_state(scene, result)
        self.moves.set_plan(scene, result)
        self.moves.select_step(0)
        self.state.setText("Выполняю план")
        self.metrics.setText(f"Поиск {result.elapsed_ms:.0f} мс  ·  Размещений {result.explored_placements}")

    def _bot_progress(self, phase: str, detail: str) -> None:
        labels = {
            "verifying": "Сверяю поле перед движением",
            "pickup": "Беру фигуру",
            "aiming": "Проверяю наведение",
            "dropping": "Подтверждённая постановка",
            "verified": "Ход выполнен",
            "watchdog": "Ожидаю стабильное поле",
        }
        self.state.setText(labels.get(phase, "Бот работает"))
        self.hint.setText(detail)
        if phase == "verified" and self.last_result and self.board.step + 1 < len(self.last_result.moves):
            self.moves.select_step(self.board.step + 1)

    def _play_message(self, message: str) -> None:
        first = message.splitlines()[0]
        if first.startswith("watchdog:"):
            self.state.setText("Ожидаю стабильное поле")
            self.hint.setText("Ввод заблокирован до восстановления зрения")
        elif first.startswith("safety search:"):
            self.hint.setText("Сложная позиция: выполняется более широкий поиск")

    def _play_failed(self, message: str) -> None:
        self.state.setText("Остановлено без продолжения")
        self.hint.setText(message)

    def stop_play(self) -> None:
        if self.stop_event is not None:
            self.stop_event.set()
            self.state.setText("Останавливаю")
            self.hint.setText("Текущая фигура будет безопасно возвращена в лоток")

    def _play_finished(self) -> None:
        self.play_thread = None
        self.stop_event = None
        self._set_input_passthrough(False)
        self.refresh.setEnabled(True)
        self.once_button.show()
        self.auto_button.show()
        self.stop_button.hide()
        self.last_result = None
        self.plan_key = None
        self._set_plan_available(False)
        self._set_mode(False)
        self.moves.set_plan(None, None)
        self.board.set_state(None, None)
        self.analysis_timer.start()
        QTimer.singleShot(180, self.request_analysis)

    def toggle_collapsed(self) -> None:
        self.collapsed = not self.collapsed
        self.content.setVisible(not self.collapsed)
        self.action_panel.setVisible(not self.collapsed)
        label = "Развернуть оверлей" if self.collapsed else "Свернуть до заголовка"
        self.collapse_button.setAccessibleName(label)
        self.collapse_button.setToolTip(label)
        self.collapse_button.setText("+" if self.collapsed else "−")
        self.surface.layout().activate()
        self.layout().invalidate()
        self.adjustSize()

    def toggle_visibility(self) -> None:
        if self.isVisible():
            self.hide()
        else:
            self.show()
            self.raise_()

    def _poll_hotkeys(self) -> None:
        if sys.platform != "win32":
            return
        for hotkey_id, key in self.HOTKEYS.items():
            pressed = is_key_pressed(key)
            if pressed and not self.hotkey_down[hotkey_id]:
                if hotkey_id == 1:
                    self.toggle_visibility()
                elif hotkey_id == 2:
                    self.request_analysis()
                elif hotkey_id == 3:
                    self.start_play(True)
                elif hotkey_id == 4:
                    self.stop_play() if self.play_thread is not None else self.start_play(False)
                elif hotkey_id == 5:
                    self.stop_play()
            self.hotkey_down[hotkey_id] = pressed

    def mousePressEvent(self, event: QMouseEvent) -> None:
        if event.button() == Qt.MouseButton.LeftButton and not self.input_passthrough:
            self.drag_origin = event.globalPosition().toPoint() - self.frameGeometry().topLeft()
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event: QMouseEvent) -> None:
        if self.drag_origin is not None and event.buttons() & Qt.MouseButton.LeftButton:
            self.move(event.globalPosition().toPoint() - self.drag_origin)
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event: QMouseEvent) -> None:
        self.drag_origin = None
        self.settings.setValue("position", self.pos())
        super().mouseReleaseEvent(event)

    def _threads_stopped(self) -> bool:
        if self.play_thread is not None:
            self.play_thread.requestInterruption()
            if not self.play_thread.wait(8000):
                return False
        if self.analysis_thread is not None:
            self.analysis_thread.requestInterruption()
            if not self.analysis_thread.wait(12000):
                return False
        return True

    def closeEvent(self, event) -> None:
        self.closing = True
        self.analysis_timer.stop()
        self.hotkey_timer.stop()
        if self.stop_event is not None:
            self.stop_event.set()
        if not self._threads_stopped():
            self.closing = False
            self.hint.setText("Фоновая задача не завершилась; закройте окно позже")
            event.ignore()
            return
        self.settings.setValue("position", self.pos())
        event.accept()


def run_overlay() -> int:
    enable_dpi_awareness()
    app = QApplication.instance() or QApplication(sys.argv)
    window = OverlayWindow()
    window.show()
    return app.exec()
