# Architecture

This document describes the implementation that ships in this repository. It does not describe a hypothetical cross-platform backend or a cloud service.

## Purpose and boundaries

BlockPuzzleBotRoblox separates four concerns:

1. **Perception** turns one RGB frame into a validated `Scene`.
2. **Modelling** represents the board, pieces and placement results without platform dependencies.
3. **Search** evaluates complete batches of visible pieces with a deterministic bounded beam.
4. **Presentation and control** render state, coordinate background work, and optionally send Win32 input after explicit permission.

The following dependencies are not allowed:

- `model.py` and `solver.py` must not import PyQt6, Pillow, NumPy, Win32 modules or capture code.
- `vision.py` must not import Qt or input modules.
- `controller.py` may coordinate capture, vision, solver and input, but must not own puzzle mathematics or widget layout.
- UI modules must not duplicate recognition or solving logic.

This keeps the mathematical core testable on saved frames and pure board states.

## Component map

```mermaid
flowchart LR
    subgraph Presentation
        GUI[gui.py: diagnostic panel]
        HUD[overlay.py: compact HUD]
        Widgets[hud_widgets.py]
        Style[ui_style.py]
        Debug[vision_debug.py]
    end

    subgraph Background
        Workers[ui_workers.py]
        Controller[controller.py]
    end

    subgraph Perception
        Capture[screen_capture.py]
        Window[window_capture.py]
        Vision[vision.py]
        Aim[aiming.py]
    end

    subgraph Core
        Model[model.py]
        Solver[solver.py]
        Errors[control_errors.py]
    end

    subgraph Platform
        Input[mouse.py]
        Hotkeys[win32_overlay.py]
    end

    GUI --> Workers
    HUD --> Workers
    Workers --> Capture
    Workers --> Vision
    Workers --> Solver
    Workers --> Controller
    Capture --> Window
    Vision --> Model
    Solver --> Model
    Controller --> Capture
    Controller --> Vision
    Controller --> Solver
    Controller --> Aim
    Controller --> Input
    Aim --> Vision
    GUI --> Debug
    HUD --> Debug
    HUD --> Widgets
    HUD --> Style
    GUI --> Style
    HUD --> Hotkeys
```

## Image-to-result flow

```mermaid
sequenceDiagram
    participant UI as Qt interface
    participant W as AnalysisThread
    participant S as screen_capture
    participant V as vision.py
    participant P as scene_problem
    participant R as solver.py
    participant C as controller.py

    UI->>W: beam_width, cached rect/size/key
    W->>S: capture_screen()
    S-->>W: CapturedFrame(image, physical origin, source)
    W->>V: analyze_image(image, reusable rect)
    V-->>W: Scene(board, rect, pieces, scores)
    W->>P: validate scores, count, slots and bounds
    alt invalid scene
        P-->>W: reason
        W-->>UI: failed(reason)
    else valid scene
        W->>R: solve_with_fallback(board, shapes, beam)
        R-->>W: SearchResult or None
        W-->>UI: captured then planned
        UI-->>UI: action buttons enabled only for a matching plan
    end
    opt user enables live input and requests a plan
        UI->>C: PlayThread(execute=True)
        C->>S: fresh capture and focus checks
        C->>V: re-read board and expected piece
        C->>C: drag, two-frame aim confirmation, post-move verification
    end
```

## Module responsibilities

