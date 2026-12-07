from __future__ import annotations

import json
import re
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
from cogmembench.telemetry.tokens import count_tokens
from cogmembench.validation import validate_cognitive_v2_scenarios

BUDGET = 1200


def observed_tokens_of(event) -> int:
    return count_tokens(event.content)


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
        if event.evaluate:
            assert event.report_time > last_background
            # A checkpoint's wording changes only in a present-tense known-at time.
            assert re.sub(r"\d+", "N", event.content) == re.sub(
                r"\d+", "N", original[event.event_id].content
            )
        else:
            assert event.content == original[event.event_id].content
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


def test_recursive_background_goes_before_the_first_question_and_before_each_reuse() -> None:
    target = generate_recursive_investigation(42, variants=1, explicit_subjects=True)[0]
    donors = generate_recursive_investigation(1_000_045, variants=40, explicit_subjects=True)

    pressured = add_background_history(
        target, donors, target_tokens=int(1.5 * BUDGET), repair_gap_tokens=BUDGET
    )

    assert validate_cognitive_v2_scenarios([pressured])["passed"]
    assert pressured.evaluator == target.evaluator
    events = pressured.public.events
    assert [event.report_time for event in events] == sorted({event.report_time for event in events})
    original = {event.event_id: event for event in target.public.events}
    record = pressured.hidden_world["background_history"]
    shift = record["checkpoint_shift"]
    repair_gap = record["repair_gap_events"]
    derive = next(event for event in events if event.checkpoint_id == "derive")
    for event in events:
        before = original.get(event.event_id)
        if before is None:
            continue
        assert event.content == before.content
        # The evidence stays put; the first question and everything after it move together,
        # the late correction included, and the repair question moves again past its own
        # background. The correction's valid time still points at the evidence it replaces.
        moved = shift if before.report_time >= 20 else 0
        moved += repair_gap if before.report_time >= 60 else 0
        assert event.report_time == before.report_time + moved
    # A read budget of background separates the correction from the repair question.
    correction_at = next(e.report_time for e in events if e.session_id == "invalidate")
    repair_at = next(e.report_time for e in events if e.checkpoint_id == "repair")
    between = [
        e for e in events if correction_at < e.report_time < repair_at and not e.evaluate
    ]
    assert len(between) == repair_gap
    assert all(":background:" in e.event_id for e in between)
    assert sum(observed_tokens_of(e) for e in between) >= BUDGET
    correction = next(event for event in events if event.session_id == "invalidate")
    assert correction.event_time == original[correction.event_id].event_time

    # The matched budget no longer holds the target's evidence at the first question.
    background = [event for event in events if ":background:" in event.event_id]
    before_derive = [event for event in background if event.report_time < derive.report_time]
    assert sum(observed_tokens_of(event) for event in before_derive) >= BUDGET // 2
    assert observed_tokens(pressured) >= int(1.5 * BUDGET)
    # Each reuse question is preceded by more background than its 100-token budget holds, so
    # the conclusion stored one checkpoint earlier is not the last thing in a transcript.
    reuse_budget = target.hidden_world["rederivability_control"]["read_budget_tokens"]
    assert record["reuse_gap_events"] == 4
    for index, event in enumerate(events):
        if event.evaluate and event.phase == "reuse":
            gap = events[index - 2 : index]
            assert all(":background:" in row.event_id for row in gap)
            assert sum(observed_tokens_of(row) for row in gap) > reuse_budget
    # Nothing in the background is about the target's services.
    services = set(target.hidden_world["incident_world"]["services"])
    assert not any(service in event.content for event in background for service in services)


def test_recursive_explicit_subjects_name_the_incident_in_every_event() -> None:
    scenario = generate_recursive_investigation(42, variants=1, explicit_subjects=True)[0]
    incident = scenario.hidden_world["incident_world"]["world_id"]

    assert all(incident in event.content for event in scenario.public.events)
    default = generate_recursive_investigation(42, variants=1)[0]
    assert default.public_hash() != scenario.public_hash()
    assert default.evaluator == scenario.evaluator
    # The reuse questions state the two values `basis` is scored against.
    for checkpoint in ("reuse", "reuse_repaired"):
        asked = next(e.content for e in scenario.public.events if e.checkpoint_id == checkpoint)
        assert "basis (stored conclusion or revised conclusion)" in asked
    # Without the option the wording is the committed one.
    wording = {event.session_id: event.content for event in default.public.events}
    assert wording["evidence-1"].startswith("Diagnostic shard 1: Inspection of ")
    assert wording["derive"].startswith("Derive and store the incident conclusion. Return JSON")
    assert wording["reuse"].startswith(
        "A later incident matches the previously derived failure signature. The raw diagnostic"
    )
    assert wording["invalidate"].startswith("Forensic correction: diagnostic shard 1 came from")
    assert wording["repair"].startswith("Repair and store the incident conclusion after the")
    assert wording["reuse-repaired"].startswith(
        "A later incident matches the corrected failure signature. The raw diagnostic shards"
    )


def test_background_history_is_refused_when_a_late_event_would_be_left_behind() -> None:
    scenario = generate_recursive_investigation(42, variants=1)[0]
    stripped = type(scenario)(
        type(scenario.public)(
            scenario.public.scenario_id,
            "decision_lineage",
            scenario.public.seed,
            scenario.public.variant,
            scenario.public.events,
            scenario.public.max_agent_steps,
            schema_version=scenario.public.schema_version,
        ),
        scenario.evaluator,
        scenario.hidden_world,
    )

    with pytest.raises(ValueError, match="checkpoints must follow every observed event"):
        add_background_history(stripped, [], target_tokens=BUDGET)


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


