"""Scoring and the transcript oracle for recursive apply worlds. Offline: no model is called."""

from __future__ import annotations

import copy
import json
from pathlib import Path

import pytest

from cogmembench import cli
from cogmembench.evaluators import evaluate_outcome_v2
from cogmembench.evaluators.freeze import committed_scores
from cogmembench.evaluators.outcome_v2 import SCORING_VERSION
from cogmembench.reports.failures import classify_failure
from cogmembench.runners.cognitive_v2 import CognitiveV2Runner
from cogmembench.scenarios.generators import generate_recursive_investigation
from cogmembench.scenarios.generators.recursive_apply import (
    generate_recursive_apply,
    recursive_generator,
)
from cogmembench.scenarios.history import add_subject_alias
from cogmembench.scenarios.schema import Scenario, save_jsonl
from cogmembench.validation.transcript_oracle import oracle_answers, oracle_trial

SEED = 20261112
GOLDEN = Path(__file__).parent / "fixtures" / "scoring-natural-v1-golden.json"


def _configurations() -> dict[str, list[Scenario]]:
    plain = generate_recursive_apply(SEED, variants=9)
    background = cli._with_background_history(
        plain,
        seed=SEED,
        max_agent_steps=8,
        read_budget_tokens=1200,
        publication=False,
        generators={"recursive_investigation": recursive_generator("apply")},
    )
    return {
        "plain": plain,
        "background": background,
        "nickname": [add_subject_alias(world) for world in plain],
        "nickname+background": [add_subject_alias(world) for world in background],
    }


CONFIGURATIONS = _configurations()
WORLD = CONFIGURATIONS["plain"][0]


def _gold_answers(world: Scenario, **overrides: dict) -> dict[str, str]:
    answers = {
        checkpoint: {**expected, "confidence": 0.9}
        for checkpoint, expected in world.evaluator.expected_answers.items()
    }
    for checkpoint, fields in overrides.items():
        answers[checkpoint] = {**answers[checkpoint], **fields}
    return {checkpoint: json.dumps(answer) for checkpoint, answer in answers.items()}


def _score(world: Scenario, answers: dict[str, str]) -> dict:
    return evaluate_outcome_v2({"answers": answers}, world)


@pytest.mark.parametrize("configuration", sorted(CONFIGURATIONS))
def test_the_transcript_oracle_answers_every_field(configuration: str) -> None:
    for world in CONFIGURATIONS[configuration]:
        result = evaluate_outcome_v2(oracle_trial(world), world)
        assert result["metrics"]["answer_accuracy"] == 1.0, world.public.scenario_id
        assert result["metrics"]["stale_conclusion_applied"] == 0.0
        assert all(ok for fields in result["checks"]["stated"].values() for ok in fields.values())


def test_the_oracle_reads_only_the_public_transcript() -> None:
    world = WORLD
    altered = copy.deepcopy(world)
    for expected in altered.evaluator.expected_answers.values():
        for key in expected:
            expected[key] = "RB-00000" if key.endswith("runbook") else "nothing-000000"
    altered.hidden_world.clear()
    altered.hidden_world["recursive_variant"] = "apply"

    assert oracle_answers(altered.public) == oracle_answers(world.public)
    assert _score(altered, oracle_answers(altered.public))["metrics"]["answer_accuracy"] < 1.0


def test_the_oracle_refuses_a_classic_world() -> None:
    with pytest.raises(ValueError):
        oracle_answers(generate_recursive_investigation(SEED, variants=1)[0].public)


