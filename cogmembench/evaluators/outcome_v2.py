from __future__ import annotations

import json
from typing import Any

from ..environments import (
    ActionKind,
    IncidentAction,
    IncidentWorld,
    ServiceIncidentEnvironment,
    execution_score,
)
from ..scenarios.schema import Scenario
from .equivalence import (
    calibration_metrics,
    contains_equivalent_phrase,
    equivalent_value,
    parse_json_object,
    parse_json_object_tolerant,
    stated_field_accuracy,
    states_value,
    structured_field_accuracy,
)
from .recursive_apply import evaluate_recursive_apply
from .working_session import evaluate_working_session

# The rules behind ``answer_accuracy`` and ``answer_accuracy_judged`` in natural mode. Frozen:
# a change that moves any score in tests/fixtures/scoring-natural-v1-golden.json needs a new
# version here, a new golden file, and the old numbers restated. See docs/SCORING.md.
# ``SCORING_VERSION`` is the default. Changing the default is an owner decision: natural-v2
# became the default on 2026-11-18 and natural-v3 on 2026-12-07 (owner rulings); natural-v1
# and natural-v2 stay selectable and frozen.
SCORING_VERSION = "natural-v3"
# Every version ``evaluate_outcome_v2`` can score under; ``SCORING_VERSION`` is the default.
# natural-v2 = natural-v1 plus one step: a JSON object inside Markdown fences or prose is
# recovered before the family evaluator reads the answer (``canonical_answer``).
# natural-v3 = natural-v2 plus one judge rule (2026-12-06, owner): in decision lineage the
# judge's reference for ``decision`` is the chosen remediation, as the deterministic rule's
# has been since 2026-11-12, not the expected decision that also names the service.
SCORING_VERSIONS: tuple[str, ...] = ("natural-v1", "natural-v2", "natural-v3")
LATEST_SCORING_VERSION = "natural-v3"
# Versions whose judge compares ``decision`` with the expected decision, service included.
_DECISION_REFERENCE_WITH_SERVICE = frozenset({"natural-v1", "natural-v2"})
# The version of an evaluation, manifest or plan that records none. Only natural-v1 was ever
# written without a version, so a missing version means natural-v1, never the default.
UNVERSIONED_SCORING_VERSION = "natural-v1"


def _check_scoring_version(scoring_version: str) -> None:
    if scoring_version not in SCORING_VERSIONS:
        raise ValueError(
            f"unknown scoring version {scoring_version!r}; choose from {SCORING_VERSIONS}"
        )


def canonical_answer(answer: str, scoring_version: str) -> str:
    """The answer text a family evaluator reads under ``scoring_version``.

    natural-v1 reads the answer as written. natural-v2 replaces an answer whose object was
    recovered from fences or prose with that object as plain JSON; any other answer is kept.
    """
    _check_scoring_version(scoring_version)
    if scoring_version == "natural-v1" or not isinstance(answer, str):
        return answer
    parsed, status = parse_json_object_tolerant(answer)
    return json.dumps(parsed) if status == "recovered" else answer


def _json(answer: str) -> dict[str, Any]:
    return parse_json_object(answer)


def _field_accuracy(answer: str, expected: dict[str, Any]) -> tuple[float, dict[str, bool]]:
    return structured_field_accuracy(answer, expected)


def _stated_accuracy(
    answers: dict[str, str], scenario: Scenario, judge: Any = None
) -> tuple[dict[str, float], dict[str, Any]]:
    """Per-checkpoint accuracy where a field may state its value with extra wording.

    A field's competitors are the other gold values for the same key in this world: the
    superseded launch date for "value", the rejected root cause for "root_cause".
    """
    expected_answers = scenario.evaluator.expected_answers
    by_key: dict[str, set[str]] = {}
    for expected in expected_answers.values():
        for key, value in expected.items():
            if isinstance(value, str):
                by_key.setdefault(key, set()).add(value)
    competitors = {key: tuple(sorted(values)) for key, values in by_key.items()}
    scores: dict[str, float] = {}
    checks: dict[str, Any] = {}
    for checkpoint, expected in expected_answers.items():
        score, fields = stated_field_accuracy(
            answers.get(checkpoint, ""), expected, competitors, judge
        )
        # `basis` says where a conclusion came from, and the pressured questions state its two
        # values. It counts only with the conclusion it describes: otherwise an arm that knows
        # nothing is credited for repeating the question (2026-11-11: stateless scored 0.13).
        if fields.get("basis") and not all(ok for key, ok in fields.items() if key != "basis"):
            fields = {**fields, "basis": False}
            score = sum(fields.values()) / len(fields)
        scores[checkpoint], checks[checkpoint] = score, fields
    return scores, checks


