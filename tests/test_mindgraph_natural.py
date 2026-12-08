from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

import pytest

from cogmembench.agents import CognitiveAgentTrialExecutor
from cogmembench.evaluators import evaluate_outcome_v2
from cogmembench.providers import DeterministicProvider
from cogmembench.runners import CognitiveV2Runner
from cogmembench.runners.cognitive_v2 import unsupported_capability
from cogmembench.scenarios.generators import (
    generate_bitemporal_belief_revision,
    generate_recursive_investigation,
)
from cogmembench.scenarios.schema import Event, save_jsonl
from cogmembench.substrate import (
    COGNITIVE_V2_CONDITIONS,
    IsolationError,
    MindGraphNaturalAdapter,
    NaturalSettings,
    ReferenceSubstrateAdapter,
    RetrievalBudget,
    SubstrateError,
    UnsupportedCapabilityError,
)
from cogmembench.telemetry import EventLog
from cogmembench.telemetry.tokens import count_tokens

LEGEND = "Legend: [current] = the value that replaced earlier statements; " + "filler " * 40
READER_RULE = (
    "Reader rule: where two statements in the record disagree and no resolution is recorded, "
    "quote both as stated."
)


class FakeMindGraph:
    """The four routes the adapter uses, with extraction replaced by one node per turn.

    A job reports ``running`` for ``polls_until_done`` polls. Reads refuse to run while a job is
    unfinished, so a test fails if the adapter reads before extraction has finished.
    """

    def __init__(self, *, polls_until_done: int = 2, fail_session: str | None = None) -> None:
        self.polls_until_done = polls_until_done
        self.fail_session = fail_session
        self.calls: list[tuple[str, str, Any]] = []
        self.sessions: list[dict[str, Any]] = []
        self.jobs: dict[str, dict[str, Any]] = {}
        self.max_inflight = 0
        self.clears = 0
        self.working_set = True

    def request(self, method: str, path: str, body: Any = None, *, allow_not_found: bool = False):
        self.calls.append((method, path, body))
        if path == "/clear":
            self.clears += 1
            removed = len(self.sessions)
            self.sessions, self.jobs = [], {}
            return {"cleared": True, "nodes_removed": removed}
        if path == "/ingest/session":
            if any(row["content"] == body["content"] for row in self.sessions):
                return {"deduplicated": True, "document_uid": "doc-existing"}
            job_id = f"job-{len(self.jobs) + 1}"
            self.sessions.append(dict(body))
            self.jobs[job_id] = {"polls": 0, "title": body["title"]}
            self.max_inflight = max(self.max_inflight, self._unfinished())
            return {"job_id": job_id, "document_uid": f"doc-{job_id}"}
        if path.startswith("/jobs/"):
            job = self.jobs[path.rsplit("/", 1)[1]]
            job["polls"] += 1
            if job["polls"] <= self.polls_until_done:
                return {"status": "running"}
            if self.fail_session and self.fail_session in job["title"]:
                return {"status": "failed", "error": "extraction provider refused"}
            return {
                "status": "completed",
                "result": {
                    "provider_telemetry": {
                        "extraction": {
                            "by_model": {
                                "test/extractor": {
                                    "requests": 5,
                                    "prompt_tokens": 1000,
                                    "completion_tokens": 200,
                                }
                            }
                        }
                    }
                },
            }
        if path == "/retrieve/context":
            assert not self._unfinished(), "read issued while extraction was still running"
            return self._context(body)
        raise AssertionError(f"unexpected request {method} {path}")

    def _unfinished(self) -> int:
        return sum(job["polls"] <= self.polls_until_done for job in self.jobs.values())

    def _context(self, body: dict[str, Any]) -> dict[str, Any]:
        terms = set(re.findall(r"\w+", body["query"].lower()))
        rows = []
        for session in self.sessions:
            if session["occurred_at"] > body["as_of"]:
                continue
            for turn in session["content"].split("\n\n"):
                overlap = len(terms & set(re.findall(r"\w+", turn.lower())))
                rows.append((overlap, session["occurred_at"], turn))
        rows.sort(key=lambda row: -row[0])
        nodes = rows[: body["node_limit"]]
        lines = [LEGEND, f"As of: {body['as_of']}", "## Dated evidence (earliest first)"]
        if body["max_tokens"] <= 256:
            # The real server spends its minimum budget on the legend and renders no evidence.
            nodes_rendered: list = []
        else:
            nodes_rendered = nodes
        lines += [
            f"[{occurred}] Observation — {turn}\n  · {occurred} \"{turn[:30]}\""
            for _, occurred, turn in sorted(nodes_rendered, key=lambda row: row[1])
        ]
        if body.get("chunk_limit"):
            lines += ["## Transcript"]
            lines += [f"[transcript · {occurred}]\n{turn}" for _, occurred, turn in nodes]
        lines += ["", READER_RULE]
        response = {
            "context_text": "\n".join(lines),
            "graph": {"nodes": [{"label": turn} for _, _, turn in nodes]},
            "chunks": [],
            "truncated": False,
        }
        if body.get("effort") == "minimal":
            if not self.working_set:
                raise RuntimeError("400 working_set_disabled")
            turn = int((body.get("token") or "t0")[1:]) + 1
            response["working_set"] = {
                "token": f"t{turn}",
                "turn": turn,
                "entered": [{"uid": "a"}, {"uid": "b"}] if turn == 1 else [],
                "kept": [] if turn == 1 else [{"uid": "a"}],
                "left": [] if turn == 1 else [{"uid": "b", "reason": "faded"}],
                "changed": [],
                "strength": {"nothing_strong": False, "strongest_session": 0.25},
                "walk": {"seeds_admitted": 2, "promoted": 1, "chosen_added": 0,
                         "relays_per_round": [2, 3, 3], "max_fanout": 4},
            }
        return response


