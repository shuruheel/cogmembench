from __future__ import annotations

import json
import shutil
from collections import namedtuple
from pathlib import Path
from typing import Any

import pytest
from test_mindgraph_natural import FakeMindGraph

from cogmembench.cli import main
from cogmembench.providers import DeterministicProvider
from cogmembench.savedgraph import replay as replay_module
from cogmembench.savedgraph import store
from cogmembench.savedgraph.replay import (
    ARM_PRESETS,
    RecordingTransport,
    parse_arm,
    replay_saved_graph,
)
from cogmembench.savedgraph.store import save_graph
from cogmembench.scenarios.generators import generate_bitemporal_belief_revision
from cogmembench.scenarios.schema import save_jsonl

Usage = namedtuple("Usage", "total used free")


@pytest.fixture(autouse=True)
def _tmp_is_durable_here(monkeypatch):
    monkeypatch.setattr(store, "scratch_prefixes", lambda: ())


@pytest.fixture
def scenario():
    return generate_bitemporal_belief_revision(42, variants=1)[0]


class ReadOnlyGraph(FakeMindGraph):
    """A saved graph: one session already extracted; nothing may be written or cleared."""

    def __init__(self, scenario: Any) -> None:
        super().__init__()
        session = scenario.public.events[0]
        self.sessions.append({"content": session.content, "occurred_at": "2030-01-01T00:00:00Z",
                              "title": "saved"})

    def request(self, method: str, path: str, body: Any = None, *, allow_not_found: bool = False):
        if path == "/clear" or path.startswith("/ingest"):
            raise AssertionError(f"replay wrote to the saved graph: {path}")
        result = super().request(method, path, body, allow_not_found=allow_not_found)
        if path == "/retrieve/context" and body.get("explain"):
            result = {**result, "phase_latencies_ms": {"total": 1.0}}
        return result


def _artifact(tmp_path: Path, scenario: Any, **settings: Any):
    db = tmp_path / "live-db"
    db.mkdir()
    (db / "CURRENT").write_text("MANIFEST-1\n")
    (db / "000001.sst").write_bytes(b"graph")
    return save_graph(
        db,
        root=tmp_path / "artifacts",
        artifact_id="run--trial",
        world={"scenario_id": scenario.public.scenario_id,
               "scenario_public_hash": scenario.public_hash()},
        run={"run_id": "run"},
        executor={"retrieval_k": 8, "retrieval_tokens": 1200, "scaffold_version": "canonical-v1",
                  "recursive_lifecycle_policy": "baseline",
                  "recursive_selection_policy": "adapter-default",
                  "observation_turns": "silent", "temperature": 0.0, "max_output_tokens": 1024},
        adapter={"name": "mindgraph-natural", "settings": {"poll_seconds": 0, **settings}},
        server={"build_sha": "abc", "binary_sha256": None, "env": {}},
        capture_mode="attached-copy",
        consistency="idle-copy-verified",
        created_at="2026-11-17T00:00:00+00:00",
        disk_usage=lambda _p: Usage(10**12, 0, 10**12),
    )


def _replay(tmp_path: Path, scenario: Any, graph: Any, **kwargs: Any) -> dict:
    defaults = {
        "artifact": None,
        "db_path": None,
        "scenario": scenario,
        "provider": DeterministicProvider(),
        "provider_name": "deterministic",
        "cost_report": lambda: None,
        "arms": list(ARM_PRESETS["as-run"]),
        "trials": 1,
        "latency_repeats": 1,
        "output": tmp_path / "out" / "replay.json",
        "created_at": "2026-11-17T01:00:00+00:00",
        "work_root": tmp_path / "artifacts" / "replay-work",
        "transport_factory": lambda _url: graph,
    }
    defaults.update(kwargs)
    return replay_saved_graph(**defaults)