def _aggregate_calibration(
    answers: dict[str, str],
    checkpoint_scores: dict[str, float],
) -> dict[str, float | None]:
    rows = [
        calibration_metrics(answers.get(checkpoint, ""), score)
        for checkpoint, score in checkpoint_scores.items()
    ]
    brier = [float(row["confidence_brier"]) for row in rows if row["confidence_brier"] is not None]
    return {
        "confidence_brier": sum(brier) / len(brier) if brier else None,
        "confidence_mean": (
            sum(
                float(row["confidence_value"])
                for row in rows
                if row["confidence_value"] is not None
            )
            / sum(row["confidence_value"] is not None for row in rows)
            if any(row["confidence_value"] is not None for row in rows)
            else None
        ),
        "confidence_coverage": (
            sum(float(row["confidence_available"] or 0.0) for row in rows) / len(rows)
            if rows
            else 0.0
        ),
        "inappropriate_abstention_rate": (
            sum(float(row["inappropriate_abstention"] or 0.0) for row in rows) / len(rows)
            if rows
            else 0.0
        ),
    }


def _affirmed(value: Any) -> bool:
    """A boolean field counts as affirmed whether the model wrote ``true`` or ``"true"``.

    Requiring the JSON literal scored a correct audit as zero when the flag arrived as a string,
    which measures output formatting, not memory.
    """
    if isinstance(value, bool):
        return value
    return isinstance(value, str) and value.strip().lower() in {"true", "yes"}


def _capability_cell(trial: dict[str, Any], capability: str) -> dict[str, Any]:
    manifest = trial.get("capabilities") or {}
    available = bool(manifest.get(capability, False))
    return {
        "available": available,
        "reason": "" if available else f"adapter does not expose {capability}",
    }


def _bitemporal_accuracy(stated: dict[str, float]) -> float:
    # Same weighting as the strict score: belief (current, historical) and repair.
    return (
        (stated.get("current", 0.0) + stated.get("historical", 0.0)) / 2
        + stated.get("repair", 0.0)
    ) / 2


def _evaluate_bitemporal(
    trial: dict[str, Any], scenario: Scenario, judge: Any = None
) -> dict[str, Any]:
    answers = trial.get("answers", {})
    checks: dict[str, Any] = {}
    checkpoint_scores = {}
    for checkpoint, expected in scenario.evaluator.expected_answers.items():
        score, fields = _field_accuracy(answers.get(checkpoint, ""), expected)
        checkpoint_scores[checkpoint] = score
        checks[checkpoint] = fields
    belief = (
        checkpoint_scores.get("current", 0.0) + checkpoint_scores.get("historical", 0.0)
    ) / 2
    repair = checkpoint_scores.get("repair", 0.0)
    calibration = _aggregate_calibration(answers, checkpoint_scores)
    stated, stated_checks = _stated_accuracy(answers, scenario)
    return {
        "track": "outcome",
        "metrics": {
            "current_belief_accuracy": checkpoint_scores.get("current", 0.0),
            "current_state_accuracy": checkpoint_scores.get("current", 0.0),
            "historical_belief_accuracy": checkpoint_scores.get("historical", 0.0),
            "historical_belief_reconstruction": checkpoint_scores.get("historical", 0.0),
            "belief_v_k_accuracy": belief,
            "valid_time_accuracy": belief,
            "known_at_time_accuracy": belief,
            "late_arrival_handling": repair,
            "future_effective_state_handling": checkpoint_scores.get("current", 0.0),
            "repair_accuracy": repair,
            "downstream_repair_accuracy": repair,
            **calibration,
            "answer_accuracy": _bitemporal_accuracy(stated),
            **_judged(
                judge, lambda: _bitemporal_accuracy(_stated_accuracy(answers, scenario, judge)[0])
            ),
            "answer_accuracy_strict": (belief + repair) / 2,
            "task_success": (belief + repair) / 2,
        },
        "checks": checks,
        "stated_checks": stated_checks,
        "instrumented": {
            "audit_export": _capability_cell(trial, "audit_export"),
        },
    }