def _adapter(server: FakeMindGraph, **settings: Any) -> MindGraphNaturalAdapter:
    return MindGraphNaturalAdapter(
        dedicated=True,
        settings=NaturalSettings(poll_seconds=0, **settings),
        transport=server,
        sleep=lambda _seconds: None,
    )


def _event(session: str, time: int, content: str, role: str = "user") -> Event:
    return Event(session, 1, role, content, event_time=time, report_time=time, event_id=f"e{time}")


def test_refuses_a_server_it_could_damage() -> None:
    with pytest.raises(IsolationError, match="COGMEMBENCH_MINDGRAPH_DEDICATED=1"):
        MindGraphNaturalAdapter(transport=FakeMindGraph())
    with pytest.raises(IsolationError, match="loopback"):
        MindGraphNaturalAdapter(
            "https://api.mindgraph.cloud", dedicated=True, transport=FakeMindGraph()
        )


def test_from_env_requires_the_explicit_confirmation(monkeypatch) -> None:
    monkeypatch.delenv("COGMEMBENCH_MINDGRAPH_DEDICATED", raising=False)
    with pytest.raises(IsolationError):
        MindGraphNaturalAdapter.from_env()

    monkeypatch.setenv("COGMEMBENCH_MINDGRAPH_DEDICATED", "1")
    monkeypatch.setenv("COGMEMBENCH_MINDGRAPH_NATURAL", '{"layers": ["Reality", "memory"]}')
    assert MindGraphNaturalAdapter.from_env().settings.layers == ("reality", "memory")

    monkeypatch.setenv("COGMEMBENCH_MINDGRAPH_NATURAL", '{"node_limt": 3}')
    with pytest.raises(ValueError, match="node_limt"):
        MindGraphNaturalAdapter.from_env()


def test_reset_clears_the_graph_and_use_before_reset_is_refused() -> None:
    server = FakeMindGraph()
    adapter = _adapter(server)

    with pytest.raises(IsolationError):
        adapter.observe(_event("s1", 1, "x"), 1)
    adapter.reset("world-a")
    adapter.reset("world-b")

    assert server.clears == 2


def test_a_closed_session_is_ingested_as_one_dated_transcript() -> None:
    server = FakeMindGraph()
    adapter = _adapter(server, layers=("reality", "memory"))
    adapter.reset("world")

    adapter.observe(_event("s1", 5, "The launch date is April 11."), 5)
    adapter.observe(
        Event("s1", 2, "assistant", "Noted.", event_time=6, report_time=6, event_id="e6"), 6
    )
    assert not server.sessions, "an open session is not submitted until it closes or is read"
    adapter.close_session("s1", 7)

    (session,) = server.sessions
    assert session["content"] == "User: The launch date is April 11.\n\nAssistant: Noted."
    assert session["occurred_at"] == "2030-01-06"
    assert session["layers"] == ["reality", "memory"]
    assert "logical time 5 is 2030-01-06" in session["context"]
    assert [row["role"] for row in session["participants"]] == ["user", "assistant"]


