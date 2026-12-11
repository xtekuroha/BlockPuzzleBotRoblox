from __future__ import annotations

import sys
import threading

from PyQt6.QtCore import Qt, QTimer
from PyQt6.QtGui import QCloseEvent, QIcon, QImage, QPainter, QPixmap
from PyQt6.QtWidgets import (
    QApplication,
    QButtonGroup,
    QCheckBox,
    QComboBox,
    QDoubleSpinBox,
    QFormLayout,
    QFrame,
    QHBoxLayout,
    QLabel,
    QMainWindow,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QSpinBox,
    QStackedWidget,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from . import enable_dpi_awareness
from .controller import Bot
from .hud_widgets import LOGO_PATH, AppMark, MiniBoard, MoveList
from .solver import SearchResult
from .ui_style import PANEL_STYLESHEET
from .ui_workers import AnalysisThread, FrameData, PlayThread
from .vision import Scene
from .vision_debug import render_overlay


class FramePreview(QWidget):
    def __init__(self) -> None:
        super().__init__()
        self.pixmap = QPixmap()
        self.setAccessibleName("Кадр с разметкой распознавания")

    def paintEvent(self, _event) -> None:
        if self.pixmap.isNull():
            return
        size = self.pixmap.size().scaled(self.size(), Qt.AspectRatioMode.KeepAspectRatio)
        rect = self.rect()
        rect.setSize(size)
        rect.moveCenter(self.rect().center())
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        painter.drawPixmap(rect, self.pixmap)


class MainWindow(QMainWindow):
    def __init__(self) -> None:
        super().__init__()
        self.setWindowTitle("Block Puzzle · Диагностика")
        self.setWindowIcon(QIcon(LOGO_PATH))
        self.resize(1060, 680)
        self.setMinimumSize(780, 500)
        self.analysis_thread: AnalysisThread | None = None
        self.capture_pending = False
        self.play_thread: PlayThread | None = None
        self.stop_event: threading.Event | None = None
        self.last_frame: FrameData | None = None
        self.last_result: SearchResult | None = None
        self.plan_key: tuple[int, tuple[tuple[tuple[int, int], ...], ...]] | None = None
        self.plan_available = False
        self.closing = False

        root = QWidget()
        self.setCentralWidget(root)
        layout = QVBoxLayout(root)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        layout.addWidget(self._build_header())
        body = QHBoxLayout()
        body.setSpacing(0)
        body.addWidget(self._build_stage(), 1)
        side = QFrame()
        side.setObjectName("inspector")
        side.setFixedWidth(318)
        side_layout = QVBoxLayout(side)
        side_layout.setContentsMargins(16, 13, 16, 16)
        side_layout.setSpacing(10)
        self.tabs = QTabWidget()
        self.tabs.setDocumentMode(True)
        self.tabs.addTab(self._build_plan(), "План")
        self.tabs.addTab(self._build_settings(), "Настройки")
        self.tabs.addTab(self._build_journal(), "Журнал")
        side_layout.addWidget(self.tabs, 1)
        side_layout.addWidget(self._build_actions())
        body.addWidget(side)
        layout.addLayout(body, 1)
        self._set_plan_available(False)
        self.setStyleSheet(PANEL_STYLESHEET)

        self.timer = QTimer(self)
        self.timer.setInterval(900)
        self.timer.timeout.connect(self.request_analysis)
        self.timer.start()
        QTimer.singleShot(100, self.request_analysis)

    def _build_header(self) -> QWidget:
        header = QFrame()
        header.setObjectName("header")
        bar = QHBoxLayout(header)
        bar.setContentsMargins(18, 11, 18, 11)
        bar.setSpacing(10)
        bar.addWidget(AppMark())
        title = QLabel("Block Puzzle")
        title.setObjectName("title")
        bar.addWidget(title)
        caption = QLabel("Диагностика")
        caption.setObjectName("caption")
        bar.addWidget(caption)
        bar.addStretch()
        self.live_preview = QCheckBox("Автообновление")
        self.live_preview.setChecked(True)
        self.live_preview.toggled.connect(self._toggle_live)
        bar.addWidget(self.live_preview)
        self.refresh = QPushButton("Обновить кадр")
        self.refresh.clicked.connect(self.request_analysis)
        bar.addWidget(self.refresh)
        return header

    def _build_stage(self) -> QWidget:
        stage = QFrame()
        stage.setObjectName("stage")
        stage_layout = QVBoxLayout(stage)
        stage_layout.setContentsMargins(22, 17, 22, 16)
        stage_layout.setSpacing(8)
        stage_bar = QHBoxLayout()
        stage_title = QLabel("Игровое поле")
        stage_title.setObjectName("stageTitle")
        stage_bar.addWidget(stage_title)
        stage_bar.addStretch()
        self.scheme = QPushButton("Схема")
        self.markup = QPushButton("Разметка")
        views = QButtonGroup(self)
        stage_bar.setSpacing(2)
        for button in (self.scheme, self.markup):
            button.setCheckable(True)
            button.setObjectName("viewTab")
            views.addButton(button)
            stage_bar.addWidget(button)
        self.scheme.setChecked(True)
        stage_layout.addLayout(stage_bar)
        self.canvas = QStackedWidget()
        self.board = MiniBoard(compact=False)
        self.canvas.addWidget(self.board)
        self.preview = FramePreview()
        self.canvas.addWidget(self.preview)
        self.empty_view = QWidget()
        empty_layout = QVBoxLayout(self.empty_view)
        empty_layout.addStretch()
        empty_layout.addWidget(MiniBoard(), 0, Qt.AlignmentFlag.AlignHCenter)
        self.empty = QLabel("Ожидание первого кадра")
        self.empty.setObjectName("emptyBoard")
        self.empty.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.empty.setWordWrap(True)
        empty_layout.addWidget(self.empty)
        empty_layout.addStretch()
        self.canvas.addWidget(self.empty_view)
        self.canvas.setCurrentWidget(self.empty_view)
        self.scheme.clicked.connect(self._update_view)
        self.markup.clicked.connect(self._update_view)
        stage_layout.addWidget(self.canvas, 1)
        footer = QHBoxLayout()
        self.legend = QLabel()
        self.legend.setObjectName("legend")
        self.legend.setWordWrap(True)
        footer.addWidget(self.legend, 1)
        self.occupancy = QLabel()
        self.occupancy.setObjectName("legend")
        footer.addWidget(self.occupancy)
        stage_layout.addLayout(footer)
        return stage

    def _build_plan(self) -> QWidget:
        plan = QWidget()
        plan_layout = QVBoxLayout(plan)
        plan_layout.setContentsMargins(0, 15, 0, 0)
        plan_layout.setSpacing(7)
        self.status = QLabel("Ожидание кадра")
        self.status.setObjectName("state")
        self.status.setWordWrap(True)
        self.status.setTextFormat(Qt.TextFormat.PlainText)
        plan_layout.addWidget(self.status)
        self.plan_note = QLabel("Откройте поле Classic и лоток с фигурами в Roblox.")
        self.plan_note.setObjectName("secondary")
        self.plan_note.setWordWrap(True)
        plan_layout.addWidget(self.plan_note)
        self.moves = MoveList()
        self.moves.selected.connect(self._select_step)
        for row in self.moves.rows:
            row.setFixedHeight(46)
            row.clicked.connect(self.scheme.click)
        plan_layout.addWidget(self.moves)
        self.step_title = QLabel()
        self.step_title.setObjectName("stepTitle")
        self.step_title.hide()
        plan_layout.addSpacing(5)
        plan_layout.addWidget(self.step_title)
        self.plan_summary = QLabel()
        self.plan_summary.setObjectName("secondary")
        self.plan_summary.setWordWrap(True)
        plan_layout.addWidget(self.plan_summary)
        plan_layout.addStretch()
        return plan

    def _build_settings(self) -> QWidget:
        settings = QWidget()
        form = QFormLayout(settings)
        form.setContentsMargins(0, 15, 0, 0)
        form.setSpacing(9)
        form.setFieldGrowthPolicy(QFormLayout.FieldGrowthPolicy.AllNonFixedFieldsGrow)
        self.search_mode = QComboBox()
        for label, width in (("Быстро", 300), ("Баланс", 1000), ("Глубоко", 4000), ("Вручную", None)):
            self.search_mode.addItem(label, width)
        self.search_mode.setCurrentIndex(1)
        form.addRow("Поиск", self.search_mode)
        self.beam_width = QSpinBox()
        self.beam_width.setRange(30, 10000)
        self.beam_width.setSingleStep(100)
        self.beam_width.setValue(1000)
        form.addRow("Ширина луча", self.beam_width)
        self.search_mode.currentIndexChanged.connect(self._choose_preset)
        self.beam_width.valueChanged.connect(self._match_preset)
        self.cursor_lift = QDoubleSpinBox()
        self.cursor_lift.setRange(0.0, 3.5)
        self.cursor_lift.setSingleStep(0.05)
        self.cursor_lift.setDecimals(2)
        self.cursor_lift.setValue(1.40)
        self.cursor_lift.setSuffix(" кл.")
        self.cursor_lift.setToolTip("Смещение курсора ниже центра фигуры в клетках")
        self.cursor_lift.valueChanged.connect(self._update_view)
        form.addRow("Смещение курсора", self.cursor_lift)
        self.hide_for_capture = QCheckBox("Скрывать панель при захвате")
        self.hide_for_capture.setToolTip("Для резервного захвата рабочего стола")
        form.addRow(self.hide_for_capture)
        return settings

    def _build_journal(self) -> QWidget:
        diagnostics = QWidget()
        diag_layout = QVBoxLayout(diagnostics)
        diag_layout.setContentsMargins(0, 10, 0, 0)
        diag_layout.setSpacing(5)
        diag_layout.addWidget(QLabel("Данные кадра"))
        self.plan_text = QPlainTextEdit()
        self.plan_text.setReadOnly(True)
        self.plan_text.setAccessibleName("Данные кадра")
        self.plan_text.setPlaceholderText("Ожидание кадра")
        diag_layout.addWidget(self.plan_text, 2)
        diag_layout.addWidget(QLabel("События"))
        self.log = QPlainTextEdit()
        self.log.setReadOnly(True)
        self.log.setMaximumBlockCount(300)
        self.log.setAccessibleName("События")
        diag_layout.addWidget(self.log, 1)
        return diagnostics

    def _build_actions(self) -> QWidget:
        actions = QFrame()
        actions.setObjectName("actions")
        actions_layout = QVBoxLayout(actions)
        actions_layout.setContentsMargins(0, 10, 0, 0)
        actions_layout.setSpacing(9)
        self.run_mode = QLabel("Наблюдение")
        self.run_mode.setObjectName("runMode")
        actions_layout.addWidget(self.run_mode)
        self.mouse_permission = QCheckBox("Разрешить управление мышью")
        self.mouse_permission.toggled.connect(self._permission_changed)
        actions_layout.addWidget(self.mouse_permission)
        buttons = QHBoxLayout()
        buttons.setSpacing(6)
        self.play_once = QPushButton("Выполнить план")
        self.play_once.setObjectName("primary")
        self.play_once.clicked.connect(lambda: self._start_play(once=True))
        buttons.addWidget(self.play_once, 3)
        self.autoplay = QPushButton("Автоигра")
        self.autoplay.clicked.connect(lambda: self._start_play(once=False))
        buttons.addWidget(self.autoplay, 2)
        actions_layout.addLayout(buttons)
        self.stop = QPushButton("Остановить")
        self.stop.setObjectName("stop")
        self.stop.setEnabled(False)
        self.stop.hide()
        self.stop.clicked.connect(self._stop_play)
        actions_layout.addWidget(self.stop)
        return actions

    def _choose_preset(self) -> None:
        width = self.search_mode.currentData()
        if width is not None:
            self.beam_width.setValue(width)

    def _match_preset(self, width: int) -> None:
        preset = self.search_mode.findData(width)
        self.search_mode.setCurrentIndex(preset if preset >= 0 else self.search_mode.count() - 1)

    def _permission_changed(self) -> None:
        self._set_plan_available(self.plan_available)
        self._set_run_mode(self.play_thread is not None)

    def _set_run_mode(self, live: bool) -> None:
        if live:
            self.run_mode.setText("Бот управляет мышью")
        else:
            self.run_mode.setText("Ввод разрешён" if self.mouse_permission.isChecked() else "Наблюдение")

    @staticmethod
    def _key(scene: Scene) -> tuple[int, tuple[tuple[tuple[int, int], ...], ...]]:
        return (scene.board.bits, tuple(piece.shape.cells for piece in scene.pieces))

    def _set_plan_available(self, available: bool) -> None:
        self.plan_available = available
        can_start = available and self.mouse_permission.isChecked() and self.play_thread is None
        self.play_once.setEnabled(can_start)
        self.autoplay.setEnabled(can_start)

    def _toggle_live(self, enabled: bool) -> None:
        if enabled and self.play_thread is None:
            self.timer.start()
            self.request_analysis()
        else:
            self.timer.stop()
            if not enabled and self.last_frame is None:
                self.status.setText("Автообновление выключено")

    def request_analysis(self) -> None:
        if (
            self.closing
            or self.capture_pending
            or self.analysis_thread is not None
            or self.play_thread is not None
        ):
            return
        self._set_plan_available(False)
        if self.last_result is None:
            self.status.setText("Считываю экран…")
        if self.hide_for_capture.isChecked() and not self.isMinimized():
            self.capture_pending = True
            self.setWindowOpacity(0.0)
            QTimer.singleShot(120, self._start_analysis_thread)
            return
        self._start_analysis_thread()

    def _start_analysis_thread(self) -> None:
        self.capture_pending = False
        if self.closing or self.analysis_thread is not None or self.play_thread is not None:
            self.setWindowOpacity(1.0)
            return
        known_rect = self.last_frame.scene.board_rect if self.last_frame is not None else None
        known_size = self.last_frame.image.size if self.last_frame is not None else None
        cached_key = None
        if self.last_frame is not None:
            cached_key = (
                self.last_frame.scene.board.bits,
                tuple(piece.shape.cells for piece in self.last_frame.scene.pieces),
            )
        worker = AnalysisThread(
            self.beam_width.value(),
            known_rect,
            known_size,
            cached_key,
            self.last_result,
        )
        self.analysis_thread = worker
        worker.captured.connect(self._show_capture)
        worker.planned.connect(self._show_plan)
        worker.failed.connect(self._analysis_failed)
        worker.finished.connect(self._analysis_finished)
        worker.start()

    def _show_capture(self, frame: FrameData) -> None:
        self.setWindowOpacity(1.0)
        self.last_frame = frame
        if self.plan_key == self._key(frame.scene) and self.last_result is not None:
            self._update_view()
            return
        self.last_result = None
        self.plan_key = None
        self._set_plan_available(False)
        self.board.set_state(frame.scene, None)
        self.moves.set_plan(frame.scene, None)
        self._update_view()
        self.status.setText("Расчёт ходов")
        self.plan_note.setText("Поиск проверяет размещения фигур.")
        self.plan_note.show()
        self.plan_summary.clear()
        self._update_text(frame, None)

    def _show_plan(self, frame: FrameData, result: SearchResult | None) -> None:
        self.last_frame = frame
        self.last_result = result
        self.plan_key = self._key(frame.scene) if result is not None else None
        self._set_plan_available(result is not None)
        self.board.set_state(frame.scene, result)
        self.moves.set_plan(frame.scene, result)
        self._update_view()
        self._update_text(frame, result)
        if result is None:
            self.status.setText("Нет полного плана")
            self.plan_note.setText("Попробуйте увеличить ширину луча в настройках поиска.")
            self.plan_note.show()
            self.plan_summary.clear()
            return
        self.status.setText("Порядок ходов")
        self.plan_note.hide()

    def _select_step(self, index: int) -> None:
        self.board.set_step(index)
        outcome = self.board.outcome
        self.step_title.setVisible(outcome is not None)
        if outcome is None:
            self.plan_summary.clear()
            return
        lines = []
        if outcome.cleared_rows:
            lines.append("Очищенные ряды: " + ", ".join(str(i + 1) for i in outcome.cleared_rows))
        if outcome.cleared_cols:
            lines.append("Очищенные столбцы: " + ", ".join(chr(ord("A") + i) for i in outcome.cleared_cols))
        self.step_title.setText(f"После хода {index + 1}")
        lines.append(f"Занято клеток: {outcome.board.occupied} из 64")
        self.plan_summary.setText("\n".join(lines))
        self._update_count()

    def _update_count(self) -> None:
        if self.scheme.isChecked() and self.board.outcome is not None and self.board.position is not None:
            self.occupancy.setText(
                f"До хода {self.board.step + 1}  ·  Занято {self.board.position.occupied}/64"
            )
        elif self.last_frame is not None:
            self.occupancy.setText(f"Занято на кадре  {self.last_frame.scene.board.occupied}/64")
        else:
            self.occupancy.clear()

    def _update_text(self, frame: FrameData, result: SearchResult | None) -> None:
        scene = frame.scene
        lines = [
            frame.capture_source,
            f"Захват {frame.capture_ms:.0f} мс  ·  Распознавание {frame.vision_ms:.0f} мс",
            f"Оценка поля: {scene.board_confidence:.2f}",
            "",
            scene.board.render(),
            "",
        ]
        lines.extend(
            f"Фигура {piece.slot + 1}: {piece.shape.compact()}  ({piece.confidence:.2f})"
            for piece in scene.pieces
        )
        if result is not None:
            lines.extend(
                (
                    "",
                    f"Проверено размещений: {result.explored_placements}",
                    f"Ширина луча: {result.beam_width}",
                    f"Заблокированных форм: {result.blocked_future_shapes}",
                    f"Линий к очистке: {result.lines_cleared}  ·  Поиск {result.elapsed_ms:.0f} мс",
                    "",
                    Bot.describe_plan(scene, result),
                )
            )
        current = "\n".join(lines)
        if self.plan_text.toPlainText() != current:
            scroll = self.plan_text.verticalScrollBar()
            position = scroll.value()
            self.plan_text.setPlainText(current)
            scroll.setValue(position)

    def _update_view(self) -> None:
        frame = self.last_frame
        self._update_count()
        if frame is None:
            self.canvas.setCurrentWidget(self.empty_view)
            self.legend.clear()
            return
        if self.markup.isChecked():
            self.canvas.setCurrentWidget(self.preview)
            self.legend.setText("Бирюзовый — сетка, зелёный — клетки, жёлтый — фигуры")
            self._render(frame, self.last_result)
        else:
            self.canvas.setCurrentWidget(self.board)
            self.legend.setText(
                '<span style="color:#acbab7">■</span>  Занято'
                + (' &nbsp; <span style="color:#6edbc0">▣</span>  Выбранный ход' if self.last_result else "")
            )

    def _render(self, frame: FrameData, result: SearchResult | None) -> None:
        overlaid = render_overlay(
            frame.image,
            frame.scene,
            result,
            self.cursor_lift.value(),
        )
        rect = frame.scene.board_rect
        cell = (rect.width + rect.height) / 16
        left = max(0, round(rect.left - cell * 0.65))
        top = max(0, round(rect.top - cell * 0.65))
        right = min(overlaid.width, round(rect.right + cell * 0.65))
        bottom = min(overlaid.height, round(rect.bottom + cell * 2.75))
        cropped = overlaid.crop((left, top, right, bottom))
        data = cropped.tobytes("raw", "RGB")
        qimage = QImage(
            data,
            cropped.width,
            cropped.height,
            cropped.width * 3,
            QImage.Format.Format_RGB888,
        ).copy()
        self.preview.pixmap = QPixmap.fromImage(qimage)
        self.preview.update()

    def _analysis_failed(self, message: str) -> None:
        self.setWindowOpacity(1.0)
        self.status.setText("Поле не распознано")
        self.plan_note.setText("Покажите поле Classic и лоток целиком. Подробности в журнале.")
        self.plan_note.show()
        self.plan_summary.clear()
        diagnostic = f"{message}\n\nПлан очищен. Управление заблокировано."
        if self.plan_text.toPlainText() != diagnostic:
            self.log.appendPlainText(message)
        self.plan_text.setPlainText(diagnostic)
        self.last_frame = None
        self.last_result = None
        self.plan_key = None
        self._set_plan_available(False)
        self.board.set_state(None, None)
        self.moves.set_plan(None, None)
        self.preview.pixmap = QPixmap()
        self.empty.setText("Нет достоверного кадра")
        self._update_view()

    def _analysis_finished(self) -> None:
        self.analysis_thread = None

    def _start_play(self, once: bool) -> None:
        if self.play_thread is not None:
            return
        if not self.plan_available or self.last_result is None or self.last_frame is None:
            QMessageBox.information(
                self,
                "Нет подтверждённого плана",
                "Сначала дождитесь успешного распознавания и полного плана.",
            )
            return
        if not self.mouse_permission.isChecked():
            QMessageBox.information(
                self,
                "Управление выключено",
                "Включите «Разрешить управление мышью». Затем запустите план ещё раз.",
            )
            return
        mode = "разместить только видимые фигуры" if once else "начать непрерывную автоигру"
        answer = QMessageBox.question(
            self,
            "Подтверждение",
            f"Бот будет управлять курсором и {mode}. Продолжить?",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if answer != QMessageBox.StandardButton.Yes:
            return
        self.timer.stop()
        self.live_preview.setEnabled(False)
        self.hide_for_capture.setEnabled(False)
        self.mouse_permission.setEnabled(False)
        self.search_mode.setEnabled(False)
        self.beam_width.setEnabled(False)
        self.cursor_lift.setEnabled(False)
        self.refresh.setEnabled(False)
        self.play_once.setEnabled(False)
        self.autoplay.setEnabled(False)
        self.stop.setEnabled(True)
        self.stop.show()
        self.stop_event = threading.Event()
        worker = PlayThread(
            once,
            self.beam_width.value(),
            self.cursor_lift.value(),
            self.stop_event,
        )
        self.play_thread = worker
        worker.message.connect(self._play_message)
        worker.failed.connect(self._play_failed)
        worker.finished.connect(self._play_finished)
        self._set_run_mode(True)
        self.status.setText("Бот выполняет проверенный план…")
        self.showMinimized()
        QTimer.singleShot(350, lambda: self._start_play_worker(worker))

    def _start_play_worker(self, worker: PlayThread) -> None:
        if not self.closing and self.play_thread is worker and not worker.isRunning():
            worker.start()

    def _play_message(self, message: str) -> None:
        self.log.appendPlainText(message)
        self.status.setText(message.splitlines()[0])

    def _play_failed(self, message: str) -> None:
        self.log.appendPlainText(f"STOPPED: {message}")
        self.status.setText(f"Безопасная остановка: {message}")
        self._set_run_mode(False)

    def _stop_play(self) -> None:
        if self.stop_event is not None:
            self.stop_event.set()
            self.status.setText("Останавливаю после текущего безопасного шага…")
            self.log.appendPlainText("Запрошена остановка пользователем")

    def _play_finished(self) -> None:
        self.play_thread = None
        self.stop_event = None
        self.live_preview.setEnabled(True)
        self.hide_for_capture.setEnabled(True)
        self.mouse_permission.setEnabled(True)
        self.search_mode.setEnabled(True)
        self.beam_width.setEnabled(True)
        self.cursor_lift.setEnabled(True)
        self.refresh.setEnabled(True)
        self.stop.setEnabled(False)
        self.stop.hide()
        self.last_result = None
        self.plan_key = None
        self._set_plan_available(False)
        self._set_run_mode(False)
        self.last_frame = None
        self.board.set_state(None, None)
        self.moves.set_plan(None, None)
        self.plan_text.clear()
        self.preview.pixmap = QPixmap()
        self.empty.setText("Ожидание нового кадра")
        self._update_view()
        self.plan_note.setText("Для следующего плана нужен новый кадр.")
        self.plan_note.show()
        self.showNormal()
        self.raise_()
        self.activateWindow()
        if self.live_preview.isChecked():
            self.timer.start()
            QTimer.singleShot(250, self.request_analysis)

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

    def closeEvent(self, event: QCloseEvent) -> None:
        self.closing = True
        self.timer.stop()
        if self.stop_event is not None:
            self.stop_event.set()
        if not self._threads_stopped():
            self.closing = False
            self.status.setText("Фоновая задача не завершилась; закрытие отменено")
            event.ignore()
            return
        event.accept()


def run_gui() -> int:
    enable_dpi_awareness()
    app = QApplication.instance() or QApplication(sys.argv)
    window = MainWindow()
    window.show()
    return app.exec()