def test_replay_on_a_running_server_reads_only(tmp_path: Path, scenario) -> None:
    graph = ReadOnlyGraph(scenario)
    artifact = _artifact(tmp_path, scenario)

    document = _replay(tmp_path, scenario, graph, artifact=artifact, base_url="http://127.0.0.1:1",
                       arms=list(ARM_PRESETS["rd1"]), trials=2)

    paths = {call[1] for call in graph.calls}
    assert paths == {"/retrieve/context"}
    assert set(document["arms"]) == {"omitted", "zero", "five"}
    assert all(len(data["trials"]) == 2 for data in document["arms"].values())
    assert document["arms"]["zero"]["trials"][0]["settings"]["chunk_limit"] == 0
    assert document["arms"]["omitted"]["trials"][0]["settings"]["chunk_limit"] is None
    assert set(document["arm_means"]) == {"omitted", "zero", "five"}
    assert document["scoring_version"] == "natural-v1"
    assert document["saved_graph"]["artifact_id"] == "run--trial"
    assert document["saved_graph"]["verified_before"] is None
    assert document["latency_reads"] and document["latency_reads"][0]["repeats"]
    assert all("context_text" not in read for data in document["arms"].values()
               for read in data["reads"])
    written = json.loads((tmp_path / "out" / "replay.json").read_text())
    assert written["arm_means"] == document["arm_means"]
    assert written["created_at"] == "2026-11-17T01:00:00+00:00"


def test_replay_starts_a_server_on_a_copy_and_leaves_the_artifact(tmp_path: Path, scenario) -> None:
    graph = ReadOnlyGraph(scenario)
    artifact = _artifact(tmp_path, scenario)
    binary = tmp_path / "mindgraph-server"
    binary.write_bytes(b"bin")
    started: dict[str, Any] = {}

    class FakeServer:
        binary_sha256 = "c" * 64

        def __init__(self, binary_path, db_path, *, env, extra_env, log_path) -> None:
            started.update(db=db_path, env=env, extra_env=extra_env, existed=db_path.is_dir())

        def start(self) -> str:
            # A server writes into its database; only the working copy may change.
            (started["db"] / "LOG").write_text("opened\n")
            return "http://127.0.0.1:2"

        def stop(self) -> int:
            started["stopped"] = True
            return 0

    def clone(source: Path, destination: Path) -> str:
        shutil.copytree(source, destination)
        return "copy"

    document = _replay(tmp_path, scenario, graph, artifact=artifact, server_binary=binary,
                       server_factory=FakeServer, clone=clone,
                       extra_server_env={"OPENAI_API_KEY": "sk", "MINDGRAPH_LLM_MODEL": "m"})

    assert started["existed"] and started["stopped"]
    assert started["db"] != artifact.db_path
    assert started["extra_env"] == {"OPENAI_API_KEY": "sk", "MINDGRAPH_LLM_MODEL": "m"}
    assert not started["db"].exists()  # the working copy is removed
    assert document["saved_graph"]["verified_before"] is True
    assert document["saved_graph"]["unchanged_after"] is True
    assert document["server"]["binary_sha256"] == "c" * 64
    assert document["server"]["build_sha"] == "abc"
    assert "OPENAI_API_KEY" not in document["server"]["env"]
    assert not (artifact.db_path / "LOG").exists()


def test_replay_refuses_another_world_and_a_changed_artifact(tmp_path: Path, scenario) -> None:
    artifact = _artifact(tmp_path, scenario)
    other = generate_bitemporal_belief_revision(43, variants=1)[0]
    with pytest.raises(ValueError, match="not the saved graph's world"):
        _replay(tmp_path, other, ReadOnlyGraph(other), artifact=artifact, base_url="http://x")

    (artifact.db_path / "000001.sst").write_bytes(b"changed")
    binary = tmp_path / "bin"
    binary.write_bytes(b"x")

    def never(*_a, **_k):
        raise AssertionError("no server may start on a changed artifact")

    with pytest.raises(ValueError, match="does not match its manifest"):
        _replay(tmp_path, scenario, ReadOnlyGraph(scenario), artifact=artifact,
                server_binary=binary, server_factory=never)


