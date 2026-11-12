"""The frozen scores of the committed natural-mode runs.

``committed_scores`` rescoring the raw trials in ``results/raw/natural-bank-20261112`` must
reproduce ``tests/fixtures/scoring-natural-v1-golden.json`` exactly. Judged scores use the
recorded verdicts only; no model is called. To change a scoring rule, bump
``outcome_v2.SCORING_VERSION``, regenerate with ``python -m cogmembench.evaluators.freeze
--write <new golden file>``, and restate the published numbers (docs/SCORING.md).
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any

from ..scenarios.schema import load_jsonl
from .judged import CachedVerdicts
from .outcome_v2 import SCORING_VERSION, evaluate_outcome_v2

ROOT = Path(__file__).resolve().parents[2]
RUNS = ROOT / "results" / "raw" / "natural-bank-20261112"
WORLDS = ROOT / "scenarios" / "diagnostic" / "natural-bank-20261112"
VERDICTS = ROOT / "results" / "judged" / "verdicts-20261112.jsonl"


def committed_scores() -> list[dict[str, Any]]:
    """One row per committed trial: run, world, arm, deterministic and judged accuracy."""
    judge = CachedVerdicts(VERDICTS)
    rows = []
    for path in sorted(RUNS.glob("*.jsonl")):
        run, world = path.stem.split("-", 1)
        scenario = load_jsonl(WORLDS / f"{world}.jsonl")[0]
        for line in path.read_text(encoding="utf-8").splitlines():
            trial = json.loads(line)
            metrics = evaluate_outcome_v2(trial, scenario, judge)["metrics"]
            rows.append(
                {
                    "run": run,
                    "world": world,
                    "arm": trial["condition"],
                    "answer_accuracy": round(metrics["answer_accuracy"], 4),
                    "answer_accuracy_judged": round(metrics["answer_accuracy_judged"], 4),
                }
            )
    return rows


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="cogmembench.evaluators.freeze")
    parser.add_argument("--write", type=Path, help="write the scores to this golden file")
    args = parser.parse_args(argv)
    document = {"scoring_version": SCORING_VERSION, "trials": committed_scores()}
    text = json.dumps(document, indent=1) + "\n"
    if args.write:
        args.write.write_text(text, encoding="utf-8")
    else:
        print(text, end="")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
