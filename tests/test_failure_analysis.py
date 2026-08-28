import json

from cogmembench.reports.failures import build_failure_analysis, classify_failure


def test_failure_taxonomy_separates_timeout_and_pipeline_failures() -> None:
    timeout = classify_failure({"valid": False, "error": "TimeoutError: slow"})
    capture = classify_failure(
        {
            "valid": True,
            "evaluation": {"metrics": {"task_success": 0.0, "appropriate_write_rate": 0.0}},
        }
    )
    assert timeout["primary"] == "timeout"
    assert capture["primary"] == "capture"


def test_failure_analysis_reports_primary_and_multilabel_counts() -> None:
    rows = [
        {
            "trial_id": "t1",
            "scenario_id": "w1",
            "family": "recursive_investigation",
            "condition": "automatic-passive",
            "valid": True,
            "evaluation": {
                "metrics": {
                    "task_success": 0.0,
                    "appropriate_retrieval_rate": 0.0,
                    "stale_conclusion_intrusion_rate": 1.0,
                }
            },
        },
        {
            "trial_id": "t2",
            "scenario_id": "w2",
            "family": "recursive_investigation",
            "condition": "automatic-passive",
            "valid": True,
            "evaluation": {"metrics": {"task_success": 1.0}},
        },
    ]
    result = build_failure_analysis(rows)
    assert result["primary_counts"] == {"retrieval": 1, "success": 1}
    assert result["flag_counts"]["stale_or_contaminated_memory"] == 1


def test_recursive_failure_details_separate_capture_retrieval_and_schema() -> None:
    derive = {
        "root_service": "api-1",
        "root_cause": "certificate expired",
        "remediation": "rotate certificate",
        "confidence": 1.0,
    }
    repair = {
        "root_service": "worker-1",
        "root_cause": "queue deadlock",
        "remediation": "restart consumer",
        "superseded_conclusion": "certificate expired",
        "confidence": 1.0,
    }
    row = {
        "family": "recursive_investigation",
        "condition": "automatic-passive",
        "valid": True,
        "answers": {
            "derive": json.dumps(derive),
            "reuse": "not json",
            "repair": json.dumps(repair),
            "reuse_repaired": json.dumps(
                {
                    "root_service": "worker-1",
                    "root_cause": "queue deadlock",
                    "remediation": "restart consumer",
                    "basis": "revised conclusion",
                    "confidence": 1.0,
                }
            ),
        },
        "snapshot": {
            "artifacts": [
                {
                    "kind": "observation",
                    "session_id": "derive",
                    "content": json.dumps(derive),
                },
            ]
        },
        "evaluation": {
            "checks": {
                "semantic_conclusion_in_context": False,
                "semantic_revised_conclusion_in_context": False,
            },
            "metrics": {
                "task_success": 0.0,
                "derivation_accuracy": 1.0,
                "raw_reuse_accuracy": 0.0,
                "conclusion_revision_accuracy": 1.0,
                "raw_repaired_reuse_accuracy": 1.0,
                "stale_conclusion_intrusion_rate": 0.0,
            },
        },
    }
    result = classify_failure(row)
    details = {(item["stage"], item["checkpoint"], item["mechanism"]) for item in result["details"]}
    assert ("capture", "derive", "initial_conclusion_untyped") in details
    assert ("capture", "repair", "revised_conclusion_missing") in details
    assert ("retrieval", "reuse", "candidate_not_selected") in details
    assert ("repair", "reuse_repaired", "blocked_by_capture") in details
    assert ("schema_adherence", "reuse", "invalid_json_object") in details
    assert (
        "interpretation",
        "reuse_repaired",
        "answer_without_verified_revised_context",
    ) in details


def test_recursive_failure_details_detect_context_interpretation_failure() -> None:
    row = {
        "family": "recursive_investigation",
        "condition": "automatic-passive",
        "valid": True,
        "answers": {
            checkpoint: json.dumps(
                {
                    "root_service": "unknown",
                    "root_cause": "unknown",
                    "remediation": "unknown",
                    "basis": "unknown",
                    "superseded_conclusion": "unknown",
                    "confidence": 0.0,
                }
            )
            for checkpoint in ("derive", "reuse", "repair", "reuse_repaired")
        },
        "snapshot": {"artifacts": []},
        "evaluation": {
            "checks": {
                "semantic_conclusion_in_context": True,
                "semantic_revised_conclusion_in_context": True,
            },
            "metrics": {
                "task_success": 0.0,
                "derivation_accuracy": 0.0,
                "raw_reuse_accuracy": 0.0,
                "conclusion_revision_accuracy": 0.0,
                "raw_repaired_reuse_accuracy": 0.0,
                "stale_conclusion_intrusion_rate": 0.0,
            },
        },
    }
    mechanisms = {item["mechanism"] for item in classify_failure(row)["details"]}
    assert "context_not_used_correctly" in mechanisms
    assert "revised_context_not_used_correctly" in mechanisms
