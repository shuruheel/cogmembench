"""Keep README.md and docs/appendix/README.md consistent with the code and the docs folder."""

from __future__ import annotations

import re
import shlex
from pathlib import Path

import pytest

from cogmembench.cli import build_parser

ROOT = Path(__file__).resolve().parents[1]
README = ROOT / "README.md"
APPENDIX = ROOT / "docs" / "appendix" / "README.md"
RECORD = ROOT / "results" / "aggregated" / "natural-bank-20261112.md"

FENCE = re.compile(r"^```[^\n]*\n(.*?)^```", re.MULTILINE | re.DOTALL)
LINK = re.compile(r"\]\(([^)\s]+)\)")


def _commands(path: Path) -> list[list[str]]:
    commands = []
    for block in FENCE.findall(path.read_text(encoding="utf-8")):
        joined = re.sub(r"\\\n\s*", " ", block)
        for line in joined.splitlines():
            line = line.strip()
            if line.startswith("cogmembench "):
                commands.append(shlex.split(line)[1:])
    return commands


def _relative_links(path: Path) -> list[str]:
    links = []
    for target in LINK.findall(path.read_text(encoding="utf-8")):
        if re.match(r"^[a-z]+:", target) or target.startswith("#"):
            continue
        links.append(target.split("#", 1)[0])
    return links


@pytest.mark.parametrize("path", [README, APPENDIX], ids=["readme", "appendix"])
def test_readme_commands_parse(path: Path) -> None:
    commands = _commands(path)
    assert commands, f"no cogmembench command found in {path.name}"
    parser = build_parser()
    for argv in commands:
        try:
            parser.parse_args(argv)
        except SystemExit as exc:  # argparse reports errors by exiting
            pytest.fail(f"{path.name}: `cogmembench {' '.join(argv)}` does not parse ({exc})")


def test_readme_local_run_uses_controls_in_natural_mode() -> None:
    run = next(argv for argv in _commands(README) if argv[0] == "run-cognitive-v2")
    args = build_parser().parse_args(run)
    assert args.model == "deterministic-v1"
    assert args.adapter == "bm25-content"
    assert args.operating_mode == "natural"
    assert args.conditions.split(",") == ["stateless", "transcript-full", "automatic-passive"]
    assert args.results_root.startswith("artifacts/")


@pytest.mark.parametrize("path", [README, APPENDIX], ids=["readme", "appendix"])
def test_relative_links_resolve(path: Path) -> None:
    missing = [
        target for target in _relative_links(path) if not (path.parent / target).resolve().exists()
    ]
    assert not missing, f"{path.name} links to missing files: {missing}"


def test_every_doc_is_reachable_from_the_readme_or_the_appendix() -> None:
    linked = {
        (path.parent / target).resolve()
        for path in (README, APPENDIX)
        for target in _relative_links(path)
    }
    docs = sorted((ROOT / "docs").glob("*.md"))
    assert docs
    unreachable = [doc.name for doc in docs if doc.resolve() not in linked]
    assert not unreachable, f"docs not linked from README.md or the appendix: {unreachable}"


def test_the_appendix_keeps_the_record_store_sections() -> None:
    text = APPENDIX.read_text(encoding="utf-8")
    for heading in (
        "### Why this benchmark exists",
        "### What is evaluated",
        "### Experimental structure",
        "### Design controls that matter",
        "### Five-minute local run",
        "### Supported adapters",
        "### Repository map",
        "### MindGraph relationship and governance",
    ):
        assert heading in text, heading
    for adapter in ("reference", "flat", "summary", "vector", "hybrid", "mindgraph-v2",
                    "mindgraph-native-v2", "mem0-oss", "zep-cloud", "cognee"):
        assert f"| `{adapter}` |" in text, adapter
    readme = README.read_text(encoding="utf-8")
    assert "## Why this benchmark exists" not in readme
    assert "docs/appendix/README.md" in readme


def _table_rows(text: str, after: str) -> list[list[str]]:
    section = text.split(after, 1)[1]
    rows = []
    for line in section.splitlines():
        if not line.startswith("|"):
            if rows:
                break
            continue
        cells = [cell.strip() for cell in line.strip("|").split("|")]
        if re.fullmatch(r"\d\.\d\d", cells[-1]):
            rows.append(cells)
    return rows


def test_readme_numbers_come_from_the_record() -> None:
    readme = README.read_text(encoding="utf-8")
    record = RECORD.read_text(encoding="utf-8")
    rows = _table_rows(readme, "## Where it stands")
    assert len(rows) == 7
    for label, *numbers in rows:
        assert len(numbers) == 4, label
        if "2026-11-15" in label:
            bitemporal, recursive, lineage, overall = numbers
            assert (
                f"bitemporal {bitemporal}, recursive {recursive}, decision lineage {lineage}"
                in record
            ), label
            assert f"**{overall}**" in record, label
        else:
            assert "| " + " | ".join(numbers) + " |" in record, label
