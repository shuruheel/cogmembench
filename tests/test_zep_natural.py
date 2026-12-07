"""zep-natural against a fake Zep v4 transport. No test makes a network call."""

from __future__ import annotations

import json
import re
from dataclasses import asdict
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

import pytest

from cogmembench.agents import CognitiveAgentTrialExecutor
from cogmembench.cli import build_parser, cmd_validate_adapter_v2
from cogmembench.evaluators import evaluate_outcome_v2
from cogmembench.providers import DeterministicProvider
from cogmembench.runners import CognitiveV2Runner
from cogmembench.runners.cognitive_v2 import unsupported_capability
from cogmembench.scenarios.generators import generate_bitemporal_belief_revision
from cogmembench.scenarios.schema import Event, save_jsonl
from cogmembench.substrate import (
    COGNITIVE_V2_CONDITIONS,
    IsolationError,
    RetrievalBudget,
    SubstrateError,
    UnsupportedCapabilityError,
    ZepNaturalAdapter,
    ZepNaturalSettings,
)
from cogmembench.substrate.natural_vendors import build_natural_vendor_adapter
from cogmembench.telemetry import EventLog
from cogmembench.telemetry.tokens import count_tokens
from cogmembench.validation import audit_adapter_portability

API = "/api/v4"
CONTEXT_FIELDS = {"query", "filters", "include_results", "max_characters", "recency_bias",
                  "template_uuid"}
EPOCH = datetime(2026, 11, 17, tzinfo=timezone.utc)


def _words(text: str) -> set[str]:
    return set(re.findall(r"[a-z0-9-]+", text.lower()))


def _iso(moment: datetime) -> str:
    return moment.strftime("%Y-%m-%dT%H:%M:%S.%fZ")


def _parse(value: str) -> datetime:
    return datetime.fromisoformat(value.replace("Z", "+00:00"))