| Module | Owns | Does not own |
| --- | --- | --- |
| `model.py` | Board bits, shape normalization, legal placement, simultaneous line clearing | Capture, UI, input |
| `solver.py` | State enumeration, deduplication, beam heuristic, future probe score, adaptive fallback | Roblox, Qt, pointers |
| `vision.py` | `Rect`, `DetectedPiece`, `Scene`, board location, cell reading, tray detection, scene validation | UI rendering |
| `vision_debug.py` | Annotated overlays and diagnostic PNG output | Recognition thresholds or planning |
| `screen_capture.py` | `CapturedFrame`, direct-window-first capture, desktop fallback | Window enumeration details |
| `window_capture.py` | Win32 window discovery, focus attempt, `PrintWindow`, DIB extraction, resource release | Puzzle logic |
| `aiming.py` | Target geometry, pickup candidates, hover preview inference, image/physical rectangle conversion | Mouse state machine |
| `mouse.py` | Absolute virtual-desktop movement, button events, small safe delays | Board verification |
| `control_errors.py` | Exception hierarchy shared by input and controller paths | Presentation |
| `controller.py` | Capture, confidence gates, planning, fresh-state checks, execution/retry/stop state machine | Widgets and solver internals |
| `ui_workers.py` | QThread boundaries, timing payloads, exception-to-signal conversion | Widget layout |
| `hud_widgets.py` | Painted mini board, plan rows, compact brand mark | Domain state |
| `overlay.py` | Compact HUD lifecycle, hotkeys, dry-run/live labels, action enabling | Vision algorithms |
| `win32_overlay.py` | Async key polling and native mouse pass-through | Qt layout |
| `gui.py` | Full diagnostic panel and operator controls | Recognition logic |
| `cli.py` | Command-line parsing and exit codes | UI internals |

## Board model

The board is a 64-bit integer. The cell at `(row, col)` uses bit:

```text
index = row * 8 + col
```

`Board.from_matrix()` accepts exactly eight rows of eight boolean/0-1 values. `Board(bits)` rejects values outside `0 .. 2^64 - 1`. `Board.to_matrix()` and `render()` are presentation helpers.

A `Shape` is a tuple of normalized cell coordinates. Validation requires:

- at least one cell;
- unique integer coordinates;
- a normalized position whose maximum row and column both fit inside 8×8.

`Board.can_place()` checks the four board boundaries first and then tests the shape mask against occupied bits. `Board.place()` raises for an illegal placement rather than returning a silent sentinel.

After the piece mask is OR-ed into the board, completed rows and completed columns are found independently. The clear mask is the union of all completed row and column masks. This means one placement can clear two or more lines, including a row and column that intersect at the placed piece. `PlacementResult` retains the ordered row and column indices and the cleared board.

## Search algorithm

`SearchResult` contains:

- `moves`: each original piece index, top-left row/column and shape;
- `final_board`;
- heuristic `score`;
- `lines_cleared`;
- `explored_placements`;
- `elapsed_ms`;
- `blocked_future_shapes`;
- effective `beam_width`.

### Enumeration and pruning

`solve_batch(board, pieces, beam_width)` enumerates piece orders and legal placements. A state contains the board bits, remaining piece indices, the move prefix and accumulated clears.

At each depth:

1. Distinct remaining shapes are considered once.
2. Duplicate resulting states are keyed by `(board_bits, sorted remaining shape cells)`.
3. The state with the higher accumulated line count wins a duplicate key.
4. After a non-final depth, states larger than the beam are sorted by `lines * 320 + quick_board_value(bits)` and truncated.

The last depth may create many completed states, so it evaluates only the strongest `beam_width` quick-score finalists with the more expensive probe-shape score. This limits the expensive future-fit calculation while preserving a deterministic winner among retained finalists.

### Evaluation

The cheap board value rewards:

- empty cells;
- the largest connected empty component;
- concentration of occupancy in rows and columns.

It penalizes:

- multiple disconnected empty components;
- isolated empty cells;
- many row/column edge transitions.

The final score adds a weighted future-fit estimate over 28 probe shapes, including difficult 3×3, 3×2, 5×1 and L-shaped pieces. The estimate is a heuristic proxy, not a model of the game’s actual future piece sequence.

### Determinism and failure semantics

Python dictionary insertion order, sorted shape keys and ordered placement loops make the same input and beam deterministic. Ties in the final score keep the first candidate produced by that ordering.

A narrow beam can prune a state that would lead to a complete plan. Therefore:

- a returned plan is legal and consumes every supplied piece;
- a `None` result under a narrow beam means no plan survived that beam;
- `None` is not a proof that the batch is impossible.

`solve_with_fallback()` retries at the deeper beam if the first result is missing, the board is crowded (`occupied >= 32`) or the first plan has blocked probe shapes. The CLI can turn the retry off with `--fixed-search`.