def test_a_read_waits_for_open_sessions_and_running_extraction() -> None:
    server = FakeMindGraph(polls_until_done=3)
    adapter = _adapter(server)
    adapter.reset("world")
    adapter.observe(_event("s1", 5, "The launch date is April 11."), 5)
    adapter.close_session("s1", 6)
    adapter.observe(_event("s2", 7, "The review is on April 10."), 7)
    adapter.quiesce()

    result = adapter.retrieve("launch date", RetrievalBudget(8, 1200), 9)

    assert len(server.sessions) == 2
    assert "April 11" in result.items[0].artifact.content
    assert "April 10" in result.items[0].artifact.content
    usage = adapter.usage_report()
    assert (usage.write_operations, usage.read_operations) == (2, 1)
    assert (usage.model_calls, usage.input_tokens, usage.output_tokens) == (10, 2000, 400)


def test_extraction_concurrency_never_exceeds_the_session_window() -> None:
    server = FakeMindGraph(polls_until_done=2)
    adapter = _adapter(server, session_window=2)
    adapter.reset("world")
    for index in range(7):
        adapter.observe(_event(f"s{index}", index + 1, f"fact number {index}"), index + 1)
        adapter.close_session(f"s{index}", index + 1)

    adapter.retrieve("fact", RetrievalBudget(8, 1200), 20)

    assert len(server.sessions) == 7
    assert server.max_inflight == 2


def test_a_read_as_of_an_earlier_time_excludes_what_was_reported_later() -> None:
    server = FakeMindGraph()
    adapter = _adapter(server)
    adapter.reset("world")
    adapter.observe(_event("s1", 10, "The launch date is April 11."), 10)
    adapter.close_session("s1", 11)
    adapter.observe(_event("s3", 20, "Correction: the launch date is April 22."), 20)
    adapter.close_session("s3", 21)

    current = adapter.retrieve("launch date", RetrievalBudget(8, 1200), 30, valid_at=5, known_at=25)
    historical = adapter.retrieve(
        "launch date", RetrievalBudget(8, 1200), 31, valid_at=5, known_at=15
    )

    reads = [body for _, path, body in server.calls if path == "/retrieve/context"]
    assert [body["as_of"] for body in reads] == ["2030-01-26", "2030-01-16"]
    assert reads[0]["valid_at"] == "2030-01-06"
    assert "April 22" in current.items[0].artifact.content
    assert "April 22" not in historical.items[0].artifact.content
    assert "April 11" in historical.items[0].artifact.content


def test_block_reads_stay_inside_the_benchmark_token_budget() -> None:
    server = FakeMindGraph()
    adapter = _adapter(server)
    adapter.reset("world")
    for index in range(30):
        adapter.observe(_event(f"s{index}", index + 1, f"metric {index} " + "normal " * 20), index + 1)
        adapter.close_session(f"s{index}", index + 1)

    result = adapter.retrieve("metric", RetrievalBudget(8, 300), 40)

    assert result.truncated
    assert count_tokens(result.items[0].artifact.content) <= 300
    budgets = [body["max_tokens"] for _, path, body in server.calls if path == "/retrieve/context"]
    assert budgets[0] == 300
    assert all(budget >= 256 for budget in budgets)


@pytest.mark.parametrize(
    ("fill", "budget", "expected"),
    [
        (False, 9600, (40, 9, 5)),  # the published reads: fixed counts at every budget
        (True, 1200, (40, 9, 5)),  # up to 1,200 tokens filling changes nothing
        (True, 2400, (60, 14, 10)),
        (True, 4800, (96, 22, 20)),  # the server refuses more than 96 nodes
        (True, 9600, (96, 22, 40)),
    ],
)
def test_fill_budget_raises_the_read_counts_with_the_budget(fill, budget, expected) -> None:
    server = FakeMindGraph()
    adapter = MindGraphNaturalAdapter(
        dedicated=True,
        settings=NaturalSettings(fill_budget=fill, poll_seconds=0),
        transport=server,
        sleep=lambda _seconds: None,
    )
    adapter.reset("world")
    adapter.observe(_event("s1", 1, "root cause is expired certificate edge-9921"), 1)
    adapter.close_session("s1", 2)

    adapter.retrieve("root cause", RetrievalBudget(8, budget), 5)
    adapter.retrieve("root cause", RetrievalBudget(8, 100), 6)

    block, *items = [body for _, path, body in server.calls if path == "/retrieve/context"]
    assert (block["node_limit"], block["graph_expansion_limit"], block["chunk_limit"]) == expected
    # Reads under the server's text minimum keep their own counts.
    assert items and all(body["chunk_limit"] == 0 for body in items)
    assert all(body["node_limit"] <= 40 for body in items)


