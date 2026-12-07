"""Judged scores from recorded verdicts alone; a missing verdict gives bounds, not a score."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from cogmembench.evaluators.freeze import RUNS, VERDICTS, WORLDS
from cogmembench.evaluators.judge_ledger import (
    judged_score,
    load_scenarios,
    load_trials,
    load_verdicts,
    match_scenarios,
)

GOLDEN = RUNS.parents[2] / "tests" / "fixtures" / "scoring-natural-v1-golden.json"
NICKNAME_WORLDS = WORLDS.parent / "natural-bank-20261112-nickname"


@pytest.fixture(scope="module")
def pairs():
    return match_scenarios(load_trials([RUNS]), load_scenarios([WORLDS, NICKNAME_WORLDS]))


def test_recorded_verdicts_reproduce_the_golden_judged_scores() -> None:
    verdicts = load_verdicts([VERDICTS])
    trials = load_trials([RUNS], with_source=True)
    pairs = match_scenarios(trials, load_scenarios([WORLDS, NICKNAME_WORLDS]))
    expected = {
        (row["run"], row["world"], row["arm"]): row["answer_accuracy_judged"]
        for row in json.loads(GOLDEN.read_text())["trials"]
    }
    assert len(pairs) == 54
    for trial, scenario in pairs:
        score = judged_score(trial, scenario, verdicts, scoring_version="natural-v2")
        run, world = Path(trial["_source"]).stem.split("-", 1)
        assert score.complete
        assert round(score.answer_accuracy_judged, 4) == expected[(run, world, trial["condition"])]


def test_a_missing_verdict_makes_the_trial_incomplete_with_bounds(pairs) -> None:
    verdicts = dict(load_verdicts([VERDICTS]))
    for trial, scenario in pairs:
        full = judged_score(trial, scenario, verdicts)
        if full.fields_needing_verdict and full.answer_accuracy_judged < 1:
            break
    dropped = {key: value for key, value in verdicts.items() if key != full_key(trial, scenario)}
    score = judged_score(trial, scenario, dropped)
    assert score.complete is False and score.answer_accuracy_judged is None
    assert score.fields_unjudged == 1
    assert score.lower_bound <= full.answer_accuracy_judged <= score.upper_bound
    assert score.lower_bound < score.upper_bound
    block = score.block(reason="budget")
    assert block["unjudged_reason"] == "budget" and len(block["unjudged_keys"]) == 1


def full_key(trial, scenario) -> str:
    """The first asked key whose verdict is refused, so dropping it widens the range."""
    verdicts = load_verdicts([VERDICTS])
    score = judged_score(trial, scenario, {})
    refused = [request.key for request in score.unjudged if not verdicts[request.key]]
    return refused[0]


def test_conflicting_verdict_files_raise(tmp_path) -> None:
    row = json.loads(VERDICTS.read_text().splitlines()[0])
    flipped = tmp_path / "flipped.jsonl"
    flipped.write_text(json.dumps({**row, "states": not row["states"]}) + "\n")
    with pytest.raises(ValueError, match="conflicting verdicts"):
        load_verdicts([VERDICTS, flipped])


def test_other_prompt_version_rows_are_skipped_and_counted(tmp_path) -> None:
    row = json.loads(VERDICTS.read_text().splitlines()[0])
    other = tmp_path / "other.jsonl"
    other.write_text(
        json.dumps({**row, "prompt_version": "v2"}) + "\n" + json.dumps({**row, "model": "x"}) + "\n"
    )
    verdicts = load_verdicts([other])
    assert len(verdicts) == 0
    assert verdicts.skipped == {"prompt_version": 1, "model": 1}


def test_trials_match_worlds_by_public_hash() -> None:
    trials = load_trials([RUNS])
    scenarios = load_scenarios([WORLDS, NICKNAME_WORLDS])
    pairs = match_scenarios(trials, scenarios)
    plain = {scenario.public_hash() for scenario in load_scenarios([WORLDS])}
    assert all(scenario.public_hash() in plain for _, scenario in pairs)
    with pytest.raises(ValueError, match="match no world"):
        match_scenarios([{**trials[0], "scenario_public_hash": "unknown"}], scenarios)
