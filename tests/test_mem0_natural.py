"""mem0-natural against a fake Mem0 Platform transport. No test makes a network call."""

from __future__ import annotations

import json
import re
import urllib.error
from dataclasses import asdict
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import pytest

from cogmembench.agents import CognitiveAgentTrialExecutor
from cogmembench.cli import build_parser, cmd_validate_adapter_v2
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
    Mem0NaturalAdapter,
    Mem0NaturalSettings,
    RetrievalBudget,
    SubstrateError,
    UnsupportedCapabilityError,
)
from cogmembench.substrate.natural_vendors import (
    NATURAL_VENDOR_ADAPTERS,
    build_natural_vendor_adapter,
)
from cogmembench.telemetry import EventLog
from cogmembench.telemetry.tokens import count_tokens
from cogmembench.validation import audit_adapter_portability

ADD_FIELDS = {"messages", "user_id", "metadata", "infer", "observation_date", "timestamp"}
SEARCH_FIELDS = {"query", "filters", "top_k", "threshold", "reference_date", "rerank"}


def _words(text: str) -> set[str]:
    return set(re.findall(r"[a-z0-9-]+", text.lower()))


class FakeMem0:
    """The documented Mem0 Platform surface, kept in memory.

    An add answers PENDING; its memories become searchable when a poll of its event reports
    SUCCEEDED, after ``polls_until_done`` polls. Each message becomes one memory.
    """

    def __init__(
        self,
        *,
        polls_until_done: int = 1,
        honor_date_filter: bool = True,
        keep_metadata: bool = True,
        keep_created_at: bool = True,
        event_ids_in_results: bool = True,
    ) -> None:
        self.polls_until_done = polls_until_done
        self.honor_date_filter = honor_date_filter
        self.keep_metadata = keep_metadata
        self.keep_created_at = keep_created_at
        self.event_ids_in_results = event_ids_in_results
        self.users: dict[str, dict[str, dict[str, Any]]] = {}
        self.events: dict[str, dict[str, Any]] = {}
        self.calls: list[tuple[str, str, Any]] = []
        self.counter = 0

    def request(self, method: str, path: str, body: Any = None, *, allow_not_found: bool = False):
        self.calls.append((method, path, body))
        if method == "POST" and path == "/v3/memories/add/":
            return self._add(body)
        if method == "GET" and path.startswith("/v1/event/"):
            return self._event(path.split("/")[3])
        if method == "POST" and path == "/v3/memories/search/":
            return self._search(body)
        if method == "POST" and path == "/v3/memories/":
            user = _user_of(body["filters"])
            rows = list(self.users.get(user, {}).values())
            return {"count": len(rows), "next": None, "results": rows[:1]}
        if method == "DELETE" and path.startswith("/v1/memories/?user_id="):
            return self._delete(path.split("=", 1)[1])
        raise AssertionError(f"unexpected call {method} {path}")

    def _next_id(self, prefix: str) -> str:
        self.counter += 1
        return f"{prefix}-{self.counter}"

    def _add(self, body: dict[str, Any]) -> dict[str, Any]:
        assert set(body) <= ADD_FIELDS | {"enable_graph"}, body
        created = datetime.fromtimestamp(body["timestamp"], tz=timezone.utc).isoformat()
        rows = []
        for message in body["messages"]:
            row: dict[str, Any] = {"id": self._next_id("mem"), "memory": message["content"]}
            if self.keep_metadata:
                row["metadata"] = dict(body["metadata"])
            if self.keep_created_at:
                row["created_at"] = created
            rows.append(row)
        event_id = self._next_id("event")
        self.events[event_id] = {
            "user": body["user_id"],
            "rows": rows,
            "polls": self.polls_until_done,
            "kind": "add",
        }
        return {"event_id": event_id, "status": "PENDING", "message": "queued"}

    def _event(self, event_id: str) -> dict[str, Any]:
        event = self.events[event_id]
        event["polls"] -= 1
        if event["polls"] > 0:
            return {"id": event_id, "status": "RUNNING"}
        if event["kind"] == "add" and not event.get("applied"):
            store = self.users.setdefault(event["user"], {})
            for row in event["rows"]:
                store[row["id"]] = row
            event["applied"] = True
        results = [
            {"id": row["id"], "event": "ADD", "data": {"memory": row["memory"]}}
            if self.event_ids_in_results
            else {"memory": row["memory"]}
            for row in event.get("rows", [])
        ]
        return {"id": event_id, "status": "SUCCEEDED", "results": results, "latency": 1500}

    def _delete(self, user: str) -> dict[str, Any]:
        self.users.pop(user, None)
        event_id = self._next_id("event")
        self.events[event_id] = {"user": user, "polls": 1, "kind": "delete"}
        return {"message": "deletion started", "event_id": event_id}

    def _search(self, body: dict[str, Any]) -> dict[str, Any]:
        assert set(body) <= SEARCH_FIELDS, body
        user = _user_of(body["filters"])
        limit = _created_limit(body["filters"]) if self.honor_date_filter else None
        query = _words(body["query"])
        scored = []
        for row in self.users.get(user, {}).values():
            if limit and row.get("created_at", "")[:10] > limit:
                continue
            overlap = len(query & _words(row["memory"]))
            if overlap or body.get("threshold") == 0:
                scored.append((overlap, row))
        scored.sort(key=lambda pair: -pair[0])
        return {
            "results": [
                {**row, "score": round(0.1 * overlap, 3)}
                for overlap, row in scored[: body.get("top_k", 10)]
            ]
        }

    def pending(self) -> int:
        return sum(1 for event in self.events.values() if event["polls"] > 0)