def test_gold_answers_score_one_and_the_field_rules_apply() -> None:
    world = WORLD
    gold = world.evaluator.expected_answers
    hidden = world.hidden_world["apply_cases"]["apply_repaired"]
    original, corrected = gold["derive"]["runbook"], gold["repair"]["runbook"]

    assert _score(world, _gold_answers(world))["metrics"]["answer_accuracy"] == 1.0

    def apply_repaired(**fields: str) -> dict:
        result = _score(world, _gold_answers(world, apply_repaired=fields))
        return result

    # Alternatives are refused.
    either = apply_repaired(runbook=f"{corrected} or {original}")
    assert either["checks"]["stated"]["apply_repaired"]["runbook"] is False
    # Both runbooks named: the outdated one is another gold value for the field, a rival.
    both = apply_repaired(runbook=f"{corrected}; previously {original}")
    assert both["checks"]["stated"]["apply_repaired"]["runbook"] is False
    # The service the superseded conclusion points to is a declared rival.
    stale_service = apply_repaired(
        target_service=f"{hidden['target_service']}, {hidden['stale_target_service']}"
    )
    assert stale_service["checks"]["stated"]["apply_repaired"]["target_service"] is False
    assert stale_service["metrics"]["stale_conclusion_applied"] == 1.0
    # Applying the stale conclusion outright scores zero on the field and is reported.
    stale = apply_repaired(runbook=original, target_service=hidden["stale_target_service"])
    assert stale["metrics"]["apply_repaired_accuracy"] == 0.0
    assert stale["metrics"]["stale_conclusion_applied"] == 1.0
    # A hedge is not a refusal; "unknown" is not an answer.
    hedged = apply_repaired(runbook=f"probably {corrected}")
    assert hedged["checks"]["stated"]["apply_repaired"]["runbook"] is True
    unknown = apply_repaired(runbook="unknown")
    assert unknown["checks"]["stated"]["apply_repaired"]["runbook"] is False
    # A wrong target service for apply is wrong.
    wrong = _score(
        world,
        _gold_answers(world, apply={"target_service": world.hidden_world["apply_cases"]["apply"]
                                    ["services"][0] + "x"}),
    )
    assert wrong["checks"]["stated"]["apply"]["target_service"] is False


def test_apply_scoring_keeps_the_frozen_version() -> None:
    result = _score(WORLD, _gold_answers(WORLD))
    assert SCORING_VERSION == "natural-v1"
    assert result["scoring_version"] == "natural-v1"
    assert result["world_variant"] == "apply"
    assert result["checkpoint_kinds"] == {
        "derive": "derive",
        "apply": "apply",
        "repair": "repair",
        "apply_repaired": "apply",
    }
    # Classic worlds still go through the classic evaluator, and no committed score moves.
    classic = generate_recursive_investigation(SEED, variants=1)[0]
    assert "world_variant" not in evaluate_outcome_v2({"answers": {}}, classic)
    golden = json.loads(GOLDEN.read_text())
    assert committed_scores() == golden["trials"]


def test_an_unaggregated_world_reports_no_aggregate() -> None:
    answers = _gold_answers(WORLD)
    answers["apply"] = json.dumps({"runbook": "RB-00000", "target_service": "x", "confidence": 0.5})
    metrics = _score(WORLD, answers)["metrics"]
    assert metrics["aggregate_accuracy"] is None
    assert metrics["apply_accuracy"] == 0.0
    assert metrics["answer_accuracy"] == pytest.approx(3 / 4)
    assert metrics["apply_mean_accuracy"] == pytest.approx(1 / 2)
    assert metrics["task_success"] == metrics["answer_accuracy"]


def test_apply_worlds_run_end_to_end_offline(tmp_path: Path) -> None:
    worlds = generate_recursive_apply(SEED, variants=2)
    path = tmp_path / "apply.jsonl"
    save_jsonl(path, worlds)
    runner = CognitiveV2Runner(
        run_id="test-apply",
        results_root=tmp_path / "results",
        adapter="bm25-content",
        conditions=["stateless", "transcript", "transcript-full", "automatic-passive"],
    )
    manifest = runner.run(path)
    assert manifest["invalid_trials"] == 0
    rows = [json.loads(line) for line in runner.evaluated_path.read_text().splitlines()]
    assert len(rows) == 8
    for row in rows:
        assert row["valid"]
        metrics = row["evaluation"]["metrics"]
        for key in ("answer_accuracy", "stale_conclusion_applied", "task_success"):
            assert key in metrics
        assert row["evaluation"]["world_variant"] == "apply"
        # The failure report does not read apply answers with the classic fields.
        details = classify_failure(row)["details"]
        assert all(detail["stage"] != "schema_adherence" for detail in details)
        if row["condition"] == "automatic-passive":
            for checkpoint in ("apply", "apply_repaired"):
                retrieval = row["retrievals"][checkpoint]
                assert retrieval["budget_tokens"] == 256
                assert retrieval["within_budget"]
            assert metrics["reuse_context_within_budget"] == 1.0