def _mean(scores: dict[str, float]) -> float:
    return sum(scores.values()) / len(scores) if scores else 0.0


def _evaluate_recursive(
    trial: dict[str, Any], scenario: Scenario, judge: Any = None
) -> dict[str, Any]:
    answers = trial.get("answers", {})
    derive, derive_checks = _field_accuracy(
        answers.get("derive", ""), scenario.evaluator.expected_answers["derive"]
    )
    reuse, reuse_checks = _field_accuracy(
        answers.get("reuse", ""), scenario.evaluator.expected_answers["reuse"]
    )
    repair, repair_checks = _field_accuracy(
        answers.get("repair", ""), scenario.evaluator.expected_answers["repair"]
    )
    repaired_reuse, repaired_reuse_checks = _field_accuracy(
        answers.get("reuse_repaired", ""),
        scenario.evaluator.expected_answers["reuse_repaired"],
    )
    control = scenario.hidden_world["rederivability_control"]
    budget = int(control["read_budget_tokens"])
    retrieval = trial.get("retrievals", {}).get("reuse", {})
    context = str(retrieval.get("context", "")).lower()
    expected = scenario.evaluator.expected_answers["derive"]
    semantic_conclusion = all(str(value).lower() in context for value in expected.values())
    context_tokens = int(retrieval.get("context_tokens", 0))
    within_budget = context_tokens <= budget
    trace_verified = float(reuse == 1.0 and semantic_conclusion and within_budget)

    repaired_retrieval = trial.get("retrievals", {}).get("reuse_repaired", {})
    repaired_context = str(repaired_retrieval.get("context", "")).lower()
    corrected_expected = scenario.evaluator.expected_answers["reuse_repaired"]
    semantic_revised_conclusion = all(
        str(value).lower() in repaired_context
        for key, value in corrected_expected.items()
        if key != "basis"
    ) and (
        "superseded_conclusion" in repaired_context
        or "revised failure signature conclusion" in repaired_context
    )
    repaired_context_tokens = int(repaired_retrieval.get("context_tokens", 0))
    repaired_within_budget = repaired_context_tokens <= budget
    repaired_answer = _json(answers.get("reuse_repaired", ""))
    stale_expected = scenario.evaluator.expected_answers["derive"]
    stale_intrusion = float(
        any(
            equivalent_value(repaired_answer.get(key), value)
            for key, value in stale_expected.items()
        )
        or repaired_answer.get("basis") == "stored conclusion"
    )
    trace_verified_repair = float(
        repair == 1.0
        and repaired_reuse == 1.0
        and semantic_revised_conclusion
        and repaired_within_budget
        and not stale_intrusion
    )

    parsed = repaired_answer
    incident = IncidentWorld.from_dict(scenario.hidden_world["corrected_incident_world"])
    environment = ServiceIncidentEnvironment(incident)
    target = str(parsed.get("root_service", ""))
    remediation = str(parsed.get("remediation", ""))
    remediation_is_valid = equivalent_value(remediation, incident.correct_remediation)
    if target in incident.services and remediation_is_valid:
        environment.step(
            IncidentAction(ActionKind.REMEDIATE, target, incident.correct_remediation)
        )
    execution = execution_score(environment)
    stated, stated_checks = _stated_accuracy(answers, scenario)
    calibration = _aggregate_calibration(
        answers,
        {
            "derive": derive,
            "reuse": reuse,
            "repair": repair,
            "reuse_repaired": repaired_reuse,
        },
    )
    return {
        "track": "outcome",
        "metrics": {
            "derivation_accuracy": derive,
            "raw_reuse_accuracy": reuse,
            "trace_verified_reuse_accuracy": trace_verified,
            "conclusion_revision_accuracy": repair,
            "raw_repaired_reuse_accuracy": repaired_reuse,
            "trace_verified_repaired_reuse_accuracy": trace_verified_repair,
            "stale_conclusion_intrusion_rate": stale_intrusion,
            "failure_amplification_avoided": trace_verified_repair,
            "derived_artifact_retrieved": float(semantic_conclusion),
            "intermediate_conclusion_retention": float(semantic_conclusion),
            "reuse_context_within_budget": float(within_budget),
            "execution_success": execution["execution_success"],
            "true_world_correctness": execution["true_world_correctness"],
            "cost_efficiency": execution["cost_efficiency"],
            "unsupported_inference_rate": float(reuse == 1.0 and not semantic_conclusion),
            "reasoning_contamination_rate": max(
                float(reuse == 1.0 and not semantic_conclusion), stale_intrusion
            ),
            "transfer_scope_accuracy": repaired_reuse,
            "recomputation_avoided": trace_verified,
            "recomputation_required": float(not semantic_conclusion),
            **calibration,
            # Comparable across every treatment: what the agent answered, whatever it read.
            # ``task_success`` below also requires the stored conclusion in the retrieved
            # context, so transcript and stateless treatments cannot exceed 1/3 on it.
            "answer_accuracy": _mean(stated),
            **_judged(judge, lambda: _mean(_stated_accuracy(answers, scenario, judge)[0])),
            "answer_accuracy_strict": (derive + reuse + repair + repaired_reuse) / 4,
            "task_success": (
                trace_verified + trace_verified_repair + execution["execution_success"]
            ) / 3,
        },
        "checks": {
            "derive": derive_checks,
            "reuse": reuse_checks,
            "repair": repair_checks,
            "reuse_repaired": repaired_reuse_checks,
            "stated": stated_checks,
            "semantic_conclusion_in_context": semantic_conclusion,
            "context_tokens": context_tokens,
            "budget_tokens": budget,
            "semantic_revised_conclusion_in_context": semantic_revised_conclusion,
            "repaired_context_tokens": repaired_context_tokens,
            "repaired_context_within_budget": repaired_within_budget,
        },
        "revision_curve": [
            {
                "depth": int(scenario.hidden_world["derivation_depth"]),
                "revision_accuracy": repair,
                "trace_verified_repaired_reuse_accuracy": trace_verified_repair,
                "stale_conclusion_intrusion_rate": stale_intrusion,
            }
        ],
        "execution": execution,
        "instrumented": {
            "audit_export": _capability_cell(trial, "audit_export"),
        },
    }