def _user_of(filters: dict[str, Any]) -> str:
    return next(cond["user_id"] for cond in filters["AND"] if "user_id" in cond)


def _created_limit(filters: dict[str, Any]) -> str | None:
    for cond in filters["AND"]:
        if "created_at" in cond:
            return cond["created_at"]["lte"]
    return None


class Clock:
    def __init__(self) -> None:
        self.now = 0.0
        self.sleeps: list[float] = []

    def sleep(self, seconds: float) -> None:
        self.sleeps.append(seconds)
        self.now += max(seconds, 1.0)

    def monotonic(self) -> float:
        return self.now


def _adapter(server: FakeMem0, clock: Clock | None = None, **settings: Any) -> Mem0NaturalAdapter:
    clock = clock or Clock()
    return Mem0NaturalAdapter(
        settings=Mem0NaturalSettings(poll_seconds=0, **settings),
        transport=server,
        sleep=clock.sleep,
        monotonic=clock.monotonic,
    )


def _event(session: str, time: int, content: str, role: str = "user") -> Event:
    return Event(session, 1, role, content, event_time=time, report_time=time, event_id=f"e{time}")


def _texts(result) -> list[str]:
    return [item.artifact.content for item in result.items]


def _searches(server: FakeMem0) -> list[dict[str, Any]]:
    return [
        body
        for method, path, body in server.calls
        if path == "/v3/memories/search/" and body.get("threshold") != 0
    ]


BUDGET = RetrievalBudget(8, max_context_tokens=400)


# ── construction and settings ────────────────────────────────────────────────


def test_from_env_requires_a_key_and_reads_one_settings_object(monkeypatch) -> None:
    monkeypatch.delenv("MEM0_API_KEY", raising=False)
    with pytest.raises(RuntimeError, match="MEM0_API_KEY"):
        Mem0NaturalAdapter.from_env()
    with pytest.raises(RuntimeError, match="MEM0_API_KEY"):
        build_natural_vendor_adapter("mem0-natural")
    monkeypatch.setenv("MEM0_API_KEY", "m0-test")
    monkeypatch.setenv("COGMEMBENCH_MEM0_NATURAL", json.dumps({"search_limit": 5}))
    adapter = build_natural_vendor_adapter("mem0-natural")
    assert isinstance(adapter, Mem0NaturalAdapter)
    assert adapter.settings.search_limit == 5
    assert adapter.http.base_url == "https://api.mem0.ai"
    assert adapter.http.headers["Authorization"] == "Token m0-test"
    monkeypatch.setenv("COGMEMBENCH_MEM0_NATURAL", json.dumps({"surprise": 1}))
    with pytest.raises(ValueError, match="surprise"):
        Mem0NaturalAdapter.from_env()
    assert NATURAL_VENDOR_ADAPTERS == ("mem0-natural", "zep-natural")


