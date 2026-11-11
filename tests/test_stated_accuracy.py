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
