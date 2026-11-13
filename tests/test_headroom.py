from __future__ import annotations

import json
from pathlib import Path

import pytest

from cogmembench.evaluators import evaluate_outcome_v2
from cogmembench.scenarios.schema import load_jsonl
from cogmembench.validation.headroom import headroom_report

ROOT = Path(__file__).resolve().parents[1]


def _rows(family: str, **arms: list[float]) -> list[dict]:
    return [
        {"family": family, "arm": arm.replace("_", "-"), "answer_accuracy": score}
        for arm, scores in arms.items()
        for score in scores
    ]


def test_a_family_passes_when_the_transcript_answers_it_and_keyword_search_does_not() -> None:
    report = headroom_report(
        _rows("hard", stateless=[0.0], control=[0.2, 0.3], transcript_full=[0.9, 1.0])
        + _rows("searchable", stateless=[0.0], control=[0.8], transcript_full=[1.0])
        + _rows("unanswerable", stateless=[0.0], control=[0.1], transcript_full=[0.5])
    )

    hard = report["families"]["hard"]
    assert (hard["control"], hard["ceiling"], hard["headroom"]) == (0.25, 0.95, 0.7)
    assert hard["passed"]
    # Keyword search already answers it: the family measures retrieval.
    assert not report["families"]["searchable"]["control_ok"]
    # The whole transcript does not answer it: the family measures the question, not memory.
    assert not report["families"]["unanswerable"]["ceiling_ok"]
    assert not report["passed"]


def test_an_unmeasured_family_does_not_pass() -> None:
    report = headroom_report(_rows("no-control", stateless=[0.0], transcript_full=[1.0]))

    assert report["families"]["no-control"]["headroom"] is None
    assert not report["families"]["no-control"]["passed"]
    assert not headroom_report([])["passed"]
    with pytest.raises(ValueError, match="unknown arm"):
        headroom_report([{"family": "x", "arm": "mindgraph", "answer_accuracy": 1.0}])


def test_the_first_nine_worlds_fail_the_gate_on_the_control() -> None:
    """The committed runs: ceiling 0.95, keyword-search control 0.79."""
    worlds = ROOT / "scenarios" / "diagnostic" / "natural-bank-20261112"
    bank = ROOT / "results" / "raw" / "natural-bank-20261112"
    comparison = ROOT / "results" / "raw" / "natural-bank-20261112-comparison"
    trials = []
    for path in sorted(worlds.glob("*.jsonl")):
        scenario = load_jsonl(path)[0]
        sources = [(bank / f"bank-{path.stem}.jsonl", {"stateless": "stateless", "transcript-full": "transcript-full"})]
        sources.append((comparison / f"bm25content-{path.stem}.jsonl", {"automatic-passive": "control"}))
        for source, arms in sources:
            for line in source.read_text().splitlines():
                trial = json.loads(line)
                if trial["condition"] in arms:
                    score = evaluate_outcome_v2(trial, scenario)["metrics"]["answer_accuracy"]
                    trials.append({"family": scenario.public.family, "arm": arms[trial["condition"]], "answer_accuracy": score})

    report = headroom_report(trials)

    assert not report["passed"]
    for family in report["families"].values():
        assert family["trials"] == {"stateless": 3, "control": 3, "transcript-full": 3}
        assert not family["control_ok"]
    controls = [family["control"] for family in report["families"].values()]
    assert round(sum(controls) / 3, 2) == 0.79