def test_settings_cannot_replace_the_fields_the_adapter_controls() -> None:
    with pytest.raises(ValueError, match="filters"):
        Mem0NaturalSettings(search_extra={"filters": {}})
    with pytest.raises(ValueError, match="user_id"):
        Mem0NaturalSettings(add_extra={"user_id": "someone"})
    with pytest.raises(ValueError):
        Mem0NaturalSettings(search_limit=0)
    with pytest.raises(ValueError):
        Mem0NaturalSettings(user_prefix="bad prefix")
    Mem0NaturalSettings(add_extra={"enable_graph": True})


def test_the_key_is_only_sent_over_https_or_to_a_loopback_address() -> None:
    with pytest.raises(ValueError, match="https"):
        Mem0NaturalAdapter("http://api.mem0.ai", api_key="k")
    Mem0NaturalAdapter("http://127.0.0.1:9000", api_key="k")


def test_the_key_never_appears_in_the_manifest_or_the_usage_report(monkeypatch) -> None:
    secret = "m0-SECRET-0123456789"
    monkeypatch.setenv("MEM0_API_KEY", secret)
    adapter = Mem0NaturalAdapter.from_env()
    adapter.http = FakeMem0()
    adapter.reset("world")
    text = json.dumps(asdict(adapter.capability_manifest()), default=str)
    text += json.dumps(asdict(adapter.usage_report()), default=str)
    assert secret not in text


def test_use_before_reset_is_refused() -> None:
    adapter = _adapter(FakeMem0())
    with pytest.raises(IsolationError):
        adapter.observe(_event("s1", 1, "hello"), 1)
    with pytest.raises(IsolationError):
        adapter.retrieve("q", BUDGET, 1)


# ── isolation ────────────────────────────────────────────────────────────────


def test_each_namespace_gets_its_own_neutral_user_and_reset_empties_only_it() -> None:
    server = FakeMem0()
    first, second = _adapter(server), _adapter(server)
    first.reset("world-a")
    second.reset("world-b")
    first.observe(_event("s1", 1, "The vault code is ORCHID-11."), 1)
    first.close_session("s1", 2)
    second.observe(_event("s1", 1, "The vault code is MAPLE-22."), 1)
    second.close_session("s1", 2)

    assert "ORCHID-11" in " ".join(_texts(first.retrieve("vault code", BUDGET, 3)))
    assert "MAPLE" not in " ".join(_texts(first.retrieve("vault code", BUDGET, 3)))
    user_a = first.usage_report().metadata["mem0_user_id"]
    user_b = second.usage_report().metadata["mem0_user_id"]
    assert user_a != user_b and re.fullmatch(r"sessions-[0-9a-f]{32}", user_a)
    assert "world" not in user_a

    first.reset("world-a")
    assert server.users.get(user_a, {}) == {}
    assert len(server.users[user_b]) == 1
    assert first.retrieve("vault code", BUDGET, 3).items == ()


def test_a_reset_that_leaves_memories_behind_raises() -> None:
    class LeakyDelete(FakeMem0):
        def _delete(self, user):
            event_id = self._next_id("event")
            self.events[event_id] = {"user": user, "polls": 1, "kind": "delete"}
            return {"message": "deletion started", "event_id": event_id}

    server = LeakyDelete()
    adapter = _adapter(server, reset_timeout_seconds=5)
    adapter.reset("world")
    adapter.observe(_event("s1", 1, "left behind"), 1)
    adapter.close_session("s1", 2)
    adapter.retrieve("left behind", BUDGET, 3)
    with pytest.raises(IsolationError, match="still holds memories"):
        adapter.reset("world")


def test_a_failed_delete_event_raises() -> None:
    class FailingDelete(FakeMem0):
        def _event(self, event_id):
            if self.events[event_id]["kind"] == "delete":
                return {"status": "FAILED", "error": "nope"}
            return super()._event(event_id)

    with pytest.raises(IsolationError, match="nope"):
        _adapter(FailingDelete()).reset("world")


# ── write path ───────────────────────────────────────────────────────────────


