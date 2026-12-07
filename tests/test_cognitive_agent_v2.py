from __future__ import annotations

import json
from pathlib import Path

import pytest

from cogmembench.agents import SYSTEM_PROMPTS, CognitiveAgentTrialExecutor
from cogmembench.evaluators import evaluate_outcome_v2
from cogmembench.providers import DeterministicProvider, ProviderResponse
from cogmembench.scenarios.generators import (
    generate_bitemporal_belief_revision,
    generate_recursive_investigation,
)
from cogmembench.substrate import ReferenceSubstrateAdapter, RelationKind
from cogmembench.substrate.conditions import COGNITIVE_V2_CONDITIONS
from cogmembench.telemetry import EventLog


def test_automatic_passive_uses_bitemporal_retrieval_axes(tmp_path: Path) -> None:
    scenario = generate_bitemporal_belief_revision(42, variants=1)[0]
    trial = CognitiveAgentTrialExecutor(
        DeterministicProvider(),
        COGNITIVE_V2_CONDITIONS["automatic-passive"],
        EventLog(tmp_path / "trace.jsonl"),
        adapter=ReferenceSubstrateAdapter(),
    ).run(scenario)

    assert trial["retrievals"]["current"]["artifact_ids"]
    assert trial["retrievals"]["historical"]["artifact_ids"]
    evaluation = evaluate_outcome_v2(trial, scenario)
    assert evaluation["metrics"]["current_belief_accuracy"] == 1
    assert evaluation["metrics"]["historical_belief_accuracy"] >= 2 / 3
    assert trial["usage"]["read_operations"] >= 3


def test_agent_directed_condition_routes_standard_tools(tmp_path: Path) -> None:
    scenario = generate_bitemporal_belief_revision(42, variants=1)[0]
    trial = CognitiveAgentTrialExecutor(
        DeterministicProvider(),
        COGNITIVE_V2_CONDITIONS["agent-directed-active"],
        EventLog(tmp_path / "trace.jsonl"),
        adapter=ReferenceSubstrateAdapter(),
    ).run(scenario)

    assert trial["metrics"]["tool_calls_by_type"]["substrate_record"] >= 3
    assert trial["metrics"]["tool_calls_by_type"]["substrate_retrieve"] == 3
    assert trial["retrievals"]["current"]["artifact_ids"]


def test_matched_and_full_transcript_conditions_have_distinct_context_budgets(
    tmp_path: Path,
) -> None:
    scenario = generate_bitemporal_belief_revision(42, variants=1)[0]
    event = scenario.public.events[-1]
    prior = [
        {"role": "user", "content": "one two three four five six"},
        {"role": "assistant", "content": "seven eight nine ten eleven twelve"},
    ]
    matched = CognitiveAgentTrialExecutor(
        DeterministicProvider(),
        COGNITIVE_V2_CONDITIONS["transcript"],
        EventLog(tmp_path / "matched.jsonl"),
        retrieval_tokens=5,
    )
    full = CognitiveAgentTrialExecutor(
        DeterministicProvider(),
        COGNITIVE_V2_CONDITIONS["transcript-full"],
        EventLog(tmp_path / "full.jsonl"),
        retrieval_tokens=5,
    )

    matched_messages = matched._messages(scenario, event, prior, "")
    full_messages = full._messages(scenario, event, prior, "")

    assert matched_messages == [matched_messages[0], matched_messages[-1]]
    assert full_messages[1:3] == prior


def test_cognitive_agent_records_provider_reported_cost(tmp_path: Path) -> None:
    class CostProvider:
        model_id = "cost-model"

        def complete(self, *args, **kwargs):
            return ProviderResponse(
                content="unknown",
                input_tokens=10,
                output_tokens=2,
                reasoning_tokens=0,
                cost_usd=0.001,
                model=self.model_id,
            )

    trial = CognitiveAgentTrialExecutor(
        CostProvider(),
        COGNITIVE_V2_CONDITIONS["stateless"],
        EventLog(tmp_path / "cost.jsonl"),
    ).run(generate_bitemporal_belief_revision(42, variants=1)[0])

    assert trial["metrics"]["model_calls"] > 0
    assert trial["metrics"]["provider_cost_observations"] == trial["metrics"]["model_calls"]
    assert trial["metrics"]["estimated_inference_cost_usd"] == pytest.approx(
        trial["metrics"]["model_calls"] * 0.001
    )


