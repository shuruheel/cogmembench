from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from cogmembench.agents import CognitiveAgentTrialExecutor
from cogmembench.agents.read_tools import (
    MEMORY_SEARCH,
    MIN_READ_TOKENS,
    ReadSession,
    ReadToolResult,
)
from cogmembench.evaluators import evaluate_outcome_v2
from cogmembench.providers import DeterministicProvider, ProviderResponse
from cogmembench.providers.base import ToolCall
from cogmembench.savedgraph.replay import parse_arm
from cogmembench.scenarios.generators import (
    generate_bitemporal_belief_revision,
    generate_recursive_investigation,
)
from cogmembench.substrate import (
    COGNITIVE_V2_CONDITIONS,
    DIAGNOSTIC_CONDITIONS,
    CaptureMode,
    ReferenceSubstrateAdapter,
    RetrievalPolicy,
)
from cogmembench.telemetry import EventLog
from cogmembench.telemetry.tokens import count_tokens

ACTIVE = DIAGNOSTIC_CONDITIONS["automatic-active"]


class ScriptedProvider:
    """Calls the listed tools in order while tools are offered, then answers."""

    model_id = "scripted"

    def __init__(self, script: list[list[tuple[str, dict[str, Any]]]]) -> None:
        self.script = [list(step) for step in script]
        self.requests: list[dict[str, Any]] = []

    def complete(self, messages, *, tools=None, temperature=0, max_output_tokens=1024):
        self.requests.append({"messages": [dict(m) for m in messages], "tools": tools})
        last_user = next(m for m in reversed(messages) if m["role"] == "user")
        checkpoint_calls = sum(
            1 for r in self.requests
            if next(m for m in reversed(r["messages"]) if m["role"] == "user")["content"]
            == last_user["content"]
        )
        if tools and checkpoint_calls <= len(self.script):
            step = self.script[checkpoint_calls - 1]
            return ProviderResponse(
                tool_calls=[
                    ToolCall(f"c{len(self.requests)}-{i}", name, dict(args))
                    for i, (name, args) in enumerate(step)
                ],
                model=self.model_id,
            )
        return ProviderResponse(content='{"answer": "unknown"}', model=self.model_id)


def _run(provider, scenario, tmp_path: Path, **kwargs: Any) -> dict[str, Any]:
    return CognitiveAgentTrialExecutor(
        provider,
        ACTIVE,
        EventLog(tmp_path / "trace.jsonl"),
        adapter=ReferenceSubstrateAdapter(),
        observation_turns="silent",
        **kwargs,
    ).run(scenario)


def test_the_cell_is_diagnostic_and_not_in_the_default_matrix() -> None:
    assert "automatic-active" not in COGNITIVE_V2_CONDITIONS
    assert ACTIVE.capture_mode is CaptureMode.AUTOMATIC
    assert ACTIVE.retrieval_policy is RetrievalPolicy.ACTIVE_PULL
    assert not ACTIVE.instrumented_track


def test_read_agent_reads_with_search_only_and_scores(tmp_path: Path) -> None:
    scenario = generate_bitemporal_belief_revision(42, variants=1)[0]
    provider = DeterministicProvider()
    trial = _run(provider, scenario, tmp_path)

    checkpoints = [e.checkpoint_id for e in scenario.public.events if e.evaluate]
    # Silent observation turns: the model is called at checkpoints only, twice each
    # (one search, then the answer).
    assert trial["metrics"]["model_calls"] == 2 * len(checkpoints)
    assert trial["metrics"]["tool_calls_by_type"] == {MEMORY_SEARCH: len(checkpoints)}
    for checkpoint in checkpoints:
        record = trial["retrievals"][checkpoint]
        assert record["tools"] == [MEMORY_SEARCH]
        assert record["model_calls"] == 2
        assert record["context_tokens"] <= record["budget_tokens"]
        assert record["context_tokens"] == sum(m["tokens"] for m in record["moves"])
        assert not record["forced_answer"]
    assert trial["read_agent"] == {"read_budget_multiplier": 1.0, "read_tools": None}
    evaluation = evaluate_outcome_v2(trial, scenario)
    assert evaluation["metrics"]["current_belief_accuracy"] == 1
    # Nothing was written by the agent: the substrate holds automatic captures only.
    assert all(row["actor_id"] != "agent" for row in trial["snapshot"]["artifacts"])