def test_a_bare_database_replays_with_the_rd1_defaults(tmp_path: Path, scenario) -> None:
    document = _replay(tmp_path, scenario, ReadOnlyGraph(scenario), db_path=tmp_path,
                       base_url="http://127.0.0.1:1")
    assert document["manifest"] is None
    assert document["base_settings"]["node_limit"] == 40
    assert document["base_settings"]["base_date"] == "2030-01-01"


def test_the_recording_transport_keeps_a_working_set_reads_counts_and_not_its_token() -> None:
    class Inner:
        def request(self, method, path, body=None, *, allow_not_found=False):
            return {"context_text": "text", "working_set": {
                "token": "ws1.secret", "turn": 2, "entered": [{"uid": "a"}], "kept": [],
                "left": [{"uid": "b"}, {"uid": "c"}], "changed": [],
                "strength": {"nothing_strong": True},
                "walk": {"seeds_admitted": 3, "periphery_chosen": 1},
            }}

    transport = RecordingTransport(Inner())
    transport.request("POST", "/retrieve/context", {"query": "q", "effort": "minimal"})
    (read,) = transport.reads
    assert read["working_set"]["turn"] == 2
    assert (read["working_set"]["entered"], read["working_set"]["left"]) == (1, 2)
    assert read["working_set"]["periphery_chosen"] == 1
    assert "ws1.secret" not in str(read["working_set"])


def test_the_recording_transport_refuses_writes() -> None:
    transport = RecordingTransport(FakeMindGraph())
    for path in ("/clear", "/ingest/session", "/ingest/document"):
        with pytest.raises(AssertionError):
            transport.request("POST", path, {})


def test_parse_arm() -> None:
    arm = parse_arm('ten={"chunk_limit": 10}')
    assert arm.name == "ten" and arm.settings == {"chunk_limit": 10}
    for bad in ("ten", '={"chunk_limit": 1}', "ten=[1]", 'ten={"no_such_setting": 1}'):
        with pytest.raises((ValueError, TypeError)):
            parse_arm(bad)


def test_replay_graph_command(tmp_path: Path, scenario, monkeypatch, capsys) -> None:
    artifact = _artifact(tmp_path, scenario)
    scenarios = tmp_path / "suite.jsonl"
    save_jsonl(scenarios, [generate_bitemporal_belief_revision(43, variants=1)[0], scenario])
    graph = ReadOnlyGraph(scenario)
    monkeypatch.setattr(replay_module, "HTTPJSONTransport", lambda _url, timeout: graph)
    output = tmp_path / "out" / "cli.json"

    code = main(["replay-graph", "--artifact", "run--trial",
                 "--artifacts-dir", str(tmp_path / "artifacts"),
                 "--scenarios", str(scenarios), "--base-url", "http://127.0.0.1:3",
                 "--arm", 'two={"chunk_limit": 2}', "--output", str(output)])

    assert code == 0
    document = json.loads(output.read_text())
    assert document["world"] == scenario.public.scenario_id
    assert set(document["arm_means"]) == {"two"}
    assert json.loads(capsys.readouterr().out.strip().splitlines()[-1])["output"] == str(output)
    assert artifact.path.is_dir()


def test_replay_graph_command_guards(tmp_path: Path) -> None:
    common = ["replay-graph", "--db", str(tmp_path), "--scenarios", "s.jsonl",
              "--output", str(tmp_path / "o.json")]
    with pytest.raises(SystemExit, match="exactly one"):
        main(common)
    with pytest.raises(SystemExit, match="loopback"):
        main([*common, "--base-url", "http://x"])
    with pytest.raises(SystemExit, match="max-agent-usd"):
        main([*common, "--base-url", "http://127.0.0.1:1", "--model", "strong-model"])