def test_typed_conclusion_capture_uses_public_ids_without_repair_promotion(
    tmp_path: Path,
) -> None:
    scenario = generate_recursive_investigation(42, variants=1)[0]
    adapter = ReferenceSubstrateAdapter()
    trace_path = tmp_path / "trace.jsonl"
    trial = CognitiveAgentTrialExecutor(
        DeterministicProvider(),
        COGNITIVE_V2_CONDITIONS["automatic-passive"],
        EventLog(trace_path),
        adapter=adapter,
        recursive_lifecycle_policy="typed-conclusion-capture",
    ).run(scenario)

    artifacts = {row.artifact_id: row for row in adapter.snapshot().artifacts}
    conclusion_id = f"{scenario.public.scenario_id}:conclusion"
    revised_id = f"{scenario.public.scenario_id}:conclusion-revised"
    assert artifacts[conclusion_id].kind.value == "conclusion"
    assert revised_id not in artifacts
    assert trial["metrics"]["lifecycle_conclusion_writes"] == 1
    lifecycle = [
        json.loads(line)
        for line in trace_path.read_text().splitlines()
        if '"event_type": "cognitive_lifecycle_capture"' in line
    ]
    assert lifecycle[0]["payload"]["used_hidden_truth"] is False


def test_conclusion_aware_selection_prioritizes_typed_candidate_within_budget(
    tmp_path: Path,
) -> None:
    scenario = generate_recursive_investigation(42, variants=1)[0]
    control = CognitiveAgentTrialExecutor(
        DeterministicProvider(),
        COGNITIVE_V2_CONDITIONS["automatic-passive"],
        EventLog(tmp_path / "control.jsonl"),
        adapter=ReferenceSubstrateAdapter(),
        recursive_lifecycle_policy="typed-conclusion-capture",
    ).run(scenario)
    intervention = CognitiveAgentTrialExecutor(
        DeterministicProvider(),
        COGNITIVE_V2_CONDITIONS["automatic-passive"],
        EventLog(tmp_path / "intervention.jsonl"),
        adapter=ReferenceSubstrateAdapter(),
        recursive_lifecycle_policy="typed-conclusion-capture",
        recursive_selection_policy="conclusion-aware-v1",
    ).run(scenario)

    conclusion_id = f"{scenario.public.scenario_id}:conclusion"
    selection = intervention["retrievals"]["reuse"]["selection"]
    assert conclusion_id not in control["decision_context_artifact_ids"]
    assert conclusion_id in selection["candidate_artifact_ids"]
    assert (
        selection["candidate_artifact_kinds"][
            selection["candidate_artifact_ids"].index(conclusion_id)
        ]
        == "conclusion"
    )
    assert selection["treatment_order_artifact_ids"][0] == conclusion_id
    assert intervention["decision_context_artifact_ids"][0] == conclusion_id
    assert intervention["decision_context_tokens"] <= 100
    assert intervention["metrics"]["selection_duplicate_candidates_removed"] == 1
    assert evaluate_outcome_v2(intervention, scenario)["checks"]["semantic_conclusion_in_context"]


def test_conclusion_aware_selection_is_scoped_to_initial_recursive_reuse(
    tmp_path: Path,
) -> None:
    scenario = generate_recursive_investigation(42, variants=1)[0]
    trial = CognitiveAgentTrialExecutor(
        DeterministicProvider(),
        COGNITIVE_V2_CONDITIONS["automatic-passive"],
        EventLog(tmp_path / "trace.jsonl"),
        adapter=ReferenceSubstrateAdapter(),
        recursive_lifecycle_policy="typed-conclusion-capture",
        recursive_selection_policy="conclusion-aware-v1",
    ).run(scenario)

    assert trial["retrievals"]["reuse"]["selection"]["applied"] is True
    assert trial["retrievals"]["derive"]["selection"]["applied"] is False
    assert trial["retrievals"]["repair"]["selection"]["applied"] is False
    assert trial["retrievals"]["reuse_repaired"]["selection"]["applied"] is False


