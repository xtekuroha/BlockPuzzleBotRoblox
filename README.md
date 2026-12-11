<p align="center">
  <img src="docs/assets/logo.svg" width="96" alt="BlockPuzzleBotRoblox logo">
</p>

<h1 align="center">BlockPuzzleBotRoblox</h1>

<p align="center"><em>Computer vision and move planning for the Classic 8×8 block puzzle in Roblox.</em></p>

<p align="center">
  <a href="README.ru.md">Русский</a>
</p>

<p align="center">
  <a href="#overview">Overview</a> ·
  <a href="#screenshots--demo">Demo</a> ·
  <a href="#architecture">Architecture</a> ·
  <a href="#getting-started">Getting Started</a> ·
  <a href="#usage">Usage</a> ·
  <a href="#configuration">Configuration</a>
</p>

<p align="center">
  <img src="https://img.shields.io/badge/Python-3.10%2B-3776AB?style=flat-square&logo=python&logoColor=white" alt="Python 3.10+">
  <img src="https://img.shields.io/badge/Windows-10%2F11-0078D4?style=flat-square&logo=windows&logoColor=white" alt="Windows 10 and 11">
  <img src="https://img.shields.io/badge/NumPy-2.2.6-013243?style=flat-square&logo=numpy&logoColor=white" alt="NumPy 2.2.6">
  <img src="https://img.shields.io/badge/PyQt6-6.12.1-41CD52?style=flat-square&logo=qt&logoColor=white" alt="PyQt6 6.12.1">
  <a href="LICENSE"><img src="https://img.shields.io/badge/License-MIT-2F6F9F?style=flat-square" alt="MIT License"></a>
</p>

## Overview

BlockPuzzleBotRoblox reads the board and up to three tray pieces from a screenshot or a captured game window. It searches for a way to place the whole tray, accounting for rows and columns that clear between moves. The result includes the piece order and the destination of each piece.

Use the CLI to inspect a saved frame, the compact overlay to follow moves alongside the game, or the diagnostic panel to compare recognition against the source image. Both windows start in observation mode. Mouse input requires a separate opt-in.

## Screenshots & Demo

<p align="center">
  <img src="docs/assets/showcase.png" alt="Source frame, detected board and pieces, and suggested placements" width="100%">
</p>

<p align="center">
  <img src="docs/assets/demo.gif" alt="Saved-frame walkthrough from recognition to a plan in the compact overlay" width="720">
</p>

| Diagnostic panel · second move selected | Compact overlay · first move selected |
| --- | --- |
| ![Panel previewing the right tray piece at C6 and the resulting row clear](docs/assets/screenshots/application.png) | ![Overlay highlighting F6 for the middle tray piece](docs/assets/screenshots/dry-run.png) |

[Board and tray detection](docs/assets/screenshots/board-recognition.png) · [Annotated placement plan](docs/assets/screenshots/puzzle-solution.png)

## Features

- **Board recognition.** The detector locates the square border, samples the centre of each cell and reconstructs each tray piece from its coloured blocks. A low detection score blocks execution and clears the displayed plan.
- **Move search.** The solver tries different piece orders and legal placements. It scores completed lines and the space left for future shapes. Rotations and reflections are excluded.
- **Step preview.** Select any move to see the board as it would stand after earlier moves. The panel shows which rows or columns that move clears and how many cells remain occupied.
- **Optional mouse control.** The controller checks the active window and board before dragging, confirms the placement preview, then checks the board after release against the simulated result.

## Technology Stack

| Area | Technology | Used for |
| --- | --- | --- |
| Runtime | Python 3.10+ | CLI, 64-bit board representation and beam search |
| Vision | NumPy 2.2.6, Pillow 12.3.0 | Cell sampling, tray segmentation and annotated images |
| Desktop UI | PyQt6 6.12.1, Qt 6.12.0 | Overlay, diagnostic panel and background analysis |
| Window capture and input | Win32 `PrintWindow`, Pillow `ImageGrab`, Win32 `SendInput` | Window capture, desktop fallback and opt-in dragging |
| Packaging | setuptools | Editable installation, source archive and wheel |

The table lists the library versions used for the checks below. Installation constraints and the `gui` and `dev` extras are in [pyproject.toml](pyproject.toml).

## Architecture

```mermaid
flowchart LR
    File["Saved image"] --> Vision["analyze_image"]
    Capture["capture_screen"] --> Vision
    Vision --> Scene["Scene: board and tray"]
    Scene --> Check["scene_problem"]
    Check -->|valid| Search["solve_with_fallback"]
    Search --> Plan["SearchResult"]
    Plan --> CLI["CLI output"]
    Plan --> UI["Qt move preview"]
```

`Board` stores one bit per cell. A placement builds a mask for the piece, checks for overlap and clears all completed rows and columns together. At each search depth, the solver merges states with the same board and remaining shapes, then keeps the highest-ranked candidates within the beam.

In the GUI, `AnalysisThread` sends the captured scene and the finished plan separately, so the window can show the board while the search runs. `PlayThread` delegates execution to `Bot`, which captures fresh frames before moving the cursor. [Component map and execution flow](docs/architecture.md)

## Project Structure

```text
BlockPuzzleBotRoblox/
├── blockpuzzle_bot/
│   ├── cli.py
│   ├── vision.py
│   ├── model.py
│   ├── solver.py
│   ├── controller.py
│   ├── overlay.py
│   └── gui.py
├── docs/
│   ├── architecture.md
│   └── assets/
├── tests/
│   └── fixtures/
├── pyproject.toml
├── README.md
├── README.ru.md
└── LICENSE
```

