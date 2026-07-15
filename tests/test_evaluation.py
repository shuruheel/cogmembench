from __future__ import annotations

from cogmembench.agents import TrialExecutor
from cogmembench.evaluators import evaluate_trial
from cogmembench.evaluators.deterministic import _value_match
from cogmembench.memory import ReferenceCognitiveMemory
from cogmembench.providers import DeterministicProvider
from cogmembench.reports import aggregate_results, render_report
from cogmembench.scenarios.generators import generate_suite
from cogmembench.telemetry import EventLog
from cogmembench.telemetry.tokens import count_tokens


def test_deterministic_evaluator_scores_correct_answer(tmp_path):
    scenario = generate_suite("smoke", 42, 1, [42], 8)[0]
    log = EventLog(tmp_path / "eval.jsonl")
    trial = TrialExecutor(DeterministicProvider(), "mindgraph-passive", log, memory=ReferenceCognitiveMemory()).run(scenario.public)
    evaluation = evaluate_trial(trial, scenario, log.events)
    assert evaluation["metrics"]["task_success"] == 1
    assert evaluation["metrics"]["memory_recall"] > 0


def test_metric_aggregation_and_report_are_reproducible():
    row = {
        "scenario_id": "x",
        "condition": "stateless",
        "answer": "{}",
        "metrics": {"input_tokens": 10, "model_calls": 1},
        "evaluation": {"metrics": {"task_success": 0.5, "memory_contamination": 0.0}},
    }
    weights = {"task_success": 0.9, "inverse_memory_contamination": 0.1}
    a = aggregate_results([row], weights)
    b = aggregate_results([row], weights)
    assert a == b
    manifest = {"run_id": "r", "generated_at": "now", "scale": "smoke", "model": "m", "provider": "p", "backend": "reference", "token_accounting": "fallback", "scenario_count": 1, "completed_trials": 1, "base_seed": 42, "conditions": ["stateless"]}
    assert render_report(a, manifest) == render_report(b, manifest)


def test_token_counter_is_stable():
    assert count_tokens("alpha, beta!") == 4
    assert count_tokens("alpha, beta!") == count_tokens("alpha, beta!")


def test_deterministic_equivalence_is_semantic_but_not_overbroad():
    assert _value_match("March 19, 2026", "March 19")
    assert _value_match("United States", "US")
    assert _value_match("fixed-width binary decoding", "fixed-width binary decoder")
    assert _value_match("updated preference", "corrected preference")
    assert not _value_match("car", "rental car")
    assert not _value_match("delimited text and binary", "delimited text only")


def test_infrastructure_nodes_do_not_reduce_memory_precision():
    scenario = generate_suite("smoke", 42, 1, [42], 8)[0]
    expected = scenario.evaluator.durable[0]
    trial = {
        "answer": "{}",
        "memory_snapshot": {
            "records": [
                {"uid": "pref", "node_type": "Preference", "summary": expected.text},
                {"uid": "chunk", "node_type": "Chunk", "summary": expected.text},
            ]
        },
    }
    result = evaluate_trial(trial, scenario, [])
    assert result["metrics"]["memory_precision"] == 1.0
