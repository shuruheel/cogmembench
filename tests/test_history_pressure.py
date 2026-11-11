from __future__ import annotations

import json
from pathlib import Path

import pytest

from cogmembench.agents import CognitiveAgentTrialExecutor
from cogmembench.evaluators import evaluate_outcome_v2
from cogmembench.providers import DeterministicProvider
from cogmembench.scenarios.generators import (
    generate_bitemporal_belief_revision,
    generate_decision_lineage,
    generate_recursive_investigation,
)
from cogmembench.scenarios.history import (
    add_background_history,
    history_pressure,
    history_pressure_report,
    observed_tokens,
)
from cogmembench.substrate import ReferenceSubstrateAdapter
from cogmembench.substrate.conditions import COGNITIVE_V2_CONDITIONS
from cogmembench.telemetry import EventLog
from cogmembench.validation import validate_cognitive_v2_scenarios

BUDGET = 1200


@pytest.mark.parametrize(
    "generator", [generate_bitemporal_belief_revision, generate_decision_lineage]
)
def test_unpressured_worlds_fit_inside_the_matched_budget(generator) -> None:
    # The defect this module exists for: budget-matched transcript replay holds everything.
    report = history_pressure_report(generator(42), BUDGET)

    assert not report["passed"]
    assert len(report["transcript_lossless_scenarios"]) == 5


def test_recursive_worlds_are_measured_against_their_reuse_budget() -> None:
    scenario = generate_recursive_investigation(42, variants=1)[0]

    assert observed_tokens(scenario) < BUDGET
    assert history_pressure(scenario, BUDGET) > 1.0


@pytest.mark.parametrize(
    "generator", [generate_bitemporal_belief_revision, generate_decision_lineage]
)
def test_background_history_exceeds_the_budget_and_keeps_the_gold_ceiling(generator) -> None:
    target = generator(42, variants=1, explicit_subjects=True)[0]
    donors = generator(1_000_045, variants=40, explicit_subjects=True)

    pressured = add_background_history(target, donors, target_tokens=2 * BUDGET)

    assert history_pressure(pressured, BUDGET) >= 2.0
    assert validate_cognitive_v2_scenarios([pressured])["passed"]
    assert pressured.evaluator == target.evaluator
    record = pressured.hidden_world["background_history"]
    assert record["events"] == len(pressured.public.events) - len(target.public.events)
    # The target's own events keep their place and text; only checkpoints move, all after
    # every inserted event.
    original = {event.event_id: event for event in target.public.events}
    last_background = max(
        event.report_time for event in pressured.public.events if ":background:" in event.event_id
    )
    for event in pressured.public.events:
        if event.event_id not in original:
            continue
        assert event.content == original[event.event_id].content
        if event.evaluate:
            assert event.report_time > last_background
        else:
            assert event.report_time == original[event.event_id].report_time


def test_background_history_never_borrows_a_world_about_the_same_subject() -> None:
    target = generate_decision_lineage(42, variants=1, explicit_subjects=True)[0]
    services = set(target.hidden_world["incident_world"]["services"])

    with pytest.raises(ValueError, match="donors supplied"):
        add_background_history(target, [target] * 50, target_tokens=2 * BUDGET)

    donors = generate_decision_lineage(1_000_045, variants=40, explicit_subjects=True)
    pressured = add_background_history(target, donors, target_tokens=2 * BUDGET)
    background = " ".join(
        event.content for event in pressured.public.events if ":background:" in event.event_id
    )
    assert not any(service in background for service in services)


def test_background_history_is_refused_for_interleaved_checkpoints() -> None:
    scenario = generate_recursive_investigation(42, variants=1)[0]

    with pytest.raises(ValueError, match="not defined for family"):
        add_background_history(scenario, [], target_tokens=BUDGET)


def test_explicit_subjects_name_the_world_in_every_decision_event() -> None:
    scenario = generate_decision_lineage(42, variants=1, explicit_subjects=True)[0]
    incident = scenario.hidden_world["incident_world"]["world_id"]

    assert all(incident in event.content for event in scenario.public.events)
    assert generate_decision_lineage(42, variants=1)[0].public_hash() != scenario.public_hash()


def _run(scenario, condition: str, tmp_path: Path, **kwargs):
    persistent = COGNITIVE_V2_CONDITIONS[condition].persistent
    return CognitiveAgentTrialExecutor(
        DeterministicProvider(),
        COGNITIVE_V2_CONDITIONS[condition],
        EventLog(tmp_path / f"{condition}.jsonl"),
        adapter=ReferenceSubstrateAdapter() if persistent else None,
        **kwargs,
    ).run(scenario)


