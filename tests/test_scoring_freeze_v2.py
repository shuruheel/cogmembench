from __future__ import annotations

import json
from pathlib import Path

import pytest

from cogmembench.evaluators import freeze
from cogmembench.evaluators.freeze import committed_scores
from cogmembench.evaluators.judge_ledger import LedgerJudge, load_verdicts
from cogmembench.evaluators.judged import CachedVerdicts
from cogmembench.evaluators.outcome_v2 import evaluate_outcome_v2
from cogmembench.scenarios.generators import generate_recursive_investigation

FIXTURES = Path(__file__).parent / "fixtures"
GOLDEN_V1 = FIXTURES / "scoring-natural-v1-golden.json"
GOLDEN_V2 = FIXTURES / "scoring-natural-v2-golden.json"


def test_the_committed_runs_score_exactly_as_published_under_natural_v2() -> None:
    golden = json.loads(GOLDEN_V2.read_text())

    assert golden["scoring_version"] == "natural-v2"
    scores = committed_scores("natural-v2")
    assert len(scores) == 54
    changed = [(now, then) for now, then in zip(scores, golden["trials"]) if now != then]
    assert not changed, f"a natural-v2 score moved; regenerate only with a new version: {changed[:3]}"


def test_natural_v2_moves_no_committed_score() -> None:
    v1 = json.loads(GOLDEN_V1.read_text())["trials"]
    v2 = json.loads(GOLDEN_V2.read_text())["trials"]
    assert v1 == v2
    assert all("unjudged" not in row for row in v2)


def test_the_freeze_command_writes_the_requested_version(tmp_path: Path) -> None:
    target = tmp_path / "golden.json"
    assert freeze.main(["--scoring-version", "natural-v2", "--write", str(target)]) == 0
    assert target.read_text() == GOLDEN_V2.read_text()
    with pytest.raises(ValueError):
        committed_scores("natural-v9")


def test_every_committed_natural_answer_parses_the_same() -> None:
    from cogmembench.evaluators.version_diff import compare

    report = compare("natural-v1", "natural-v2")
    runs = report["runs"]
    assert sum(run["trials"] for run in runs) == 118
    assert all(run["not_rescored"] == 0 for run in runs)
    assert not [arm for run in runs for arm in run["arms"] if arm["changed_trials"]]
    assert not [arm for run in runs for arm in run["arms"] if arm["newly_unjudged"]]
    parses: dict[str, int] = {}
    for run in runs:
        for key, count in run["parse_counts"].items():
            parses[key] = parses.get(key, 0) + count
    assert parses == {"strict": 299, "invalid": 2}


def test_unjudged_fields_are_reported_not_guessed(tmp_path: Path) -> None:
    scenario = generate_recursive_investigation(42, variants=1)[0]
    expected = scenario.evaluator.expected_answers["derive"]
    # Right in substance, worded differently, inside a fence: v2 recovers the object, and the
    # reworded field needs a verdict that was never recorded.
    answer = {key: f"{value} as found earlier" for key, value in expected.items()}
    answer["root_cause"] = "a cause worded so differently nobody recorded a verdict for it"
    trial = {"answers": {"derive": "```json\n" + json.dumps(answer) + "\n```"}, "metrics": {}}
    verdicts = tmp_path / "verdicts.jsonl"
    verdicts.write_text("")
    judge = LedgerJudge(load_verdicts([verdicts]), assume=False)

    result = evaluate_outcome_v2(trial, scenario, judge, scoring_version="natural-v2")

    assert result["answer_parse"] == {"derive": "recovered"}
    assert [request.field for request in judge.missing] == ["root_cause"]
    with pytest.raises(LookupError):
        evaluate_outcome_v2(trial, scenario, CachedVerdicts(verdicts), scoring_version="natural-v2")
