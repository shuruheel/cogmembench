from __future__ import annotations

import hashlib
import json
from pathlib import Path

import pytest

from cogmembench.evaluators import evaluate_outcome_v2, judged
from cogmembench.evaluators.freeze import VERDICTS, committed_scores
from cogmembench.evaluators.judged import CachedVerdicts
from cogmembench.evaluators.outcome_v2 import SCORING_VERSION
from cogmembench.scenarios.generators import generate_recursive_investigation

GOLDEN = Path(__file__).parent / "fixtures" / "scoring-natural-v1-golden.json"
JUDGE_PROMPT_SHA256 = "b0fbf3a024f614714f55952e8942abb90d9a9a9cc942c7ea4f0d6b6e58ae3409"


def test_the_committed_runs_score_exactly_as_published() -> None:
    golden = json.loads(GOLDEN.read_text())

    assert golden["scoring_version"] == SCORING_VERSION, "bump the golden file with the version"
    scores = committed_scores()
    assert len(scores) == 54
    changed = [(now, then) for now, then in zip(scores, golden["trials"]) if now != then]
    assert not changed, (
        "a scoring rule changed a published score; bump SCORING_VERSION and regenerate "
        f"(docs/SCORING.md): {changed[:3]}"
    )


def test_the_published_means_are_the_ones_in_the_record() -> None:
    trials = json.loads(GOLDEN.read_text())["trials"]

    def mean(run: str, arm: str, key: str) -> float:
        rows = [row[key] for row in trials if (row["run"], row["arm"]) == (run, arm)]
        assert len(rows) == 9
        return round(sum(rows) / 9, 2)

    assert mean("bank", "stateless", "answer_accuracy") == 0.05
    assert mean("bank", "transcript", "answer_accuracy") == 0.07
    assert (mean("bank", "transcript-full", "answer_accuracy"), mean("bank", "transcript-full", "answer_accuracy_judged")) == (0.95, 1.0)
    assert (mean("bank", "automatic-passive", "answer_accuracy"), mean("bank", "automatic-passive", "answer_accuracy_judged")) == (0.35, 0.37)
    assert (mean("rerun", "automatic-passive", "answer_accuracy"), mean("rerun", "automatic-passive", "answer_accuracy_judged")) == (0.55, 0.61)
    assert (mean("third", "automatic-passive", "answer_accuracy"), mean("third", "automatic-passive", "answer_accuracy_judged")) == (0.52, 0.61)


def test_the_judge_prompt_is_part_of_the_frozen_version() -> None:
    material = judged.PROMPT_VERSION + judged.SYSTEM + judged._user("f", "e", "a", ("r",))
    assert hashlib.sha256(material.encode()).hexdigest() == JUDGE_PROMPT_SHA256, (
        "the judge prompt changed: bump judged.PROMPT_VERSION and SCORING_VERSION, "
        "revalidate on tests/fixtures/judge_pairs.jsonl, and judge the committed runs again"
    )


def test_recorded_verdicts_never_call_a_model_and_never_guess() -> None:
    judge = CachedVerdicts(VERDICTS)
    recorded = json.loads(VERDICTS.read_text().splitlines()[0])

    assert judge(recorded["field"], recorded["expected"], recorded["actual"], tuple(recorded["rivals"])) is recorded["states"]
    with pytest.raises(LookupError):
        judge("remediation", "restart consumer-1", "an answer nobody judged", ())


def test_every_result_names_the_scoring_version() -> None:
    scenario = generate_recursive_investigation(42, variants=1)[0]
    assert evaluate_outcome_v2({"answers": {}, "metrics": {}}, scenario)["scoring_version"] == "natural-v1"