class FakeZep:
    """The documented Zep v4 surface, kept in memory, processing one user's messages in order.

    Server time advances one second per request. Each message becomes one episode and one edge
    (its fact is the message text, valid from its reference time); every user also has one
    entity node whose summary grows with each session and is linked to every episode.
    """

    def __init__(
        self,
        *,
        polls_until_done: int = 1,
        honor_filters: bool = True,
        final_status: str = "succeeded",
        episodes_in_task: bool = True,
        return_results: bool = True,
    ) -> None:
        self.polls_until_done = polls_until_done
        self.honor_filters = honor_filters
        self.final_status = final_status
        self.episodes_in_task = episodes_in_task
        self.return_results = return_results
        self.clock = EPOCH
        self.users: dict[str, dict[str, Any]] = {}  # external user_id -> user
        self.graphs: dict[str, dict[str, Any]] = {}  # graph uuid -> {"edges", "episodes", "node"}
        self.threads: dict[str, str] = {}  # thread uuid -> graph uuid
        self.tasks: dict[str, dict[str, Any]] = {}
        self.calls: list[tuple[str, str, Any]] = []
        self.counter = 0

    def _id(self, prefix: str) -> str:
        self.counter += 1
        return f"{prefix}-{self.counter:04d}"

    def request(self, method: str, path: str, body: Any = None, *, allow_not_found: bool = False):
        self.calls.append((method, path, body))
        self.clock += timedelta(seconds=1)
        route = path.split("?")[0]
        if route == f"{API}/users/lookup":
            user = self.users.get(body["user_id"])
            if user is None:
                if allow_not_found:
                    return None
                raise RuntimeError("HTTP 404: not found")
            return user
        if method == "POST" and route == f"{API}/users":
            if body["user_id"] in self.users:
                raise RuntimeError("HTTP 409: conflict")
            uuid = self._id("user")
            graph = self._id("graph")
            self.graphs[graph] = {"edges": [], "episodes": [], "node": None}
            user = {"uuid": uuid, "graph_uuid": graph, "user_id": body["user_id"],
                    "time_zone": body["time_zone"]}
            self.users[body["user_id"]] = user
            return user
        if method == "DELETE" and route.startswith(f"{API}/users/"):
            return self._delete(route.rsplit("/", 1)[1])
        if method == "POST" and route == f"{API}/threads":
            graph = next(u["graph_uuid"] for u in self.users.values() if u["uuid"] == body["user_uuid"])
            uuid = self._id("thread")
            self.threads[uuid] = graph
            return {"uuid": uuid, "user_uuid": body["user_uuid"], "graph_uuid": graph}
        if method == "POST" and route.endswith("/messages"):
            return self._add(route.split("/")[4], body)
        if method == "GET" and route.startswith(f"{API}/tasks/"):
            return self._task(route.rsplit("/", 1)[1])
        if method == "POST" and route.endswith("/context"):
            return self._context(route.split("/")[4], body)
        if method == "POST" and "/search/" in route:
            graph = self.graphs.get(route.split("/")[4], {"edges": [], "episodes": []})
            kind = route.rsplit("/", 1)[1]
            return {"items": graph[kind][:1]}
        raise AssertionError(f"unexpected call {method} {path}")

    def _delete(self, user_uuid: str) -> dict[str, Any]:
        external = next(key for key, user in self.users.items() if user["uuid"] == user_uuid)
        task = self._new_task("user.delete", {"delete": external})
        return {"task": task}

    def _new_task(self, kind: str, payload: dict[str, Any]) -> dict[str, Any]:
        uuid = self._id("task")
        self.tasks[uuid] = {"uuid": uuid, "type": kind, "status": "pending",
                            "created_at": _iso(self.clock), "polls": self.polls_until_done,
                            **payload}
        return {"uuid": uuid, "status": "pending", "created_at": _iso(self.clock)}

    def _add(self, thread: str, body: dict[str, Any]) -> dict[str, Any]:
        messages = []
        for message in body["messages"]:
            assert set(message) <= {"role", "content", "metadata", "reference_time", "name"}
            assert len(message["metadata"]) <= 10
            messages.append({**message, "uuid": self._id("msg"), "episode": self._id("ep")})
        task = self._new_task("messages.add", {"graph": self.threads[thread], "messages": messages})
        return {"messages": [{"uuid": m["uuid"], "content": m["content"]} for m in messages],
                "task": task}

    def _task(self, uuid: str) -> dict[str, Any]:
        task = self.tasks[uuid]
        if task["status"] in {"pending", "processing"}:
            task.setdefault("started_at", _iso(self.clock))
            task["status"] = "processing"
            task["polls"] -= 1
            if task["polls"] <= 0:
                self._finish(task)
        answer = {key: task[key] for key in ("uuid", "type", "status", "created_at")}
        for key in ("started_at", "completed_at", "error", "result"):
            if key in task:
                answer[key] = task[key]
        return answer

    def _finish(self, task: dict[str, Any]) -> None:
        if "delete" in task:
            user = self.users.pop(task["delete"])
            self.graphs.pop(user["graph_uuid"], None)
        else:
            graph = self.graphs[task["graph"]]
            for message in task["messages"]:
                self.clock += timedelta(seconds=1)
                graph["episodes"].append({"uuid": message["episode"], "content": message["content"]})
                graph["edges"].append({
                    "uuid": self._id("edge"),
                    "fact": message["content"],
                    "created_at": _iso(self.clock),
                    "valid_at": message["reference_time"],
                    "episodes": [message["episode"]],
                })
                node = graph["node"] or {"uuid": self._id("node"), "name": "user",
                                         "summary": "", "episodes": [],
                                         "created_at": _iso(self.clock)}
                node["summary"] = (node["summary"] + " " + message["content"]).strip()
                node["episodes"].append(message["episode"])
                graph["node"] = node
            if self.episodes_in_task:
                task["result"] = {"episodes": [{"episode_uuid": m["episode"]}
                                               for m in task["messages"]]}
        task["status"] = self.final_status
        if self.final_status != "succeeded":
            task["error"] = {"code": "extraction", "message": "one message was not processed"}
        task["completed_at"] = _iso(self.clock + timedelta(seconds=1))

    def _context(self, graph_uuid: str, body: dict[str, Any]) -> dict[str, Any]:
        assert set(body) <= CONTEXT_FIELDS, body
        graph = self.graphs[graph_uuid]
        groups = body.get("filters", {}).get("date_filters", {}).get("any_of", [])
        query = _words(body["query"])
        edges = [
            edge for edge in graph["edges"]
            if query & _words(edge["fact"])
            and (not self.honor_filters or not groups or any(_matches(edge, g["all_of"]) for g in groups))
        ]
        nodes = [graph["node"]] if graph["node"] else []
        lines = ["FACTS:"] + [f"- {edge['fact']}" for edge in edges]
        lines += ["ENTITIES:"] + [f"- {node['name']}: {node['summary']}" for node in nodes]
        context = "\n".join(lines)[: body["max_characters"]]
        answer: dict[str, Any] = {"context": context, "truncated": False}
        if self.return_results and body.get("include_results"):
            answer["results"] = {"edges": edges, "nodes": nodes, "observations": [],
                                 "thread_summaries": [], "episodes": []}
        return answer

    def unfinished(self) -> int:
        return sum(task["status"] in {"pending", "processing"} for task in self.tasks.values())