def test_the_model_never_sees_a_write_tool(tmp_path: Path) -> None:
    scenario = generate_bitemporal_belief_revision(42, variants=1)[0]
    provider = ScriptedProvider([[(MEMORY_SEARCH, {"query": "current belief"})]])
    _run(provider, scenario, tmp_path)

    offered = {
        tool["function"]["name"]
        for request in provider.requests
        for tool in request["tools"] or []
    }
    assert offered == {MEMORY_SEARCH}


def test_all_reads_of_a_checkpoint_share_one_budget(tmp_path: Path) -> None:
    scenario = generate_bitemporal_belief_revision(42, variants=1)[0]
    searches = [[(MEMORY_SEARCH, {"query": "belief revision evidence", "max_tokens": 40})]] * 6
    provider = ScriptedProvider(searches)
    trial = _run(provider, scenario, tmp_path, retrieval_tokens=60)

    for record in trial["retrievals"].values():
        assert record["budget_tokens"] == 60
        assert record["context_tokens"] <= 60
        assert count_tokens(record["context"]) == record["context_tokens"]
        # The second search gets what is left, not what it asked for.
        moves = [m for m in record["moves"] if "limit" in m]
        assert moves[0]["limit"] == 40
        assert moves[1]["limit"] == min(40, 60 - moves[0]["tokens"])
        assert sum(m["tokens"] for m in record["moves"]) <= 60


def test_a_spent_budget_ends_the_reading_and_forces_an_answer(tmp_path: Path) -> None:
    scenario = generate_bitemporal_belief_revision(42, variants=1)[0]
    searches = [[(MEMORY_SEARCH, {"query": "belief revision evidence", "max_tokens": 30})]] * 6
    provider = ScriptedProvider(searches)
    trial = _run(provider, scenario, tmp_path, retrieval_tokens=30)

    record = trial["retrievals"]["current"]
    assert record["budget_exhausted"] and record["forced_answer"]
    assert record["context_tokens"] > 30 - MIN_READ_TOKENS
    assert trial["metrics"]["read_agent_budget_exhausted"] >= 1
    assert trial["answers"]["current"]


def test_the_closing_call_restates_the_reads_as_text_without_tool_messages(
    tmp_path: Path,
) -> None:
    scenario = generate_bitemporal_belief_revision(42, variants=1)[0]
    limit = scenario.public.max_agent_steps
    searches = [[(MEMORY_SEARCH, {"query": "belief", "max_tokens": MIN_READ_TOKENS})]] * (limit + 2)
    provider = ScriptedProvider(searches)
    _run(provider, scenario, tmp_path, retrieval_tokens=5000)

    question = next(e.content for e in scenario.public.events if e.checkpoint_id == "current")
    requests = [r for r in provider.requests if r["messages"][-1]["content"] == question
                or any(m.get("role") == "tool" for m in r["messages"])]
    closing = [r for r in requests if r["tools"] is None
               and r["messages"][-1]["content"] == question]
    assert len(closing) == 1
    roles = [m["role"] for m in closing[0]["messages"]]
    # No tool history rides on a request that offers no tools.
    assert "tool" not in roles and "assistant" not in roles
    assert roles[-1] == "user"
    reads = closing[0]["messages"][-2]["content"]
    assert reads.count("memory_search") == limit - 1 and "No further reads" in reads
    # While tools are offered, every tool message answers a call of the message before it.
    open_requests = [r for r in requests if r["tools"] is not None]
    for request in open_requests:
        messages = request["messages"]
        for index, message in enumerate(messages):
            if message["role"] == "tool":
                owner = next(m for m in reversed(messages[:index]) if m["role"] == "assistant")
                assert message["tool_call_id"] in {c["id"] for c in owner["tool_calls"]}


