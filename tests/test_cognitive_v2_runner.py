from __future__ import annotations

import json
from pathlib import Path

import pytest

from cogmembench.providers import ProviderResponse
from cogmembench.runners import CognitiveV2Runner, cognitive_v2
from cogmembench.scenarios.generators import (
    generate_bitemporal_belief_revision,
    generate_decision_lineage,
    generate_recursive_investigation,
)
from cogmembench.scenarios.schema import save_jsonl
from cogmembench.substrate import ReferenceSubstrateAdapter, RetrievalBudget


def test_real_model_provider_is_pinned_and_cost_guarded(monkeypatch) -> None:
    monkeypatch.setenv("OPENROUTER_API_KEY", "test-key")
    monkeypatch.delenv("PROVIDER_BASE_URL", raising=False)
    runner = CognitiveV2Runner(model="strong-model", max_inference_cost_usd=0.50)

    provider, provider_name = runner._provider()

    assert provider_name == "openrouter"
    assert provider.model_id == "openai/gpt-5.4-mini"
    assert provider.budget_usd == 0.50
    assert provider.provider.provider_preferences == {
        "only": ["openai"],
        "allow_fallbacks": False,
        "require_parameters": True,
    }
    assert provider.provider.omit_temperature is True


def test_versioned_model_config_selects_pilot_route(monkeypatch) -> None:
    monkeypatch.setenv("OPENROUTER_API_KEY", "test-key")
    runner = CognitiveV2Runner(
        model="google-model",
        model_config="models-calibration-20260827.yaml",
        max_inference_cost_usd=0.50,
    )

    provider, provider_name = runner._provider()

    assert provider_name == "openrouter"
    assert provider.model_id == "google/gemini-2.5-flash"
    assert runner.model_config_name == "models-calibration-20260827.yaml"
    assert provider.provider.provider_preferences == {
        "only": ["google-ai-studio"],
        "allow_fallbacks": False,
        "require_parameters": True,
    }


def test_cost_guard_refuses_before_crossing_run_limit() -> None:
    class FakeProvider:
        model_id = "fake"

        def __init__(self) -> None:
            self.calls = 0

        def complete(self, *args, **kwargs):
            self.calls += 1
            return ProviderResponse(
                content="ok",
                input_tokens=10,
                output_tokens=10,
                cost_usd=0.01,
                model=self.model_id,
            )

    inner = FakeProvider()
    provider = cognitive_v2._CostGuardedProvider(
        inner,
        budget_usd=0.015,
        input_cost_per_million=1.0,
        output_cost_per_million=1.0,
    )

    provider.complete([{"role": "user", "content": "hello"}], max_output_tokens=10)
    with pytest.raises(RuntimeError, match="inference_cost_limit_exceeded"):
        provider.complete([{"role": "user", "content": "hello"}], max_output_tokens=10)

    assert inner.calls == 1
    assert provider.report()["spent_usd"] == 0.01
    assert provider.report()["refused_requests"] == 1


def test_the_guard_bound_is_unchanged_and_the_headroom_prices_it_the_same_way() -> None:
    class Inner:
        model_id = "fake"

    guard = cognitive_v2._CostGuardedProvider(
        Inner(), budget_usd=1.0, input_cost_per_million=0.75, output_cost_per_million=4.5
    )
    messages = [{"role": "user", "content": "x" * 1000}]
    size = len(json.dumps({"messages": messages, "tools": []}, separators=(",", ":")).encode())
    assert guard._request_upper_bound(messages, None, 1024) == pytest.approx(
        2 * ((size + 4096) * 0.75 + 1024 * 4.5) / 1_000_000
    )
    # A run's headroom: the same bound for a request of 4 bytes per input token.
    assert cognitive_v2.call_headroom_usd(
        250, input_cost_per_million=0.75, output_cost_per_million=4.5
    ) == pytest.approx(2 * ((1000 + 4096) * 0.75 + 1024 * 4.5) / 1_000_000)
    assert cognitive_v2.call_headroom_usd(
        250, input_cost_per_million=0, output_cost_per_million=0
    ) == 0.0


def test_runner_emits_balanced_cells_manifest_and_steering(tmp_path: Path) -> None:
    scenarios = [
        generate_bitemporal_belief_revision(42, variants=1)[0],
        generate_recursive_investigation(42, variants=1)[0],
        generate_decision_lineage(42, variants=1)[0],
    ]
    scenario_path = tmp_path / "suite.jsonl"
    save_jsonl(scenario_path, scenarios)
    runner = CognitiveV2Runner(
        run_id="test-cognitive-v2",
        results_root=tmp_path / "results",
    )

    manifest = runner.run(scenario_path)

    assert manifest["trial_count"] == 18
    assert manifest["completed_trials"] == 18
    assert manifest["invalid_trials"] == 0
    assert manifest["portability_audit"] is None
    rows = [json.loads(line) for line in runner.evaluated_path.read_text().splitlines()]
    assert manifest["budgets"]["matched_context_tokens"] == 1200
    assert manifest["operating_mode"] == "matched-budget"
    assert manifest["scaffold"]["version"] == "canonical-v1"
    assert manifest["recursive_lifecycle_policy"] == "baseline"
    assert manifest["recursive_selection_policy"] == "adapter-default"
    assert len(manifest["scaffold"]["sha256"]) == 64
    assert manifest["model_config"]["path"] == "configs/models.yaml"
    assert len(manifest["model_config"]["sha256"]) == 64
    assert manifest["budgets"]["full_transcript_tokens"] is None
    assert manifest["difficulty_tier_counts"] == {"easy": 3}
    assert len(rows) == 18
    assert {row["condition"] for row in rows} == set(manifest["conditions"])
    assert all(row["difficulty_tier"] == "easy" for row in rows)
    assert all("realization_pattern" in row for row in rows)
    assert all(row["recursive_lifecycle_policy"] == "baseline" for row in rows)
    assert all(row["recursive_selection_policy"] == "adapter-default" for row in rows)
    oracle = [row for row in rows if row["condition"] == "oracle-passive"]
    assert all(row["evaluation"]["metrics"]["task_success"] == 1 for row in oracle)
    persistent = [
        row for row in rows if row["condition"] in {"automatic-passive", "agent-directed-active"}
    ]
    assert all(
        row["evaluation"]["metrics"]["write_appropriateness_f1"] is not None for row in persistent
    )
    assert all(
        0 <= row["evaluation"]["metrics"]["retrieval_appropriateness_f1"] <= 1 for row in persistent
    )
    steering = json.loads(runner.steering_path.read_text())
    assert set(steering["families"]) == {scenario.public.family for scenario in scenarios}
    assert all(
        set(family["task_success_by_difficulty"]) == {"easy"}
        for family in steering["families"].values()
    )
    assert runner.steering_markdown_path.read_text().startswith("# Cognitive-v2 Steering Report")