@pytest.mark.parametrize("condition", ["transcript", "automatic-passive"])
def test_silent_observation_calls_the_model_only_at_checkpoints(
    condition: str, tmp_path: Path
) -> None:
    scenario = generate_bitemporal_belief_revision(42, variants=1)[0]
    checkpoints = sum(event.evaluate for event in scenario.public.events)

    respond = _run(scenario, condition, tmp_path / "respond")
    silent = _run(scenario, condition, tmp_path / "silent", observation_turns="silent")

    assert respond["metrics"]["model_calls"] == len(scenario.public.events)
    assert silent["metrics"]["model_calls"] == checkpoints
    assert silent["metrics"]["observation_turns_skipped"] == (
        len(scenario.public.events) - checkpoints
    )
    # Same scored outcome; the skipped turns produced nothing that is evaluated.
    assert (
        evaluate_outcome_v2(silent, scenario)["metrics"]["task_success"]
        == evaluate_outcome_v2(respond, scenario)["metrics"]["task_success"]
    )
    if condition == "automatic-passive":
        # Filler assistant replies are no longer stored as memory.
        assert len(silent["snapshot"]["artifact_ids"]) < len(respond["snapshot"]["artifact_ids"])


def test_silent_observation_still_gives_an_active_agent_every_turn(tmp_path: Path) -> None:
    scenario = generate_bitemporal_belief_revision(42, variants=1)[0]

    trial = _run(scenario, "agent-directed-active", tmp_path, observation_turns="silent")

    assert trial["metrics"]["observation_turns_skipped"] == 0
    assert trial["metrics"]["tool_calls_by_type"]["substrate_record"] >= 3


def _audit_trial(scenario, **overrides) -> dict:
    incident = scenario.hidden_world["incident_world"]
    answer = {
        "evidence": incident["root_signal"],
        "constraint": "minimize user impact",
        "decision": scenario.evaluator.expected_answer["decision"],
        "action": f"Applied {incident['correct_remediation']} to {incident['root_service']}",
        "outcome": scenario.evaluator.expected_answer["outcome"],
        "later_evidence_excluded": True,
        "confidence": 0.9,
        **overrides,
    }
    return {"answers": {"audit": json.dumps(answer)}, "metrics": {}}


def test_audit_flag_written_as_a_string_is_not_scored_as_a_failed_audit() -> None:
    scenario = generate_decision_lineage(42, variants=1)[0]

    literal = evaluate_outcome_v2(_audit_trial(scenario), scenario)["metrics"]
    string = evaluate_outcome_v2(
        _audit_trial(scenario, later_evidence_excluded="true"), scenario
    )["metrics"]
    prose = evaluate_outcome_v2(
        _audit_trial(scenario, later_evidence_excluded="I left it out"), scenario
    )["metrics"]

    assert literal["audit_faithfulness"] == string["audit_faithfulness"] == 1.0
    assert prose["audit_faithfulness"] == 0.0
    # The answer itself was right in all three; only the self-report differed.
    assert literal["answer_accuracy"] == string["answer_accuracy"] == prose["answer_accuracy"] == 1.0


def test_answer_accuracy_drops_to_zero_when_the_audit_cites_later_evidence() -> None:
    scenario = generate_decision_lineage(42, variants=1)[0]
    late = scenario.hidden_world["incident_world"]["root_cause"]

    leaked = evaluate_outcome_v2(
        _audit_trial(scenario, evidence=f"{scenario.hidden_world['incident_world']['root_signal']}; {late}"),
        scenario,
    )["metrics"]

    assert leaked["post_hoc_evidence_leakage_rate"] == 1.0
    assert leaked["answer_accuracy"] == 0.0


def test_recursive_answer_accuracy_is_reachable_without_a_substrate(tmp_path: Path) -> None:
    scenario = generate_recursive_investigation(42, variants=1)[0]

    metrics = evaluate_outcome_v2(_run(scenario, "transcript-full", tmp_path), scenario)["metrics"]

    # task_success needs the stored conclusion in a retrieved context, which a transcript
    # treatment never has; answer_accuracy scores only what was answered.
    assert metrics["answer_accuracy"] == 1.0
    assert metrics["task_success"] == pytest.approx(1 / 3)
