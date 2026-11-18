"""Runner and agent support for repeated extractions and agent trials (p3, offline)."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from cogmembench.evaluators import evaluate_outcome_v2
from cogmembench.providers import DeterministicProvider
from cogmembench.runners import CognitiveV2Runner
from cogmembench.runners.cognitive_v2 import replicate_trial
from cogmembench.scenarios.generators import (
    generate_bitemporal_belief_revision,
    generate_decision_lineage,
)
from cogmembench.scenarios.schema import load_jsonl, save_jsonl

REPETITION_KEYS = {"extraction_index", "agent_trials", "answer_replicates", "evaluation_replicates"}
PASSIVE = ["stateless", "automatic-passive"]


@pytest.fixture
def suite(tmp_path: Path) -> Path:
    path = tmp_path / "suite.jsonl"
    save_jsonl(
        path,
        [
            generate_bitemporal_belief_revision(42, variants=1)[0],
            generate_decision_lineage(42, variants=1)[0],
        ],
    )
    return path


def _rows(path: Path) -> list[dict]:
    return [json.loads(line) for line in path.read_text().splitlines()]


def _run(tmp_path: Path, suite: Path, name: str, **kwargs) -> tuple[CognitiveV2Runner, dict]:
    runner = CognitiveV2Runner(
        run_id=name, results_root=tmp_path / "results", conditions=PASSIVE, **kwargs
    )
    return runner, runner.run(suite)


def test_defaults_add_no_repetition_keys_and_match_explicit_none(tmp_path, suite) -> None:
    absent, absent_manifest = _run(tmp_path, suite, "absent")
    explicit, explicit_manifest = _run(
        tmp_path, suite, "explicit", extraction_index=None, agent_trials=1
    )
    absent_rows = _rows(absent.evaluated_path)
    explicit_rows = _rows(explicit.evaluated_path)
    assert not REPETITION_KEYS & set(absent_manifest)
    assert set(absent_manifest) == set(explicit_manifest)
    for left, right in zip(absent_rows, explicit_rows, strict=True):
        assert not REPETITION_KEYS & set(left)
        assert set(left) == set(right)
        assert left["trial_id"] == right["trial_id"]
    assert not REPETITION_KEYS & set(_rows(absent.raw_path)[0])


def test_extraction_index_changes_trial_ids_and_is_recorded(tmp_path, suite) -> None:
    base, _ = _run(tmp_path, suite, "base")
    x0, manifest0 = _run(tmp_path, suite, "x0", extraction_index=0)
    x1, manifest1 = _run(tmp_path, suite, "x1", extraction_index=1)
    ids = [{row["trial_id"] for row in _rows(r.evaluated_path)} for r in (base, x0, x1)]
    assert ids[0].isdisjoint(ids[1])
    assert ids[1].isdisjoint(ids[2])
    assert manifest0["extraction_index"] == 0
    assert manifest1["extraction_index"] == 1
    assert "agent_trials" not in manifest1
    rows = _rows(x1.evaluated_path)
    assert all(row["extraction_index"] == 1 for row in rows)
    assert all("agent_trials" not in row for row in rows)
    # The same extraction index on a second run gives the same ids: a retried unit is
    # recognisable as the same trials.
    again, _ = _run(tmp_path, suite, "x1-again", extraction_index=1)
    assert {row["trial_id"] for row in _rows(again.evaluated_path)} == ids[2]


def test_agent_trials_ride_on_the_primary_row(tmp_path, suite) -> None:
    single, _ = _run(tmp_path, suite, "single")
    runner, manifest = _run(tmp_path, suite, "triple", agent_trials=3)
    assert manifest["agent_trials"] == 3
    assert "extraction_index" not in manifest
    rows = _rows(runner.evaluated_path)
    raws = _rows(runner.raw_path)
    single_rows = _rows(single.evaluated_path)
    # One row per trial: replicates never add rows.
    assert len(rows) == len(single_rows) == manifest["trial_count"]
    assert [row["trial_id"] for row in rows] == [row["trial_id"] for row in single_rows]
    for row, raw in zip(rows, raws, strict=True):
        assert row["agent_trials"] == 3
        assert set(row["answer_replicates"]) == set(row["answers"])
        assert all(len(values) == 2 for values in row["answer_replicates"].values())
        assert raw["answer_replicates"] == row["answer_replicates"]
        assert "evaluation_replicates" not in raw
        assert len(row["evaluation_replicates"]) == 2
        # The deterministic provider gives the same answer on the same context.
        for values in row["answer_replicates"].values():
            assert len(set(values)) == 1
        assert all(
            rep["metrics"] == row["evaluation"]["metrics"] for rep in row["evaluation_replicates"]
        )
    # Each replicate is one more model call per scored checkpoint, counted apart so the
    # primary trial's efficiency metrics match an agent_trials=1 run.
    for row, base in zip(rows, single_rows, strict=True):
        checkpoints = len(row["answers"])
        for key in ("model_calls", "input_tokens", "output_tokens"):
            assert row["metrics"][key] == base["metrics"][key]
        assert row["metrics"]["replicate_model_calls"] == 2 * checkpoints
        assert row["metrics"]["replicate_input_tokens"] > 0
        assert "replicate_model_calls" not in base["metrics"]


def test_replicates_are_scored_under_the_runs_scoring_version(tmp_path, suite) -> None:
    runner, manifest = _run(tmp_path, suite, "v2", agent_trials=2, scoring_version="natural-v2")
    assert manifest["scoring_version"] == "natural-v2"
    for row in _rows(runner.evaluated_path):
        assert row["evaluation"]["scoring_version"] == "natural-v2"
        assert [rep["scoring_version"] for rep in row["evaluation_replicates"]] == ["natural-v2"]


def test_replicates_share_the_primary_context_and_are_scored_separately(
    tmp_path, suite, monkeypatch
) -> None:
    class SameContextProbe:
        """Answers like the deterministic provider, except on a call that repeats the last
        call's exact message list: that is a replicate, and it answers "unknown"."""

        model_id = "deterministic-v1"

        def __init__(self) -> None:
            self.inner = DeterministicProvider()
            self.last = None
            self.replicate_calls = 0

        def complete(self, messages, **kwargs):
            if messages is self.last:
                self.replicate_calls += 1
                response = self.inner.complete(messages, **kwargs)
                response.content = "unknown"
                return response
            self.last = messages
            return self.inner.complete(messages, **kwargs)

    probe = SameContextProbe()
    runner = CognitiveV2Runner(
        run_id="probe",
        results_root=tmp_path / "results",
        conditions=["automatic-passive"],
        agent_trials=2,
    )
    monkeypatch.setattr(runner, "_provider", lambda: (probe, "deterministic"))
    runner.run(suite)
    rows = _rows(runner.evaluated_path)
    scenarios = {s.public.scenario_id: s for s in load_jsonl(suite)}
    assert probe.replicate_calls == sum(len(row["answers"]) for row in rows)
    for row in rows:
        assert all(values == ["unknown"] for values in row["answer_replicates"].values())
        expected = evaluate_outcome_v2(replicate_trial(row, 1), scenarios[row["scenario_id"]])
        assert row["evaluation_replicates"][0]["metrics"] == json.loads(
            json.dumps(expected["metrics"], default=str)
        )


