"""Scoring and the transcript oracle for recursive apply worlds. Offline: no model is called."""

from __future__ import annotations

import copy
import dataclasses
import json
from pathlib import Path

import pytest

from cogmembench import cli
from cogmembench.agents import CognitiveAgentTrialExecutor
from cogmembench.evaluators import evaluate_outcome_v2
from cogmembench.evaluators.freeze import committed_scores
from cogmembench.evaluators.outcome_v2 import SCORING_VERSION
from cogmembench.providers import DeterministicProvider
from cogmembench.reports.failures import APPLY_FAILURE_CHECKS, classify_failure
from cogmembench.runners.cognitive_v2 import CognitiveV2Runner
from cogmembench.scenarios.generators import generate_recursive_investigation
from cogmembench.scenarios.generators.recursive_apply import (
    background_donor_generator,
    generate_recursive_apply,
    recursive_generator,
)
from cogmembench.scenarios.history import add_subject_alias
from cogmembench.scenarios.schema import Scenario, save_jsonl
from cogmembench.substrate import ReferenceSubstrateAdapter
from cogmembench.substrate.conditions import COGNITIVE_V2_CONDITIONS
from cogmembench.telemetry import EventLog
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
        generators={
            "recursive_investigation": background_donor_generator(recursive_generator("apply"))
        },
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


def test_the_oracle_follows_a_change_to_the_public_transcript() -> None:
    world = copy.deepcopy(WORLD)
    corrected = world.hidden_world["runbooks"]["corrected"]
    events = list(world.public.events)
    index = next(i for i, event in enumerate(events) if event.session_id == "invalidate")
    events[index] = dataclasses.replace(
        events[index], content=events[index].content.replace(corrected, "RB-00000")
    )
    altered = dataclasses.replace(world.public, events=tuple(events))
    before, after = oracle_answers(world.public), oracle_answers(altered)
    assert json.loads(before["repair"])["runbook"] == corrected
    assert json.loads(after["repair"])["runbook"] == "RB-00000"
    assert json.loads(after["apply_repaired"])["runbook"] == "RB-00000"
    assert before["derive"] == after["derive"]


def test_a_list_of_the_cases_services_is_a_hedge_at_both_apply_checkpoints() -> None:
    for world in CONFIGURATIONS["plain"]:
        cases = world.hidden_world["apply_cases"]
        for checkpoint in ("apply", "apply_repaired"):
            case = cases[checkpoint]
            target = case["target_service"]
            other = next(service for service in case["services"] if service != target)
            for hedge in (
                f"{target}, {other}",
                f"{other} and {target}",
                ", ".join(case["services"]),
                " ".join(case["services"]),
            ):
                answers = _gold_answers(world, **{checkpoint: {"target_service": hedge}})
                checks = _score(world, answers)["checks"]["stated"][checkpoint]
                assert checks == {"runbook": True, "target_service": False}, (hedge, checkpoint)
            # The service alone, with wording around it, still scores.
            answers = _gold_answers(
                world, **{checkpoint: {"target_service": f"the {target} service"}}
            )
            assert _score(world, answers)["checks"]["stated"][checkpoint]["target_service"]


def test_failure_labels_of_apply_trials_come_from_apply_metrics() -> None:
    def row(**metrics: float) -> dict:
        base = {
            "derivation_accuracy": 1.0,
            "apply_accuracy": 1.0,
            "conclusion_revision_accuracy": 1.0,
            "apply_repaired_accuracy": 1.0,
            "aggregate_accuracy": None,
            "stale_conclusion_applied": 0.0,
            "task_success": 1.0,
            # Classic policy metrics a trial may still carry: they must not set the label.
            "write_appropriateness_f1": 0.0,
            "retrieval_recall": 0.0,
            "trace_verified_reuse_accuracy": 0.0,
        }
        base.update(metrics)
        return {
            "family": "recursive_investigation",
            "valid": True,
            "condition": "stateless",
            "evaluation": {"world_variant": "apply", "metrics": base},
        }

    assert classify_failure(row())["primary"] == "success"
    result = classify_failure(row(apply_accuracy=0.5, task_success=0.875))
    assert result["primary"] == "apply"
    assert result["flags"] == ["apply"]
    assert result["details"] == [
        {"stage": "unsupported_world_variant", "checkpoint": "*", "mechanism": "apply"}
    ]
    stale = classify_failure(
        row(apply_repaired_accuracy=0.0, stale_conclusion_applied=1.0, task_success=0.75)
    )
    assert stale["flags"] == ["apply_repaired", "stale_or_contaminated_memory"]


@pytest.mark.parametrize(
    ("policy", "applied"),
    [
        ("adapter-default", {"apply": False, "apply_repaired": False}),
        ("conclusion-aware-v1", {"apply": True, "apply_repaired": False}),
        ("current-conclusion-aware-v1", {"apply": True, "apply_repaired": True}),
    ],
)
def test_selection_policies_act_at_the_apply_checkpoints(
    tmp_path: Path, policy: str, applied: dict[str, bool]
) -> None:
    trial = CognitiveAgentTrialExecutor(
        DeterministicProvider(),
        COGNITIVE_V2_CONDITIONS["automatic-passive"],
        EventLog(tmp_path / "trace.jsonl"),
        adapter=ReferenceSubstrateAdapter(),
        recursive_lifecycle_policy="typed-conclusion-capture",
        recursive_selection_policy=policy,
    ).run(WORLD)
    for checkpoint, expected in applied.items():
        assert trial["retrievals"][checkpoint]["selection"]["applied"] is expected, checkpoint
        assert trial["retrievals"][checkpoint]["context_tokens"] <= 256
    assert trial["retrievals"]["derive"]["selection"]["applied"] is False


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
    assert SCORING_VERSION == "natural-v2"
    assert result["scoring_version"] == "natural-v2"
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


def test_apply_worlds_are_scored_after_natural_v2_canonicalisation() -> None:
    fenced = {
        checkpoint: f"Here it is:\n```json\n{answer}\n```"
        for checkpoint, answer in _gold_answers(WORLD).items()
    }
    result = evaluate_outcome_v2({"answers": fenced}, WORLD, scoring_version="natural-v2")
    assert result["scoring_version"] == "natural-v2"
    assert result["world_variant"] == "apply"
    assert result["metrics"]["answer_accuracy"] == 1.0
    assert set(result["answer_parse"].values()) == {"recovered"}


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
        result = classify_failure(row)
        assert all(detail["stage"] != "schema_adherence" for detail in result["details"])
        assert result["primary"] in {
            "success",
            "execution_or_answer",
            "stale_or_contaminated_memory",
            *(category for category, _ in APPLY_FAILURE_CHECKS),
        }, result
        if row["condition"] == "automatic-passive":
            for checkpoint in ("apply", "apply_repaired"):
                retrieval = row["retrievals"][checkpoint]
                assert retrieval["budget_tokens"] == 256
                assert retrieval["within_budget"]
            assert metrics["reuse_context_within_budget"] == 1.0
