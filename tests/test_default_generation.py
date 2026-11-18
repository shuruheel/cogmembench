"""Default generation stays byte-identical to the committed bank.

This is the only byte-identity test for ``scenarios/diagnostic/natural-bank-20261112``. A package
that adds generation flags appends one row to ``DEFAULT_FLAG_ROWS`` holding its new flags at their
defaults, instead of adding its own copy of this test.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from cogmembench.cli import main

ROOT = Path(__file__).resolve().parents[1]
BANK = ROOT / "scenarios" / "diagnostic" / "natural-bank-20261112"

# Both recipes reproduce the committed bank (confirmed 2026-11-17): the bank keeps variants
# 00, 03 and 06 of each family, which seven and nine variants generate identically.
BANK_RECIPE = [
    "generate", "--generator-version", "cognitive-v2", "--scale", "smoke", "--seed", "20261112",
    "--v2-variants", "7", "--history-pressure", "tiered",
]  # fmt: skip
BANK_RECIPE_DEVELOPMENT = [
    "generate", "--generator-version", "cognitive-v2", "--scale", "development", "--seed",
    "20261112", "--v2-variants", "9", "--history-pressure", "tiered",
]  # fmt: skip
BANK_RECIPES = {"smoke-7": BANK_RECIPE, "development-9": BANK_RECIPE_DEVELOPMENT}

# One row per package: its new generation flags at their defaults. ``[]`` is no extra flags.
DEFAULT_FLAG_ROWS: list[list[str]] = [
    [],
    ["--answer-schema", "1"],  # p2-reader
    ["--recursive-variant", "classic"],  # p1b-recursive
    ["--subject-references", "identifier", "--session-turns", "1"],  # p1-worlds
]


def _generated_lines(tmp_path: Path, recipe: list[str], flags: list[str]) -> dict[str, str]:
    path = tmp_path / "worlds.jsonl"
    assert main([*recipe, *flags, "--output", str(path)]) == 0
    return {
        json.loads(line)["public"]["scenario_id"]: line
        for line in path.read_text(encoding="utf-8").splitlines()
    }


def test_bank_is_committed() -> None:
    assert len(sorted(BANK.glob("*.jsonl"))) == 9


@pytest.mark.parametrize("recipe", list(BANK_RECIPES), ids=list(BANK_RECIPES))
@pytest.mark.parametrize("flags", DEFAULT_FLAG_ROWS, ids=lambda flags: " ".join(flags) or "none")
def test_default_generation_reproduces_bank(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], recipe: str, flags: list[str]
) -> None:
    lines = _generated_lines(tmp_path, BANK_RECIPES[recipe], flags)
    capsys.readouterr()
    for file in sorted(BANK.glob("*.jsonl")):
        assert file.stem in lines, f"{recipe} {flags} did not generate {file.stem}"
        assert (lines[file.stem] + "\n").encode("utf-8") == file.read_bytes(), (
            f"{recipe} {flags} changed the bytes of {file.name}"
        )