def test_fill_budget_leaves_an_omitted_or_zero_chunk_limit_alone() -> None:
    from cogmembench.substrate.mindgraph_natural import _filled_limits

    for chunk_limit in (None, 0):
        settings = NaturalSettings(fill_budget=True, chunk_limit=chunk_limit)
        assert _filled_limits(settings, 9600)["chunk_limit"] == chunk_limit


@pytest.mark.parametrize(
    ("raw", "expected"),
    [('{"chunk_limit": null}', "omitted"), ('{"chunk_limit": 0}', 0), ("{}", 5)],
)
def test_chunk_limit_null_omits_the_field_so_the_server_default_decides(raw, expected) -> None:
    settings = NaturalSettings.from_json(raw)
    server = FakeMindGraph()
    adapter = MindGraphNaturalAdapter(
        dedicated=True,
        settings=NaturalSettings(**{**settings.to_manifest(), "poll_seconds": 0}),
        transport=server,
        sleep=lambda _seconds: None,
    )
    adapter.reset("world")
    adapter.observe(_event("s1", 1, "root cause is expired certificate edge-9921"), 1)
    adapter.close_session("s1", 2)

    adapter.retrieve("root cause", RetrievalBudget(8, 1200), 5)
    adapter.retrieve("root cause", RetrievalBudget(8, 100), 6)

    block, *items = [body for _, path, body in server.calls if path == "/retrieve/context"]
    if expected == "omitted":
        assert "chunk_limit" not in block
    else:
        assert block["chunk_limit"] == expected
    # Reads under the server's text minimum strip windows, so they always opt out explicitly.
    assert items and all(body["chunk_limit"] == 0 for body in items)
    # The setting is recorded in the row metadata as given (JSON null when omitted).
    recorded = adapter.usage_report().metadata["settings"]["chunk_limit"]
    assert recorded == (None if expected == "omitted" else expected)


def test_a_budget_below_the_server_minimum_returns_only_top_ranked_item_lines() -> None:
    server = FakeMindGraph()
    adapter = _adapter(server)
    adapter.reset("world")
    adapter.observe(_event("s1", 1, "root cause is expired certificate edge-9921"), 1)
    adapter.close_session("s1", 2)
    for index in range(6):
        adapter.observe(_event(f"d{index}", index + 3, f"telemetry shard {index} " + "normal " * 12), index + 3)
        adapter.close_session(f"d{index}", index + 3)

    result = adapter.retrieve("what is the root cause certificate", RetrievalBudget(8, 100), 20)

    context = "\n".join(item.artifact.content for item in result.items)
    assert count_tokens(context) <= 100
    assert "expired certificate edge-9921" in context
    assert "Legend:" not in context and "Reader rule" not in context
    assert "## " not in context and "[transcript" not in context
    reads = [body for _, path, body in server.calls if path == "/retrieve/context"]
    assert all(body["chunk_limit"] == 0 and body["graph_expansion_limit"] == 0 for body in reads)
    assert all(body["max_tokens"] > 256 for body in reads)
    assert '  · ' not in context, "quoted source lines are dropped under a small budget"
    assert [body["node_limit"] for body in reads] == sorted(
        (body["node_limit"] for body in reads), reverse=True
    )


def test_an_empty_graph_reads_as_nothing_not_as_a_legend() -> None:
    adapter = _adapter(FakeMindGraph())
    adapter.reset("world")

    assert adapter.retrieve("anything", RetrievalBudget(8, 1200), 1).items == ()
    assert adapter.retrieve("anything", RetrievalBudget(8, 100), 2).items == ()


def test_a_failed_extraction_job_fails_the_trial() -> None:
    server = FakeMindGraph(fail_session="Session s1")
    adapter = _adapter(server)
    adapter.reset("world")
    adapter.observe(_event("s1", 1, "something"), 1)
    adapter.close_session("s1", 2)

    with pytest.raises(SubstrateError, match="extraction provider refused"):
        adapter.retrieve("something", RetrievalBudget(8, 1200), 3)