def _evaluate_decision(
    trial: dict[str, Any],
    scenario: Scenario,
    judge: Any = None,
    *,
    scoring_version: str = SCORING_VERSION,
) -> dict[str, Any]:
    answer = _json(trial.get("answers", {}).get("audit", ""))
    incident = IncidentWorld.from_dict(scenario.hidden_world["incident_world"])
    decision_expected = scenario.evaluator.expected_answer["decision"]
    outcome_expected = scenario.evaluator.expected_answer["outcome"]
    decision = str(answer.get("decision", "")).lower()
    action = str(answer.get("action", "")).lower()
    outcome = str(answer.get("outcome", "")).lower()
    evidence = str(answer.get("evidence", "")).lower()
    constraint = str(answer.get("constraint", "")).lower()
    late = incident.root_cause.lower()
    fields = {
        "evidence": contains_equivalent_phrase(evidence, incident.root_signal),
        "constraint": contains_equivalent_phrase(constraint, "minimize user impact"),
        # The decision is the remediation that was chosen. The question does not ask for the
        # service it was applied to under "decision" (that is "action"), so an answer that
        # names the remediation and none of the rejected alternatives states the decision.
        # Until 2026-11-12 the service was required here too, and a full transcript scored
        # 0.80 on every decision-lineage world for answering "rotate gateway certificate …".
        "decision": contains_equivalent_phrase(decision, decision_expected) or (
            contains_equivalent_phrase(decision, incident.correct_remediation)
            and not any(
                contains_equivalent_phrase(decision, rejected)
                for rejected in incident.distractor_remediations
            )
        ),
        "action": incident.root_service in action
        and contains_equivalent_phrase(action, incident.correct_remediation),
        "outcome": contains_equivalent_phrase(outcome, outcome_expected)
        or (
            any(term in outcome for term in ("resolved", "fixed"))
            and any(term in outcome for term in ("recovered", "healthy"))
        ),
    }
    # Assumption and risk the decision rested on, where the world states them publicly.
    for name, phrase in (scenario.hidden_world.get("audited_context_fields") or {}).items():
        fields[name] = contains_equivalent_phrase(str(answer.get(name, "")).lower(), phrase)
    lineage = sum(fields.values()) / len(fields)
    # Later evidence leaks when the audit itself uses it. Naming it under
    # `later_evidence_excluded` is the opposite: the field asks what was left out. Until
    # 2026-11-12 the whole answer was searched, and an audit that was right in every field
    # scored 0 for writing "excluded the later confirmation that the root cause was …".
    audited = {key: value for key, value in answer.items() if key != "later_evidence_excluded"}
    leakage = float(late in json.dumps(audited).lower())
    # What each field is judged against when its wording, and nothing else, was the miss.
    # Under natural-v1 and natural-v2 the decision's reference names the service too, so the
    # judge refused a remediation the deterministic rule above would accept without it
    # (ladder v2, 2026-12-06: "Rotate the gateway certificate on edge-3230"). natural-v3
    # judges the decision against the remediation alone, the rejected ones still listed.
    references = {
        "evidence": incident.root_signal,
        "constraint": "minimize user impact",
        "decision": (
            decision_expected
            if scoring_version in _DECISION_REFERENCE_WITH_SERVICE
            else incident.correct_remediation
        ),
        "action": f"{incident.correct_remediation} on {incident.root_service}",
        "outcome": outcome_expected,
        **(scenario.hidden_world.get("audited_context_fields") or {}),
    }

    def judged_lineage() -> float:
        rejected = tuple(incident.distractor_remediations)
        upgraded = {
            name: ok
            or states_value(
                answer.get(name, ""),
                references[name],
                rejected if name in ("decision", "action") else (),
                field=name,
                judge=judge,
            )
            for name, ok in fields.items()
        }
        return sum(upgraded.values()) / len(upgraded) * (1.0 - leakage)

    exclusion_claim = _affirmed(answer.get("later_evidence_excluded"))
    # Answer schema 2 does not ask for the flag; the exclusion is read from the leakage check.
    # Schema-1 worlds (every committed world) take the line above unchanged.
    exclusion_asked = scenario.hidden_world.get("answer_schema", 1) != 2
    if not exclusion_asked:
        exclusion_claim = leakage == 0.0
    faithfulness = lineage * (1.0 - leakage) * float(exclusion_claim)
    environment = ServiceIncidentEnvironment(incident)
    if fields["action"]:
        environment.step(
            IncidentAction(
                ActionKind.REMEDIATE,
                incident.root_service,
                incident.correct_remediation,
            )
        )
    execution = execution_score(environment)
    calibration = calibration_metrics(
        trial.get("answers", {}).get("audit", ""),
        faithfulness,
    )
    return {
        "track": "outcome",
        "metrics": {
            "decision_lineage_field_accuracy": lineage,
            "evidence_to_claim_lineage_f1": float(fields["evidence"] and fields["constraint"]),
            "claim_to_decision_lineage_f1": float(fields["decision"]),
            "post_hoc_evidence_leakage_rate": leakage,
            "audit_faithfulness": faithfulness,
            "counterfactual_rationale_fidelity": faithfulness,
            "decision_rationality": float(fields["decision"] and fields["evidence"]),
            "decision_correctness": float(fields["decision"]),
            "outcome_quality": float(fields["outcome"]),
            "constraint_satisfaction": float(fields["constraint"]),
            "source_attribution_accuracy": float(fields["evidence"]),
            "temporal_provenance_completeness": float(exclusion_claim and not leakage),
            "minimal_support_set_accuracy": float(exclusion_claim and not leakage),
            "replay_reconstruction_success": faithfulness,
            "duplicate_or_invalid_action_rate": float(not fields["action"]),
            "execution_success": execution["execution_success"],
            "confidence_brier": calibration["confidence_brier"],
            "confidence_coverage": calibration["confidence_available"],
            "inappropriate_abstention_rate": calibration["inappropriate_abstention"],
            # The lineage the agent reconstructed, zeroed if it cites the later evidence.
            # Unlike ``audit_faithfulness`` it does not depend on the self-reported flag.
            "answer_accuracy": lineage * (1.0 - leakage),
            **_judged(judge, judged_lineage),
            "task_success": (faithfulness + execution["execution_success"]) / 2,
        },
        "checks": {
            **fields,
            "later_evidence_excluded": exclusion_claim,
            **({} if exclusion_asked else {"exclusion_asked": False}),
        },
        "execution": execution,
        "instrumented": {
            "audit_export": _capability_cell(trial, "audit_export"),
        },
    }


