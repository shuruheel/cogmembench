"""The frozen scores of the committed natural-mode runs.

``committed_scores`` rescoring the raw trials in ``results/raw/natural-bank-20261112`` must
reproduce ``tests/fixtures/scoring-natural-v1-golden.json`` exactly, and under natural-v2
``tests/fixtures/scoring-natural-v2-golden.json``. Judged scores use the recorded verdicts
only; no model is called. To change a scoring rule, add a version to
``outcome_v2.SCORING_VERSIONS``, regenerate with ``python -m cogmembench.evaluators.freeze
--scoring-version <version> --write <new golden file>``, and restate the published numbers
(docs/SCORING.md).
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any

from ..scenarios.schema import load_jsonl
from .judged import CachedVerdicts
from .outcome_v2 import SCORING_VERSION, SCORING_VERSIONS, evaluate_outcome_v2

ROOT = Path(__file__).resolve().parents[2]
RUNS = ROOT / "results" / "raw" / "natural-bank-20261112"
WORLDS = ROOT / "scenarios" / "diagnostic" / "natural-bank-20261112"
VERDICTS = ROOT / "results" / "judged" / "verdicts-20261112.jsonl"


class _UnjudgedRecorder:
    """Recorded verdicts, and a list of the questions that have none.

    Temporary: p4-judged replaces it with ``judge_ledger.LedgerJudge(assume=False)``. A
    missing verdict returns a provisional ``False`` so scoring can finish; the caller then
    reports that trial's judged score as ``None``. The provisional value is never published.
    """

    def __init__(self, judge: Any) -> None:
        self._judge = judge
        self.missing: list[dict[str, str]] = []

    def __call__(self, field: str, expected: str, actual: str, rivals: tuple[str, ...]) -> bool:
        try:
            return self._judge(field, expected, actual, rivals)
        except LookupError:
            self.missing.append({"field": field, "expected": expected, "actual": actual})
            return False


def committed_scores(scoring_version: str = SCORING_VERSION) -> list[dict[str, Any]]:
    """One row per committed trial: run, world, arm, deterministic and judged accuracy.

    Under natural-v1 a missing verdict is an error (``LookupError``). Under a later version an
    answer that the new rule reads differently may need a verdict nobody recorded: that row's
    judged score is ``None`` and ``unjudged`` lists the fields. It is never guessed.
    """
    if scoring_version not in SCORING_VERSIONS:
        raise ValueError(f"unknown scoring version {scoring_version!r}")
    cached = CachedVerdicts(VERDICTS)
    rows = []
    for path in sorted(RUNS.glob("*.jsonl")):
        run, world = path.stem.split("-", 1)
        scenario = load_jsonl(WORLDS / f"{world}.jsonl")[0]
        for line in path.read_text(encoding="utf-8").splitlines():
            trial = json.loads(line)
            if scoring_version == "natural-v1":
                metrics = evaluate_outcome_v2(trial, scenario, cached)["metrics"]
                missing: list[dict[str, str]] = []
            else:
                judge = _UnjudgedRecorder(cached)
                metrics = evaluate_outcome_v2(
                    trial, scenario, judge, scoring_version=scoring_version
                )["metrics"]
                missing = judge.missing
            row = {
                "run": run,
                "world": world,
                "arm": trial["condition"],
                "answer_accuracy": round(metrics["answer_accuracy"], 4),
                "answer_accuracy_judged": (
                    None if missing else round(metrics["answer_accuracy_judged"], 4)
                ),
            }
            if missing:
                row["unjudged"] = missing
            rows.append(row)
    return rows


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="cogmembench.evaluators.freeze")
    parser.add_argument("--write", type=Path, help="write the scores to this golden file")
    parser.add_argument(
        "--scoring-version", choices=SCORING_VERSIONS, default=SCORING_VERSION
    )
    args = parser.parse_args(argv)
    document = {
        "scoring_version": args.scoring_version,
        "trials": committed_scores(args.scoring_version),
    }
    text = json.dumps(document, indent=1) + "\n"
    if args.write:
        args.write.write_text(text, encoding="utf-8")
    else:
        print(text, end="")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