def test_identical_session_content_is_not_waited_for() -> None:
    server = FakeMindGraph()
    adapter = _adapter(server)
    adapter.reset("world")
    for session in ("a", "b"):
        adapter.observe(_event(session, 1, "Outcome: service health recovered."), 1)
        adapter.close_session(session, 1)

    adapter.retrieve("outcome", RetrievalBudget(8, 1200), 2)

    assert adapter.usage_report().metadata["sessions_deduplicated"] == 1


def test_canonical_writes_and_instrumentation_are_declared_absent() -> None:
    adapter = _adapter(FakeMindGraph())
    adapter.reset("world")
    manifest = adapter.capability_manifest()

    assert manifest.automatic_capture
    assert not (manifest.agent_directed_capture or manifest.oracle_capture or manifest.snapshot)
    assert unsupported_capability("automatic-passive", manifest) is None
    assert "agent_directed_capture" in unsupported_capability("agent-directed-active", manifest)
    assert "oracle_capture" in unsupported_capability("oracle-passive", manifest)
    assert unsupported_capability("oracle-passive", ReferenceSubstrateAdapter().capability_manifest()) is None
    with pytest.raises(UnsupportedCapabilityError):
        adapter.snapshot()
    with pytest.raises(UnsupportedCapabilityError):
        adapter.export_audit("decision")


@pytest.mark.parametrize(
    "generator", [generate_bitemporal_belief_revision, generate_recursive_investigation]
)
def test_an_automatic_passive_trial_runs_end_to_end(generator, tmp_path: Path) -> None:
    scenario = generator(42, variants=1)[0]
    server = FakeMindGraph()

    trial = CognitiveAgentTrialExecutor(
        DeterministicProvider(),
        COGNITIVE_V2_CONDITIONS["automatic-passive"],
        EventLog(tmp_path / "trace.jsonl"),
        adapter=_adapter(server),
        observation_turns="silent",
    ).run(scenario)
    evaluation = evaluate_outcome_v2(trial, scenario)

    assert trial["snapshot"] is None
    assert evaluation["metrics"]["write_appropriateness_f1"] is None
    assert 0.0 <= evaluation["metrics"]["answer_accuracy"] <= 1.0
    for checkpoint, retrieval in trial["retrievals"].items():
        assert retrieval["context_tokens"] <= retrieval["budget_tokens"], checkpoint
    # Every public event reached the server, and so did the agent's own checkpoint answers.
    ingested = "\n".join(session["content"] for session in server.sessions)
    assert all(event.content in ingested for event in scenario.public.events)
    assert "Assistant: " in ingested


def test_the_capture_only_contract_passes_and_catches_a_leaking_reset() -> None:
    from cogmembench.validation import audit_adapter_portability

    audit = audit_adapter_portability(_adapter(FakeMindGraph()))

    assert audit["passed"], audit
    assert audit["contract"]["contract"] == "capture-only"
    assert audit["coverage"]["snapshot"] == "capability_absent"
    assert audit["coverage"]["automatic_capture"] == "present_correct"

    class LeakyClear(FakeMindGraph):
        def request(self, method, path, body=None, *, allow_not_found=False):
            if path == "/clear":
                self.calls.append((method, path, body))
                return {"cleared": True}
            return super().request(method, path, body, allow_not_found=allow_not_found)

    leaky = audit_adapter_portability(_adapter(LeakyClear()))
    assert not leaky["passed"]
    assert leaky["coverage"]["reset"] == "present_incorrect"