def _matches(edge: dict[str, Any], conditions: list[dict[str, Any]]) -> bool:
    for condition in conditions:
        value = edge.get(condition["field"])
        operator = condition["operator"]
        if operator == "is_null":
            ok = value is None
        elif value is None:
            ok = False
        else:
            left, right = _parse(value), _parse(condition["value"])
            ok = {"lt": left < right, "lte": left <= right, "gt": left > right,
                  "gte": left >= right}[operator]
        if not ok:
            return False
    return True


class Clock:
    def __init__(self) -> None:
        self.now = 0.0

    def sleep(self, seconds: float) -> None:
        self.now += max(seconds, 1.0)

    def monotonic(self) -> float:
        return self.now


def _adapter(server: FakeZep, **settings: Any) -> ZepNaturalAdapter:
    clock = Clock()
    return ZepNaturalAdapter(
        settings=ZepNaturalSettings(poll_seconds=0, **settings),
        transport=server,
        sleep=clock.sleep,
        monotonic=clock.monotonic,
    )


def _event(session: str, time: int, content: str, role: str = "user", turn: int = 1) -> Event:
    return Event(session, turn, role, content, event_time=time, report_time=time,
                 event_id=f"e{time}-{turn}")


def _texts(result) -> list[str]:
    return [item.artifact.content for item in result.items]


def _contexts(server: FakeZep) -> list[dict[str, Any]]:
    return [body for _, path, body in server.calls if path.endswith("/context")]


BUDGET = RetrievalBudget(8, max_context_tokens=400)


def _two_sessions(server: FakeZep, **settings: Any) -> ZepNaturalAdapter:
    adapter = _adapter(server, **settings)
    adapter.reset("world")
    adapter.observe(_event("s1", 1, "The vault code is ORCHID-11."), 1)
    adapter.close_session("s1", 2)
    adapter.retrieve("vault code", BUDGET, 2)
    adapter.observe(_event("s2", 6, "The vault code is now MAPLE-22."), 6)
    adapter.close_session("s2", 7)
    return adapter


# ── construction and settings ────────────────────────────────────────────────


def test_from_env_requires_a_key_and_reads_one_settings_object(monkeypatch) -> None:
    monkeypatch.delenv("ZEP_API_KEY", raising=False)
    with pytest.raises(RuntimeError, match="ZEP_API_KEY"):
        build_natural_vendor_adapter("zep-natural")
    monkeypatch.setenv("ZEP_API_KEY", "z-test")
    monkeypatch.setenv("COGMEMBENCH_ZEP_NATURAL", json.dumps({"recency_bias": "mild"}))
    adapter = build_natural_vendor_adapter("zep-natural")
    assert isinstance(adapter, ZepNaturalAdapter)
    assert adapter.settings.recency_bias == "mild"
    assert adapter.http.headers["Authorization"] == "Api-Key z-test"
    assert adapter.http.base_url == "https://api.getzep.com"
    with pytest.raises(ValueError):
        ZepNaturalSettings(recency_bias="extreme")
    with pytest.raises(ValueError, match="filters"):
        ZepNaturalSettings(context_extra={"filters": {}})
    with pytest.raises(ValueError, match="https"):
        ZepNaturalAdapter("http://api.getzep.com", api_key="k")


def test_the_key_never_appears_in_the_manifest_or_the_usage_report(monkeypatch) -> None:
    secret = "z-SECRET-0123456789"
    monkeypatch.setenv("ZEP_API_KEY", secret)
    adapter = ZepNaturalAdapter.from_env()
    adapter.http = FakeZep()
    adapter.reset("world")
    text = json.dumps(asdict(adapter.capability_manifest()), default=str)
    text += json.dumps(asdict(adapter.usage_report()), default=str)
    assert secret not in text


# ── isolation ────────────────────────────────────────────────────────────────


