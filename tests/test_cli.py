from __future__ import annotations

from pathlib import Path

import pytest
from PIL import Image

from blockpuzzle_bot.cli import _parser, main

FIXTURES = Path(__file__).parent / "fixtures"


def test_parser_rejects_non_positive_beam() -> None:
    with pytest.raises(SystemExit):
        _parser().parse_args(["analyze", "frame.png", "--beam-width", "0"])


def test_parser_rejects_confidence_outside_unit_interval() -> None:
    with pytest.raises(SystemExit):
        _parser().parse_args(["play", "--confidence", "1.1"])


def test_saved_fixture_analysis_cli(capsys: pytest.CaptureFixture[str]) -> None:
    exit_code = main(
        [
            "analyze",
            str(FIXTURES / "mid-game.png"),
            "--beam-width",
            "100",
        ]
    )

    output = capsys.readouterr().out
    assert exit_code == 0
    assert "board:" in output
    assert "slot 1:" in output
    assert "search:" in output


def test_blank_image_cli_fails_cleanly(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    image_path = tmp_path / "blank.png"
    Image.new("RGB", (800, 600), "black").save(image_path)

    exit_code = main(["analyze", str(image_path)])

    output = capsys.readouterr().out
    assert exit_code == 2
    assert "Stopped:" in output
