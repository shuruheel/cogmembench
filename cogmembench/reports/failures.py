from __future__ import annotations

import json
from collections import Counter, defaultdict
from typing import Any

RECURSIVE_SCHEMA_FIELDS = {
    "derive": {"root_service", "root_cause", "remediation", "confidence"},
    "reuse": {"root_service", "root_cause", "remediation", "basis", "confidence"},
    "repair": {
        "root_service",
        "root_cause",
        "remediation",
        "superseded_conclusion",
        "confidence",
    },
    "reuse_repaired": {
        "root_service",
        "root_cause",
        "remediation",
        "basis",
        "confidence",
    },
}


# Apply worlds (``generate --recursive-variant apply``): flags come from their own answer
# metrics; the classic trace and policy metrics do not describe them.
APPLY_FAILURE_CHECKS = (
    ("derivation", ("derivation_accuracy",)),
    ("apply", ("apply_accuracy",)),
    ("dependency_repair", ("conclusion_revision_accuracy",)),
    ("apply_repaired", ("apply_repaired_accuracy",)),
    ("aggregate", ("aggregate_accuracy",)),
)


def _metric(row: dict[str, Any], key: str) -> float | None:
    value = row.get("evaluation", {}).get("metrics", {}).get(key)
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    return float(value)


def _json_object(value: Any) -> dict[str, Any] | None:
    if not isinstance(value, str):
        return None
    try:
        parsed = json.loads(value)
    except json.JSONDecodeError:
        return None
    return parsed if isinstance(parsed, dict) else None


def _semantic_values(answer: Any) -> tuple[str, ...]:
    parsed = _json_object(answer)
    if parsed is None:
        return ()
    values = []
    for key in ("root_service", "root_cause", "remediation"):
        value = parsed.get(key)
        if isinstance(value, str) and value and value.lower() != "unknown":
            values.append(value.lower())
    return tuple(values) if len(values) == 3 else ()


def _snapshot_matches(row: dict[str, Any], answer: Any, *, session_id: str) -> list[dict[str, Any]]:
    values = _semantic_values(answer)
    snapshot = row.get("snapshot")
    if not values or not isinstance(snapshot, dict):
        return []
    artifacts = snapshot.get("artifacts", [])
    return [
        artifact
        for artifact in artifacts
        if isinstance(artifact, dict)
        and str(artifact.get("session_id", "")) == session_id
        and all(value in str(artifact.get("content", "")).lower() for value in values)
    ]


def _detail(stage: str, checkpoint: str, mechanism: str, **extra: Any) -> dict[str, Any]:
    return {
        "stage": stage,
        "checkpoint": checkpoint,
        "mechanism": mechanism,
        **extra,
    }


def _schema_details(row: dict[str, Any]) -> list[dict[str, Any]]:
    if row.get("family") != "recursive_investigation":
        return []
    answers = row.get("answers")
    if not isinstance(answers, dict):
        answers = {}
    details = []
    for checkpoint, required in RECURSIVE_SCHEMA_FIELDS.items():
        parsed = _json_object(answers.get(checkpoint))
        if parsed is None:
            details.append(_detail("schema_adherence", checkpoint, "invalid_json_object"))
            continue
        missing = sorted(required - set(parsed))
        if missing:
            details.append(
                _detail(
                    "schema_adherence",
                    checkpoint,
                    "missing_required_fields",
                    fields=missing,
                )
            )
    return details


def _recursive_stage_details(row: dict[str, Any]) -> list[dict[str, Any]]:
    if row.get("family") != "recursive_investigation" or not row.get("valid", True):
        return []
    if row.get("condition") == "oracle-passive":
        return []
    if row.get("evaluation", {}).get("world_variant") == "apply":  # classic fields do not apply
        return [_detail("unsupported_world_variant", "*", "apply")]
    metrics = row.get("evaluation", {}).get("metrics", {})
    checks = row.get("evaluation", {}).get("checks", {})
    answers = row.get("answers") if isinstance(row.get("answers"), dict) else {}
    persistent = row.get("condition") not in {"stateless", "transcript", "transcript-full"}
    snapshot_available = isinstance(row.get("snapshot"), dict)
    details = _schema_details(row)

    initial_matches = _snapshot_matches(row, answers.get("derive"), session_id="derive")
    revised_matches = _snapshot_matches(row, answers.get("repair"), session_id="repair")
    for checkpoint, accuracy_key, matches in (
        ("derive", "derivation_accuracy", initial_matches),
        ("repair", "conclusion_revision_accuracy", revised_matches),
    ):
        if not persistent or not snapshot_available or float(metrics.get(accuracy_key, 0.0)) < 1.0:
            continue
        if not matches:
            mechanism = (
                "initial_conclusion_missing"
                if checkpoint == "derive"
                else "revised_conclusion_missing"
            )
            details.append(_detail("capture", checkpoint, mechanism))
        elif not any(str(item.get("kind", "")).lower() == "conclusion" for item in matches):
            mechanism = (
                "initial_conclusion_untyped"
                if checkpoint == "derive"
                else "revised_conclusion_untyped"
            )
            details.append(_detail("capture", checkpoint, mechanism))

    initial_context = bool(checks.get("semantic_conclusion_in_context", False))
    revised_context = bool(checks.get("semantic_revised_conclusion_in_context", False))
    if persistent and not initial_context:
        details.append(
            _detail(
                "retrieval",
                "reuse",
                "candidate_not_selected" if initial_matches else "blocked_by_capture",
            )
        )
    if initial_context and float(metrics.get("raw_reuse_accuracy", 0.0)) < 1.0:
        details.append(_detail("interpretation", "reuse", "context_not_used_correctly"))
    if persistent and not initial_context and float(metrics.get("raw_reuse_accuracy", 0.0)) == 1.0:
        details.append(_detail("interpretation", "reuse", "answer_without_verified_context"))

    if float(metrics.get("conclusion_revision_accuracy", 0.0)) < 1.0:
        details.append(_detail("repair", "repair", "incorrect_revision_answer"))
    if persistent and not revised_context:
        details.append(
            _detail(
                "repair",
                "reuse_repaired",
                "revised_candidate_not_selected" if revised_matches else "blocked_by_capture",
            )
        )
    if revised_context and float(metrics.get("raw_repaired_reuse_accuracy", 0.0)) < 1.0:
        details.append(
            _detail("interpretation", "reuse_repaired", "revised_context_not_used_correctly")
        )
    if (
        persistent
        and not revised_context
        and float(metrics.get("raw_repaired_reuse_accuracy", 0.0)) == 1.0
    ):
        details.append(
            _detail(
                "interpretation",
                "reuse_repaired",
                "answer_without_verified_revised_context",
            )
        )
    if float(metrics.get("stale_conclusion_intrusion_rate", 0.0)) > 0:
        details.append(_detail("repair", "reuse_repaired", "stale_conclusion_intrusion"))
    return details