def test_reset_deletes_recreates_and_verifies_the_user() -> None:
    server = FakeZep(polls_until_done=2)
    adapter = _adapter(server)
    adapter.reset("world")
    adapter.observe(_event("s1", 1, "The vault code is ORCHID-11."), 1)
    adapter.retrieve("vault code", BUDGET, 2)
    external = adapter.usage_report().metadata["zep_user_id"]
    first_uuid = server.users[external]["uuid"]
    assert re.fullmatch(r"sessions-[0-9a-f]{32}", external)

    adapter.reset("world")

    assert server.users[external]["uuid"] != first_uuid
    deletes = [path for method, path, _ in server.calls if method == "DELETE"]
    assert deletes == [f"{API}/users/{first_uuid}"]
    assert adapter.retrieve("vault code", BUDGET, 2).items == ()


def test_a_graph_that_is_not_empty_after_reset_raises() -> None:
    class Leaky(FakeZep):
        def request(self, method, path, body=None, *, allow_not_found=False):
            if "/search/" in path:
                self.calls.append((method, path, body))
                return {"items": [{"uuid": "left-behind"}]}
            return super().request(method, path, body, allow_not_found=allow_not_found)

    with pytest.raises(IsolationError, match="still has graph content"):
        _adapter(Leaky(), reset_timeout_seconds=5).reset("world")


# ── write path ───────────────────────────────────────────────────────────────


def test_each_session_part_is_one_thread_of_dated_messages_in_batches() -> None:
    server = FakeZep()
    adapter = _adapter(server, message_batch=2)
    adapter.reset("world")
    for turn in range(1, 4):
        adapter.observe(_event("s1", 3, f"message {turn}", turn=turn), 3)
    adapter.close_session("s1", 4)

    threads = [body for method, path, body in server.calls if path == f"{API}/threads"]
    adds = [body for _, path, body in server.calls if path.endswith("/messages")]
    assert len(threads) == 1 and [len(add["messages"]) for add in adds] == [2, 1]
    first = adds[0]["messages"][0]
    assert first["role"] == "user" and first["reference_time"] == "2030-01-04T00:00:00Z"
    assert first["metadata"] == {"session_date": "2030-01-04",
                                 "session_timestamp": 1893715200,
                                 "session_part": "s1#p1"}
    assert server.unfinished() == 2  # lazy: not awaited until the next read


def test_a_read_waits_for_tasks_and_records_timing() -> None:
    server = FakeZep(polls_until_done=3)
    adapter = _adapter(server)
    adapter.reset("world")
    adapter.observe(_event("s1", 1, "The vault code is ORCHID-11."), 1)

    texts = _texts(adapter.retrieve("vault code", BUDGET, 2))

    assert server.unfinished() == 0
    assert "- The vault code is ORCHID-11." in texts
    usage = adapter.usage_report().metadata
    assert usage["threads"] == 1 and usage["tasks_partial"] == 0
    timing = usage["capture_timing"]
    assert timing["measured"] == 1 and timing["server_reported_seconds"]["observations"] == 1


def test_partial_tasks_are_counted_and_failed_tasks_stop_the_trial() -> None:
    adapter = _adapter(FakeZep(final_status="partial"))
    adapter.reset("world")
    adapter.observe(_event("s1", 1, "The vault code is ORCHID-11."), 1)
    adapter.retrieve("vault code", BUDGET, 2)
    usage = adapter.usage_report().metadata
    assert usage["tasks_partial"] == 1 and "not processed" in usage["partial_task_errors"][0]

    adapter = _adapter(FakeZep(final_status="failed"))
    adapter.reset("world")
    adapter.observe(_event("s1", 1, "bad"), 1)
    with pytest.raises(SubstrateError, match="failed to process"):
        adapter.retrieve("bad", BUDGET, 2)

    adapter = _adapter(FakeZep(polls_until_done=10_000), processing_timeout_seconds=20)
    adapter.reset("world")
    adapter.observe(_event("s1", 1, "slow"), 1)
    with pytest.raises(SubstrateError, match="not ready within 20s"):
        adapter.retrieve("slow", BUDGET, 2)


# ── read path ────────────────────────────────────────────────────────────────