def test_the_runner_reports_unsupported_treatments_as_absent(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setattr(
        MindGraphNaturalAdapter, "from_env", classmethod(lambda cls: _adapter(FakeMindGraph()))
    )
    scenario_path = tmp_path / "suite.jsonl"
    save_jsonl(scenario_path, [generate_bitemporal_belief_revision(42, variants=1)[0]])
    runner = CognitiveV2Runner(
        adapter="mindgraph-natural",
        run_id="natural",
        results_root=tmp_path / "results",
        capture_repository_state=False,
    )

    manifest = runner.run(scenario_path)

    rows = {
        row["condition"]: row
        for row in map(json.loads, runner.evaluated_path.read_text().splitlines())
    }
    assert manifest["trial_count"] == 6
    assert rows["automatic-passive"]["valid"]
    assert rows["automatic-passive"]["backend"] == "mindgraph-natural"
    for condition in ("agent-directed-active", "oracle-passive"):
        assert rows[condition]["valid"] is False
        assert rows[condition]["capability_absent"] is True
        assert "does not expose" in rows[condition]["error"]
    for condition in ("stateless", "transcript", "transcript-full"):
        assert rows[condition]["valid"]
    steering = json.loads(runner.steering_path.read_text())
    assert set(steering["capability_absent_conditions"]) == {
        "agent-directed-active",
        "oracle-passive",
    }
    family = steering["families"]["bitemporal_belief_revision"]
    assert set(family["answer_accuracy_by_condition"]) == {
        "stateless",
        "transcript",
        "transcript-full",
        "automatic-passive",
    }
    assert family["answer_accuracy_automatic_minus_transcript"] is not None
    assert "Treatments this substrate does not support" in runner.steering_markdown_path.read_text()


def test_usage_is_reported_only_after_trailing_extraction_has_finished() -> None:
    server = FakeMindGraph(polls_until_done=3)
    adapter = _adapter(server)
    adapter.reset("world")
    adapter.observe(_event("s1", 1, "a final checkpoint answer"), 1)
    adapter.close_session("s1", 2)

    usage = adapter.usage_report()

    assert server._unfinished() == 0
    assert usage.input_tokens == 1000


def test_reset_retries_while_the_server_drains_cancelled_extraction() -> None:
    class Draining(FakeMindGraph):
        refusals = 2

        def request(self, method, path, body=None, *, allow_not_found=False):
            if path == "/clear" and self.refusals:
                self.refusals -= 1
                raise RuntimeError(
                    'POST /clear returned HTTP 503: {"code":"ingestion_drain_timeout"}'
                )
            return super().request(method, path, body, allow_not_found=allow_not_found)

    server = Draining()
    _adapter(server).reset("world")
    assert server.clears == 1

    server = Draining()
    server.refusals = 99
    with pytest.raises(RuntimeError, match="ingestion_drain_timeout"):
        _adapter(server).reset("world")


def test_the_extraction_budget_stops_the_run_not_just_the_trial() -> None:
    from cogmembench.substrate.mindgraph_natural import ExtractionBudgetExceeded

    MindGraphNaturalAdapter.extraction_tokens_used = 0
    try:
        server = FakeMindGraph()
        first = _adapter(server, max_extraction_tokens=2000, session_window=1)
        first.reset("world-a")
        with pytest.raises(ExtractionBudgetExceeded, match="2400 tokens"):
            for index in range(5):
                first.observe(_event(f"s{index}", index + 1, f"fact {index}"), index + 1)
                first.close_session(f"s{index}", index + 1)
        # Two sessions (1,200 tokens each) were extracted before the third was refused.
        assert len(server.sessions) == 2

        # The runner builds a new adapter per trial; the budget must already be spent for it.
        second = _adapter(server, max_extraction_tokens=2000)
        second.reset("world-b")
        second.observe(_event("s1", 1, "another fact"), 1)
        with pytest.raises(ExtractionBudgetExceeded):
            second.close_session("s1", 2)
        assert not server.sessions
    finally:
        MindGraphNaturalAdapter.extraction_tokens_used = 0


def test_a_dead_model_key_stops_the_run_before_anything_is_ingested(tmp_path: Path, monkeypatch) -> None:
    server = FakeMindGraph()
    monkeypatch.setattr(MindGraphNaturalAdapter, "from_env", classmethod(lambda cls: _adapter(server)))

    class DeadKey:
        def complete(self, *args, **kwargs):
            raise RuntimeError('provider HTTP 401 after 1 attempt(s): {"error":"User not found."}')

    scenario_path = tmp_path / "suite.jsonl"
    save_jsonl(scenario_path, [generate_bitemporal_belief_revision(42, variants=1)[0]])
    runner = CognitiveV2Runner(
        adapter="mindgraph-natural",
        run_id="dead-key",
        results_root=tmp_path / "results",
        capture_repository_state=False,
    )
    monkeypatch.setattr(runner, "_provider", lambda: (DeadKey(), "openrouter"))

    with pytest.raises(RuntimeError, match="provider preflight failed.*nothing was run.*401"):
        runner.run(scenario_path)

    assert server.calls == []


def _context_bodies(server: FakeMindGraph) -> list[dict[str, Any]]:
    return [body for _, path, body in server.calls if path == "/retrieve/context"]


def test_a_working_set_read_carries_the_servers_token_from_one_read_to_the_next() -> None:
    server = FakeMindGraph()
    adapter = _adapter(server, working_set=True)
    adapter.reset("world")
    adapter.observe(_event("s1", 1, "the checkout rollout paused"), 1)
    adapter.close_session("s1", 1)

    first = adapter.retrieve("checkout rollout", RetrievalBudget(8, 600), 2)
    second = adapter.retrieve("who owns it", RetrievalBudget(8, 600), 3)

    bodies = _context_bodies(server)
    assert [body.get("effort") for body in bodies] == ["minimal", "minimal"]
    assert "token" not in bodies[0] and bodies[1]["token"] == "t1"
    # The read's other settings, the expansion included, are sent as in a plain read.
    assert all(body["graph_expansion_limit"] == 9 for body in bodies)
    summary = first.items[0].metadata["working_set"]
    assert summary == {
        "turn": 1, "entered": 2, "kept": 0, "left": 0, "changed": 0,
        "nothing_strong": False, "strongest_session": 0.25, "seeds_admitted": 2,
        "promoted": 1, "chosen_added": 0, "relays_per_round": [2, 3, 3], "max_fanout": 4,
    }
    assert second.items[0].metadata["working_set"]["turn"] == 2
    assert second.items[0].metadata["working_set"]["left"] == 1
    assert "token" not in str(first.items[0].metadata)
    assert first.items[0].metadata["read_ms"] >= 0.0

    # A new world starts a new session.
    adapter.reset("another-world")
    adapter.observe(_event("s1", 1, "the checkout rollout paused"), 1)
    adapter.close_session("s1", 1)
    adapter.retrieve("checkout rollout", RetrievalBudget(8, 600), 2)
    assert "token" not in _context_bodies(server)[-1]


def test_every_request_of_one_read_is_the_same_working_set_turn() -> None:
    server = FakeMindGraph()
    adapter = _adapter(server, working_set=True)
    adapter.reset("world")
    for index in range(30):
        adapter.observe(_event(f"s{index}", index + 1, f"metric {index} " + "normal " * 20), index + 1)
        adapter.close_session(f"s{index}", index + 1)
    adapter.retrieve("metric", RetrievalBudget(8, 600), 40)
    before = len(_context_bodies(server))

    # Below the server's text minimum the adapter asks for fewer nodes until the lines fit.
    result = adapter.retrieve("metric", RetrievalBudget(8, 120), 41)

    asked = _context_bodies(server)[before:]
    assert len(asked) > 1
    assert {body["token"] for body in asked} == {"t1"}
    assert result.items[0].metadata["working_set"]["turn"] == 2
    adapter.retrieve("metric", RetrievalBudget(8, 600), 42)
    assert _context_bodies(server)[-1]["token"] == "t2"


def test_a_server_without_the_working_set_fails_the_read_and_a_plain_read_sends_no_field() -> None:
    server = FakeMindGraph()
    server.working_set = False
    adapter = _adapter(server, working_set=True)
    adapter.reset("world")
    adapter.observe(_event("s1", 1, "the checkout rollout paused"), 1)
    adapter.close_session("s1", 1)
    with pytest.raises(RuntimeError, match="working_set_disabled"):
        adapter.retrieve("checkout rollout", RetrievalBudget(8, 600), 2)

    plain = _adapter(FakeMindGraph())
    plain.reset("world")
    plain.observe(_event("s1", 1, "the checkout rollout paused"), 1)
    plain.close_session("s1", 1)
    result = plain.retrieve("checkout rollout", RetrievalBudget(8, 600), 2)
    body = _context_bodies(plain.http)[-1]
    assert "effort" not in body and "token" not in body and body["graph_expansion_limit"] == 9
    assert "working_set" not in result.items[0].metadata


def test_a_second_search_text_is_sent_with_the_read_and_not_remembered() -> None:
    server = FakeMindGraph()
    adapter = _adapter(server)
    assert adapter.supports_also_search
    adapter.reset("world")
    adapter.observe(_event("s1", 1, "the checkout rollout paused"), 1)
    adapter.close_session("s1", 1)
    adapter.retrieve("what caused it", RetrievalBudget(8, 600), 2,
                     also_search="checkout rollout\nwhat caused it")
    adapter.retrieve("who owns it", RetrievalBudget(8, 600), 3)
    first, second = _context_bodies(server)[-2:]
    assert first["query"] == "what caused it"
    assert first["also_search"] == "checkout rollout\nwhat caused it"
    assert "also_search" not in second