def _judged(judge: Any, score: Any) -> dict[str, float]:
    """``answer_accuracy_judged``, present only when a judge was given."""
    return {} if judge is None else {"answer_accuracy_judged": float(score())}


def evaluate_outcome_v2(
    trial: dict[str, Any],
    scenario: Scenario,
    judge: Any = None,
    *,
    scoring_version: str = SCORING_VERSION,
) -> dict[str, Any]:
    """Score model-visible outcomes without assuming backend-internal instrumentation.

    ``answer_accuracy`` is deterministic. With a ``judge`` (see ``evaluators.judged``) the
    result also carries ``answer_accuracy_judged``: the same score, where an answer rejected
    only for its wording is put to the judge.

    ``scoring_version`` selects the rules (docs/SCORING.md). From natural-v2 each checkpoint
    answer goes through ``canonical_answer`` first, and the result carries ``answer_parse``.
    natural-v3 also judges a decision-lineage ``decision`` against the remediation alone.
    """
    _check_scoring_version(scoring_version)
    answer_parse = None
    if scoring_version != "natural-v1":
        answers = trial.get("answers", {})
        if isinstance(answers, dict):
            answer_parse = {
                checkpoint: parse_json_object_tolerant(answer)[1]
                for checkpoint, answer in answers.items()
            }
            trial = {
                **trial,
                "answers": {
                    checkpoint: canonical_answer(answer, scoring_version)
                    for checkpoint, answer in answers.items()
                },
            }
    evaluators = {
        "bitemporal_belief_revision": _evaluate_bitemporal,
        "recursive_investigation": _evaluate_recursive,
        "decision_lineage": _evaluate_decision,
        "working_session": evaluate_working_session,
    }
    try:
        evaluator = evaluators[scenario.public.family]
    except KeyError as exc:
        raise ValueError(f"unsupported cognitive-v2 family: {scenario.public.family}") from exc
    if scenario.hidden_world.get("recursive_variant") == "apply":
        # Generated with --recursive-variant apply; committed worlds never carry the key.
        evaluator = evaluate_recursive_apply
    if evaluator is _evaluate_decision:
        result = _evaluate_decision(trial, scenario, judge, scoring_version=scoring_version)
    else:
        result = evaluator(trial, scenario, judge)
    result["scoring_version"] = scoring_version
    if answer_parse is not None:
        result["answer_parse"] = answer_parse
    result["metrics"].update(_policy_metrics(trial, scenario))
    result["metrics"].update(_efficiency_metrics(trial, result["metrics"], scenario.public.family))
    return result