@pytest.mark.parametrize("condition", ["agent-directed-active", "oracle-passive"])
def test_agent_trials_refuse_answer_dependent_context(condition) -> None:
    with pytest.raises(ValueError, match="does not depend on the answer"):
        CognitiveV2Runner(conditions=["stateless", condition], agent_trials=2)
    CognitiveV2Runner(conditions=["stateless", condition], agent_trials=1)


@pytest.mark.parametrize(
    "kwargs",
    [
        {"extraction_index": -1},
        {"extraction_index": True},
        {"extraction_index": 1.0},
        {"agent_trials": 0},
        {"agent_trials": True},
        {"agent_trials": 2.0},
    ],
)
def test_repetition_options_are_validated(kwargs) -> None:
    with pytest.raises(ValueError):
        CognitiveV2Runner(conditions=PASSIVE, **kwargs)


def test_replicate_trial_swaps_answers_and_final_answer() -> None:
    trial = {
        "answer": "b-primary",
        "answers": {"a": "a-primary", "b": "b-primary"},
        "answer_replicates": {"a": ["a1", "a2"], "b": ["b1", "b2"]},
        "other": [1],
    }
    second = replicate_trial(trial, 2)
    assert second["answers"] == {"a": "a2", "b": "b2"}
    assert second["answer"] == "b2"
    assert second["other"] is trial["other"]
    assert trial["answers"] == {"a": "a-primary", "b": "b-primary"}
    with pytest.raises(ValueError, match="replicate 0"):
        replicate_trial(trial, 0)
    with pytest.raises(ValueError, match="not 3"):
        replicate_trial(trial, 3)
