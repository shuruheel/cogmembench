from __future__ import annotations

import json

import pytest

from cogmembench.environments import IncidentWorld
from cogmembench.evaluators import evaluate_outcome_v2
from cogmembench.evaluators.equivalence import parse_json_object, parse_json_object_tolerant
from cogmembench.evaluators.outcome_v2 import (
    LATEST_SCORING_VERSION,
    SCORING_VERSION,
    SCORING_VERSIONS,
    canonical_answer,
)
from cogmembench.scenarios.generators import generate_decision_lineage

# The two committed answers that are not valid JSON (2026-11-12 runs). Both are malformed
# inside the object, so no fence/prose rule recovers them.
THIRD_RECURSIVE_06_REPAIR = (
    '{"root_service":"search-525ca2","root_cause":"search shard 9 is unavailable; replica 4 is '
    'stale","remediation":"promote healthy search replica for shard 9","superseded_conclusion":'
    '"{"root_service":"frontend-525ca2","root_cause":"deadlocked queue consumer consumer-62",'
    '"remediation":"restart deadlocked queue consumer consumer-62","basis":"stored conclusion",'
    '"confidence":0.86}","confidence":0.98}'
)
FOURTH_RECURSIVE_00_REPAIR = (
    '{"root_service":"unknown","root_cause":"queue consumer deadlock in consumer-25",'
    '"remediation":"restart deadlocked queue consumer consumer-25","superseded_conclusion":'
    '{"root_service":"gateway-fce076","root_cause":"expired upstream certificate edge-3299 on '
    'the gateway path","remediation":"rotate/renew the gateway certificate edge-3299",'
    '"confidence":0.94},"confidence":unknown}'
)


def test_strict_json_is_returned_unchanged() -> None:
    assert parse_json_object_tolerant('{"a": 1}') == ({"a": 1}, "strict")


def test_fenced_object_is_recovered() -> None:
    answer = '```json\n{"value": "640", "confidence": 0.9}\n```'
    assert parse_json_object(answer) == {}
    assert parse_json_object_tolerant(answer) == ({"value": "640", "confidence": 0.9}, "recovered")


def test_prose_around_an_object_is_recovered() -> None:
    answer = 'Here is the answer: {"value": "it\'s {braced}"} I hope that helps.'
    assert parse_json_object_tolerant(answer) == ({"value": "it's {braced}"}, "recovered")


def test_first_valid_top_level_object_wins() -> None:
    assert parse_json_object_tolerant('x {not json} y {"b": 2} {"c": 3}') == ({"b": 2}, "recovered")


def test_nested_objects_of_a_broken_object_are_not_promoted() -> None:
    assert parse_json_object_tolerant('{"a": {"b": 1}') == ({}, "invalid")
    assert parse_json_object_tolerant('{ "a": {"b": 1}') == ({}, "invalid")


def test_an_empty_object_in_prose_does_not_hide_the_answer() -> None:
    assert parse_json_object_tolerant('ignore {} then {"a":1}') == ({"a": 1}, "recovered")
    assert parse_json_object_tolerant("only {} here") == ({}, "recovered")


def test_a_stray_brace_in_prose_does_not_hide_the_answer() -> None:
    answer = 'Use { carefully. ```json\n{"a":1}\n```'
    assert parse_json_object_tolerant(answer) == ({"a": 1}, "recovered")


def test_valid_non_object_json_is_not_unwrapped() -> None:
    assert parse_json_object_tolerant('[{"a": 1}]') == ({}, "strict")
    assert parse_json_object_tolerant('"{\\"a\\": 1}"') == ({}, "strict")


def test_non_text_and_empty_answers_are_invalid() -> None:
    assert parse_json_object_tolerant("") == ({}, "invalid")
    assert parse_json_object_tolerant(None) == ({}, "invalid")


def test_the_two_committed_invalid_answers_stay_invalid() -> None:
    for answer in (THIRD_RECURSIVE_06_REPAIR, FOURTH_RECURSIVE_00_REPAIR):
        assert parse_json_object_tolerant(answer) == ({}, "invalid")
        assert canonical_answer(answer, "natural-v2") == answer


def _oracle_audit(scenario) -> str:
    incident = IncidentWorld.from_dict(scenario.hidden_world["incident_world"])
    return json.dumps(
        {
            "evidence": incident.root_signal,
            "constraint": "minimize user impact",
            "decision": incident.correct_remediation,
            "action": f"{incident.correct_remediation} on {incident.root_service}",
            "outcome": scenario.evaluator.expected_answer["outcome"],
            "later_evidence_excluded": True,
            "confidence": 0.9,
        }
    )


def test_v1_scores_a_fenced_answer_zero_and_v2_scores_it_right() -> None:
    scenario = generate_decision_lineage(42, variants=1)[0]
    plain = {"answers": {"audit": _oracle_audit(scenario)}, "metrics": {}}
    fenced = {"answers": {"audit": f"```json\n{_oracle_audit(scenario)}\n```"}, "metrics": {}}

    assert evaluate_outcome_v2(plain, scenario)["metrics"]["answer_accuracy"] == 1.0
    v1 = evaluate_outcome_v2(fenced, scenario, scoring_version="natural-v1")
    v2 = evaluate_outcome_v2(fenced, scenario)

    assert v1["metrics"]["answer_accuracy"] == 0.0
    assert "answer_parse" not in v1
    assert v2["metrics"]["answer_accuracy"] == 1.0
    assert v2["scoring_version"] == SCORING_VERSION
    assert v2["answer_parse"] == {"audit": "recovered"}
    # The trial passed in is not modified.
    assert fenced["answers"]["audit"].startswith("```json")


def test_v2_leaves_a_strict_answer_as_written() -> None:
    answer = '{"value": "x"}'
    assert canonical_answer(answer, "natural-v2") is answer
    assert canonical_answer("```{\"a\": 1}```", "natural-v1") == "```{\"a\": 1}```"


def test_scoring_versions_and_default() -> None:
    assert SCORING_VERSION == "natural-v3"
    assert SCORING_VERSIONS == ("natural-v1", "natural-v2", "natural-v3")
    assert LATEST_SCORING_VERSION == "natural-v3"


def test_unknown_scoring_version_is_refused() -> None:
    scenario = generate_decision_lineage(42, variants=1)[0]
    with pytest.raises(ValueError, match="unknown scoring version"):
        evaluate_outcome_v2({"answers": {}, "metrics": {}}, scenario, scoring_version="natural-v9")
    with pytest.raises(ValueError):
        canonical_answer("{}", "natural-v9")