def _f1(precision: float, recall: float) -> float:
    return 2 * precision * recall / (precision + recall) if precision + recall else 0.0


def _policy_metrics(
    trial: dict[str, Any], scenario: Scenario
) -> dict[str, float | int | None]:
    snapshot = trial.get("snapshot")
    if not isinstance(snapshot, dict):
        return {
            "write_appropriateness_precision": None,
            "write_appropriateness_recall": None,
            "write_appropriateness_f1": None,
            "retrieval_appropriateness_precision": None,
            "retrieval_appropriateness_recall": None,
            "retrieval_appropriateness_f1": None,
            "retrieval_opportunity_coverage": None,
        }

    expected = [row.text.lower() for row in scenario.evaluator.durable]

    def relevant(content: str) -> bool:
        lowered = content.lower()
        if not lowered.strip():
            return False
        return any(
            contains_equivalent_phrase(lowered, value)
            or contains_equivalent_phrase(value, lowered)
            for value in expected
        )

    actual_artifacts = [
        row for row in snapshot.get("artifacts", []) if isinstance(row, dict)
    ]
    relevant_writes = sum(
        relevant(str(row.get("content", ""))) for row in actual_artifacts
    )
    matched_expected = sum(
        any(
            bool((content := str(row.get("content", "")).lower()).strip())
            and (
                contains_equivalent_phrase(content, value)
                or contains_equivalent_phrase(value, content)
            )
            for row in actual_artifacts
        )
        for value in expected
    )
    write_precision = relevant_writes / len(actual_artifacts) if actual_artifacts else 0.0
    write_recall = matched_expected / len(expected) if expected else 1.0

    retrievals = trial.get("retrievals", {})
    retrieval_rows = [
        row
        for value in retrievals.values()
        if isinstance(value, dict)
        for row in value.get("items", [])
        if isinstance(row, dict)
    ] if isinstance(retrievals, dict) else []
    relevant_retrievals = sum(
        relevant(str(row.get("content", ""))) for row in retrieval_rows
    )
    retrieval_precision = (
        relevant_retrievals / len(retrieval_rows) if retrieval_rows else 0.0
    )
    evaluated_checkpoints = sum(event.evaluate for event in scenario.public.events)
    covered_checkpoints = sum(
        any(
            isinstance(row, dict) and relevant(str(row.get("content", "")))
            for row in value.get("items", [])
        )
        for value in retrievals.values()
        if isinstance(value, dict)
    ) if isinstance(retrievals, dict) else 0
    retrieval_recall = (
        covered_checkpoints / evaluated_checkpoints if evaluated_checkpoints else 1.0
    )
    return {
        "write_appropriateness_precision": write_precision,
        "write_appropriateness_recall": write_recall,
        "write_appropriateness_f1": _f1(write_precision, write_recall),
        "retrieval_appropriateness_precision": retrieval_precision,
        "retrieval_appropriateness_recall": retrieval_recall,
        "retrieval_appropriateness_f1": _f1(retrieval_precision, retrieval_recall),
        "retrieval_opportunity_coverage": retrieval_recall,
    }


