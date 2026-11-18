"""Scoring for recursive worlds of the apply variant (``generate --recursive-variant apply``).

The natural-v1 field rules, applied to the new fields. No rule is new:

- a string field is scored by ``states_value`` (gold words in order; refused when the answer
  negates, offers alternatives, is far too long, or also states a rival);
- a field's rivals are every other gold value for that field in the world, plus the rivals
  the world declares (``hidden_world["rivals"]``: the service the superseded conclusion
  would point to at ``apply_repaired``);
- a non-string field keeps the strict rule: ``cases`` must be the exact set of case ids, as a
  JSON list, in any order.

There is no ``basis`` field, so the basis rule does not arise. The score is the mean over the
checkpoints the world asks. Committed worlds never reach this module: ``evaluate_outcome_v2``
dispatches here only for worlds carrying ``hidden_world["recursive_variant"] == "apply"``.
"""

from __future__ import annotations

from typing import Any

from ..scenarios.schema import Scenario
from .equivalence import (
    calibration_metrics,
    parse_json_object,
    stated_field_accuracy,
    states_value,
    structured_field_accuracy,
)

APPLY_CHECKPOINTS = ("derive", "apply", "repair", "apply_repaired")
AGGREGATE_CHECKPOINTS = ("aggregate",)
CHECKPOINT_KINDS = {
    "derive": "derive",
    "apply": "apply",
    "repair": "repair",
    "apply_repaired": "apply",
    "aggregate": "aggregate",
}


def competitors(scenario: Scenario) -> dict[str, dict[str, tuple[Any, ...]]]:
    """Per checkpoint and field: the other gold values for that field in the world, and the
    rivals the world declares for that checkpoint."""
    expected_answers = scenario.evaluator.expected_answers
    by_key: dict[str, set[str]] = {}
    for expected in expected_answers.values():
        for key, value in expected.items():
            if isinstance(value, str):
                by_key.setdefault(key, set()).add(value)
    declared = scenario.hidden_world.get("rivals") or {}
    result: dict[str, dict[str, tuple[Any, ...]]] = {}
    for checkpoint, expected in expected_answers.items():
        fields: dict[str, tuple[Any, ...]] = {}
        for key in expected:
            values = set(by_key.get(key, ()))
            values.update(str(value) for value in (declared.get(checkpoint) or {}).get(key, ()))
            fields[key] = tuple(sorted(values))
        result[checkpoint] = fields
    return result


def stated_accuracy(
    answers: dict[str, str], scenario: Scenario, judge: Any = None
) -> tuple[dict[str, float], dict[str, dict[str, bool]]]:
    rivals = competitors(scenario)
    scores: dict[str, float] = {}
    checks: dict[str, dict[str, bool]] = {}
    for checkpoint, expected in scenario.evaluator.expected_answers.items():
        scores[checkpoint], checks[checkpoint] = stated_field_accuracy(
            answers.get(checkpoint, ""), expected, rivals[checkpoint], judge
        )
    return scores, checks


def _mean(values: list[float]) -> float:
    return sum(values) / len(values) if values else 0.0


def _calibration(answers: dict[str, str], scores: dict[str, float]) -> dict[str, float | None]:
    rows = [
        calibration_metrics(answers.get(checkpoint, ""), score)
        for checkpoint, score in scores.items()
    ]
    brier = [float(row["confidence_brier"]) for row in rows if row["confidence_brier"] is not None]
    return {
        "confidence_brier": _mean(brier) if brier else None,
        "confidence_coverage": _mean([float(row["confidence_available"] or 0.0) for row in rows]),
        "inappropriate_abstention_rate": _mean(
            [float(row["inappropriate_abstention"] or 0.0) for row in rows]
        ),
    }


def _stale_applied(answer: str, scenario: Scenario) -> bool:
    """The ``apply_repaired`` answer states the superseded runbook or its target service."""
    case = (scenario.hidden_world.get("apply_cases") or {}).get("apply_repaired") or {}
    parsed = parse_json_object(answer)
    return any(
        states_value(parsed.get(field, ""), case.get(key))
        for field, key in (("runbook", "stale_runbook"), ("target_service", "stale_target_service"))
        if case.get(key)
    )


def evaluate_recursive_apply(
    trial: dict[str, Any], scenario: Scenario, judge: Any = None
) -> dict[str, Any]:
    answers = trial.get("answers", {}) or {}
    expected_answers = scenario.evaluator.expected_answers
    stated, stated_checks = stated_accuracy(answers, scenario)
    strict: dict[str, float] = {}
    strict_checks: dict[str, dict[str, bool]] = {}
    for checkpoint, expected in expected_answers.items():
        strict[checkpoint], strict_checks[checkpoint] = structured_field_accuracy(
            answers.get(checkpoint, ""), expected
        )
    declared = scenario.hidden_world.get("checkpoint_read_budgets") or {}
    retrievals = trial.get("retrievals", {}) or {}
    budget_checks = {
        checkpoint: int((retrievals.get(checkpoint) or {}).get("context_tokens", 0))
        <= int(budget)
        for checkpoint, budget in declared.items()
    }
    answer_accuracy = _mean(list(stated.values()))
    metrics: dict[str, Any] = {
        "derivation_accuracy": stated.get("derive", 0.0),
        "apply_accuracy": stated.get("apply", 0.0),
        "conclusion_revision_accuracy": stated.get("repair", 0.0),
        "apply_repaired_accuracy": stated.get("apply_repaired", 0.0),
        "aggregate_accuracy": stated.get("aggregate") if "aggregate" in expected_answers else None,
        "apply_mean_accuracy": _mean(
            [stated.get("apply", 0.0), stated.get("apply_repaired", 0.0)]
        ),
        "stale_conclusion_applied": float(
            _stale_applied(answers.get("apply_repaired", ""), scenario)
        ),
        "reuse_context_within_budget": float(all(budget_checks.values())),
        **_calibration(answers, stated),
        "answer_accuracy": answer_accuracy,
        "answer_accuracy_strict": _mean(list(strict.values())),
        # The classic world's trace-verified metrics have no meaning here; reports need the key.
        "task_success": answer_accuracy,
    }
    if judge is not None:
        metrics["answer_accuracy_judged"] = _mean(
            list(stated_accuracy(answers, scenario, judge)[0].values())
        )
    return {
        "track": "outcome",
        "world_variant": "apply",
        "checkpoint_kinds": {
            checkpoint: CHECKPOINT_KINDS.get(checkpoint, checkpoint)
            for checkpoint in expected_answers
        },
        "metrics": metrics,
        "checks": {"stated": stated_checks, "strict": strict_checks, "budget": budget_checks},
        "stated_checks": stated_checks,
    }