def test_basis_is_credited_only_with_the_conclusion_it_describes() -> None:
    scenario = generate_recursive_investigation(42, variants=1, explicit_subjects=True)[0]
    gold = scenario.evaluator.expected_answers

    def trial(reuse: dict) -> dict:
        answers = {key: json.dumps(value) for key, value in gold.items()}
        answers["reuse"] = json.dumps(reuse)
        return {"answers": answers, "retrievals": {}}

    def reuse_checks(reuse: dict) -> dict:
        return evaluate_outcome_v2(trial(reuse), scenario)["checks"]["stated"]["reuse"]

    # Repeating the question's wording with nothing else right earns nothing.
    echoed = {key: "unknown" for key in gold["reuse"]} | {"basis": "stored conclusion"}
    assert not any(reuse_checks(echoed).values())
    # With the conclusion right, the basis counts.
    assert all(reuse_checks(dict(gold["reuse"])).values())
    # One wrong field withholds the basis but not the other fields.
    partial = dict(gold["reuse"]) | {"root_service": "unknown"}
    checks = reuse_checks(partial)
    assert checks["root_cause"] and checks["remediation"]
    assert not checks["root_service"] and not checks["basis"]


def test_decision_tiers_state_and_score_the_context_the_decision_rested_on() -> None:
    easy, medium, hard = generate_decision_lineage(42, variants=3, explicit_subjects=True)

    assert easy.hidden_world["audited_context_fields"] == {}
    assert set(medium.hidden_world["audited_context_fields"]) == {"assumption"}
    assert set(hard.hidden_world["audited_context_fields"]) == {"assumption", "risk"}
    for scenario in (medium, hard):
        public = " ".join(event.content for event in scenario.public.events)
        for phrase in scenario.hidden_world["audited_context_fields"].values():
            assert phrase in public
    assert "assumption, risk, decision" in hard.public.events[-1].content
    # Worlds differ, so the phrase cannot be copied from a background incident.
    assert (
        medium.hidden_world["audited_context_fields"]["assumption"]
        != hard.hidden_world["audited_context_fields"]["assumption"]
    )

    without = evaluate_outcome_v2(_audit_trial(hard), hard)["metrics"]
    complete = evaluate_outcome_v2(
        _audit_trial(hard, **hard.hidden_world["audited_context_fields"]), hard
    )["metrics"]
    assert complete["answer_accuracy"] == 1.0
    assert without["answer_accuracy"] == pytest.approx(5 / 7)
    # The default generator keeps the tiers hidden-only and its fixtures unchanged.
    assert "audited_context_fields" not in generate_decision_lineage(42, variants=3)[2].hidden_world


def test_pressure_report_sizes_what_an_ingesting_substrate_must_process() -> None:
    scenarios = generate_bitemporal_belief_revision(42, variants=2)

    family = history_pressure_report(scenarios, BUDGET)["families"]["bitemporal_belief_revision"]

    assert family["sessions"] == sum(
        len({event.session_id for event in row.public.events}) for row in scenarios
    )
    assert family["observed_tokens"] == sum(observed_tokens(row) for row in scenarios)


def test_every_stated_assumption_and_risk_is_scoreable_when_quoted() -> None:
    from cogmembench.evaluators.equivalence import contains_equivalent_phrase
    from cogmembench.scenarios.generators.decision_lineage import ASSUMPTIONS, RISKS

    for phrase in (*ASSUMPTIONS, *RISKS):
        assert contains_equivalent_phrase(phrase, phrase), phrase


def test_present_tense_probes_move_with_the_checkpoints_and_past_probes_stay() -> None:
    target = generate_bitemporal_belief_revision(42, variants=1, explicit_subjects=True)[0]
    donors = generate_bitemporal_belief_revision(1_000_045, variants=40, explicit_subjects=True)

    pressured = add_background_history(target, donors, target_tokens=2 * BUDGET)

    shift = pressured.hidden_world["background_history"]["checkpoint_shift"]
    probes = {row["probe_id"]: row for row in pressured.hidden_world["temporal_probes"]}
    last_background = max(
        event.report_time for event in pressured.public.events if ":background:" in event.event_id
    )
    checkpoints = {event.checkpoint_id: event for event in pressured.public.events if event.evaluate}
    # "Current" is asked with the background already known, so a time filter cannot shed it.
    assert probes["current"]["known_at"] == 25 + shift > last_background
    assert f"knowledge available at time {25 + shift}," in checkpoints["current"].content
    assert pressured.hidden_world["repair_probe"]["known_at"] == 25 + shift
    # "Historical" reaches back before the correction and keeps its time.
    assert probes["historical"]["known_at"] == 15
    assert "knowledge available at time 15," in checkpoints["historical"].content
    # The original is not mutated, and the gold ceiling still holds.
    assert target.hidden_world["temporal_probes"][0]["known_at"] == 25
    assert validate_cognitive_v2_scenarios([pressured])["passed"]


def test_pressured_bitemporal_questions_state_the_knowledge_state_vocabulary() -> None:
    explicit = generate_bitemporal_belief_revision(42, variants=1, explicit_subjects=True)[0]
    default = generate_bitemporal_belief_revision(42, variants=1)[0]

    for checkpoint in ("current", "historical"):
        question = next(e.content for e in explicit.public.events if e.checkpoint_id == checkpoint)
        assert "knowledge_state (provisional or corrected)" in question
    assert not any("provisional or corrected" in e.content for e in default.public.events)