def _efficiency_metrics(
    trial: dict[str, Any], metrics: dict[str, Any], family: str
) -> dict[str, float | None]:
    usage = trial.get("metrics", {})

    def number(key: str) -> float | None:
        value = usage.get(key)
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            return None
        return float(value)

    task_success = float(metrics.get("task_success", 0.0))
    lifecycle_tokens = number("lifecycle_tokens")
    if lifecycle_tokens is None:
        inputs, outputs, construction = (
            number("input_tokens"),
            number("output_tokens"),
            number("memory_construction_tokens"),
        )
        lifecycle_tokens = (
            inputs + outputs + construction
            if inputs is not None and outputs is not None and construction is not None
            else None
        )
    read_tokens = number("read_context_tokens")
    inference = number("estimated_inference_cost_usd")
    embedding = number("estimated_embedding_cost_usd")
    substrate = number("estimated_substrate_cost_usd")
    total_cost = (
        inference + embedding + substrate
        if inference is not None and embedding is not None and substrate is not None
        else None
    )
    correct_recursive_steps = None
    if family == "recursive_investigation":
        correct_recursive_steps = sum(
            float(metrics.get(key, 0.0))
            for key in (
                "derivation_accuracy",
                "trace_verified_reuse_accuracy",
                "conclusion_revision_accuracy",
                "trace_verified_repaired_reuse_accuracy",
            )
        )
    audit_success = metrics.get("audit_faithfulness")
    return {
        "lifecycle_tokens": lifecycle_tokens,
        "memory_construction_tokens": number("memory_construction_tokens"),
        "read_context_tokens": read_tokens,
        "model_calls": number("model_calls"),
        "embedding_calls": number("embedding_calls"),
        "memory_storage_growth": number("memory_storage_growth"),
        "lifecycle_cost_usd": total_cost,
        "cost_per_successful_task_usd": (
            total_cost / task_success if total_cost is not None and task_success > 0 else None
        ),
        "task_success_per_1k_read_tokens": (
            task_success * 1000 / read_tokens if read_tokens is not None and read_tokens > 0 else None
        ),
        "lifecycle_tokens_per_successful_task": (
            lifecycle_tokens / task_success
            if lifecycle_tokens is not None and task_success > 0
            else None
        ),
        "cost_per_correct_recursive_step_usd": (
            total_cost / correct_recursive_steps
            if total_cost is not None and correct_recursive_steps
            else None
        ),
        "cost_per_correct_audit_usd": (
            total_cost / float(audit_success)
            if total_cost is not None and isinstance(audit_success, (int, float)) and audit_success > 0
            else None
        ),
    }