def test_a_closed_session_is_one_dated_add_with_the_documented_fields() -> None:
    server = FakeMem0()
    adapter = _adapter(server)
    adapter.reset("world")
    adapter.observe(_event("s1", 3, "We moved the launch to Friday."), 3)
    adapter.observe(_event("s1", 3, "Noted.", role="assistant"), 3)
    adapter.close_session("s1", 4)

    (add,) = [body for _, path, body in server.calls if path == "/v3/memories/add/"]
    assert add["messages"] == [
        {"role": "user", "content": "We moved the launch to Friday."},
        {"role": "assistant", "content": "Noted."},
    ]
    assert add["observation_date"] == "2030-01-04"
    assert add["timestamp"] == int(datetime(2030, 1, 4, tzinfo=timezone.utc).timestamp())
    assert add["metadata"] == {
        "session_date": "2030-01-04",
        "session_timestamp": add["timestamp"],
        "session_part": "s1#p1",
    }
    assert add["infer"] is True and add["user_id"].startswith("sessions-")


def test_a_read_waits_for_pending_add_events() -> None:
    server = FakeMem0(polls_until_done=3)
    adapter = _adapter(server)
    adapter.reset("world")
    adapter.observe(_event("s1", 1, "The vault code is ORCHID-11."), 1)

    result = adapter.retrieve("vault code", BUDGET, 2)

    assert server.pending() == 0
    assert _texts(result) == ["[2030-01-02] The vault code is ORCHID-11."]
    usage = adapter.usage_report().metadata
    assert usage["events_polled"] == 3
    assert usage["memory_events"]["ADD"] == 1
    timing = usage["capture_timing"]
    assert timing["submitted"] == 1 and timing["measured"] == 1 and timing["censored"] == 0
    assert timing["server_reported_seconds"]["observations"] == 1
    assert timing["server_values"] == [1.5]


def test_processing_that_never_finishes_or_fails_stops_the_trial() -> None:
    adapter = _adapter(FakeMem0(polls_until_done=10_000), processing_timeout_seconds=30)
    adapter.reset("world")
    adapter.observe(_event("s1", 1, "slow"), 1)
    with pytest.raises(SubstrateError, match="not ready within 30s"):
        adapter.retrieve("slow", BUDGET, 2)

    class Failing(FakeMem0):
        def _event(self, event_id):
            if self.events[event_id]["kind"] == "add":
                return {"status": "FAILED", "error": "extraction failed"}
            return super()._event(event_id)

    adapter = _adapter(Failing())
    adapter.reset("world")
    adapter.observe(_event("s1", 1, "bad"), 1)
    with pytest.raises(SubstrateError, match="extraction failed"):
        adapter.retrieve("bad", BUDGET, 2)


def test_a_rate_limited_request_is_repeated() -> None:
    class Limited(FakeMem0):
        limited = 2

        def request(self, method, path, body=None, *, allow_not_found=False):
            if path == "/v3/memories/search/" and body.get("threshold") != 0 and self.limited:
                self.limited -= 1
                raise RuntimeError("HTTP 429: too many requests")
            return super().request(method, path, body, allow_not_found=allow_not_found)

    adapter = _adapter(Limited())
    adapter.reset("world")
    adapter.observe(_event("s1", 1, "The vault code is ORCHID-11."), 1)
    assert _texts(adapter.retrieve("vault code", BUDGET, 2))


def test_a_stalled_add_is_not_resent_when_the_service_already_lists_it() -> None:
    class Stalling(FakeMem0):
        stalled = False

        def _add(self, body):
            result = super()._add(body)
            if not self.stalled:
                self.stalled = True
                # Accepted and processed, but the answer never arrives.
                self._event(result["event_id"])
                raise urllib.error.URLError("timed out")
            return result

    server = Stalling()
    adapter = _adapter(server)
    adapter.reset("world")
    adapter.observe(_event("s1", 1, "The vault code is ORCHID-11."), 1)
    result = adapter.retrieve("vault code", BUDGET, 2)

    adds = [path for _, path, _ in server.calls if path == "/v3/memories/add/"]
    assert len(adds) == 1
    assert _texts(result) == ["[2030-01-02] The vault code is ORCHID-11."]
    usage = adapter.usage_report().metadata
    assert usage["stalled_requests_repeated"] == 1
    # The add was taken as accepted without its event: counted, and its updates unverified.
    assert usage["adds_assumed_accepted"] == 1
    assert usage["touch_map_unverified"] is True


