"""Rescore every committed natural-mode run under two scoring versions, offline.

Used to restate the numbers in docs/SCORING.md when a rule changes. No model is called:
judged scores come only from ``results/judged/verdicts-20261112.jsonl``, and a trial that
would need a verdict nobody recorded is reported as unjudged, never guessed.

Worlds are matched by each trial's ``scenario_public_hash`` through ``trial_io`` (the bank
and nickname worlds share scenario ids). A trial whose world is not committed is counted as
"not rescored", never dropped silently. Invalid trials (``valid: false``) are skipped and
counted.
"""

from __future__ import annotations

import argparse
import json
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any

from .equivalence import parse_json_object_tolerant
from .freeze import VERDICTS, _UnjudgedRecorder
from .judged import CachedVerdicts
from .outcome_v2 import SCORING_VERSION, SCORING_VERSIONS, evaluate_outcome_v2

ROOT = Path(__file__).resolve().parents[2]

# (label, raw glob relative to ROOT). The RD1 glob must stay ``rd1/live/*.jsonl``: the rest of
# ``rd1/`` holds ledger and replay rows that are not trials.
COMMITTED_NATURAL_RUNS = (
    ("bank, re-run, third", "results/raw/natural-bank-20261112/*.jsonl"),
    (
        "comparison (keyword search, MindGraph fourth, Supermemory)",
        "results/raw/natural-bank-20261112-comparison/*.jsonl",
    ),
    ("nickname", "results/raw/natural-bank-20261112-nickname/*.jsonl"),
    ("RD1 live", "results/raw/natural-bank-20261112-rd1/live/*.jsonl"),
    ("canaries 2026-11-10/11", "results/raw/natural-canary-2026111*.jsonl"),
)


def _trial_io() -> Any:
    try:
        from . import trial_io
    except ImportError as exc:  # pragma: no cover - only before p0-contracts merges
        raise RuntimeError("requires p0-contracts: cogmembench.evaluators.trial_io") from exc
    return trial_io


def _run_name(label: str, path: Path) -> str:
    # The bank directory holds three runs, named by the file prefix (bank-, rerun-, third-).
    return path.stem.split("-", 1)[0] if label.startswith("bank") else ""


def _score(trial: dict[str, Any], scenario: Any, version: str, cached: Any) -> tuple[float, float | None]:
    judge = _UnjudgedRecorder(cached)
    metrics = evaluate_outcome_v2(trial, scenario, judge, scoring_version=version)["metrics"]
    judged = None if judge.missing else float(metrics["answer_accuracy_judged"])
    return float(metrics["answer_accuracy"]), judged


def _mean(values: list[float | None]) -> float | None:
    if not values or any(value is None for value in values):
        return None
    return sum(values) / len(values)  # type: ignore[arg-type]


def compare(
    old: str = SCORING_VERSION,
    new: str = "natural-v2",
    *,
    root: Path = ROOT,
    runs: tuple[tuple[str, str], ...] = COMMITTED_NATURAL_RUNS,
    verdicts: Path = VERDICTS,
) -> dict[str, Any]:
    """Per committed run and arm: trials, means under both versions, changed trials, parses.

    ``runs`` and ``verdicts`` default to the committed record; tests pass their own.
    """
    for version in (old, new):
        if version not in SCORING_VERSIONS:
            raise ValueError(f"unknown scoring version {version!r}")
    trial_io = _trial_io()
    worlds = list(trial_io.committed_worlds(root).values())
    cached = CachedVerdicts(verdicts)
    report_runs = []
    for label, pattern in runs:
        groups: dict[tuple[str, str], list[dict[str, Any]]] = defaultdict(list)
        parses: Counter[str] = Counter()
        invalid = not_rescored = 0
        for path in sorted(root.glob(pattern)):
            rows = trial_io.load_trials([path])
            valid = [row for row in rows if row.get("valid", True)]
            invalid += len(rows) - len(valid)
            matched = trial_io.match_trials(valid, worlds, unmatched="skip")
            not_rescored += len(valid) - len(matched)
            for trial, scenario in matched:
                for answer in (trial.get("answers") or {}).values():
                    parses[parse_json_object_tolerant(answer)[1]] += 1
                arm = f"{trial['condition']}/{trial.get('backend', 'none')}"
                groups[(_run_name(label, path), arm)].append(
                    {
                        "trial_id": trial["trial_id"],
                        old: _score(trial, scenario, old, cached),
                        new: _score(trial, scenario, new, cached),
                    }
                )
        arms = []
        for (run, arm), rows in sorted(groups.items()):
            arms.append(
                {
                    "run": run,
                    "arm": arm,
                    "trials": len(rows),
                    **{
                        version: {
                            "answer_accuracy": _mean([row[version][0] for row in rows]),
                            "answer_accuracy_judged": _mean([row[version][1] for row in rows]),
                            "unjudged_trials": sum(row[version][1] is None for row in rows),
                        }
                        for version in (old, new)
                    },
                    "changed_trials": [
                        row["trial_id"] for row in rows if row[old] != row[new]
                    ],
                    # Judged under the old version, but the new rule reads an answer that needs
                    # a verdict nobody recorded. Reported, never guessed.
                    "newly_unjudged": [
                        row["trial_id"]
                        for row in rows
                        if row[old][1] is not None and row[new][1] is None
                    ],
                }
            )
        report_runs.append(
            {
                "label": label,
                "glob": pattern,
                "trials": sum(arm["trials"] for arm in arms),
                "invalid_skipped": invalid,
                "not_rescored": not_rescored,
                "parse_counts": dict(sorted(parses.items())),
                "arms": arms,
            }
        )
    return {"old": old, "new": new, "runs": report_runs}


def _cell(value: float | None) -> str:
    return "not judged" if value is None else f"{value:.2f}"


def _judged_cell(scores: dict[str, Any], trials: int) -> str:
    unjudged = scores["unjudged_trials"]
    if unjudged == 0:
        return _cell(scores["answer_accuracy_judged"])
    if unjudged == trials:
        return "not judged"
    return f"unjudged ({unjudged} of {trials})"


def render_markdown(report: dict[str, Any]) -> str:
    old, new = report["old"], report["new"]
    lines = [
        (
            f"| Run | Arm | Trials | {old} det. | {new} det. | {old} judged | {new} judged "
            "| Changed | Newly unjudged |"
        ),
        "|---|---|---:|---:|---:|---:|---:|---:|---:|",
    ]
    for run in report["runs"]:
        for arm in run["arms"]:
            name = f"{run['label']}{' / ' + arm['run'] if arm['run'] else ''}"
            lines.append(
                f"| {name} | {arm['arm']} | {arm['trials']} | "
                f"{_cell(arm[old]['answer_accuracy'])} | {_cell(arm[new]['answer_accuracy'])} | "
                f"{_judged_cell(arm[old], arm['trials'])} | "
                f"{_judged_cell(arm[new], arm['trials'])} | {len(arm['changed_trials'])} | "
                f"{len(arm['newly_unjudged'])} |"
            )
    return "\n".join(lines) + "\n"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="cogmembench.evaluators.version_diff")
    parser.add_argument("--old", choices=SCORING_VERSIONS, default=SCORING_VERSION)
    parser.add_argument("--new", choices=SCORING_VERSIONS, default="natural-v2")
    parser.add_argument("--markdown", action="store_true")
    args = parser.parse_args(argv)
    report = compare(args.old, args.new)
    print(render_markdown(report) if args.markdown else json.dumps(report, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