def test_base_url_must_be_loopback_and_is_marked_unverified(tmp_path: Path, scenario) -> None:
    from cogmembench.savedgraph.replay import is_loopback_url

    assert is_loopback_url("http://127.0.0.1:18790") and is_loopback_url("http://localhost:1")
    assert is_loopback_url("http://[::1]:1")
    for url in ("http://10.0.0.5:18790", "https://api.example.com", "http://x", "not a url"):
        assert not is_loopback_url(url)
    artifact = _artifact(tmp_path, scenario)
    with pytest.raises(ValueError, match="loopback"):
        _replay(tmp_path, scenario, ReadOnlyGraph(scenario), artifact=artifact,
                base_url="http://10.0.0.5:18790")
    document = _replay(tmp_path, scenario, ReadOnlyGraph(scenario), artifact=artifact,
                       base_url="http://127.0.0.1:1", trials=1)
    assert document["saved_graph"]["served_graph_verified"] is False
    assert document["server"]["env_source"].startswith("benchmark process")


def test_replay_scores_under_the_saved_runs_scoring_version(tmp_path: Path, scenario) -> None:
    artifact = _artifact(tmp_path, scenario)
    artifact.manifest["run"]["scoring_version"] = "natural-v2"
    document = _replay(tmp_path, scenario, ReadOnlyGraph(scenario), artifact=artifact,
                       base_url="http://127.0.0.1:1")
    assert document["scoring_version"] == "natural-v2"
    assert document["captured_scoring_version"] == "natural-v2"
    document = _replay(tmp_path, scenario, ReadOnlyGraph(scenario), artifact=artifact,
                       base_url="http://127.0.0.1:1", scoring_version="natural-v1")
    assert document["scoring_version"] == "natural-v1"
    assert document["captured_scoring_version"] == "natural-v2"
    with pytest.raises(ValueError, match="unknown scoring version"):
        _replay(tmp_path, scenario, ReadOnlyGraph(scenario), artifact=artifact,
                base_url="http://127.0.0.1:1", scoring_version="natural-v0")


def test_replay_scores_a_read_agent_arm_beside_the_passive_one(tmp_path: Path, scenario) -> None:
    graph = ReadOnlyGraph(scenario)
    artifact = _artifact(tmp_path, scenario)
    arms = [parse_arm('passive={}'),
            parse_arm('agent={"condition": "automatic-active"}'),
            parse_arm('agent3x={"condition": "automatic-active", "read_budget_multiplier": 3}')]

    document = _replay(tmp_path, scenario, graph, artifact=artifact,
                       base_url="http://127.0.0.1:1", arms=arms, latency_repeats=0)

    # A read agent only reads: the saved graph sees the same single route.
    assert {call[1] for call in graph.calls} == {"/retrieve/context"}
    passive = document["arms"]["passive"]["trials"][0]
    agent = document["arms"]["agent"]["trials"][0]
    wide = document["arms"]["agent3x"]["trials"][0]
    assert passive["condition"] == "automatic-passive" and passive["arm_executor"] == {}
    assert agent["condition"] == "automatic-active"
    assert "moves" not in passive["checkpoints"]["current"]
    for name, checkpoint in agent["checkpoints"].items():
        assert checkpoint["tools"] == ["memory_search"]
        assert checkpoint["model_calls"] == 2 and len(checkpoint["moves"]) == 1
        assert checkpoint["context_tokens"] <= checkpoint["budget_tokens"]
        assert checkpoint["budget_tokens"] == passive["checkpoints"][name]["budget_tokens"]
        assert wide["checkpoints"][name]["budget_tokens"] == 3 * checkpoint["budget_tokens"]
    assert agent["agent_metrics"]["tool_calls_by_type"] == {"memory_search": 3}


def test_replay_refuses_an_unknown_read_tool_before_any_trial(tmp_path: Path, scenario) -> None:
    graph = ReadOnlyGraph(scenario)
    artifact = _artifact(tmp_path, scenario)
    arms = [parse_arm('passive={}'),
            parse_arm('agent={"condition": "automatic-active", "read_tools": ["look_around"]}')]

    with pytest.raises(ValueError, match="not offered by this adapter"):
        _replay(tmp_path, scenario, graph, artifact=artifact, base_url="http://127.0.0.1:1",
                arms=arms, latency_repeats=0)
    assert graph.calls == []