def test_the_ingest_budget_stops_the_run() -> None:
    Mem0NaturalAdapter.ingest_tokens_submitted = 0
    try:
        adapter = _adapter(FakeMem0(), max_ingest_tokens=5)
        adapter.reset("world")
        adapter.observe(_event("s1", 1, "one two three four five six seven"), 1)
        adapter.close_session("s1", 2)
        adapter.observe(_event("s2", 3, "more"), 3)
        with pytest.raises(SubstrateError, match="budget"):
            adapter.close_session("s2", 4)
    finally:
        Mem0NaturalAdapter.ingest_tokens_submitted = 0


# ── read path ────────────────────────────────────────────────────────────────


def test_a_read_sends_the_documented_search_with_an_as_of_filter() -> None:
    server = FakeMem0()
    adapter = _adapter(server)
    adapter.reset("world")
    adapter.observe(_event("s1", 1, "The vault code is ORCHID-11."), 1)
    adapter.retrieve("vault code", BUDGET, 4, valid_at=2)

    (search,) = _searches(server)
    assert search["query"] == "vault code"
    assert search["top_k"] == 10
    assert search["reference_date"] == "2030-01-05"
    assert search["filters"]["AND"][1] == {"created_at": {"lte": "2030-01-05"}}
    assert "valid_at" not in json.dumps(search)


@pytest.mark.parametrize("honor", [True, False])
def test_an_earlier_as_of_read_excludes_later_sessions(honor: bool) -> None:
    server = FakeMem0(honor_date_filter=honor)
    adapter = _adapter(server)
    adapter.reset("world")
    adapter.observe(_event("s1", 1, "The vault code is ORCHID-11."), 1)
    adapter.close_session("s1", 2)
    adapter.observe(_event("s2", 6, "The vault code is now MAPLE-22."), 6)
    adapter.close_session("s2", 7)

    now = _texts(adapter.retrieve("vault code", BUDGET, 8))
    earlier = _texts(adapter.retrieve("vault code", BUDGET, 9, known_at=3))

    assert any("MAPLE-22" in text for text in now)
    assert earlier == ["[2030-01-02] The vault code is ORCHID-11."]
    dropped = adapter.usage_report().metadata["results_dropped"]
    assert bool(dropped) is (not honor)


def test_a_memory_a_later_session_updated_is_dropped_from_an_earlier_read() -> None:
    class Updating(FakeMem0):
        def _event(self, event_id):
            answer = super()._event(event_id)
            event = self.events[event_id]
            if event["kind"] == "add" and "MAPLE" in event["rows"][0]["memory"]:
                # Mem0 folds the new value into the first memory and reports an UPDATE.
                store = self.users[event["user"]]
                first = next(iter(store))
                store[first] = {**store[first], "memory": "The vault code changed to MAPLE-22."}
                del store[event["rows"][0]["id"]]
                answer["results"] = [{"id": first, "event": "UPDATE"}]
            return answer

    adapter = _adapter(Updating())
    adapter.reset("world")
    adapter.observe(_event("s1", 1, "The vault code is ORCHID-11."), 1)
    adapter.close_session("s1", 2)
    adapter.observe(_event("s2", 6, "The vault code is MAPLE-22."), 6)
    adapter.close_session("s2", 7)

    assert adapter.retrieve("vault code", BUDGET, 9, known_at=3).items == ()
    usage = adapter.usage_report().metadata
    assert usage["results_dropped"] == {"updated_by_later_session": 1}
    assert usage["memory_events"]["UPDATE"] == 1