def classify_failure(row: dict[str, Any]) -> dict[str, Any]:
    error = str(row.get("error") or "").lower()
    if not row.get("valid", True):
        primary = "timeout" if "timeout" in error or "timed out" in error else "infrastructure"
        return {
            "primary": primary,
            "flags": [primary],
            "details": [],
            "error": row.get("error"),
        }
    success = _metric(row, "task_success")
    flags = []
    apply_world = row.get("evaluation", {}).get("world_variant") == "apply"
    checks = (
        (
            "capture",
            ("write_appropriateness_f1", "appropriate_write_rate", "memory_recall"),
        ),
        (
            "retrieval",
            (
                "retrieval_appropriateness_f1",
                "appropriate_retrieval_rate",
                "retrieval_recall",
            ),
        ),
        ("retrieval_contamination", ("retrieval_precision",)),
        ("temporal_revision", ("belief_v_k_accuracy", "downstream_repair_accuracy")),
        (
            "dependency_repair",
            ("dependency_invalidation_f1", "conclusion_revision_accuracy"),
        ),
        (
            "verified_reuse",
            ("trace_verified_reuse_accuracy", "trace_verified_repaired_reuse_accuracy"),
        ),
        ("audit", ("audit_receipt_fidelity", "provenance_completeness")),
    )
    if apply_world:
        checks = APPLY_FAILURE_CHECKS
    for category, metrics in checks:
        values = [_metric(row, metric) for metric in metrics]
        available = [value for value in values if value is not None]
        if available and min(available) < 1.0:
            flags.append(category)
    stale = _metric(
        row, "stale_conclusion_applied" if apply_world else "stale_conclusion_intrusion_rate"
    )
    contamination = None if apply_world else _metric(row, "memory_contamination")
    if (stale is not None and stale > 0) or (contamination is not None and contamination > 0):
        flags.append("stale_or_contaminated_memory")
    if success is not None and success < 1.0 and not flags:
        flags.append("execution_or_answer")
    if success == 1.0 and not flags:
        return {
            "primary": "success",
            "flags": [],
            "details": _recursive_stage_details(row),
            "error": None,
        }
    return {
        "primary": flags[0] if flags else "unscored",
        "flags": flags,
        "details": _recursive_stage_details(row),
        "error": None,
    }


def build_failure_analysis(rows: list[dict[str, Any]]) -> dict[str, Any]:
    if not rows:
        raise ValueError("failure analysis requires rows")
    primary = Counter()
    flags = Counter()
    details = Counter()
    cells: dict[tuple[str, str], Counter[str]] = defaultdict(Counter)
    detail_cells: dict[tuple[str, str], Counter[str]] = defaultdict(Counter)
    classified = []
    for row in rows:
        result = classify_failure(row)
        primary[result["primary"]] += 1
        flags.update(result["flags"])
        cell = (str(row.get("family", "unknown")), str(row.get("condition", "unknown")))
        cells[cell][result["primary"]] += 1
        for detail in result["details"]:
            key = f"{detail['stage']}|{detail['checkpoint']}|{detail['mechanism']}"
            details[key] += 1
            detail_cells[cell][key] += 1
        classified.append(
            {
                "trial_id": row.get("trial_id"),
                "scenario_id": row.get("scenario_id"),
                "family": cell[0],
                "condition": cell[1],
                **result,
            }
        )
    return {
        "schema_version": 1,
        "diagnostic_schema_version": "recursive-residual-v1",
        "taxonomy": {
            "primary_is_mutually_exclusive": True,
            "flags_are_multi_label": True,
            "ordering": [
                "timeout",
                "infrastructure",
                "capture",
                "retrieval",
                "retrieval_contamination",
                "temporal_revision",
                "dependency_repair",
                "verified_reuse",
                "audit",
                "stale_or_contaminated_memory",
                "execution_or_answer",
                "unscored",
                "success",
            ],
        },
        "trials": len(rows),
        "primary_counts": dict(sorted(primary.items())),
        "flag_counts": dict(sorted(flags.items())),
        "detail_counts": dict(sorted(details.items())),
        "by_family_condition": {
            f"{family}|{condition}": dict(sorted(counts.items()))
            for (family, condition), counts in sorted(cells.items())
        },
        "details_by_family_condition": {
            f"{family}|{condition}": dict(sorted(counts.items()))
            for (family, condition), counts in sorted(detail_cells.items())
        },
        "classified_trials": classified,
    }