def test_a_current_read_sends_the_documented_context_request_and_uses_the_block() -> None:
    adapter = _two_sessions(FakeZep())
    adapter_texts = _texts(adapter.retrieve("vault code", RetrievalBudget(8, max_context_tokens=300), 8))
    body = _contexts(adapter.http)[-1]

    assert body["query"] == "vault code" and body["include_results"] is True
    assert body["max_characters"] == 1200
    assert "filters" not in body and "recency_bias" not in body
    assert adapter_texts[0] == "FACTS:"
    assert "- The vault code is now MAPLE-22." in adapter_texts
    assert adapter.usage_report().metadata["rerendered_reads"] == 0


def test_a_valid_time_is_sent_as_four_date_filter_groups() -> None:
    adapter = _two_sessions(FakeZep())
    adapter.retrieve("vault code", BUDGET, 8, valid_at=3)
    groups = _contexts(adapter.http)[-1]["filters"]["date_filters"]["any_of"]
    assert len(groups) == 4
    assert {"field": "valid_at", "operator": "lte", "value": "2030-01-04T00:00:00Z"} in groups[0]["all_of"]
    assert {"field": "invalid_at", "operator": "is_null"} in groups[3]["all_of"]

    off = _two_sessions(FakeZep(), send_valid_time=False)
    off.retrieve("vault code", BUDGET, 8, valid_at=3)
    assert "filters" not in _contexts(off.http)[-1]


@pytest.mark.parametrize("honor", [True, False])
def test_an_earlier_as_of_read_is_fenced_and_checked_again(honor: bool) -> None:
    server = FakeZep(honor_filters=honor)
    adapter = _two_sessions(server)
    adapter.retrieve("vault code", BUDGET, 8)

    earlier = _texts(adapter.retrieve("vault code", BUDGET, 9, known_at=3))

    body = _contexts(server)[-1]
    (fence,) = body["filters"]["date_filters"]["any_of"][0]["all_of"]
    later_task = next(t for t in server.tasks.values() if t.get("messages")
                      and "MAPLE" in t["messages"][0]["content"])
    assert fence == {"field": "created_at", "operator": "lt",
                     "value": later_task["started_at"]}
    # The fact from the first session is kept, the later one and the user summary (which
    # the later session rewrote) are not.
    assert earlier == ["The vault code is ORCHID-11. (valid from 2030-01-02)"]
    usage = adapter.usage_report().metadata
    assert usage["rerendered_reads"] == 1
    assert usage["results_dropped"].get("linked_to_later_session") == 1
    assert usage["results_dropped"].get("created_after_fence", 0) == (0 if honor else 1)
    assert usage["episode_mapping_unverified"] is False


def test_an_end_date_set_by_a_later_session_is_not_shown() -> None:
    class Expiring(FakeZep):
        def _finish(self, task):
            super()._finish(task)
            messages = task.get("messages") or []
            if messages and "MAPLE" in messages[0]["content"]:
                first = self.graphs[task["graph"]]["edges"][0]
                first["invalid_at"] = messages[0]["reference_time"]

    adapter = _two_sessions(Expiring())
    current = _texts(adapter.retrieve("vault code", BUDGET, 8))
    earlier = _texts(adapter.retrieve("vault code", BUDGET, 9, known_at=3))
    assert "- The vault code is ORCHID-11." in current
    assert earlier == ["The vault code is ORCHID-11. (valid from 2030-01-02)"]


def test_without_results_an_earlier_read_shows_nothing() -> None:
    adapter = _two_sessions(FakeZep(return_results=False))
    assert adapter.retrieve("vault code", BUDGET, 9, known_at=3).items == ()
    assert adapter.usage_report().metadata["results_dropped"] == {"unchecked_context": 1}


def test_reads_stay_inside_the_item_and_token_budget() -> None:
    adapter = _adapter(FakeZep())
    adapter.reset("world")
    for day in range(1, 7):
        adapter.observe(_event(f"s{day}", day, f"vault note {day}: " + "detail " * 30), day)
        adapter.close_session(f"s{day}", day)

    few = adapter.retrieve("vault note", RetrievalBudget(3, max_context_tokens=4000), 9)
    assert len(few.items) == 3 and few.truncated
    tight = adapter.retrieve("vault note", RetrievalBudget(10, max_context_tokens=50), 9)
    assert sum(count_tokens(text) for text in _texts(tight)) <= 50


# ── contract, runner and CLI ─────────────────────────────────────────────────


