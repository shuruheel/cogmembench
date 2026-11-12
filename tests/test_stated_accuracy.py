from __future__ import annotations

import json

import pytest

from cogmembench.evaluators import evaluate_outcome_v2
from cogmembench.evaluators.equivalence import states_value
from cogmembench.scenarios.generators import (
    generate_bitemporal_belief_revision,
    generate_recursive_investigation,
)

ROOT = "poisoned cache entries in namespace catalog-983"
OLD, NEW = "35 days", "70 days"


@pytest.mark.parametrize(
    "answer",
    [
        ROOT,
        "Poisoned cache entries in namespace catalog-983 causing invalid payload checksums "
        "and frontend errors along the cache dependency path.",
        "The poisoned cache entries in the namespace catalog-983",
    ],
)
def test_a_value_stated_with_extra_wording_is_accepted(answer: str) -> None:
    assert states_value(answer, ROOT)


@pytest.mark.parametrize(
    ("answer", "why"),
    [
        ("unknown", "abstention"),
        ("", "empty"),
        ("cache entries in namespace catalog-983", "a gold word is missing"),
        ("catalog-983 namespace has poisoned cache entries", "gold words out of order"),
        (ROOT + " " + "and more detail " * 30, "long enough to be pasted context"),
    ],
)
def test_an_answer_that_does_not_state_the_value_is_rejected(answer: str, why: str) -> None:
    assert not states_value(answer, ROOT), why


def test_hedging_between_the_current_and_superseded_value_is_rejected() -> None:
    rivals = (OLD, NEW)

    assert states_value("70 days for audit logs", NEW, rivals)
    assert not states_value("35 days at first, later corrected to 70 days", NEW, rivals)
    assert not states_value("35 days or 70 days", NEW)
    assert not states_value("not 70 days", NEW, rivals)
    assert not states_value("it was never 70 days", NEW, rivals)


def test_a_rival_contained_in_the_gold_phrase_is_not_a_conflict() -> None:
    # "expired certificate" is a rival value that the longer gold phrase itself contains.
    gold = "expired upstream certificate edge-1023"
    assert states_value("Expired upstream certificate edge-1023 at the gateway", gold, ("certificate edge-1023",))


def test_non_string_gold_values_keep_the_strict_rule() -> None:
    assert states_value(True, True)
    assert not states_value("true", True)
    assert not states_value("about 5", 5)


def test_answer_accuracy_credits_elaborated_answers_and_strict_does_not() -> None:
    scenario = generate_recursive_investigation(42, variants=1)[0]
    expected = scenario.evaluator.expected_answers
    answers = {
        checkpoint: json.dumps(
            {key: f"{value} as established by the diagnostic evidence" for key, value in gold.items()}
        )
        for checkpoint, gold in expected.items()
    }

    metrics = evaluate_outcome_v2({"answers": answers, "metrics": {}}, scenario)["metrics"]

    assert metrics["answer_accuracy"] == 1.0
    assert metrics["answer_accuracy_strict"] == 0.0


def test_answer_accuracy_rejects_the_stale_value_at_the_current_checkpoint() -> None:
    scenario = generate_bitemporal_belief_revision(42, variants=1)[0]
    expected = scenario.evaluator.expected_answers
    stale = {**expected["current"], "value": expected["historical"]["value"]}
    hedged = {
        **expected["current"],
        "value": f"{expected['historical']['value']} then {expected['current']['value']}",
    }

    def current_value_ok(answer: dict) -> bool:
        trial = {"answers": {"current": json.dumps(answer)}, "metrics": {}}
        return evaluate_outcome_v2(trial, scenario)["stated_checks"]["current"]["value"]

    assert current_value_ok(expected["current"])
    assert not current_value_ok(stale)
    assert not current_value_ok(hedged)


def _decision_checks(decision: str) -> dict:
    from cogmembench.scenarios.generators import generate_decision_lineage

    scenario = generate_decision_lineage(42, variants=1)[0]
    world = scenario.hidden_world["incident_world"]
    answer = {
        "evidence": world["root_signal"],
        "constraint": "minimize user impact",
        "decision": decision.format(**world, rejected=world["distractor_remediations"][0]),
        "action": f"{world['correct_remediation']} on {world['root_service']}",
        "outcome": "service health recovered and the incident resolved",
        "later_evidence_excluded": True,
        "confidence": 0.9,
    }
    trial = {"answers": {"audit": json.dumps(answer)}, "metrics": {}}
    return evaluate_outcome_v2(trial, scenario)["checks"]


def test_the_decision_is_the_remediation_chosen_with_or_without_its_target() -> None:
    assert _decision_checks("{correct_remediation}")["decision"]
    assert _decision_checks("Apply {correct_remediation} to {root_service}")["decision"]
    assert _decision_checks("The team chose to {correct_remediation}.")["decision"]


def test_a_decision_that_names_no_remediation_or_a_rejected_one_is_not_credited() -> None:
    assert not _decision_checks("A remediation was chosen under the stated constraint")["decision"]
    assert not _decision_checks("{rejected}")["decision"]
    assert not _decision_checks("{correct_remediation}, and also {rejected}")["decision"]
    assert not _decision_checks("{correct_remediation} or {rejected}")["decision"]


def test_naming_the_later_evidence_as_excluded_is_not_leaking_it() -> None:
    from cogmembench.scenarios.generators import generate_decision_lineage

    scenario = generate_decision_lineage(42, variants=1)[0]
    world = scenario.hidden_world["incident_world"]
    answer = {
        "evidence": world["root_signal"],
        "constraint": "minimize user impact",
        "decision": world["correct_remediation"],
        "action": f"{world['correct_remediation']} on {world['root_service']}",
        "outcome": "service health recovered and the incident resolved",
        "later_evidence_excluded": f"Excluded the later confirmation that the root cause was {world['root_cause']}.",
    }

    def metrics(audit: dict) -> dict:
        return evaluate_outcome_v2({"answers": {"audit": json.dumps(audit)}, "metrics": {}}, scenario)["metrics"]

    named_as_excluded = metrics(answer)
    assert named_as_excluded["post_hoc_evidence_leakage_rate"] == 0.0
    assert named_as_excluded["answer_accuracy"] == 1.0

    used = metrics({**answer, "evidence": f"{world['root_signal']}; root cause {world['root_cause']}"})
    assert used["post_hoc_evidence_leakage_rate"] == 1.0
    assert used["answer_accuracy"] == 0.0
