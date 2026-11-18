"""version_diff on a small synthetic record, with a stand-in for p0's ``trial_io``.

The committed-record check (118 trials, 299 strict, 2 invalid) lives in
``test_scoring_freeze_v2.py`` and needs the real ``trial_io``. This file checks the report
itself: a changed trial is counted, and a field that newly needs a verdict is reported as
unjudged instead of guessed.
"""

from __future__ import annotations

import json
import types
from pathlib import Path
from typing import Any

import pytest

from cogmembench.evaluators import version_diff
from cogmembench.scenarios.generators import generate_recursive_investigation


def _stub_trial_io(worlds: dict[str, Any]) -> types.SimpleNamespace:
    def load_trials(paths: list[Path]) -> list[dict[str, Any]]:
        rows = []
        for path in paths:
            for line in Path(path).read_text(encoding="utf-8").splitlines():
                rows.append(json.loads(line))
        return rows

    def match_trials(trials, scenarios, *, unmatched="raise"):
        by_hash = {scenario.public_hash(): scenario for scenario in scenarios}
        return [
            (trial, by_hash[trial["scenario_public_hash"]])
            for trial in trials
            if trial.get("scenario_public_hash") in by_hash
        ]

    return types.SimpleNamespace(
        load_trials=load_trials,
        match_trials=match_trials,
        committed_worlds=lambda root: worlds,
    )


def _record(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> dict[str, Any]:
    scenario = generate_recursive_investigation(42, variants=1)[0]
    expected = scenario.evaluator.expected_answers["derive"]
    reworded = {key: f"{value} as found earlier" for key, value in expected.items()}
    reworded["root_cause"] = "a cause worded so differently nobody recorded a verdict for it"
    base = {
        "scenario_id": scenario.public.scenario_id,
        "scenario_public_hash": scenario.public_hash(),
        "condition": "automatic-passive",
        "backend": "fake",
        "metrics": {},
    }
    trials = [
        {**base, "trial_id": "plain", "answers": {"derive": json.dumps(expected)}},
        {
            **base,
            "trial_id": "fenced",
            "answers": {"derive": "```json\n" + json.dumps(reworded) + "\n```"},
        },
        {**base, "trial_id": "orphan", "scenario_public_hash": "0" * 64, "answers": {}},
        {**base, "trial_id": "broken", "valid": False, "answers": {}},
    ]
    raw = tmp_path / "results" / "raw" / "run.jsonl"
    raw.parent.mkdir(parents=True)
    raw.write_text("".join(json.dumps(trial) + "\n" for trial in trials))
    verdicts = tmp_path / "verdicts.jsonl"
    verdicts.write_text("")
    stub = _stub_trial_io({scenario.public_hash(): scenario})
    monkeypatch.setattr(version_diff, "_trial_io", lambda: stub)
    return version_diff.compare(
        "natural-v1",
        "natural-v2",
        root=tmp_path,
        runs=(("synthetic", "results/raw/*.jsonl"),),
        verdicts=verdicts,
    )


def test_a_newly_needed_verdict_is_reported_as_unjudged(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    report = _record(tmp_path, monkeypatch)

    (run,) = report["runs"]
    assert run["trials"] == 2
    assert run["invalid_skipped"] == 1
    assert run["not_rescored"] == 1
    assert run["parse_counts"] == {"recovered": 1, "strict": 1}
    (arm,) = run["arms"]
    assert arm["changed_trials"] == ["fenced"]
    assert arm["newly_unjudged"] == ["fenced"]
    assert arm["natural-v1"]["unjudged_trials"] == 0
    assert arm["natural-v2"]["unjudged_trials"] == 1
    # A mean over a partly unjudged arm is not published.
    assert arm["natural-v2"]["answer_accuracy_judged"] is None
    assert arm["natural-v2"]["answer_accuracy"] > arm["natural-v1"]["answer_accuracy"]


def test_the_markdown_says_unjudged_not_a_number(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    table = version_diff.render_markdown(_record(tmp_path, monkeypatch))

    row = table.splitlines()[2]
    cells = [cell.strip() for cell in row.strip("|").split("|")]
    assert cells[0] == "synthetic"
    assert cells[2] == "2"
    assert cells[6] == "unjudged (1 of 2)"
    assert cells[7:] == ["1", "1"]


def test_unknown_versions_are_refused() -> None:
    with pytest.raises(ValueError):
        version_diff.compare("natural-v1", "natural-v9")