def test_canonical_writes_and_instrumentation_are_declared_absent() -> None:
    adapter = _adapter(FakeZep())
    adapter.reset("world")
    manifest = adapter.capability_manifest()

    assert manifest.adapter_name == "zep-natural"
    assert manifest.automatic_capture and manifest.asynchronous_ingestion
    assert not (manifest.agent_directed_capture or manifest.oracle_capture or manifest.snapshot)
    assert unsupported_capability("automatic-passive", manifest) is None
    assert "agent_directed_capture" in unsupported_capability("agent-directed-active", manifest)
    notes = " ".join(manifest.notes)
    assert "valid_at is sent" in notes and "no live call has been made" in notes
    for call in (
        lambda: adapter.commit(None, 1),
        lambda: adapter.revise("a", None, 1),
        lambda: adapter.link("a", None, "b", 1),
        adapter.snapshot,
        lambda: adapter.export_audit("decision"),
    ):
        with pytest.raises(UnsupportedCapabilityError):
            call()


@pytest.mark.parametrize("episodes_in_task", [True, False])
def test_the_capture_only_contract_passes_on_the_fake(episodes_in_task: bool) -> None:
    audit = audit_adapter_portability(
        _adapter(FakeZep(polls_until_done=2, episodes_in_task=episodes_in_task))
    )
    assert audit["passed"], audit
    assert audit["contract"]["contract"] == "capture-only"
    assert audit["coverage"]["automatic_capture"] == "present_correct"


def test_an_automatic_passive_trial_runs_end_to_end(tmp_path: Path) -> None:
    scenario = generate_bitemporal_belief_revision(42, variants=1)[0]
    server = FakeZep()
    trial = CognitiveAgentTrialExecutor(
        DeterministicProvider(),
        COGNITIVE_V2_CONDITIONS["automatic-passive"],
        EventLog(tmp_path / "trace.jsonl"),
        adapter=_adapter(server),
        observation_turns="silent",
    ).run(scenario)
    evaluation = evaluate_outcome_v2(trial, scenario)

    assert trial["snapshot"] is None
    assert 0.0 <= evaluation["metrics"]["answer_accuracy"] <= 1.0
    for checkpoint, retrieval in trial["retrievals"].items():
        assert retrieval["context_tokens"] <= retrieval["budget_tokens"], checkpoint
    (graph,) = server.graphs.values()
    stored = "\n".join(episode["content"] for episode in graph["episodes"])
    assert all(event.content in stored for event in scenario.public.events)
    assert server.unfinished() == 0


def test_the_runner_reports_unsupported_treatments_as_absent(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setenv("ZEP_API_KEY", "z-SECRET-do-not-record")
    server = FakeZep()
    monkeypatch.setattr(
        ZepNaturalAdapter, "from_env", classmethod(lambda cls, base_url=None: _adapter(server))
    )
    scenario_path = tmp_path / "suite.jsonl"
    save_jsonl(scenario_path, [generate_bitemporal_belief_revision(42, variants=1)[0]])
    runner = CognitiveV2Runner(
        adapter="zep-natural",
        operating_mode="natural",
        run_id="zep",
        results_root=tmp_path / "results",
        capture_repository_state=False,
    )

    manifest = runner.run(scenario_path)

    rows = {
        row["condition"]: row
        for row in map(json.loads, runner.evaluated_path.read_text().splitlines())
    }
    assert manifest["portability_audit"]["passed"]
    assert rows["automatic-passive"]["valid"]
    assert rows["automatic-passive"]["backend"] == "zep-natural"
    for condition in ("agent-directed-active", "oracle-passive"):
        assert rows[condition]["capability_absent"] is True
    for path in (tmp_path / "results").rglob("*"):
        if path.is_file():
            assert "z-SECRET-do-not-record" not in path.read_text(), path


def test_cli_validation_needs_live(monkeypatch, capsys) -> None:
    parser = build_parser()
    args = parser.parse_args(["validate-adapter-v2", "--adapter", "zep-natural"])
    monkeypatch.setenv("ZEP_API_KEY", "z_test_key")
    with pytest.raises(SystemExit, match="--live"):
        cmd_validate_adapter_v2(args)
    monkeypatch.setattr(
        ZepNaturalAdapter, "from_env", classmethod(lambda cls, base_url=None: _adapter(FakeZep()))
    )
    live = parser.parse_args(["validate-adapter-v2", "--adapter", "zep-natural", "--live",
                              "--portability-audit"])
    assert cmd_validate_adapter_v2(live) == 0
    assert "z_test_key" not in capsys.readouterr().out