The solver does not rotate or flip pieces, does not see future game batches and does not claim optimality.

## Vision pipeline

### Frame validation

Every public vision entry point converts the image to a finite RGB NumPy array and rejects zero-sized frames. `analyze_image()` can reuse a cached board rectangle only when the caller also knows that the frame size is unchanged; otherwise it locates the board again.

A board rectangle must be:

- at least 32×32 pixels;
- approximately square (height/width ratio within 20%);
- fully inside the frame.

Cell patches must also be fully inside the frame. Supplied coordinates are not silently clamped.

### Board location

The locator downsamples the RGB frame by a scale-dependent step and builds a mask for dark, blue-dominant pixels. Connected components are filtered by:

- minimum side length relative to the frame;
- aspect ratio between 0.80 and 1.20;
- a density and squareness score;
- proximity to the expected centre.

The strongest coarse component becomes a square rect centred on the component. If the square is clipped by the frame edge, location fails rather than changing the board geometry.

The locator’s score is a heuristic shape/density score. A separately supplied `board_rect` is validated by `_board_border_confidence()`, which compares the edge band of the rectangle with the interior. A uniform dark rectangle therefore receives a near-zero board score instead of being accepted as an empty board.

### Cell reading

For each cell, the detector samples the central 36% of the cell and takes the maximum channel of the median RGB pixel. A cell is occupied when that value is at least `125`.

Board confidence is the minimum of:

- a margin score based on the 20th percentile distance from the threshold;
- the border-contrast score.

The number is a gate for the UI/controller, not a calibrated probability.

### Tray piece detection

The three slots are derived from fixed fractions of the board rectangle:

- slot centre x = board left + board width × (0.10 + slot × 0.40);
- slot centre y = board bottom + cell × 1.50;
- crop half-size = cell × 0.76.

Each crop is accepted only if it lies fully in the frame. The background is estimated from the crop border, pixels are separated by colour distance and saturation, and connected colour components are mapped to a normalized grid. An adaptive cell grid is used only when the component-based shape is unavailable. The resulting `DetectedPiece` stores its slot, shape, pixel bounds, anchor cell and heuristic score.

The detector assumes the visible piece tray is below the board, the pieces keep their visible orientation and the game theme has sufficiently saturated piece colours.

### Scene trust checks

`scene_problem()` rejects a scene when:

- the board score is non-finite, outside `[0, 1]`, or below the threshold;
- the piece count is not 1–3;
- slots are duplicated or outside `0, 1, 2`;
- a piece score is non-finite, outside `[0, 1]`, or below the threshold.

This function is used by both the controlled execution path and the UI analysis worker. A caller-supplied cached rectangle that fails border/score checks is re-analysed with full board location; if that also fails, the controller raises `VisionError` or enters a bounded watchdog loop in continuous mode. It never converts a rejected frame into an empty board and proceeds.

## Capture and coordinate handling

`capture_screen()` prefers `capture_window("Roblox")`. Direct capture uses Win32 GDI `PrintWindow` and extracts a top-down 32-bit DIB into an RGB Pillow image. Blank captures are rejected. Per-monitor DPI awareness is enabled before any window is created.

When direct capture raises `WindowCaptureError`, `capture_screen()` falls back to `ImageGrab.grab(all_screens=True)` and reports the fallback reason in `CapturedFrame.source`. The UI displays this source rather than hiding the fallback.

Two coordinate transformations are used:

- `physical_rect(rect, origin)`: adds the capture origin for pointer targeting.
- `image_rect(rect, origin)`: subtracts the origin for reading a known physical board rectangle from a desktop capture.

The left/top of a virtual desktop can be negative on multi-monitor systems. `Rect` does not enforce non-negative coordinates because it also represents physical desktop space; image-local validation happens at the point where a frame is indexed.

## Controller safety state machine

The dry-run path performs one scene validation and one solve, prints the plan and exits without constructing `Mouse`.

The optional execution path checks, in order:

1. A valid scene with 1–3 pieces and acceptable scores.
2. A complete plan from the solver.
3. The user stop event before any input.
4. The pointer is not in the emergency top-left zone.
5. The expected piece and board match a fresh capture immediately before mouse-down.
6. The target window is the foreground window, or the attempt fails.
7. The source piece visibly changes after mouse-down.
8. The game preview is inferred from the held-piece board or exact cell-difference pixels.
9. The same target is observed twice before mouse-up.
10. The post-drop board matches the modelled expected board on two consecutive frames.

If mouse-up has not happened, the piece is moved back to its source and the button is released. If a drag had no effect, the controller refreshes geometry and may try one other occupied pickup cell. An inconsistent post-drop board, a failed aim or an unexpected scene is a safe stop, not a cue to continue by coordinates.

## Timer and thread lifecycle

The Qt workers are `QThread` subclasses. Recognition and solving do not run on the GUI thread. The analysis worker emits:

- `captured(FrameData)` for immediate preview;
- `planned(FrameData, SearchResult | None)` for a completed plan;
- `failed(str)` for expected and unexpected worker failures.

The UI compares the current scene key `(board bits, piece cell tuples)` with the key associated with the displayed plan. If the scene changes or recognition fails, the plan is cleared and action buttons are disabled. The compact HUD retains a matching plan across periodic recaptures to avoid flicker; the diagnostic panel uses the same rule.

Closing a window stops timers, sets the cooperative stop event for live execution, requests interruption on analysis workers, and waits for them to finish. If a worker does not stop within the bounded timeout, the close event is rejected with a visible message instead of destroying a running `QThread`.

## Error handling

- Vision rejects invalid geometry, blank frames and inconsistent scene data with `VisionError`.
- Window enumeration and capture failures use `WindowCaptureError`.
- Input and controller failures use `ControlError` and its specific subclasses.
- Worker boundaries convert unexpected exceptions into a user-visible error signal; expected `VisionError`, `OSError`, `RuntimeError` and `ValueError` messages are passed through.
- CLI entry points catch expected runtime/vision failures and return status `2`. Uncaught programmer errors remain visible rather than being converted to success.

## Testing strategy

The test suite checks:

- model placement, overlap, boundaries, simultaneous clears, invalid shapes and invalid bitboards;
- solver legality, full-batch consumption, determinism, exact search on small reference states, fallback behavior and bitboard helper invariants;
- all four fixtures, board geometry, piece shapes, border-score rejection, blank/noise frames, low-confidence scores and invalid slots;
- controller dry-run behavior, capture loss, stop handling, geometry helpers and the unconfirmed-aim cleanup path;
- CLI argument validation, fixture analysis output and clean failure on a blank image;
- window-title ranking and action gating in both Qt interfaces.

Tests do not open a game window and do not send Win32 input.

## Extension points and tradeoffs

- A new vision regression belongs in `tests/fixtures/` plus a compact test in `test_vision.py`. Keep the fixture focused on one failure mode.
- A new solver heuristic must preserve the public `SearchResult` contract and be compared against the simulation and reference tests.
- A new UI state must derive from an actual `Scene` or `SearchResult`; do not add decorative confidence percentages or invented metrics.
- The project intentionally has one Windows platform path. A hypothetical second backend would not be justified without a working, tested target platform.
- The project intentionally uses a flat package instead of a framework-heavy architecture. Splitting a module further is justified only when it owns a distinct responsibility and reduces coupling.

## Known architectural limits

- The detector is colour- and layout-specific; it is not a general board-game OCR system.
- Piece segmentation relies on a fixed tray relationship and saturated colours.
- The solver’s score weights are hand-tuned and were not learned from a large labelled corpus.
- The bounded search is deterministic but not exact; global optimality is not guaranteed.
- `PrintWindow` can fail for some rendering backends, and desktop fallback can include occluding windows.
- Window discovery is title-based. Exact and prefix matches are ranked above substring matches, but another window with the same title can still be selected if it has a stronger match rank.
- The GUI includes a Russian-language operator interface while the README and architecture documentation are bilingual/English. There is no separate localization system because the project has only one interface language at this scope.
- License and fixture provenance remain organizational constraints, not code constraints. See the repository README.
