"""Offline tests for B1: native /navigate read moves, search fairness, and working-set prefetch."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from cogmembench.agents import CognitiveAgentTrialExecutor
from cogmembench.agents.read_tools import MEMORY_SEARCH, NativeReadTools, ReadSession
from cogmembench.evaluators import evaluate_outcome_v2
from cogmembench.providers import ProviderResponse
from cogmembench.providers.base import ToolCall
from cogmembench.savedgraph.replay import RecordingTransport, parse_arm, replay_trials
from cogmembench.scenarios.generators import generate_working_session
from cogmembench.scenarios.schema import Event
from cogmembench.substrate import (
    DIAGNOSTIC_CONDITIONS,
    MindGraphNaturalAdapter,
    NaturalSettings,
    RetrievalBudget,
)
from cogmembench.telemetry import EventLog
from cogmembench.telemetry.tokens import count_tokens

ACTIVE = DIAGNOSTIC_CONDITIONS["automatic-active"]


class FakeNavigateServer:
    """Mock MindGraph server supporting both /retrieve/context and POST /navigate."""

    def __init__(self, *, fail_check_501: bool = False) -> None:
        self.calls: list[tuple[str, str, Any]] = []
        self.fail_check_501 = fail_check_501

    def request(self, method: str, path: str, body: Any = None, *, allow_not_found: bool = False):
        self.calls.append((method, path, body))
        if path == "/clear":
            return {"cleared": True, "nodes_removed": 0}
        if path == "/ingest/session":
            return {"deduplicated": True, "document_uid": "doc-1"}
        if path == "/retrieve/context":
            return {
                "context_text": "Legend: [current]\n[2030-01-01] Claim — passive: alpha-42",
                "graph": {"nodes": [{"uid": "p1", "node_type": "Claim", "label": "passive"}]},
                "chunks": [],
                "truncated": False,
            }
        if path == "/navigate":
            action = body["action"]
            if action == "search":
                q = body["query"]
                return {
                    "move": "search",
                    "state": "found",
                    "shown": 1,
                    "more_available": 1,
                    "stopped": "item limit (1)",
                    "token": "nv1.page2",
                    "text": (
                        f'search for "{q}"  ·  1 items shown, 1 more available\n\n'
                        '[n:item1] Checkout timeout    current\n'
                        '  "Connector 2.4 caused the timeout."\n'
                        '  reached: search hit  ·  2 linked items\n\n'
                        'next: more {"token": …}  ·  follow [n:item1]'
                    ),
                }
            if action == "more":
                return {
                    "move": "search",
                    "state": "found",
                    "shown": 1,
                    "more_available": 0,
                    "stopped": "nothing more to reach",
                    "token": None,
                    "text": (
                        'search  ·  1 items shown, 0 more available\n\n'
                        '[n:item2] Pool limit    current\n'
                        '  "Pool limit is 40 connections."\n'
                        '  reached: search hit'
                    ),
                }
            if action == "check":
                if self.fail_check_501:
                    raise RuntimeError("POST /navigate returned HTTP 501: move_not_built")
                return {
                    "move": "check",
                    "state": "found",
                    "shown": len(body["handles"]),
                    "text": (
                        f'check {" ".join(body["handles"])}  ·  1 items checked\n\n'
                        '[n:item1] Checkout timeout\n'
                        '  support: stands\n'
                        '  standing: current'
                    ),
                }
            if action in {"open", "around", "follow", "walk", "lookup"}:
                return {
                    "move": action,
                    "state": "found",
                    "shown": 1,
                    "more_available": 0,
                    "stopped": "nothing more to reach",
                    "token": None,
                    "text": (
                        f'{action}  ·  1 items shown, 0 more available\n\n'
                        f'[n:{action}-hit] {action} result    current\n'
                        f'  "Evidence from {action} move."'
                    ),
                }
            if action == "context":
                prev = body.get("token")
                suffix = prev.split(".", 1)[1] if isinstance(prev, str) and "." in prev else ""
                turn = int(suffix) + 1 if suffix.isdigit() else 1
                focus = body.get("focus") or []
                entered = [{"uid": "ws1", "label": "Primary owner"}] if turn == 1 else (
                    [{"uid": "ws2", "label": "Focused dependency"}] if focus else []
                )
                kept = [] if turn == 1 else [{"uid": "ws1", "label": "Primary owner"}]
                left = [{"uid": "old1", "label": "Old lead", "reason": "faded"}] if turn > 1 else []
                nodes = [
                    {
                        "uid": "ws1",
                        "node_type": "Claim",
                        "label": "Primary owner",
                        "summary": "Service owner is Dana; latency threshold is 42ms.",
                    },
                    {
                        "uid": "ws2",
                        "node_type": "Claim",
                        "label": "Focused dependency",
                        "summary": "Depends on billing-core led by Priya.",
                    },
                ]
                return {
                    "context_text": "Legend: [current]\n[2030-01-01] Claim — Primary owner",
                    "graph": {"nodes": nodes, "edges": []},
                    "working_set": {
                        "token": f"ws1.{turn}",
                        "turn": turn,
                        "reread": "text" not in body,
                        "entered": entered,
                        "kept": kept,
                        "left": left,
                        "changed": [],
                        "strength": {"nothing_strong": False, "strongest_session": 0.4},
                        "walk": {"seeds_admitted": 2, "promoted": 1, "chosen_added": len(focus)},
                    },
                }
            raise AssertionError(f"unexpected action {action}")
        raise AssertionError(f"unexpected {method} {path}")


class ScriptedProvider:
    model_id = "scripted-nav"

    def __init__(self, script: list[list[tuple[str, dict[str, Any]]]]) -> None:
        self.script = [list(step) for step in script]
        self.requests: list[dict[str, Any]] = []
        self._turn_calls: dict[str, int] = {}

    def complete(self, messages, *, tools=None, temperature=0, max_output_tokens=1024):
        self.requests.append({"messages": [dict(m) for m in messages], "tools": tools})
        last_user = next(m for m in reversed(messages) if m["role"] == "user")["content"]
        idx = self._turn_calls.get(last_user, 0)
        self._turn_calls[last_user] = idx + 1
        if tools and idx < len(self.script):
            return ProviderResponse(
                tool_calls=[
                    ToolCall(f"tc-{len(self.requests)}-{i}", name, dict(args))
                    for i, (name, args) in enumerate(self.script[idx])
                ],
                model=self.model_id,
            )
        return ProviderResponse(content='{"answer": "unknown"}', model=self.model_id)


def _adapter(server: FakeNavigateServer, **settings: Any) -> MindGraphNaturalAdapter:
    adapter = MindGraphNaturalAdapter(
        dedicated=True,
        settings=NaturalSettings(poll_seconds=0, **settings),
        transport=server,
        sleep=lambda _s: None,
    )
    adapter.reset("world-1")
    return adapter


def test_default_adapter_offers_no_extra_tools_and_keeps_passive_reads_unchanged() -> None:
    server = FakeNavigateServer()
    adapter = _adapter(server, navigate=False)
    assert isinstance(adapter, NativeReadTools)
    assert adapter.read_tools() == []
    assert not adapter.handles_memory_search

    session = ReadSession(adapter, budget_tokens=400, retrieval_k=8, logical_time=1)
    assert session.tool_names == (MEMORY_SEARCH,)
    session.call(MEMORY_SEARCH, {"query": "alpha"})
    assert [path for _, path, _ in server.calls] == ["/clear", "/retrieve/context"]


def test_navigate_mode_serves_memory_search_through_search_move_and_exposes_all_moves() -> None:
    server = FakeNavigateServer()
    adapter = _adapter(server, navigate=True)
    assert adapter.handles_memory_search
    offered = {spec["function"]["name"] for spec in adapter.read_tools()}
    assert {"open", "around", "follow", "walk", "lookup", "check", "more", "context"} <= offered

    session = ReadSession(adapter, budget_tokens=1200, retrieval_k=8, logical_time=1)
    out = session.call(MEMORY_SEARCH, {"query": "checkout timeout"})
    assert "[n:item1] Checkout timeout" in out
    assert "Legend:" not in out
    assert session.moves[0]["read_path"] == "navigate:search"

    # `more` continues with the held continuation token from `search`.
    more_out = session.call("more", {})
    assert "[n:item2] Pool limit" in more_out
    assert session.moves[1]["read_path"] == "navigate:more"

    # Stateless moves all route through POST /navigate.
    for move, args in (
        ("open", {"handles": ["n:item1"], "range": [0, 20]}),
        ("around", {"handles": ["n:item1"], "window": 1}),
        ("follow", {"handles": ["n:item1"], "direction": "out", "depth": 1}),
        ("walk", {"handles": ["n:item1"], "rounds": 2}),
        ("lookup", {"name": "checkout"}),
        ("check", {"handles": ["n:item1"]}),
    ):
        res = session.call(move, args)
        assert f"{move}" in res
        assert session.moves[-1]["read_path"] == f"navigate:{move}"

    nav_bodies = [body for _, path, body in server.calls if path == "/navigate"]
    assert [b["action"] for b in nav_bodies] == [
        "search",
        "more",
        "open",
        "around",
        "follow",
        "walk",
        "lookup",
        "check",
    ]
    assert nav_bodies[1]["token"] == "nv1.page2"

    # Passive retrieve() is still /retrieve/context, unchanged.
    adapter.retrieve("alpha", RetrievalBudget(8, 400), 2)
    assert server.calls[-1][1] == "/retrieve/context"


def test_navigate_501_and_bad_args_are_tool_observations_not_crashes() -> None:
    server = FakeNavigateServer(fail_check_501=True)
    adapter = _adapter(server, navigate=True)
    session = ReadSession(adapter, budget_tokens=800, retrieval_k=8, logical_time=1)

    res_501 = session.call("check", {"handles": ["n:item1"]})
    assert "501" in res_501
    res_bad = session.call("follow", {"handles": []})
    assert "non-empty list of handles" in res_bad
    res_more = session.call("more", {})
    assert "no move to continue" in res_more.lower()


def test_working_set_prefetch_steered_arm_carries_token_and_records_anticipation(
    tmp_path: Path,
) -> None:
    scenario = generate_working_session(7, variants=1)[0]
    server = FakeNavigateServer()
    adapter = _adapter(server, navigate=True, working_set=True)
    # On each turn, steer the prefetched working set by focusing on [n:ws1], then answer.
    provider = ScriptedProvider([[("context", {"focus": ["n:ws1"]})]])

    trial = CognitiveAgentTrialExecutor(
        provider,
        ACTIVE,
        EventLog(tmp_path / "trace.jsonl"),
        adapter=adapter,
        retrieval_k=8,
        retrieval_tokens=400,
        observation_turns="silent",
        read_tools={"memory_search", "around", "follow", "lookup", "check", "walk", "context"},
        prefetch_working_set=True,
        prefetch_budget_fraction=0.5,
    ).run(scenario)

    assert trial["read_agent"]["prefetch_working_set"] is True
    scored_turns = [e.checkpoint_id for e in scenario.public.events if e.evaluate]
    assert len(scored_turns) >= 2

    # First turn has no anticipated_context; every later turn carries the previous turn's context.
    assert "anticipated_context" not in trial["retrievals"][scored_turns[0]]
    for prev_t, cur_t in zip(scored_turns, scored_turns[1:]):
        rec = trial["retrievals"][cur_t]
        assert rec["anticipated_context"] == trial["retrievals"][prev_t]["context"]
        assert rec["context_tokens"] <= rec["budget_tokens"]
        assert count_tokens(rec["context"]) == rec["context_tokens"]
        assert rec["moves"][0]["tool"] == "context"
        assert rec["moves"][0]["prefetched"] is True
        assert rec["moves"][0]["read_path"] == "navigate:context"
        # Prefetched working set includes handles so the model can steer.
        assert "[n:ws1]" in rec["context"]

    # Check that context calls carried the server token across turns and omitted text on steering.
    ctx_bodies = [
        body for _, path, body in server.calls if path == "/navigate" and body["action"] == "context"
    ]
    assert "token" not in ctx_bodies[0] and "text" in ctx_bodies[0]
    # Second call is the turn-1 steering re-read: carries ws1.1 token and omits text.
    assert ctx_bodies[1]["token"] == "ws1.1"
    assert "text" not in ctx_bodies[1]
    assert ctx_bodies[1]["focus"] == ["n:ws1"]
    # Third call is turn-2 prefetch: carries ws1.2 token from the steering move.
    assert ctx_bodies[2]["token"] == "ws1.2"
    assert "text" in ctx_bodies[2]

    # Evaluator computes anticipation_rate cleanly.
    evaluation = evaluate_outcome_v2(trial, scenario)
    assert evaluation["metrics"]["anticipation_rate"] is not None
    assert 0.0 <= evaluation["metrics"]["anticipation_rate"] <= 1.0


def test_replay_validates_navigate_arms_and_redacts_tokens_in_recorded_reads(
    tmp_path: Path,
) -> None:
    scenario = generate_working_session(11, variants=1)[0]
    arms = [
        parse_arm('c={"condition": "automatic-active", "navigate": true, "read_tools": ["memory_search"]}'),
        parse_arm(
            'd={"condition": "automatic-active", "navigate": true, '
            '"read_tools": ["memory_search", "around", "follow", "lookup", "check", "walk"]}'
        ),
        parse_arm(
            'w={"condition": "automatic-active", "navigate": true, "working_set": true, '
            '"prefetch_working_set": true, "prefetch_budget_fraction": 0.5, '
            '"read_tools": ["memory_search", "around", "follow", "lookup", "check", "walk", "context"]}'
        ),
    ]
    server = FakeNavigateServer()
    results = replay_trials(
        scenario=scenario,
        base_url="http://127.0.0.1:1",
        provider=ScriptedProvider([[("memory_search", {"query": "service owner"})]]),
        executor={
            "retrieval_k": 8,
            "retrieval_tokens": 400,
            "scaffold_version": "canonical-v1",
            "recursive_lifecycle_policy": "baseline",
            "recursive_selection_policy": "adapter-default",
            "observation_turns": "silent",
        },
        base_settings={"poll_seconds": 0},
        arms=arms,
        trials=1,
        trace=EventLog(tmp_path / "trace.jsonl"),
        transport_factory=lambda _url: server,
    )
    assert set(results) == {"c", "d", "w"}
    # Arm (c) only sees memory_search, served through /navigate search.
    c_cp = next(iter(results["c"]["trials"][0]["checkpoints"].values()))
    assert c_cp["tools"] == ["memory_search"]
    assert c_cp["moves"][0]["read_path"] == "navigate:search"
    # Arm (w) recorded /navigate reads with working_set summary and redacted tokens.
    w_reads = results["w"]["reads"]
    assert any(r.get("path") == "/navigate" and r.get("working_set") for r in w_reads)
    assert "ws1.1" not in json.dumps(w_reads)

    # RecordingTransport refuses writes and records /navigate cleanly.
    rt = RecordingTransport(FakeNavigateServer())
    rt.request("POST", "/navigate", {"action": "context", "text": "hi", "token": "ws1.secret"})
    assert rt.reads[0]["body"]["token"] == "<redacted>"
    assert "ws1.secret" not in json.dumps(rt.reads)


def test_more_token_resets_across_checkpoints_while_working_set_token_persists() -> None:
    server = FakeNavigateServer()
    adapter = _adapter(server, navigate=True, working_set=True)

    # Checkpoint 1: search sets _navigate_more_token and context sets _working_set_token.
    cp1 = ReadSession(adapter, budget_tokens=800, retrieval_k=8, logical_time=1)
    cp1.call(MEMORY_SEARCH, {"query": "checkout timeout"})
    cp1.call("context", {"text": "turn 1"})
    assert adapter._navigate_more_token == "nv1.page2"
    assert adapter._working_set_token == "ws1.1"

    # Checkpoint 2: new ReadSession clears _navigate_more_token, preserves _working_set_token.
    cp2 = ReadSession(adapter, budget_tokens=800, retrieval_k=8, logical_time=2)
    assert adapter._navigate_more_token is None
    assert adapter._working_set_token == "ws1.1"
    more_res = cp2.call("more", {})
    assert "no move to continue" in more_res.lower()
    cp2.call("context", {"text": "turn 2"})
    ctx_bodies = [
        b for _, p, b in server.calls if p == "/navigate" and b["action"] == "context"
    ]
    assert ctx_bodies[-1]["token"] == "ws1.1"


def test_harness_truncation_preserves_metadata_and_500_with_400_body_still_raises() -> None:
    class OverrunAnd500Server(FakeNavigateServer):
        def request(self, method: str, path: str, body: Any = None, *, allow_not_found: bool = False):
            if path == "/navigate" and body.get("action") == "walk":
                raise RuntimeError("POST /navigate returned HTTP 500: upstream said 400 bad upstream")
            if path == "/navigate" and body.get("action") == "open":
                return {
                    "move": "open",
                    "state": "found",
                    "shown": 1,
                    "more_available": 0,
                    "text": "word " * 200,
                }
            return super().request(method, path, body, allow_not_found=allow_not_found)

    adapter = _adapter(OverrunAnd500Server(), navigate=True)
    # Bypass adapter truncation to test ReadSession's own harness truncation guard.
    session = ReadSession(adapter, budget_tokens=60, retrieval_k=8, logical_time=1)
    orig = adapter.call_read_tool

    def overrunning_call(name, arguments, *, max_tokens, logical_time, valid_at, known_at):
        from cogmembench.agents.read_tools import ReadToolResult

        if name == "open":
            return ReadToolResult("word " * (max_tokens + 40), metadata={"read_path": "navigate:open"})
        return orig(
            name, arguments, max_tokens=max_tokens, logical_time=logical_time,
            valid_at=valid_at, known_at=known_at,
        )

    adapter.call_read_tool = overrunning_call  # type: ignore[method-assign]
    session.call("open", {"handles": ["n:item1"], "max_tokens": 30})
    assert session.moves[0]["overran_limit"] is True
    assert session.items[0]["metadata"] == {
        "read_path": "navigate:open",
        "cut_by_harness": True,
    }

    # HTTP 500 whose body mentions "400 " must NOT be swallowed as a tool observation.
    with pytest.raises(RuntimeError, match="HTTP 500"):
        session.call("walk", {"handles": ["n:item1"]})
