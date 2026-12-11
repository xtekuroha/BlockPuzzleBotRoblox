from __future__ import annotations

import argparse
from pathlib import Path

from PIL import Image

from . import enable_dpi_awareness
from .controller import Bot, BotConfig
from .solver import solve_with_fallback
from .vision import DEFAULT_CONFIDENCE_THRESHOLD, VisionError, analyze_image, scene_problem
from .vision_debug import annotate


def _positive_int(value: str) -> int:
    parsed = int(value)
    if parsed < 1:
        raise argparse.ArgumentTypeError("must be at least 1")
    return parsed


def _positive_float(value: str) -> float:
    parsed = float(value)
    if parsed <= 0:
        raise argparse.ArgumentTypeError("must be greater than 0")
    return parsed


def _nonnegative_float(value: str) -> float:
    parsed = float(value)
    if parsed < 0:
        raise argparse.ArgumentTypeError("must be zero or greater")
    return parsed


def _confidence(value: str) -> float:
    parsed = float(value)
    if not 0.0 <= parsed <= 1.0:
        raise argparse.ArgumentTypeError("must be between 0 and 1")
    return parsed


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Computer-vision and puzzle-solving toolkit for an 8x8 block puzzle"
    )
    subparsers = parser.add_subparsers(dest="command", required=True)

    analyze = subparsers.add_parser("analyze", help="analyze a saved screenshot without clicking")
    analyze.add_argument("image", type=Path)
    analyze.add_argument("--annotate", type=Path, help="save a diagnostic overlay")
    analyze.add_argument("--beam-width", type=_positive_int, default=1000)
    analyze.add_argument("--confidence", type=_confidence, default=DEFAULT_CONFIDENCE_THRESHOLD)

    play = subparsers.add_parser("play", help="analyze the live screen and optionally play")
    play.add_argument(
        "--execute",
        action="store_true",
        help="send mouse events; omitted means a read-only dry-run",
    )
    play.add_argument("--once", action="store_true", help="play only the current batch")
    play.add_argument("--beam-width", type=_positive_int, default=1000)
    play.add_argument("--drag-seconds", type=_positive_float, default=0.32)
    play.add_argument("--settle-timeout", type=_positive_float, default=2.5)
    play.add_argument("--confidence", type=_confidence, default=DEFAULT_CONFIDENCE_THRESHOLD)
    play.add_argument(
        "--cursor-lift",
        type=_nonnegative_float,
        default=1.40,
        help="pointer distance below the dragged shape, measured in board cells",
    )
    play.add_argument("--debug-dir", type=Path)
    play.add_argument(
        "--fixed-search",
        action="store_true",
        help="disable the automatic wider retry on missing or risky plans",
    )

    subparsers.add_parser("gui", help="open the compact always-on-top HUD")
    subparsers.add_parser("panel", help="open the diagnostic desktop panel")
    return parser


def _analyze(args: argparse.Namespace) -> int:
    with Image.open(args.image) as source:
        image = source.convert("RGB")
    scene = analyze_image(image)
    print(f"board: {scene.board_rect} score={scene.board_confidence:.2f}")
    print(scene.board.render())
    for piece in scene.pieces:
        print(f"slot {piece.slot + 1}: {piece.shape.compact()} score={piece.confidence:.2f}")

    problem = scene_problem(scene, args.confidence)
    result = None
    if problem is None:
        result = solve_with_fallback(
            scene.board,
            tuple(piece.shape for piece in scene.pieces),
            args.beam_width,
        )
        if result is None:
            print("no complete plan survived the configured search beam")
        else:
            print(Bot.describe_plan(scene, result))
    else:
        print(f"detection rejected: {problem}")
    if args.annotate:
        args.annotate.parent.mkdir(parents=True, exist_ok=True)
        annotate(image, scene, args.annotate, result)
        print(f"diagnostic overlay: {args.annotate}")
    return 0 if problem is None else 2


def _open_gui(command: str) -> int:
    try:
        if command == "gui":
            from .overlay import run_overlay

            return run_overlay()
        from .gui import run_gui

        return run_gui()
    except ImportError:
        print('PyQt6 is required for the desktop UI. Install it with: pip install -e ".[gui]"')
        return 2


def main(argv: list[str] | None = None) -> int:
    enable_dpi_awareness()
    args = _parser().parse_args(argv)
    try:
        if args.command == "analyze":
            return _analyze(args)
        if args.command in ("gui", "panel"):
            return _open_gui(args.command)
        Bot(
            BotConfig(
                execute=args.execute,
                once=args.once,
                beam_width=args.beam_width,
                drag_seconds=args.drag_seconds,
                settle_timeout=args.settle_timeout,
                confidence_threshold=args.confidence,
                cursor_lift_cells=args.cursor_lift,
                adaptive_search=not args.fixed_search,
                debug_dir=args.debug_dir,
            )
        ).run()
        return 0
    except (VisionError, RuntimeError, KeyboardInterrupt) as exc:
        print(f"Stopped: {exc}")
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