## Getting Started

Open PowerShell in the project directory on 64-bit Windows. The commands below use Python 3.10.

```powershell
py -3.10 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -e ".[gui]"
```

For CLI-only use, install the core package with `python -m pip install -e .`. The sample below works with Roblox closed.

### Analyze a saved frame

```powershell
blockpuzzle analyze tests\fixtures\mid-game.png --annotate mid-game-plan.png
```

The CLI prints the board, the shapes detected in the tray and the placement order. For the included frame, the move list reads as follows.

```text
1. slot 2, ##/##/## -> row 6, col 6
2. slot 3, ###/..#/..# -> row 6, col 3
3. slot 1, #/#/# -> row 6, col 4
```

In the GUI these destinations are **F6**, **C6** and **D6**. Each coordinate marks the top-left corner of the shape’s bounding box. The second move completes row 6 and the third completes row 7. Open `mid-game-plan.png` to see all three placements on the captured frame.

## Usage

| Command | What it does |
| --- | --- |
| `blockpuzzle analyze IMAGE` | Reads a saved image and prints a plan. Add `--annotate PATH` to write the detection and move overlay. |
| `blockpuzzle play` | Reads the current game window, prints one plan and exits without moving the mouse. |
| `blockpuzzle-gui` | Opens the compact always-on-top overlay. Select a move to inspect its footprint. |
| `blockpuzzle-panel` | Opens the diagnostic panel. **Разметка** shows the captured frame and **Журнал** lists the board matrix, scores, timings and errors. |

### Overlay controls

| Key | Action |
| --- | --- |
| F7 | Show or hide the overlay |
| F8 | Analyze a fresh frame |
| F9 | Play the current tray once |
| F10 | Start or stop autoplay |
| F12 | Stop execution |

To start playback from the overlay, enable **Управление мышью** and wait for a complete plan. For a CLI session where automation is permitted, `blockpuzzle play --execute --once` plays the visible batch. Omitting `--once` keeps playback running for subsequent trays.

## Configuration

| Option | Default | Scope and effect |
| --- | --- | --- |
| `--beam-width` | `1000` | `analyze`, `play`. Number of candidate states the bounded search retains. |
| `--confidence` | `0.22` | `analyze`, `play`. Minimum board-recognition score. Tray pieces have a separate threshold of `0.22`. |
| `--annotate PATH` | Off | `analyze`. Saves a diagnostic image and creates the parent directory if necessary. |
| `--fixed-search` | Off | `play`. Keeps the requested beam width for the whole search. |
| `--drag-seconds` | `0.32` | `play`. Duration in seconds of a pointer movement while aiming. |
| `--cursor-lift` | `1.40` | `play`. Vertical distance from the shape centre to the pointer, in board cells. |
| `--settle-timeout` | `2.5` | `play`. Seconds allowed for the board to settle or match the expected state. |
| `--debug-dir PATH` | Off | `play`. Writes annotated captures of the scenes used for planning. |

The panel’s **Настройки** tab offers beam widths of 300, 1000 and 4000, or a custom value from 30 to 10000. With adaptive search enabled, a narrower beam is retried at 4000 if it finds no plan, the board has at least 32 occupied cells, or the result leaves a probe shape without a legal placement.

## Testing & Code Quality

```powershell
python -m pip install -e ".[gui,dev]"
python -m pytest
ruff check blockpuzzle_bot tests
ruff format --check blockpuzzle_bot tests
mypy
python -m build
```

The vision tests use saved frames of an empty board, a mid-game position, a board after a clear and a capture at 125% DPI. Controller tests simulate capture and mouse input. GUI tests check input gating and the board preview after earlier moves clear a line.

Local check for version 0.2.0 used Windows x64 and Python 3.10.0. All 66 tests passed. Ruff passed lint and formatting checks. mypy checked the four configured core modules. The Windows CI workflow also analyzes a fixture and builds the distribution packages. [CI workflow](.github/workflows/ci.yml)

## Performance

Solver-only measurements for version 0.2.0 on an AMD Ryzen 7 9700X, Windows 11 Pro x64 (build 26300), CPython 3.10.0. The input was `mid-game.png` with 13 occupied cells and three pieces. Each width ran in a separate process. The table gives the median of seven searches after one warm-up on the same board. Capture, recognition and rendering are excluded.

| Beam width | Placements examined | Lines cleared | Median search time |
| ---: | ---: | ---: | ---: |
| 300 | 10,512 | 2 | 64.4 ms |
| 1000 | 20,150 | 2 | 82.5 ms |
| 4000 | 34,461 | 2 | 101.3 ms |

All three widths produced the same move sequence on this board. A wider beam can make a difference on positions where a promising first move leaves no room for the rest of the tray.

## Compatibility & Limitations

- Window capture, global hotkeys and mouse input use Win32. The target platforms are 64-bit Windows 10 and 11.
- Recognition expects a dark Classic 8×8 board with a light border and the tray directly below it. Keep both visible. If direct window capture fails, the program reads the desktop, where other windows can obscure the board.
- Beam search can discard a placement that leads to a solution. If a valid frame yields no complete plan, try a wider beam. For `analyze`, exit code `2` indicates a recognition failure or rejected scene. A valid scene with no surviving plan prints a message and returns `0`.

## License

This project is licensed under the [MIT License](LICENSE).