def test_several_calls_in_one_response_stop_at_the_budget(tmp_path: Path) -> None:
    scenario = generate_bitemporal_belief_revision(42, variants=1)[0]
    step = [(MEMORY_SEARCH, {"query": "belief revision evidence", "max_tokens": 30})] * 4
    provider = ScriptedProvider([step])
    trial = _run(provider, scenario, tmp_path, retrieval_tokens=30)

    record = trial["retrievals"]["current"]
    assert len(record["moves"]) == 4
    assert record["moves"][0]["tokens"] > 0
    assert [m.get("error") for m in record["moves"][1:]] == ["budget_exhausted"] * 3
    assert record["context_tokens"] <= 30 and record["model_calls"] == 2


def test_a_repeated_read_is_one_item_and_the_selection_policy_is_marked_unused(
    tmp_path: Path,
) -> None:
    scenario = generate_bitemporal_belief_revision(42, variants=1)[0]
    question = next(e.content for e in scenario.public.events if e.checkpoint_id == "current")
    same = [(MEMORY_SEARCH, {"query": question, "max_tokens": 60})]
    trial = _run(ScriptedProvider([same, same]), scenario, tmp_path, retrieval_tokens=400)

    record = trial["retrievals"]["current"]
    assert len(record["moves"]) == 2 and record["moves"][1]["tokens"] > 0
    assert record["duplicate_items_removed"] > 0
    contents = [row["content"] for row in record["items"]]
    assert len(contents) == len(set(contents))
    # The tokens of the repeated read were spent and stay counted.
    assert record["context_tokens"] == sum(m["tokens"] for m in record["moves"])
    assert record["selection"] == {"policy": "adapter-default", "applied": False}


def test_the_step_limit_closes_with_a_call_without_tools(tmp_path: Path) -> None:
    scenario = generate_bitemporal_belief_revision(42, variants=1)[0]
    limit = scenario.public.max_agent_steps
    searches = [[(MEMORY_SEARCH, {"query": "belief", "max_tokens": MIN_READ_TOKENS})]] * (limit + 5)
    provider = ScriptedProvider(searches)
    trial = _run(provider, scenario, tmp_path, retrieval_tokens=5000)

    record = trial["retrievals"]["current"]
    assert record["model_calls"] == limit
    assert len(record["moves"]) == limit - 1
    assert record["forced_answer"]
    assert trial["answers"]["current"] == '{"answer": "unknown"}'


def test_bad_arguments_and_unknown_tools_are_observations(tmp_path: Path) -> None:
    scenario = generate_bitemporal_belief_revision(42, variants=1)[0]
    provider = ScriptedProvider([[(MEMORY_SEARCH, {"query": " "}), ("substrate_record", {})]])
    trial = _run(provider, scenario, tmp_path)

    moves = trial["retrievals"]["current"]["moves"]
    assert [m.get("error") for m in moves] == ["bad_arguments", "unknown_tool"]
    assert trial["retrievals"]["current"]["context_tokens"] == 0


def test_budget_multiplier_scales_the_read_budget(tmp_path: Path) -> None:
    scenario = generate_recursive_investigation(42, variants=1)[0]
    base = _run(DeterministicProvider(), scenario, tmp_path)
    doubled = _run(DeterministicProvider(), scenario, tmp_path, read_budget_multiplier=2.0)

    for checkpoint, record in base["retrievals"].items():
        assert doubled["retrievals"][checkpoint]["budget_tokens"] == 2 * record["budget_tokens"]