def test_an_update_whose_results_carry_no_ids_hides_results_from_earlier_reads() -> None:
    class Updating(FakeMem0):
        def _event(self, event_id):
            answer = super()._event(event_id)
            event = self.events[event_id]
            if event["kind"] == "add" and "MAPLE" in event["rows"][0]["memory"]:
                store = self.users[event["user"]]
                first = next(iter(store))
                store[first] = {**store[first], "memory": "The vault code changed to MAPLE-22."}
                del store[event["rows"][0]["id"]]
                # The update is reported without a memory id.
                answer["results"] = [{"event": "UPDATE", "memory": "changed"}]
            return answer

    adapter = _adapter(Updating())
    adapter.reset("world")
    adapter.observe(_event("s1", 1, "The vault code is ORCHID-11."), 1)
    adapter.close_session("s1", 2)
    adapter.observe(_event("s2", 6, "The vault code is MAPLE-22."), 6)
    adapter.close_session("s2", 7)

    assert adapter.retrieve("vault code", BUDGET, 9, known_at=3).items == ()
    # A read after the update still shows it.
    assert _texts(adapter.retrieve("vault code", BUDGET, 9)) == [
        "[2030-01-02] The vault code changed to MAPLE-22."
    ]
    usage = adapter.usage_report().metadata
    assert usage["results_dropped"] == {"later_update_unverified": 1}
    assert usage["touch_map_unverified"] is True


def test_undated_results_are_dropped_and_an_unverified_touch_map_is_reported() -> None:
    server = FakeMem0(keep_metadata=False, keep_created_at=False, event_ids_in_results=False)
    adapter = _adapter(server)
    adapter.reset("world")
    adapter.observe(_event("s1", 1, "The vault code is ORCHID-11."), 1)

    assert adapter.retrieve("vault code", BUDGET, 2).items == ()
    usage = adapter.usage_report().metadata
    assert usage["results_dropped"] == {"undated": 1}
    assert usage["touch_map_unverified"] is True


def test_reads_stay_inside_the_item_and_token_budget() -> None:
    adapter = _adapter(FakeMem0())
    adapter.reset("world")
    for day in range(1, 7):
        adapter.observe(_event(f"s{day}", day, f"vault note {day}: " + "detail " * 40), day)
        adapter.close_session(f"s{day}", day)

    few = adapter.retrieve("vault note", RetrievalBudget(3, max_context_tokens=2000), 9)
    assert len(few.items) == 3 and few.truncated
    tight = adapter.retrieve("vault note", RetrievalBudget(10, max_context_tokens=60), 9)
    assert sum(count_tokens(text) for text in _texts(tight)) <= 60
    assert tight.truncated


# ── contract, runner and CLI ─────────────────────────────────────────────────


def test_canonical_writes_and_instrumentation_are_declared_absent() -> None:
    adapter = _adapter(FakeMem0())
    adapter.reset("world")
    manifest = adapter.capability_manifest()

    assert manifest.adapter_name == "mem0-natural"
    assert manifest.automatic_capture and manifest.asynchronous_ingestion
    assert not (manifest.agent_directed_capture or manifest.oracle_capture or manifest.snapshot)
    assert not (manifest.revision or manifest.relations or manifest.audit_export)
    assert manifest.usage_fidelity.value == "lower_bound"
    assert unsupported_capability("automatic-passive", manifest) is None
    assert "oracle_capture" in unsupported_capability("oracle-passive", manifest)
    notes = " ".join(manifest.notes)
    assert "valid_at is not sent" in notes and "no live call has been made" in notes
    for call in (
        lambda: adapter.commit(None, 1),
        lambda: adapter.revise("a", None, 1),
        lambda: adapter.link("a", None, "b", 1),
        adapter.snapshot,
        lambda: adapter.export_audit("decision"),
    ):
        with pytest.raises(UnsupportedCapabilityError):
            call()


def test_the_capture_only_contract_passes_on_the_fake() -> None:
    audit = audit_adapter_portability(_adapter(FakeMem0(polls_until_done=2)))

    assert audit["passed"], audit
    assert audit["contract"]["contract"] == "capture-only"
    assert audit["coverage"]["snapshot"] == "capability_absent"
    assert audit["coverage"]["automatic_capture"] == "present_correct"


@pytest.mark.parametrize(
    "generator", [generate_bitemporal_belief_revision, generate_recursive_investigation]
)
def test_an_automatic_passive_trial_runs_end_to_end(generator, tmp_path: Path) -> None:
    scenario = generator(42, variants=1)[0]
    server = FakeMem0()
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
    (memories,) = server.users.values()
    stored = "\n".join(row["memory"] for row in memories.values())
    assert all(event.content in stored for event in scenario.public.events)
    assert server.pending() == 0


