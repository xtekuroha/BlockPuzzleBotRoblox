"""Qt styles for the board inspector and the compact overlay."""

_COMMON = """
QWidget { font-family: "Segoe UI"; font-size: 13px; }
QLabel { background: transparent; }
QLabel#title { font-size: 17px; font-weight: 600; color: #edf4f1; }
QLabel#coordinate { font-family: "Consolas"; font-size: 15px; font-weight: 600; }
QLabel#ordinal { font-family: "Consolas"; font-size: 12px; }
QPushButton { padding: 6px 10px; border-radius: 3px; border: 1px solid; }
QPushButton#move { padding: 0; border-radius: 2px; }
QPushButton#move QLabel { background: transparent; }
QCheckBox { spacing: 6px; }
QToolTip { color: #eff5f3; background: #222b29; border: 1px solid #53615c; padding: 4px; }
"""

_DARK = """
QFrame#surface, QFrame#header, QFrame#stage { background: #1b2322; }
QFrame#surface { border: 1px solid #50605b; border-radius: 5px; }
QFrame#surface QLabel, QFrame#header QLabel, QFrame#stage QLabel,
QFrame#surface QCheckBox, QFrame#header QCheckBox { color: #e7efec; }
QLabel#mode, QLabel#hint, QLabel#metrics, QLabel#caption, QLabel#legend {
    color: #b1bdb9; font-size: 12px;
}
QFrame#surface QLabel#state { font-size: 16px; font-weight: 600; }
QFrame#stage QLabel#stageTitle { font-size: 20px; font-weight: 600; }
QFrame#surface QWidget#pieceIcon { color: #d3e2dc; }
QFrame#surface QCheckBox::indicator:unchecked, QFrame#header QCheckBox::indicator:unchecked {
    width: 14px; height: 14px; background: #27322e; border: 1px solid #94a49b; border-radius: 2px;
}
QFrame#surface QPushButton, QFrame#header QPushButton, QFrame#stage QPushButton {
    color: #e2ebe7; background: #2a3532; border-color: #475651;
}
QFrame#surface QPushButton:hover, QFrame#header QPushButton:hover, QFrame#stage QPushButton:hover {
    background: #364540;
}
QFrame#surface QPushButton:disabled { color: #a0aaa6; background: #252e2b; border-color: #394440; }
QPushButton#windowButton { min-width: 22px; max-width: 22px; padding: 0; min-height: 22px; }
QFrame#surface QPushButton#windowButton, QFrame#surface QPushButton#quietButton {
    border: 1px solid transparent; background: transparent; color: #b8c5c0;
}
QFrame#surface QPushButton#quietButton { font-size: 12px; padding: 3px 4px; }
QFrame#surface QPushButton#windowButton:hover, QFrame#surface QPushButton#quietButton:hover {
    color: #ffffff; background: #35413d;
}
QFrame#surface QPushButton#primary:enabled { color: #122a22; background: #74d8bb; border-color: #74d8bb; }
QFrame#surface QPushButton#primary:hover:enabled { background: #92e7cd; }
QFrame#surface QPushButton#move { background: transparent; border: 1px solid transparent; }
QFrame#surface QPushButton#move:hover { background: #2c3834; }
QFrame#surface QPushButton#move:checked { background: #30453d; border-color: #739c8b; }
QFrame#surface QPushButton#move:checked QLabel#coordinate { color: #9de8d0; }
QFrame#surface QPushButton#move QLabel#ordinal { color: #a5b4ac; }
QFrame#surface QPushButton:focus, QFrame#surface QPushButton#move:focus,
QFrame#surface QPushButton#quietButton:focus, QFrame#surface QPushButton#windowButton:focus,
QFrame#header QPushButton:focus, QFrame#stage QPushButton#viewTab:focus { border: 1px solid #a2edda; }
QFrame#surface QFrame#actions { border-top: 1px solid #414e48; }
QFrame#surface QPushButton#stop { color: #ffffff; background: #863d38; border-color: #ad655e; }
"""

HUD_STYLESHEET = _COMMON + _DARK

PANEL_STYLESHEET = (
    _COMMON
    + """
QMainWindow, QFrame#inspector, QTabWidget::pane { background: #f5f6f2; color: #202a26; }
QWidget { color: #202a26; }
QFrame#header { border-bottom: 1px solid #3c4944; }
QFrame#stage { border: none; }
QLabel#stageTitle { color: #eff5f1; }
QFrame#stage QPushButton#viewTab { background: transparent; color: #b6c3bd; border-color: transparent; }
QFrame#stage QPushButton#viewTab:checked { background: #384641; color: #eef4f1; border-color: #55655e; }
QFrame#stage QPushButton#viewTab:hover { background: #303e38; }
QLabel#emptyBoard { color: #a4b5ac; font-size: 17px; }
QLabel#state { font-size: 22px; font-weight: 600; }
QLabel#stepTitle { font-size: 14px; font-weight: 600; }
QLabel#secondary { color: #53625a; }
QLabel#runMode { font-weight: 600; font-size: 15px; }
QFrame#actions { border-top: 1px solid #c9d2ca; }
QTabWidget::pane { border: 0; border-top: 1px solid #c9d2ca; }
QTabBar { background: #f5f6f2; }
QTabBar::tab {
    background: #f5f6f2; color: #526057; padding: 8px 11px; border-bottom: 2px solid transparent;
}
QTabBar::tab:selected { color: #154e3c; border-bottom: 2px solid #25735b; }
QTabBar::tab:hover { background: #e7ece6; }
QPushButton { background: #f9faf7; border-color: #adbab0; }
QPushButton:hover { background: #e7ede7; }
QPushButton#primary { background: #226650; color: white; border-color: #226650; }
QPushButton#primary:hover { background: #19553f; }
QPushButton:disabled, QPushButton#primary:disabled {
    color: #637068; background: #e4e9e2; border-color: #cbd4cb;
}
QPushButton#stop { background: #8c423b; color: white; }
QPushButton#move { background: transparent; border: 1px solid transparent; border-bottom-color: #d5dcd3; }
QPushButton#move QLabel { font-size: 14px; }
QPushButton#move QLabel#coordinate { font-size: 18px; }
QPushButton#move:hover { background: #e9eee7; }
QPushButton#move:checked { background: #dfede4; border-color: #81a18e; }
QPushButton#move QLabel#ordinal { color: #59695e; }
QPushButton#move:checked QLabel#coordinate { color: #1c5e46; }
QPlainTextEdit {
    background: #ffffff; color: #27322c; padding: 4px; border: 1px solid #acb9ae; border-radius: 2px;
    selection-background-color: #2c7358; selection-color: white;
}
QPlainTextEdit { font-family: "Consolas"; font-size: 12px; }
QPushButton:focus, QPushButton#move:focus, QPlainTextEdit:focus { border: 1px solid #276d54; }
"""
    + _DARK
)