class NativeAdapter(ReferenceSubstrateAdapter):
    """An adapter with a read tool of its own that ignores its limit."""

    def read_tools(self) -> list[dict[str, Any]]:
        return [{"type": "function", "function": {
            "name": "look_around", "description": "Read around an item.",
            "parameters": {"type": "object", "properties": {"handle": {"type": "string"}},
                           "required": ["handle"]}}}]

    def call_read_tool(self, name, arguments, *, max_tokens, logical_time, valid_at, known_at):
        assert name == "look_around"
        return ReadToolResult("word " * (max_tokens + 50), metadata={"handle": arguments["handle"]})


def test_native_tools_are_offered_filtered_and_cut_to_their_limit(tmp_path: Path) -> None:
    scenario = generate_bitemporal_belief_revision(42, variants=1)[0]
    provider = ScriptedProvider([[("look_around", {"handle": "n:1", "max_tokens": 50})]])
    trial = CognitiveAgentTrialExecutor(
        provider, ACTIVE, EventLog(tmp_path / "t.jsonl"), adapter=NativeAdapter(),
        observation_turns="silent", retrieval_tokens=200,
    ).run(scenario)

    record = trial["retrievals"]["current"]
    assert record["tools"] == [MEMORY_SEARCH, "look_around"]
    move = record["moves"][0]
    assert move["tokens"] == 50 and move["overran_limit"] and move["truncated"]

    only_search = CognitiveAgentTrialExecutor(
        ScriptedProvider([]), ACTIVE, EventLog(tmp_path / "u.jsonl"), adapter=NativeAdapter(),
        observation_turns="silent", read_tools={MEMORY_SEARCH},
    ).run(scenario)
    assert only_search["retrievals"]["current"]["tools"] == [MEMORY_SEARCH]

    with pytest.raises(ValueError, match="not offered"):
        ReadSession(ReferenceSubstrateAdapter(), budget_tokens=100, retrieval_k=8,
                    logical_time=0, allowed=frozenset({"look_around"}))


def test_read_tools_need_the_read_agent_cell(tmp_path: Path) -> None:
    with pytest.raises(ValueError, match="read_tools applies only"):
        CognitiveAgentTrialExecutor(
            DeterministicProvider(), COGNITIVE_V2_CONDITIONS["automatic-passive"],
            EventLog(tmp_path / "t.jsonl"), adapter=ReferenceSubstrateAdapter(),
            read_tools={MEMORY_SEARCH},
        )


def test_agent_directed_cell_is_unchanged(tmp_path: Path) -> None:
    scenario = generate_bitemporal_belief_revision(42, variants=1)[0]
    trial = CognitiveAgentTrialExecutor(
        DeterministicProvider(),
        COGNITIVE_V2_CONDITIONS["agent-directed-active"],
        EventLog(tmp_path / "trace.jsonl"),
        adapter=ReferenceSubstrateAdapter(),
        observation_turns="silent",
    ).run(scenario)
    # An agent that captures its own memory still acts on every event.
    assert trial["metrics"]["tool_calls_by_type"]["substrate_record"] >= 3
    assert "read_agent" not in trial


def test_parse_arm_separates_agent_keys_from_adapter_settings() -> None:
    arm = parse_arm('agent={"condition": "automatic-active", "read_budget_multiplier": 3, '
                    '"read_tools": ["memory_search"], "graph_expansion_limit": 0}')
    assert arm.settings == {"graph_expansion_limit": 0}
    assert arm.executor == {"condition": "automatic-active", "read_budget_multiplier": 3,
                            "read_tools": ["memory_search"]}
    assert parse_arm('plain={"chunk_limit": 0}').executor == {}
    with pytest.raises(ValueError, match="condition must be one of"):
        parse_arm('bad={"condition": "agent-directed-active"}')
    with pytest.raises(ValueError, match="read_tools needs condition"):
        parse_arm('bad={"read_tools": ["memory_search"]}')
    with pytest.raises(ValueError, match="positive number"):
        parse_arm('bad={"read_budget_multiplier": 0}')
    assert json.loads(json.dumps(arm.executor)) == dict(arm.executor)
