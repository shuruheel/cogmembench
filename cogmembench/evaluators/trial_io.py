"""Load run rows and worlds, match rows to the exact world they ran on, and rescore them.

This is the one place that reads trial JSONL, pairs rows with worlds and rescores them, so
reports, gates and comparisons agree on what a row is and which world it belongs to.

A row is matched by ``(scenario_id, scenario_public_hash)``. A row without a hash matches by id
only when that id names exactly one world. A row whose id is known but whose hash differs
always raises ``HashMismatch``: a report must be about these exact worlds.
"""

from __future__ import annotations

import hashlib
import json
from collections import defaultdict
from collections.abc import Iterable
from pathlib import Path
from typing import Any, Literal

from ..config import ROOT
from ..scenarios.schema import Scenario, load_jsonl
from .outcome_v2 import SCORING_VERSION, evaluate_outcome_v2

TRIAL_KEYS = ("trial_id", "scenario_id", "condition")
COMMITTED_WORLDS_DIR = Path("scenarios") / "diagnostic"


class HashMismatch(ValueError):
    """A row names a known world id but a public hash none of those worlds has."""


def _jsonl_files(paths: Iterable[Path | str]) -> list[Path]:
    """JSONL files from files or directories (searched recursively, in sorted order)."""
    files: list[Path] = []
    for raw in paths:
        path = Path(raw)
        if path.is_dir():
            found = sorted(path.rglob("*.jsonl"))
            if not found:
                raise ValueError(f"no JSONL files in {path}")
            files.extend(found)
        elif path.exists():
            files.append(path)
        else:
            raise ValueError(f"no such file: {path}")
    return files


def describe_inputs(paths: Iterable[Path | str]) -> list[dict[str, Any]]:
    """``{"path", "sha256", "rows"}`` for each JSONL file, so a report names its evidence."""
    described = []
    for file in _jsonl_files(paths):
        data = file.read_bytes()
        rows = sum(1 for line in data.decode("utf-8").splitlines() if line.strip())
        described.append(
            {"path": str(file), "sha256": hashlib.sha256(data).hexdigest(), "rows": rows}
        )
    return described


def load_trials(paths: Iterable[Path | str]) -> list[dict[str, Any]]:
    """Raw or evaluated run rows. Manifests and ledger rows (no trial id) are skipped."""
    trials: list[dict[str, Any]] = []
    for file in _jsonl_files(paths):
        for line in file.read_text(encoding="utf-8").splitlines():
            if not line.strip():
                continue
            row = json.loads(line)
            if isinstance(row, dict) and all(key in row for key in TRIAL_KEYS):
                trials.append(row)
    return trials


def load_scenarios(paths: Iterable[Path | str]) -> list[Scenario]:
    """Worlds from JSONL files or directories of them."""
    scenarios: list[Scenario] = []
    for file in _jsonl_files(paths):
        scenarios.extend(load_jsonl(file))
    return scenarios


def index_by_public_hash(scenarios: Iterable[Scenario]) -> dict[str, Scenario]:
    """Worlds keyed by public hash; the first of identical worlds wins."""
    index: dict[str, Scenario] = {}
    for scenario in scenarios:
        index.setdefault(scenario.public_hash(), scenario)
    return index


def match_trials(
    trials: Iterable[dict[str, Any]],
    scenarios: Iterable[Scenario],
    *,
    unmatched: Literal["raise", "skip"] = "raise",
) -> list[tuple[dict[str, Any], Scenario]]:
    """Pair each row with the world it ran on, in row order.

    ``unmatched`` decides what happens to a row whose world cannot be identified: an unknown id,
    or a row without a hash whose id names several worlds. ``"raise"`` raises ``ValueError``;
    ``"skip"`` drops the row. A known id with a different hash always raises ``HashMismatch``.
    Invalid rows are returned like any other; callers filter them.
    """
    if unmatched not in ("raise", "skip"):
        raise ValueError(f"unmatched must be 'raise' or 'skip', not {unmatched!r}")
    by_hash = index_by_public_hash(scenarios)
    hashes_by_id: dict[str, list[str]] = defaultdict(list)
    for digest, scenario in by_hash.items():
        hashes_by_id[scenario.public.scenario_id].append(digest)

    pairs: list[tuple[dict[str, Any], Scenario]] = []
    for trial in trials:
        scenario_id = trial["scenario_id"]
        digest = trial.get("scenario_public_hash")
        known = hashes_by_id.get(scenario_id, [])
        problem: str | None = None
        if not known:
            problem = f"trial {trial.get('trial_id')!r} names unknown world {scenario_id!r}"
        elif digest is None:
            if len(known) == 1:
                pairs.append((trial, by_hash[known[0]]))
                continue
            problem = (
                f"trial {trial.get('trial_id')!r} has no public hash and id {scenario_id!r} "
                f"names {len(known)} worlds"
            )
        elif digest not in known:
            raise HashMismatch(
                f"trial {trial.get('trial_id')!r} ran on world {scenario_id!r} with public hash "
                f"{str(digest)[:12]}, which no given world has; a report must be about these "
                "exact worlds"
            )
        else:
            pairs.append((trial, by_hash[digest]))
            continue
        if unmatched == "raise":
            raise ValueError(problem)
    return pairs


def rescore(
    trial: dict[str, Any],
    scenario: Scenario,
    *,
    judge: Any = None,
    scoring_version: str = SCORING_VERSION,
) -> dict[str, Any]:
    """The outcome evaluation of ``trial`` on ``scenario`` under ``scoring_version``."""
    return evaluate_outcome_v2(trial, scenario, judge, scoring_version=scoring_version)


def world_set_sha256(public_hashes: Iterable[str]) -> str:
    """sha256 of the sorted distinct public hashes joined by newlines."""
    return hashlib.sha256("\n".join(sorted(set(public_hashes))).encode()).hexdigest()


def committed_worlds(root: Path = ROOT) -> dict[str, Scenario]:
    """Every committed diagnostic world, keyed by public hash.

    Keyed by hash, not id: the bank and nickname worlds share ids.
    """
    return index_by_public_hash(load_scenarios([Path(root) / COMMITTED_WORLDS_DIR]))