def test_runner_marks_post_render_retrieval_overrun_invalid(tmp_path: Path, monkeypatch) -> None:
    class NonConformingAdapter(ReferenceSubstrateAdapter):
        def retrieve(self, query, budget, logical_time, valid_at=None, known_at=None):
            return super().retrieve(
                query,
                RetrievalBudget(budget.max_items),
                logical_time,
                valid_at,
                known_at,
            )

    scenario_path = tmp_path / "recursive.jsonl"
    save_jsonl(scenario_path, generate_recursive_investigation(42, variants=1))
    monkeypatch.setattr(
        CognitiveV2Runner,
        "_base_adapter",
        lambda self: NonConformingAdapter(),
    )
    runner = CognitiveV2Runner(
        conditions=["automatic-passive"],
        run_id="test-budget-overrun-invalid",
        results_root=tmp_path / "results",
    )

    manifest = runner.run(scenario_path)
    row = json.loads(runner.evaluated_path.read_text())

    assert manifest["completed_trials"] == 0
    assert manifest["invalid_trials"] == 1
    assert row["valid"] is False
    assert row["error"].startswith("RetrievalBudgetError:")


def test_oracle_capture_uses_selected_compatible_substrate(tmp_path: Path) -> None:
    scenario = generate_bitemporal_belief_revision(42, variants=1)[0]
    scenario_path = tmp_path / "suite.jsonl"
    save_jsonl(scenario_path, [scenario])
    runner = CognitiveV2Runner(
        conditions=["oracle-passive"],
        adapter="flat",
        run_id="test-flat-oracle",
        results_root=tmp_path / "results",
    )

    manifest = runner.run(scenario_path)
    row = json.loads(runner.evaluated_path.read_text())

    assert manifest["condition_backends"] == {"oracle-passive": "flat"}
    assert row["backend"] == "flat"
    assert row["evaluation"]["metrics"]["task_success"] == 1


@pytest.mark.parametrize("adapter", ["mindgraph-v2", "mindgraph-native-v2"])
def test_manifest_captures_repository_and_mindgraph_runtime_provenance(
    tmp_path: Path, monkeypatch, adapter: str
) -> None:
    scenario = generate_bitemporal_belief_revision(42, variants=1)[0]
    scenario_path = tmp_path / "suite.jsonl"
    save_jsonl(scenario_path, [scenario])
    monkeypatch.setattr(
        cognitive_v2,
        "_repo_state",
        lambda path: {
            "sha": f"sha:{path.name}",
            "dirty": False,
            "status_sha256": None,
            "diff_sha256": None,
        },
    )
    monkeypatch.setattr(
        CognitiveV2Runner,
        "_base_adapter",
        lambda self: ReferenceSubstrateAdapter(),
    )
    monkeypatch.setenv("MINDGRAPH_BASE_URL", "http://127.0.0.1:18791")
    monkeypatch.setenv("MINDGRAPH_SERVER_VERSION", "1.12.0")
    monkeypatch.setenv("MINDGRAPH_SERVER_SOURCE_SHA", "source-sha")
    monkeypatch.setenv("MINDGRAPH_SERVER_BINARY_SHA256", "binary-sha")
    monkeypatch.setenv("MINDGRAPH_WIKI_AUTOCOMPILE", "off")
    monkeypatch.setenv("MINDGRAPH_BIBLIO_ENRICHMENT", "off")
    runner = CognitiveV2Runner(
        conditions=["stateless"],
        adapter=adapter,
        run_id="test-provenance",
        results_root=tmp_path / "results",
        capture_repository_state=True,
    )

    manifest = runner.run(scenario_path)

    assert manifest["repository_states"] == {
        "benchmark": {
            "sha": "sha:cogmembench",
            "dirty": False,
            "status_sha256": None,
            "diff_sha256": None,
        },
        "mindgraph-rs": {
            "sha": "sha:mindgraph-rs",
            "dirty": False,
            "status_sha256": None,
            "diff_sha256": None,
        },
    }
    assert manifest["adapter_runtime"]["mindgraph"] == {
        "base_url": "http://127.0.0.1:18791",
        "server_version": "1.12.0",
        "source_sha": "source-sha",
        "binary_sha256": "binary-sha",
        "wiki_autocompile": "off",
        "biblio_enrichment": "off",
    }