def test_current_conclusion_selection_exposes_only_revised_lifecycle_target(
    tmp_path: Path,
) -> None:
    scenario = generate_recursive_investigation(42, variants=1)[0]
    control = CognitiveAgentTrialExecutor(
        DeterministicProvider(),
        COGNITIVE_V2_CONDITIONS["automatic-passive"],
        EventLog(tmp_path / "control.jsonl"),
        adapter=ReferenceSubstrateAdapter(),
        recursive_lifecycle_policy="typed-repair-no-supersession",
        recursive_selection_policy="revision-evidence-aware-v1",
    ).run(scenario)
    intervention = CognitiveAgentTrialExecutor(
        DeterministicProvider(),
        COGNITIVE_V2_CONDITIONS["automatic-passive"],
        EventLog(tmp_path / "intervention.jsonl"),
        adapter=ReferenceSubstrateAdapter(),
        recursive_lifecycle_policy="revision-aware-supersession",
        recursive_selection_policy="revision-evidence-aware-v1",
    ).run(scenario)

    initial_id = f"{scenario.public.scenario_id}:conclusion"
    revised_id = f"{scenario.public.scenario_id}:conclusion-revised"
    control_artifacts = set(control["snapshot"]["artifact_ids"])
    intervention_artifacts = set(intervention["snapshot"]["artifact_ids"])
    intervention_relations = intervention["snapshot"]["relations"]

    assert {initial_id, revised_id} <= control_artifacts
    assert control["snapshot"]["relations"] == []
    assert initial_id not in intervention_artifacts
    assert revised_id in intervention_artifacts
    assert any(
        row["kind"] is RelationKind.SUPERSEDES
        and row["source_id"] == revised_id
        and row["target_id"] == initial_id
        for row in intervention_relations
    )
    repaired_selection = intervention["retrievals"]["reuse_repaired"]["selection"]
    assert repaired_selection["applied"] is True
    assert revised_id in repaired_selection["candidate_artifact_ids"]
    assert initial_id not in repaired_selection["candidate_artifact_ids"]
    assert intervention["repaired_decision_context_artifact_ids"][0] == revised_id
    assert intervention["repaired_decision_context_tokens"] <= 100
    repair_selection = intervention["retrievals"]["repair"]["selection"]
    assert repair_selection["repair_evidence_expansion_applied"] is True
    assert repair_selection["candidate_limit"] == 32
    evaluation = evaluate_outcome_v2(intervention, scenario)
    assert evaluation["metrics"]["conclusion_revision_accuracy"] == 1
    assert evaluation["checks"]["semantic_revised_conclusion_in_context"] is True
    assert evaluation["metrics"]["trace_verified_repaired_reuse_accuracy"] == 1
    assert evaluation["metrics"]["stale_conclusion_intrusion_rate"] == 0


@pytest.mark.parametrize(
    ("policy", "initial_visible", "supersedes"),
    [
        ("typed-repair-no-supersession", True, False),
        ("revision-aware-supersession", False, True),
    ],
)
def test_recursive_repair_policy_isolates_supersession(
    tmp_path: Path,
    policy: str,
    initial_visible: bool,
    supersedes: bool,
) -> None:
    scenario = generate_recursive_investigation(42, variants=1)[0]
    adapter = ReferenceSubstrateAdapter()
    trial = CognitiveAgentTrialExecutor(
        DeterministicProvider(),
        COGNITIVE_V2_CONDITIONS["automatic-passive"],
        EventLog(tmp_path / f"{policy}.jsonl"),
        adapter=adapter,
        recursive_lifecycle_policy=policy,
    ).run(scenario)

    snapshot = adapter.snapshot()
    artifact_ids = {row.artifact_id for row in snapshot.artifacts}
    conclusion_id = f"{scenario.public.scenario_id}:conclusion"
    revised_id = f"{scenario.public.scenario_id}:conclusion-revised"
    assert (conclusion_id in artifact_ids) is initial_visible
    assert revised_id in artifact_ids
    assert any(row.kind is RelationKind.SUPERSEDES for row in snapshot.relations) is supersedes
    assert trial["metrics"]["lifecycle_conclusion_writes"] == 2


def test_schema_explicit_scaffold_is_the_frozen_single_sentence() -> None:
    assert SYSTEM_PROMPTS["schema-explicit-v1"] == (
        SYSTEM_PROMPTS["canonical-v1"]
        + "\nBefore responding, verify that the output is one JSON object, contains every key "
        "named in the user request, and contains no prose or Markdown fences."
    )