def test_the_runner_reports_unsupported_treatments_as_absent(tmp_path: Path, monkeypatch) -> None:
    secret = "m0-SECRET-do-not-record"
    monkeypatch.setenv("MEM0_API_KEY", secret)
    server = FakeMem0()
    monkeypatch.setattr(
        Mem0NaturalAdapter, "from_env", classmethod(lambda cls, base_url=None: _adapter(server))
    )
    scenario_path = tmp_path / "suite.jsonl"
    save_jsonl(scenario_path, [generate_bitemporal_belief_revision(42, variants=1)[0]])
    runner = CognitiveV2Runner(
        adapter="mem0-natural",
        operating_mode="natural",
        run_id="mem0",
        results_root=tmp_path / "results",
        capture_repository_state=False,
    )

    manifest = runner.run(scenario_path)

    rows = {
        row["condition"]: row
        for row in map(json.loads, runner.evaluated_path.read_text().splitlines())
    }
    assert manifest["adapter_manifest"]["adapter_name"] == "mem0-natural"
    assert manifest["portability_audit"]["passed"]
    assert rows["automatic-passive"]["valid"]
    assert rows["automatic-passive"]["backend"] == "mem0-natural"
    for condition in ("agent-directed-active", "oracle-passive"):
        assert rows[condition]["valid"] is False
        assert rows[condition]["capability_absent"] is True
    timing = rows["automatic-passive"]["usage"]["metadata"]["capture_timing"]
    assert timing["submitted"] >= 1
    for path in (tmp_path / "results").rglob("*"):
        if path.is_file():
            assert secret not in path.read_text(), path


def test_cli_validation_needs_live_and_a_key(monkeypatch, capsys) -> None:
    parser = build_parser()
    run_args = parser.parse_args(
        ["run-cognitive-v2", "--scenarios", "s.jsonl", "--adapter", "mem0-natural",
         "--operating-mode", "natural"]
    )
    assert run_args.adapter == "mem0-natural"
    args = parser.parse_args(["validate-adapter-v2", "--adapter", "mem0-natural"])
    monkeypatch.setenv("MEM0_API_KEY", "m0_test_key")
    with pytest.raises(SystemExit, match="--live"):
        cmd_validate_adapter_v2(args)

    live = parser.parse_args(["validate-adapter-v2", "--adapter", "mem0-natural", "--live",
                              "--portability-audit"])
    monkeypatch.delenv("MEM0_API_KEY")
    with pytest.raises(SystemExit, match="MEM0_API_KEY"):
        cmd_validate_adapter_v2(live)

    monkeypatch.setenv("MEM0_API_KEY", "m0_test_key")
    monkeypatch.setattr(
        Mem0NaturalAdapter, "from_env",
        classmethod(lambda cls, base_url=None: _adapter(FakeMem0())),
    )
    assert cmd_validate_adapter_v2(live) == 0
    printed = capsys.readouterr().out
    assert json.loads(printed)["contract"]["contract"] == "capture-only"
    assert "m0_test_key" not in printed


def test_a_stalled_add_stops_the_trial_when_the_listing_cannot_name_the_part() -> None:
    class Stalling(FakeMem0):
        def _add(self, body):
            if "MAPLE" in body["messages"][0]["content"]:
                super()._add(body)
                raise urllib.error.URLError("timed out")
            return super()._add(body)

    # The fake listing ignores the part filter, so it lists the first session's memory.
    adapter = _adapter(Stalling())
    adapter.reset("world")
    adapter.observe(_event("s1", 1, "The vault code is ORCHID-11."), 1)
    adapter.close_session("s1", 2)
    adapter.retrieve("vault code", BUDGET, 3)
    adapter.observe(_event("s2", 6, "The vault code is MAPLE-22."), 6)
    with pytest.raises(SubstrateError, match="cannot show whether it was accepted"):
        adapter.close_session("s2", 7)
        adapter.retrieve("vault code", BUDGET, 9)
