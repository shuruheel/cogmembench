from __future__ import annotations

import json
import re
from dataclasses import asdict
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
    RetrievalBudget,
    SubstrateError,
    SupermemoryNaturalAdapter,
    SupermemoryNaturalSettings,
    UnsupportedCapabilityError,
)
from cogmembench.substrate.supermemory_natural import IngestBudgetExceeded
from cogmembench.telemetry import EventLog
from cogmembench.telemetry.tokens import count_tokens
from cogmembench.validation import audit_adapter_portability

NAMESPACE = re.compile(r"^[a-zA-Z0-9_:-]{1,100}$")
ADD_FIELDS = {
    "content",
    "id",
    "supportingContext",
    "metadata",
    "group",
    "date",
    "taskType",
    "dreaming",
}
SEARCH_FIELDS = {
    "query",
    "filter",
    "searchMode",
    "limit",
    "include",
    "threshold",
    "rerank",
    "rewriteQuery",
}


def _words(text: str) -> set[str]:
    return set(re.findall(r"\w+", text.lower()))


class FakeSupermemory:
    """The five v5 routes the adapter uses, with the request shapes the OpenAPI text declares.

    A document reports ``queued`` for ``polls_until_done`` status polls, then ``done`` with
    ``dreamingStatus: dreaming`` for one more, then ``done``/``done``. A search refuses to run
    while a document in its namespace is unfinished, so a test fails if the adapter reads
    before memories are ready. Extraction is replaced by one memory per transcript line and
    one chunk per document; ranking is word overlap with the query.

    The switches model what the documentation leaves open: whether the metadata filter is
    applied, whether a result carries its document's metadata, and whether a missing
    namespace answers 404 or an empty list.
    """

    def __init__(
        self,
        *,
        polls_until_done: int = 2,
        fail_content: str | None = None,
        apply_filter: bool = True,
        result_metadata: bool = True,
        include_document: bool = True,
        missing_namespace_404: bool = False,
        static_facts: tuple[str, ...] = (),
    ) -> None:
        self.polls_until_done = polls_until_done
        self.fail_content = fail_content
        self.apply_filter = apply_filter
        self.result_metadata = result_metadata
        self.include_document = include_document
        self.missing_namespace_404 = missing_namespace_404
        self.static_facts = static_facts
        self.calls: list[tuple[str, str, Any]] = []
        self.namespaces: dict[str, dict[str, dict[str, Any]]] = {}
        self.deletes: list[str] = []
        self.states_seen: list[tuple[str, str]] = []

    # ── transport ────────────────────────────────────────────────────────────

    def request(self, method: str, path: str, body: Any = None, *, allow_not_found: bool = False):
        self.calls.append((method, path, body))
        match = re.fullmatch(r"/ns/([^/?]+)(/[^?]*)?(?:\?(.*))?", path)
        assert match, f"unexpected request {method} {path}"
        tag, rest, query = match.group(1), match.group(2) or "", match.group(3) or ""
        assert NAMESPACE.match(tag), f"invalid namespace {tag!r}"
        try:
            if method == "DELETE" and not rest:
                assert body is None and not query
                return self._delete(tag)
            if method == "POST" and rest == "/document":
                assert not query, "the add route accepts no query parameters"
                return self._add(tag, body)
            if method == "GET" and rest.startswith("/document/"):
                assert body is None
                return self._get(tag, rest.removeprefix("/document/"))
            if method == "POST" and rest == "/search":
                assert not query, "the search route accepts no query parameters"
                return self._search(tag, body)
            if method == "POST" and rest == "/profile":
                assert not query, "the profile route accepts no query parameters"
                return self._profile(tag, body or {})
            if method == "POST" and rest == "/list/documents":
                assert query == "limit=1" and body == {}
                return self._list(tag)
        except LookupError:
            if allow_not_found:
                return None
            raise RuntimeError(f"{method} {path} returned HTTP 404: not found") from None
        raise AssertionError(f"unexpected request {method} {path}")

    # ── routes ───────────────────────────────────────────────────────────────

    def _delete(self, tag: str) -> dict[str, Any]:
        if tag not in self.namespaces:
            raise LookupError(tag)
        documents = self.namespaces.pop(tag)
        self.deletes.append(tag)
        return {
            "status": "deleted",
            "namespace": tag,
            "deletedDocumentsCount": len(documents),
            "deletedMemoriesCount": sum(len(row["lines"]) for row in documents.values()),
        }

    def _add(self, tag: str, body: dict[str, Any]) -> dict[str, Any]:
        assert set(body) <= ADD_FIELDS, f"undeclared add fields: {set(body) - ADD_FIELDS}"
        assert isinstance(body["content"], str) and body["content"]
        assert 1 <= len(body["id"]) <= 255
        assert len(body.get("supportingContext", "")) <= 1500
        assert body.get("dreaming", "dynamic") in {"dynamic", "instant"}
        for key, value in body.get("metadata", {}).items():
            assert re.fullmatch(r"[a-zA-Z0-9_.-]+", key), key
            assert isinstance(value, (str, int, float, bool)), (key, value)
        documents = self.namespaces.setdefault(tag, {})
        assert body["id"] not in documents, "the adapter never reuses a document ID"
        documents[body["id"]] = {
            **body,
            "lines": body["content"].split("\n"),
            "polls": 0,
        }
        return {"id": body["id"], "status": "queued"}

    def _state(self, row: dict[str, Any]) -> tuple[str, str]:
        if row["polls"] <= self.polls_until_done:
            return "queued", "dreaming"
        if self.fail_content and self.fail_content in row["content"]:
            return "failed", "dreaming"
        if row["polls"] == self.polls_until_done + 1:
            return "done", "dreaming"
        return "done", "done"

    def _get(self, tag: str, document_id: str) -> dict[str, Any]:
        row = self.namespaces.get(tag, {})[document_id]
        row["polls"] += 1
        status, dreaming = self._state(row)
        self.states_seen.append((status, dreaming))
        return {
            "id": document_id,
            "title": None,
            "type": "text",
            "summary": None,
            "content": row["content"],
            "metadata": row.get("metadata", {}),
            "system": {
                "source": "api",
                "status": status,
                "dreamingStatus": dreaming,
                "createdAt": "2026-11-11T00:00:00.000Z",
                "updatedAt": "2026-11-11T00:00:00.000Z",
            },
        }

    def unfinished(self, tag: str | None = None) -> int:
        return sum(
            self._state(row) != ("done", "done")
            for name, documents in self.namespaces.items()
            if tag in (None, name)
            for row in documents.values()
        )

    def _list(self, tag: str) -> dict[str, Any]:
        if tag not in self.namespaces and self.missing_namespace_404:
            raise LookupError(tag)
        documents = [
            {"id": key, "metadata": row.get("metadata", {})}
            for key, row in self.namespaces.get(tag, {}).items()
        ]
        return {"documents": documents[:1], "chunks": [], "memories": []}

    def _profile(self, tag: str, body: dict[str, Any]) -> dict[str, Any]:
        """Static facts as configured; one dynamic entry per document, its last line, dated.

        A dynamic entry carries the id of the memory it restates, so a search for the same
        line returns a result the profile already shows.
        """
        assert set(body) <= {"filter", "buckets"}, f"undeclared profile fields: {set(body)}"
        if tag not in self.namespaces and self.missing_namespace_404:
            raise LookupError(tag)
        assert not self.unfinished(tag), "profile read while a document was still processing"
        bound = None
        if "filter" in body and self.apply_filter:
            predicate = body["filter"]
            assert predicate["operator"] == "lte" and isinstance(predicate["value"], int)
            bound = (predicate["field"], predicate["value"])
        dynamic = []
        for document_id, document in self.namespaces.get(tag, {}).items():
            metadata = document.get("metadata", {})
            if bound and not metadata.get(bound[0], float("inf")) <= bound[1]:
                continue
            last = len(document["lines"]) - 1
            dynamic.append(
                {
                    "id": f"mem_{document_id}_{last}",
                    "memory": f"[{document['date']}] " + document["lines"][last].split(": ", 1)[-1],
                }
            )
        static = [
            {"id": f"aggregated_{index}", "memory": fact}
            for index, fact in enumerate(self.static_facts)
        ]
        return {"profile": {"static": static, "dynamic": dynamic, "buckets": {}}}

    def _search(self, tag: str, body: dict[str, Any]) -> dict[str, Any]:
        assert set(body) <= SEARCH_FIELDS, f"undeclared search fields: {set(body) - SEARCH_FIELDS}"
        assert isinstance(body["query"], str) and body["query"]
        assert body.get("searchMode", "hybrid") in {"hybrid", "memories", "chunks"}
        assert 1 <= body.get("limit", 10) <= 100
        include = body.get("include", {})
        assert set(include) <= {"documents", "related", "forgotten"}
        if tag not in self.namespaces and self.missing_namespace_404:
            raise LookupError(tag)
        assert not self.unfinished(tag), "search issued while a document was still processing"
        bound = None
        if "filter" in body:
            predicate = body["filter"]
            assert set(predicate) == {"field", "operator", "value"}
            assert predicate["operator"] == "lte" and isinstance(predicate["value"], int)
            if self.apply_filter:
                bound = (predicate["field"], predicate["value"])
        terms = _words(body["query"])
        mode = body.get("searchMode", "hybrid")
        rows: list[tuple[float, dict[str, Any]]] = []
        for document_id, document in self.namespaces.get(tag, {}).items():
            metadata = document.get("metadata", {})
            if bound and not metadata.get(bound[0], float("inf")) <= bound[1]:
                continue
            candidates: list[tuple[str, str, str]] = []
            if mode in {"hybrid", "memories"}:
                candidates += [
                    (f"mem_{document_id}_{index}", "memory", line.split(": ", 1)[-1])
                    for index, line in enumerate(document["lines"])
                ]
            if mode in {"hybrid", "chunks"}:
                candidates.append((f"chunk_{document_id}", "chunk", document["content"]))
            for result_id, kind, text in candidates:
                similarity = len(terms & _words(text)) / max(len(terms), 1)
                if similarity < body.get("threshold", 0.3):
                    continue
                result: dict[str, Any] = {
                    "id": result_id,
                    kind: text,
                    "metadata": dict(metadata) if self.result_metadata else {},
                    "similarity": similarity,
                    "isLatest": True,
                    "isInference": False,
                    "system": {"updatedAt": "2026-11-11T00:00:00.000Z"},
                }
                if include.get("documents") and self.include_document:
                    result["included"] = {
                        "document": {
                            "id": document_id,
                            "title": None,
                            "type": "text",
                            "metadata": dict(metadata),
                            "summary": None,
                            "system": {
                                "createdAt": "2026-11-11T00:00:00.000Z",
                                "updatedAt": "2026-11-11T00:00:00.000Z",
                            },
                        }
                    }
                rows.append((similarity, result))
        rows.sort(key=lambda row: -row[0])
        return {"results": [row for _, row in rows[: body.get("limit", 10)]], "searchTime": 3}


class Clock:
    """Time that moves only when the adapter sleeps, so timeouts need no real waiting."""

    def __init__(self) -> None:
        self.now = 0.0
        self.sleeps: list[float] = []

    def sleep(self, seconds: float) -> None:
        self.sleeps.append(seconds)
        self.now += max(seconds, 1.0)

    def monotonic(self) -> float:
        return self.now


def _adapter(server: FakeSupermemory, clock: Clock | None = None, **settings: Any):
    """An adapter on the fake service. Reads are search only unless a test asks otherwise."""
    clock = clock or Clock()
    settings.setdefault("recall", "search")
    return SupermemoryNaturalAdapter(
        settings=SupermemoryNaturalSettings(poll_seconds=0, **settings),
        transport=server,
        sleep=clock.sleep,
        monotonic=clock.monotonic,
    )


def _event(session: str, time: int, content: str, role: str = "user") -> Event:
    return Event(session, 1, role, content, event_time=time, report_time=time, event_id=f"e{time}")


def _tag(adapter: SupermemoryNaturalAdapter) -> str:
    return adapter.usage_report().metadata["supermemory_namespace"]


def _searches(server: FakeSupermemory) -> list[dict[str, Any]]:
    """Read searches, without the emptiness probes that ``reset`` makes."""
    return [
        body
        for _, path, body in server.calls
        if path.endswith("/search") and body.get("threshold") != 0
    ]


def _texts(result) -> list[str]:
    return [item.artifact.content for item in result.items]


# ── construction and settings ────────────────────────────────────────────────


def test_from_env_requires_a_key_and_reads_one_settings_object(monkeypatch) -> None:
    monkeypatch.delenv("SUPERMEMORY_API_KEY", raising=False)
    monkeypatch.delenv("SUPERMEMORY_BASE_URL", raising=False)
    monkeypatch.delenv("COGMEMBENCH_SUPERMEMORY_NATURAL", raising=False)
    with pytest.raises(RuntimeError, match="SUPERMEMORY_API_KEY"):
        SupermemoryNaturalAdapter.from_env()

    monkeypatch.setenv("SUPERMEMORY_API_KEY", "sm_test_key")
    adapter = SupermemoryNaturalAdapter.from_env()
    assert adapter.http.base_url == "https://api.supermemory.ai"
    assert adapter.settings == SupermemoryNaturalSettings()

    monkeypatch.setenv(
        "COGMEMBENCH_SUPERMEMORY_NATURAL",
        '{"dreaming": "instant", "search_mode": "memories", "search_extra": {"rerank": "order"}}',
    )
    settings = SupermemoryNaturalAdapter.from_env().settings
    assert (settings.dreaming, settings.search_mode) == ("instant", "memories")

    monkeypatch.setenv("COGMEMBENCH_SUPERMEMORY_NATURAL", '{"search_limt": 3}')
    with pytest.raises(ValueError, match="search_limt"):
        SupermemoryNaturalAdapter.from_env()


def test_settings_cannot_replace_the_fields_the_adapter_controls() -> None:
    for key in ("filter", "query", "include", "limit", "searchMode"):
        with pytest.raises(ValueError, match="search_extra cannot set"):
            SupermemoryNaturalSettings(search_extra={key: "x"})
    with pytest.raises(ValueError, match="namespace_prefix"):
        SupermemoryNaturalSettings(namespace_prefix="has space")
    with pytest.raises(ValueError, match="dreaming"):
        SupermemoryNaturalSettings(dreaming="eager")


def test_the_key_is_only_sent_over_https_or_to_a_loopback_address() -> None:
    with pytest.raises(ValueError, match="https"):
        SupermemoryNaturalAdapter("http://api.supermemory.ai", api_key="sm_test_key")
    SupermemoryNaturalAdapter("http://127.0.0.1:8787", api_key="sm_test_key")


def test_the_key_never_appears_in_the_manifest_or_the_usage_report(monkeypatch) -> None:
    secret = "sm_SECRET_do_not_record_0123456789"
    monkeypatch.setenv("SUPERMEMORY_API_KEY", secret)
    monkeypatch.delenv("COGMEMBENCH_SUPERMEMORY_NATURAL", raising=False)
    adapter = SupermemoryNaturalAdapter.from_env()

    recorded = json.dumps(
        [
            asdict(adapter.capability_manifest()),
            asdict(adapter.usage_report()),
            adapter.settings.to_manifest(),
        ],
        default=str,
    )
    assert secret not in recorded
    assert "sm_SECRET" not in repr(vars(adapter) | {"http": None})
    # The transport is the only holder of the key.
    assert adapter.http.headers["Authorization"] == f"Bearer {secret}"


# ── isolation ────────────────────────────────────────────────────────────────


def test_use_before_reset_is_refused() -> None:
    adapter = _adapter(FakeSupermemory())
    with pytest.raises(IsolationError):
        adapter.observe(_event("s1", 1, "x"), 1)
    with pytest.raises(IsolationError):
        adapter.retrieve("x", RetrievalBudget(8, 1200), 1)


def test_each_benchmark_namespace_gets_its_own_supermemory_namespace() -> None:
    server = FakeSupermemory()
    first, second = _adapter(server), _adapter(server)
    first.reset("world a / trial 1")
    second.reset("world b / trial 1")
    first.observe(_event("s1", 1, "The vault code is ORCHID-17."), 1)
    first.close_session("s1", 2)
    second.observe(_event("s1", 1, "The vault code is MAPLE-90."), 1)
    second.close_session("s1", 2)

    in_first = " ".join(_texts(first.retrieve("vault code", RetrievalBudget(8, 1200), 3)))
    in_second = " ".join(_texts(second.retrieve("vault code", RetrievalBudget(8, 1200), 3)))

    assert "ORCHID-17" in in_first and "MAPLE-90" not in in_first
    assert "MAPLE-90" in in_second and "ORCHID-17" not in in_second
    tags = {_tag(first), _tag(second)}
    assert len(tags) == 2 and all(NAMESPACE.match(tag) for tag in tags)
    assert all(tag.startswith("sessions-") for tag in tags)
    # Every request is scoped to one of the two namespaces; nothing is organization-wide.
    assert {path.split("/")[2].split("?")[0] for _, path, _ in server.calls} == tags
    # The mapping is repeatable, so a later run can find and delete what this one left.
    again = _adapter(server)
    again.reset("world a / trial 1")
    assert _tag(again) == _tag(first)


def test_reset_deletes_only_the_trial_namespace_and_verifies_it_is_empty() -> None:
    server = FakeSupermemory()
    kept, cleared = _adapter(server), _adapter(server)
    kept.reset("kept")
    cleared.reset("cleared")
    for adapter in (kept, cleared):
        adapter.observe(_event("s1", 1, "The relay station is Kestrel."), 1)
        adapter.close_session("s1", 2)
        assert adapter.retrieve("relay station", RetrievalBudget(8, 1200), 3).items
    cleared_tag = _tag(cleared)
    server.calls.clear()

    cleared.reset("cleared")

    assert server.deletes == [cleared_tag]
    assert [(method, path) for method, path, _ in server.calls] == [
        ("DELETE", f"/ns/{cleared_tag}"),
        ("POST", f"/ns/{cleared_tag}/list/documents?limit=1"),
        ("POST", f"/ns/{cleared_tag}/search"),
    ]
    probe = server.calls[-1][2]
    assert probe["threshold"] == 0 and probe["limit"] == 1
    assert not cleared.retrieve("relay station", RetrievalBudget(8, 1200), 3).items
    assert kept.retrieve("relay station", RetrievalBudget(8, 1200), 4).items


@pytest.mark.parametrize("missing_namespace_404", [False, True])
def test_a_namespace_that_does_not_exist_resets_and_reads_as_empty(missing_namespace_404) -> None:
    adapter = _adapter(FakeSupermemory(missing_namespace_404=missing_namespace_404))
    adapter.reset("fresh")

    assert adapter.retrieve("anything", RetrievalBudget(8, 1200), 1).items == ()


def test_a_reset_that_leaves_content_behind_raises() -> None:
    class LeakyDelete(FakeSupermemory):
        def _delete(self, tag):
            return {"status": "deleted", "namespace": tag}

    server, clock = LeakyDelete(), Clock()
    adapter = _adapter(server, clock)
    adapter.reset("world")
    adapter.observe(_event("s1", 1, "The relay station is Kestrel."), 1)
    adapter.close_session("s1", 2)
    adapter.usage_report()

    with pytest.raises(IsolationError, match="still holds content 120s after"):
        adapter.reset("world")
    assert clock.now > 120

    class Unconfirmed(FakeSupermemory):
        def _delete(self, tag):
            return {"status": "queued", "operationId": "op_1", "namespace": tag, "moveTo": "x"}

    with pytest.raises(IsolationError, match="did not confirm"):
        _adapter(Unconfirmed()).reset("world")


def test_reset_retries_while_the_namespace_is_busy() -> None:
    class Busy(FakeSupermemory):
        refusals = 2

        def _delete(self, tag):
            if self.refusals:
                self.refusals -= 1
                raise RuntimeError(f"DELETE /ns/{tag} returned HTTP 409: Namespace is busy")
            return super()._delete(tag)

    server = Busy()
    server.namespaces["placeholder"] = {}
    adapter = _adapter(server)
    adapter.reset("world")
    assert server.refusals == 0

    server = Busy()
    server.refusals = 10_000
    with pytest.raises(RuntimeError, match="HTTP 409"):
        _adapter(server).reset("world")


# ── ingestion ────────────────────────────────────────────────────────────────


def test_a_closed_session_is_ingested_as_one_dated_conversation_document() -> None:
    server = FakeSupermemory()
    adapter = _adapter(server)
    adapter.reset("world")

    adapter.observe(_event("s1", 5, "The launch date is April 11."), 5)
    adapter.observe(
        Event("s1", 2, "assistant", "Noted.", event_time=6, report_time=6, event_id="e6"), 6
    )
    assert not server.namespaces, "an open session is not submitted until it closes or is read"
    adapter.close_session("s1", 7)

    ((method, path, body),) = [call for call in server.calls if call[1].endswith("/document")]
    assert (method, path) == ("POST", f"/ns/{_tag(adapter)}/document")
    assert body == {
        "content": "user: The launch date is April 11.\nassistant: Noted.",
        "id": body["id"],
        "date": "2030-01-06",
        "metadata": {
            "type": "conversation",
            "session_date": "2030-01-06",
            # 2030-01-06T00:00:00Z
            "session_timestamp": 1893888000,
        },
        "supportingContext": (
            "This record is an operations log that counts time in integer logical times. "
            "Logical time N is the calendar date 2030-01-01 plus N days; "
            "logical time 5 is 2030-01-06."
        ),
        "dreaming": "dynamic",
    }
    assert re.fullmatch(r"s1-[0-9a-f]{8}-p1", body["id"])


def test_the_dreaming_mode_is_a_setting() -> None:
    server = FakeSupermemory()
    adapter = _adapter(server, dreaming="instant")
    adapter.reset("world")
    adapter.observe(_event("s1", 1, "x"), 1)
    adapter.close_session("s1", 2)

    (document,) = server.namespaces[_tag(adapter)].values()
    assert document["dreaming"] == "instant"


def test_a_session_read_while_open_is_submitted_in_separately_dated_parts() -> None:
    server = FakeSupermemory()
    adapter = _adapter(server)
    adapter.reset("world")
    adapter.observe(_event("s/1", 3, "The depot is Harbor North."), 3)
    adapter.retrieve("depot", RetrievalBudget(8, 1200), 4)
    adapter.observe(_event("s/1", 9, "The depot moved to Ridge South."), 9)
    adapter.close_session("s/1", 10)

    documents = server.namespaces[_tag(adapter)]
    assert [key[-3:] for key in documents] == ["-p1", "-p2"]
    assert [row["date"] for row in documents.values()] == ["2030-01-04", "2030-01-10"]
    # The later part stays outside a read as of a time before it was reported.
    earlier = adapter.retrieve("where is the depot", RetrievalBudget(8, 1200), 11, known_at=5)
    assert "Harbor North" in " ".join(_texts(earlier))
    assert "Ridge South" not in " ".join(_texts(earlier))


def test_a_read_waits_for_open_sessions_processing_and_dreaming() -> None:
    server = FakeSupermemory(polls_until_done=3)
    adapter = _adapter(server)
    adapter.reset("world")
    adapter.observe(_event("s1", 5, "The launch date is April 11."), 5)
    adapter.close_session("s1", 6)
    adapter.observe(_event("s2", 7, "The review date is April 10."), 7)
    adapter.quiesce()
    assert not [call for call in server.calls if call[0] == "GET"], "quiesce does not poll"

    result = adapter.retrieve("launch date", RetrievalBudget(8, 1200), 9)

    assert len(server.namespaces[_tag(adapter)]) == 2
    assert "April 11" in " ".join(_texts(result))
    # ``status: done`` alone was not enough: the adapter kept polling until dreaming finished.
    assert ("done", "dreaming") in server.states_seen
    assert server.states_seen[-1] == ("done", "done")
    usage = adapter.usage_report()
    assert (usage.write_operations, usage.read_operations) == (2, 1)
    assert usage.metadata["status_polls"] == 10


def test_processing_that_never_finishes_raises_after_the_timeout() -> None:
    server, clock = FakeSupermemory(polls_until_done=10**9), Clock()
    adapter = _adapter(server, clock, processing_timeout_seconds=30)
    adapter.reset("world")
    adapter.observe(_event("s1", 1, "something"), 1)
    adapter.close_session("s1", 2)

    with pytest.raises(SubstrateError, match=r"not ready within 30s \(status queued"):
        adapter.retrieve("something", RetrievalBudget(8, 1200), 3)
    assert 30 < clock.now < 40
    assert not _searches(server)


def test_a_failed_document_fails_the_trial() -> None:
    server = FakeSupermemory(fail_content="poison")
    adapter = _adapter(server)
    adapter.reset("world")
    adapter.observe(_event("s1", 1, "a poison pill"), 1)
    adapter.close_session("s1", 2)

    with pytest.raises(SubstrateError, match="failed to process document s1-"):
        adapter.retrieve("pill", RetrievalBudget(8, 1200), 3)


def test_usage_is_reported_only_after_trailing_processing_has_finished() -> None:
    server = FakeSupermemory(polls_until_done=3)
    adapter = _adapter(server)
    adapter.reset("world")
    adapter.observe(_event("s1", 1, "a final checkpoint answer"), 1)
    adapter.close_session("s1", 2)

    usage = adapter.usage_report()

    assert server.unfinished() == 0
    assert usage.fidelity.value == "lower_bound" and "does not report" in usage.reason
    assert (usage.model_calls, usage.input_tokens, usage.output_tokens) == (None, None, None)
    assert usage.metadata["submitted_content_tokens"] == count_tokens(
        "user: a final checkpoint answer"
    )


def test_a_rate_limited_request_is_repeated() -> None:
    class Limited(FakeSupermemory):
        refusals = 2

        def request(self, method, path, body=None, *, allow_not_found=False):
            if path.endswith("/document") and self.refusals:
                self.refusals -= 1
                raise RuntimeError(f"{method} {path} returned HTTP 429: RATE_LIMITED")
            return super().request(method, path, body, allow_not_found=allow_not_found)

    server, clock = Limited(), Clock()
    adapter = _adapter(server, clock)
    adapter.reset("world")
    adapter.observe(_event("s1", 1, "x"), 1)
    adapter.close_session("s1", 2)
    assert len(server.namespaces[_tag(adapter)]) == 1
    assert clock.sleeps[:2] == [1.0, 2.0]

    server = Limited()
    server.refusals = 99
    adapter = _adapter(server)
    adapter.reset("world")
    adapter.observe(_event("s1", 1, "x"), 1)
    with pytest.raises(RuntimeError, match="HTTP 429"):
        adapter.close_session("s1", 2)


def test_the_ingest_budget_stops_the_run_not_just_the_trial() -> None:
    SupermemoryNaturalAdapter.ingest_tokens_submitted = 0
    try:
        server = FakeSupermemory()
        first = _adapter(server, max_ingest_tokens=12)
        first.reset("world-a")
        with pytest.raises(IngestBudgetExceeded, match="15 tokens"):
            for index in range(5):
                first.observe(_event(f"s{index}", index + 1, f"fact number {index}"), index + 1)
                first.close_session(f"s{index}", index + 1)
        # Each session is five tokens ("user", ":", "fact", "number", "0"). Three were
        # submitted before the fourth was refused.
        assert len(server.namespaces[first._tag]) == 3

        # The runner builds a new adapter per trial; the budget must already be spent for it.
        second = _adapter(server, max_ingest_tokens=12)
        second.reset("world-b")
        second.observe(_event("s1", 1, "another fact"), 1)
        with pytest.raises(IngestBudgetExceeded):
            second.close_session("s1", 2)
    finally:
        SupermemoryNaturalAdapter.ingest_tokens_submitted = 0


# ── retrieval ────────────────────────────────────────────────────────────────


def test_a_read_sends_the_documented_search_with_an_as_of_filter() -> None:
    server = FakeSupermemory()
    adapter = _adapter(server, search_extra={"rerank": "order"})
    adapter.reset("world")
    adapter.observe(_event("s1", 10, "The launch date is April 11."), 10)
    adapter.close_session("s1", 11)

    adapter.retrieve("launch date", RetrievalBudget(8, 1200), 30, valid_at=5, known_at=25)
    adapter.retrieve("launch date", RetrievalBudget(8, 1200), 31)

    first, second = _searches(server)
    assert first == {
        "query": "launch date",
        "searchMode": "hybrid",
        "limit": 10,
        "include": {"documents": True},
        # 2030-01-26T00:00:00Z: the date of known_at, not of the read.
        "filter": {"field": "session_timestamp", "operator": "lte", "value": 1895616000},
        "rerank": "order",
    }
    # Without known_at the bound is the read's own date, 2030-02-01.
    assert second["filter"]["value"] == 1896134400
    assert "valid_at" not in json.dumps(first)


def test_a_read_as_of_an_earlier_time_excludes_what_was_reported_later() -> None:
    server = FakeSupermemory()
    adapter = _adapter(server)
    adapter.reset("world")
    adapter.observe(_event("s1", 10, "The launch date is April 11."), 10)
    adapter.close_session("s1", 11)
    adapter.observe(_event("s3", 20, "Correction: the launch date is April 22."), 20)
    adapter.close_session("s3", 21)

    current = adapter.retrieve("launch date", RetrievalBudget(8, 1200), 30, known_at=25)
    historical = adapter.retrieve("launch date", RetrievalBudget(8, 1200), 31, known_at=15)

    assert "April 22" in " ".join(_texts(current))
    assert "April 22" not in " ".join(_texts(historical))
    assert "April 11" in " ".join(_texts(historical))
    assert adapter.usage_report().metadata["results_dropped_after_as_of"] == 0


@pytest.mark.parametrize("result_metadata", [True, False])
def test_later_sessions_are_dropped_even_if_the_service_ignores_the_filter(result_metadata) -> None:
    # ``result_metadata=False``: the result itself carries no metadata and the date is read
    # from the included source document.
    server = FakeSupermemory(apply_filter=False, result_metadata=result_metadata)
    adapter = _adapter(server)
    adapter.reset("world")
    adapter.observe(_event("s1", 10, "The launch date is April 11."), 10)
    adapter.close_session("s1", 11)
    adapter.observe(_event("s3", 20, "Correction: the launch date is April 22."), 20)
    adapter.close_session("s3", 21)

    historical = adapter.retrieve("launch date", RetrievalBudget(8, 1200), 31, known_at=15)

    assert "April 22" not in " ".join(_texts(historical))
    assert "April 11" in " ".join(_texts(historical))
    usage = adapter.usage_report().metadata
    # The later session's memory and its chunk were both returned and both dropped.
    assert usage["results_dropped_after_as_of"] == 2
    assert usage["results_dropped_undated"] == 0
    assert usage["results_admitted"] == {"memory": 1, "chunk": 1}


def test_a_result_without_any_date_is_dropped_and_counted() -> None:
    server = FakeSupermemory(result_metadata=False, include_document=False)
    adapter = _adapter(server)
    adapter.reset("world")
    adapter.observe(_event("s1", 10, "The launch date is April 11."), 10)
    adapter.close_session("s1", 11)

    result = adapter.retrieve("launch date", RetrievalBudget(8, 1200), 30)

    assert result.items == ()
    assert adapter.usage_report().metadata["results_dropped_undated"] == 2


def test_results_keep_the_order_and_scores_the_service_returned() -> None:
    server = FakeSupermemory()
    adapter = _adapter(server, search_mode="memories")
    adapter.reset("world")
    for index, content in enumerate(
        ["alpha", "alpha beta gamma delta", "alpha beta", "alpha beta gamma"], start=1
    ):
        adapter.observe(_event(f"s{index}", index, content), index)
        adapter.close_session(f"s{index}", index)

    result = adapter.retrieve("alpha beta gamma delta", RetrievalBudget(8, 1200), 9)

    assert _texts(result) == ["alpha beta gamma delta", "alpha beta gamma", "alpha beta"]
    assert [item.score for item in result.items] == [1.0, 0.75, 0.5]
    assert {item.metadata["result_type"] for item in result.items} == {"memory"}
    assert all(item.metadata["result_id"].startswith("mem_") for item in result.items)
    assert all(item.artifact.scenario_id == "world" for item in result.items)
    assert not result.truncated
    assert _searches(server)[0]["searchMode"] == "memories"


def test_reads_stay_inside_the_benchmark_token_budget() -> None:
    server = FakeSupermemory()
    adapter = _adapter(server, search_mode="memories", search_extra={"threshold": 0})
    adapter.reset("world")
    for index in range(6):
        adapter.observe(
            _event(f"s{index}", index + 1, f"metric {index} " + "normal " * (10 + index)),
            index + 1,
        )
        adapter.close_session(f"s{index}", index + 1)

    result = adapter.retrieve("metric", RetrievalBudget(8, 30), 20)

    # The executor joins the items with newlines and counts that text.
    assert count_tokens("\n".join(_texts(result))) == 30
    assert result.truncated
    # Two whole results, then the next one cut to the tokens that remained; ranks are kept.
    assert [count_tokens(text) for text in _texts(result)] == [12, 13, 5]
    assert [text.split()[1] for text in _texts(result)] == ["0", "1", "2"]

    roomy = adapter.retrieve("metric", RetrievalBudget(8, 1200), 21)
    assert len(roomy.items) == 6 and not roomy.truncated


def test_reads_fill_the_budget_by_the_runs_budget_counter() -> None:
    pytest.importorskip("tiktoken")
    from cogmembench.telemetry import tokens

    def read() -> str:
        server = FakeSupermemory()
        adapter = _adapter(server, search_mode="memories", search_extra={"threshold": 0})
        adapter.reset("world")
        for index in range(6):
            text = f"metric {index} gateway-d7b0cb on 2030-01-{index + 10} " + "normal " * 10
            adapter.observe(_event(f"s{index}", index + 1, text), index + 1)
            adapter.close_session(f"s{index}", index + 1)
        return "\n".join(_texts(adapter.retrieve("metric", RetrievalBudget(8, 40), 20)))

    try:
        o200k = tokens.COUNTERS["o200k"].count
        o200k("ready")
    except Exception as exc:  # noqa: BLE001 - the encoding is fetched once; skip when offline
        pytest.skip(f"o200k_base encoding not available: {exc}")
    by_words = read()
    with tokens.using_counter("o200k"):
        by_o200k = read()
    # Filled to the word budget, the read passes it in o200k; under o200k it does not.
    assert tokens.count_words(by_words) == 40 and o200k(by_words) > 40
    assert 36 <= o200k(by_o200k) <= 40 and by_words.startswith(by_o200k)
    # What was sent for ingestion is counted in words under either counter.
    assert tokens.active_counter() == "words"


def test_reads_stay_inside_the_item_budget_and_the_default_token_budget() -> None:
    server = FakeSupermemory()
    adapter = _adapter(
        server, search_mode="memories", evidence_max_tokens=8, search_extra={"threshold": 0}
    )
    adapter.reset("world")
    for index in range(6):
        adapter.observe(_event(f"s{index}", index + 1, f"metric {index}"), index + 1)
        adapter.close_session(f"s{index}", index + 1)

    capped = adapter.retrieve("metric", RetrievalBudget(2, 1200), 20)
    assert len(capped.items) == 2 and capped.truncated

    # A read without a token budget uses the adapter's evidence_max_tokens.
    unbudgeted = adapter.retrieve("metric", RetrievalBudget(8), 21)
    assert count_tokens("\n".join(_texts(unbudgeted))) == 8


# ── capability manifest and the benchmark's own checks ───────────────────────


def test_canonical_writes_and_instrumentation_are_declared_absent() -> None:
    adapter = _adapter(FakeSupermemory())
    adapter.reset("world")
    manifest = adapter.capability_manifest()

    assert manifest.adapter_name == "supermemory-natural"
    assert manifest.automatic_capture and manifest.asynchronous_ingestion
    assert not (manifest.agent_directed_capture or manifest.oracle_capture or manifest.snapshot)
    assert not (manifest.revision or manifest.relations or manifest.audit_export)
    assert manifest.clock_mode.value == "mapped" and manifest.usage_fidelity.value == "lower_bound"
    assert unsupported_capability("automatic-passive", manifest) is None
    assert "agent_directed_capture" in unsupported_capability("agent-directed-active", manifest)
    assert "oracle_capture" in unsupported_capability("oracle-passive", manifest)
    notes = " ".join(manifest.notes)
    assert "metadata filter" in notes and "valid_at is not sent" in notes
    with pytest.raises(UnsupportedCapabilityError):
        adapter.commit(None, 1)
    with pytest.raises(UnsupportedCapabilityError):
        adapter.revise("a", None, 1)
    with pytest.raises(UnsupportedCapabilityError):
        adapter.link("a", None, "b", 1)
    with pytest.raises(UnsupportedCapabilityError):
        adapter.snapshot()
    with pytest.raises(UnsupportedCapabilityError):
        adapter.export_audit("decision")
    assert [call for call in adapter.http.calls if call[1].endswith("/document")] == []


def test_the_capture_only_contract_passes_and_catches_a_leaking_reset() -> None:
    audit = audit_adapter_portability(_adapter(FakeSupermemory(polls_until_done=3)))

    assert audit["passed"], audit
    assert audit["contract"]["contract"] == "capture-only"
    assert all(audit["contract"]["checks"].values())
    assert audit["coverage"]["snapshot"] == "capability_absent"
    assert audit["coverage"]["automatic_capture"] == "present_correct"

    class LeakyDelete(FakeSupermemory):
        def _delete(self, tag):
            return {"status": "deleted", "namespace": tag}

    leaky = audit_adapter_portability(_adapter(LeakyDelete()))
    assert not leaky["passed"]
    assert "IsolationError" in leaky["infrastructure_error"]

    # A service that returned later sessions and no dates would fail the audit too, because
    # the adapter then shows nothing rather than something it cannot date.
    undated = audit_adapter_portability(
        _adapter(FakeSupermemory(result_metadata=False, include_document=False))
    )
    assert not undated["passed"]
    assert undated["contract"]["checks"]["observed_event_retrievable"] is False


@pytest.mark.parametrize(
    "generator", [generate_bitemporal_belief_revision, generate_recursive_investigation]
)
def test_an_automatic_passive_trial_runs_end_to_end(generator, tmp_path: Path) -> None:
    scenario = generator(42, variants=1)[0]
    server = FakeSupermemory()
    adapter = _adapter(server)

    trial = CognitiveAgentTrialExecutor(
        DeterministicProvider(),
        COGNITIVE_V2_CONDITIONS["automatic-passive"],
        EventLog(tmp_path / "trace.jsonl"),
        adapter=adapter,
        observation_turns="silent",
    ).run(scenario)
    evaluation = evaluate_outcome_v2(trial, scenario)

    assert trial["snapshot"] is None
    assert evaluation["metrics"]["write_appropriateness_f1"] is None
    assert 0.0 <= evaluation["metrics"]["answer_accuracy"] <= 1.0
    for checkpoint, retrieval in trial["retrievals"].items():
        assert retrieval["context_tokens"] <= retrieval["budget_tokens"], checkpoint
    # Every public event reached the service, and so did the agent's own checkpoint answers.
    (documents,) = server.namespaces.values()
    ingested = "\n".join(row["content"] for row in documents.values())
    assert all(event.content in ingested for event in scenario.public.events)
    assert "assistant: " in ingested
    assert server.unfinished() == 0


def test_the_runner_reports_unsupported_treatments_as_absent(tmp_path: Path, monkeypatch) -> None:
    secret = "sm_SECRET_do_not_record_0123456789"
    monkeypatch.setenv("SUPERMEMORY_API_KEY", secret)
    server = FakeSupermemory()
    monkeypatch.setattr(
        SupermemoryNaturalAdapter, "from_env", classmethod(lambda cls: _adapter(server))
    )
    scenario_path = tmp_path / "suite.jsonl"
    save_jsonl(scenario_path, [generate_bitemporal_belief_revision(42, variants=1)[0]])
    runner = CognitiveV2Runner(
        adapter="supermemory-natural",
        operating_mode="natural",
        run_id="supermemory",
        results_root=tmp_path / "results",
        capture_repository_state=False,
    )

    manifest = runner.run(scenario_path)

    rows = {
        row["condition"]: row
        for row in map(json.loads, runner.evaluated_path.read_text().splitlines())
    }
    assert manifest["trial_count"] == 6
    assert manifest["operating_mode"] == "natural"
    assert manifest["adapter_manifest"]["adapter_name"] == "supermemory-natural"
    assert manifest["portability_audit"]["passed"]
    assert manifest["adapter_runtime"] == {"mindgraph": None}
    assert rows["automatic-passive"]["valid"]
    assert rows["automatic-passive"]["backend"] == "supermemory-natural"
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
    # Two namespaces were used: the preflight's and the one trial that touches the adapter.
    assert len({path.split("/")[2].split("?")[0] for _, path, _ in server.calls}) == 2
    for path in (tmp_path / "results").rglob("*"):
        if path.is_file():
            assert secret not in path.read_text(), path


def test_the_cli_accepts_the_adapter_and_validates_it(monkeypatch, capsys) -> None:
    parser = build_parser()
    run_args = parser.parse_args(
        [
            "run-cognitive-v2",
            "--scenarios",
            "suite.jsonl",
            "--adapter",
            "supermemory-natural",
            "--operating-mode",
            "natural",
        ]
    )
    assert (run_args.adapter, run_args.operating_mode) == ("supermemory-natural", "natural")
    args = parser.parse_args(
        ["validate-adapter-v2", "--adapter", "supermemory-natural", "--portability-audit"]
    )

    monkeypatch.delenv("SUPERMEMORY_API_KEY", raising=False)
    with pytest.raises(SystemExit, match="SUPERMEMORY_API_KEY"):
        cmd_validate_adapter_v2(args)

    monkeypatch.setenv("SUPERMEMORY_API_KEY", "sm_test_key")
    monkeypatch.setattr(
        SupermemoryNaturalAdapter,
        "from_env",
        classmethod(lambda cls, base_url=None: _adapter(FakeSupermemory())),
    )
    assert cmd_validate_adapter_v2(args) == 0
    printed = capsys.readouterr().out
    assert json.loads(printed)["contract"]["contract"] == "capture-only"
    assert "sm_test_key" not in printed


# ── profile plus search ──────────────────────────────────────────────────────


def _profiled(server: FakeSupermemory, **settings: Any):
    return _adapter(server, recall="profile+search", search_mode="memories", **settings)


def _profile_calls(server: FakeSupermemory) -> list[dict[str, Any]]:
    return [body for _, path, body in server.calls if path.endswith("/profile")]


def test_the_default_read_is_the_profile_and_the_search_under_the_documented_headings() -> None:
    assert SupermemoryNaturalSettings().recall == "profile+search"
    server = FakeSupermemory(static_facts=("Operates the gateway fleet",))
    adapter = _profiled(server, search_extra={"threshold": 0})
    adapter.reset("world")
    adapter.observe(_event("s1", 3, "rate limit is 180 a minute"), 3)
    adapter.observe(_event("s1", 3, "pager goes to team west"), 3)
    adapter.close_session("s1", 3)

    result = adapter.retrieve("rate limit", RetrievalBudget(8, 1200), 9)

    assert _texts(result) == [
        "User Background:\nOperates the gateway fleet",
        "Current Context:\n[2030-01-04] pager goes to team west",
        # The search also returned the pager line; the profile already shows that memory.
        "Relevant Memories:\nrate limit is 180 a minute",
    ]
    assert [item.metadata["result_type"] for item in result.items] == [
        "profile_static",
        "profile_dynamic",
        "search",
    ]
    assert not result.truncated
    (call,) = _profile_calls(server)
    assert call == {"filter": {"field": "session_timestamp", "operator": "lte", "value": adapter._timestamp(9)}}
    usage = adapter.usage_report().metadata
    assert usage["profile_reads"] == 1
    assert usage["profile_entries_shown_or_offered"] == {"static": 1, "dynamic": 1}


def test_the_profile_takes_its_share_and_gets_back_what_the_search_leaves() -> None:
    facts = tuple(f"standing fact number {index} about the fleet" for index in range(6))
    server = FakeSupermemory(static_facts=facts)
    adapter = _profiled(server, search_extra={"threshold": 0})
    adapter.reset("world")
    for index in range(4):
        adapter.observe(_event(f"s{index}", index + 1, f"metric {index} " + "normal " * 6), index + 1)
        adapter.observe(_event(f"s{index}", index + 1, f"closing note {index}"), index + 1)
        adapter.close_session(f"s{index}", index + 1)

    tight = adapter.retrieve("metric", RetrievalBudget(8, 60), 20)

    text = "\n".join(_texts(tight))
    assert count_tokens(text) <= 60 and tight.truncated
    background = next(item for item in _texts(tight) if item.startswith("User Background:"))
    # Half the budget goes to the profile first; no entry is cut.
    assert count_tokens(background) <= 30
    assert all(line in ("User Background:", *facts) for line in background.split("\n"))
    assert "Relevant Memories:\nmetric" in text

    # With room for everything, every profile entry and every result is shown once.
    roomy = adapter.retrieve("metric", RetrievalBudget(20, 1200), 21)
    shown = "\n".join(_texts(roomy))
    assert all(fact in shown for fact in facts) and not roomy.truncated
    assert shown.count("closing note 0") == 1

    # A search that returns little leaves its share to the profile.
    quiet = _profiled(FakeSupermemory(static_facts=facts))
    quiet.reset("world")
    quiet.observe(_event("s1", 1, "nothing relevant here"), 1)
    quiet.close_session("s1", 1)
    result = quiet.retrieve("unmatched query words", RetrievalBudget(8, 60), 5)
    assert count_tokens(_texts(result)[0]) > 30


def test_a_look_back_in_time_shows_no_profile_entry_that_could_be_later() -> None:
    server = FakeSupermemory(static_facts=("The limit is 310 a minute",), apply_filter=False)
    adapter = _profiled(server, search_extra={"threshold": 0})
    adapter.reset("world")
    adapter.observe(_event("early", 10, "the limit is 180 a minute"), 10)
    adapter.close_session("early", 10)

    # Nothing later has been ingested: the profile cannot hold later knowledge.
    present = adapter.retrieve("limit", RetrievalBudget(8, 1200), 12)
    assert any(text.startswith("User Background:") for text in _texts(present))

    adapter.observe(_event("late", 20, "correction: the limit is 310 a minute"), 20)
    adapter.close_session("late", 20)
    back = adapter.retrieve("limit", RetrievalBudget(8, 1200), 30, known_at=15)

    shown = "\n".join(_texts(back))
    assert "310" not in shown, shown
    assert "User Background:" not in shown
    assert "[2030-01-11] the limit is 180 a minute" in shown
    # One static entry and the later dynamic entry were left out, and counted.
    assert adapter.usage_report().metadata["profile_entries_dropped_as_later"] == 2

    now = adapter.retrieve("limit", RetrievalBudget(8, 1200), 31)
    assert "310" in "\n".join(_texts(now))


def test_an_empty_or_missing_profile_leaves_the_search_alone() -> None:
    server = FakeSupermemory(missing_namespace_404=True)
    adapter = _profiled(server)
    adapter.reset("world")

    assert _texts(adapter.retrieve("anything", RetrievalBudget(8, 1200), 1)) == []


def test_recall_settings_are_validated() -> None:
    with pytest.raises(ValueError, match="recall"):
        SupermemoryNaturalSettings(recall="profile")
    with pytest.raises(ValueError, match="profile_budget_share"):
        SupermemoryNaturalSettings(profile_budget_share=1.5)


# ── a connection that stalls ─────────────────────────────────────────────────


class Stalling(FakeSupermemory):
    """Times out once on the first request whose path matches, before or after serving it."""

    def __init__(self, method: str, suffix: str, *, served: bool = False) -> None:
        super().__init__()
        self.method, self.suffix, self.served = method, suffix, served
        self.stalled = False
        self.attempts: list[tuple[str, str]] = []

    def request(self, method, path, body=None, *, allow_not_found=False):
        self.attempts.append((method, path))
        hit = not self.stalled and method == self.method and re.search(self.suffix, path)
        if hit and "threshold" not in (body or {}):
            self.stalled = True
            if self.served:
                super().request(method, path, body, allow_not_found=allow_not_found)
            raise TimeoutError("The read operation timed out")
        return super().request(method, path, body, allow_not_found=allow_not_found)


def test_a_stalled_status_poll_or_read_is_repeated() -> None:
    for method, suffix in (("GET", r"/document/[^/]+$"), ("POST", r"/search$"), ("POST", r"/profile$")):
        server = Stalling(method, suffix)
        adapter = _adapter(server, recall="profile+search")
        adapter.reset("world")
        adapter.observe(_event("s1", 2, "the pilot budget is 32k"), 2)
        adapter.close_session("s1", 2)

        result = adapter.retrieve("pilot budget", RetrievalBudget(8, 1200), 5)

        assert "32k" in "\n".join(_texts(result)), (method, suffix)
        assert server.stalled
        assert adapter.usage_report().metadata["stalled_requests_repeated"] == 1


@pytest.mark.parametrize("served", [True, False])
def test_a_stalled_add_is_sent_again_only_if_it_did_not_arrive(served: bool) -> None:
    server = Stalling("POST", r"/document$", served=served)
    adapter = _adapter(server)
    adapter.reset("world")
    adapter.observe(_event("s1", 2, "the pilot budget is 32k"), 2)
    adapter.close_session("s1", 2)

    result = adapter.retrieve("pilot budget", RetrievalBudget(8, 1200), 5)

    adds = [path for method, path in server.attempts if method == "POST" and path.endswith("/document")]
    # The fake refuses a reused document id, so a blind repeat would have failed the test.
    assert len(adds) == (1 if served else 2)
    assert len(server.namespaces[_tag(adapter)]) == 1
    assert "32k" in "\n".join(_texts(result))


def test_compose_does_not_drop_search_hit_matching_unshown_profile_tail() -> None:
    from cogmembench.substrate.supermemory_natural import _compose

    filler = " ".join(f"word{i}" for i in range(55))
    target = "Decision alpha approved budget forty-two thousand."
    static = [
        {"id": "p1", "memory": filler},
        {"id": "p2", "memory": target},  # overflows profile_cap (50% of 120 = 60 tokens)
    ]
    rows = [(target, {"id": "p2", "similarity": 0.99})]
    items, _ = _compose(static, [], rows, token_budget=120, profile_share=0.5)
    rendered = "\n".join(text for text, *_ in items)
    # p1 fills profile_cap; p2 was NOT shown in the profile pass, so search MUST show it,
    # and backfill must not duplicate it.
    assert rendered.count(target) == 1
    assert any(kind == "search" and target in text for text, kind, *_ in items)


class ServerError(FakeSupermemory):
    """Answers the first `times` requests whose path matches with HTTP `status`."""

    def __init__(self, method: str, suffix: str, *, status: int = 503, times: int = 1,
                 served: bool = False) -> None:
        super().__init__()
        self.method, self.suffix, self.status, self.times, self.served = (
            method, suffix, status, times, served
        )
        self.attempts: list[tuple[str, str]] = []
        self.searches = 0

    def request(self, method, path, body=None, *, allow_not_found=False):
        self.attempts.append((method, path))
        if path.endswith("/search") and "threshold" not in (body or {}):
            self.searches += 1
        hit = self.times and method == self.method and re.search(self.suffix, path)
        if hit and "threshold" not in (body or {}):
            self.times -= 1
            if self.served:
                super().request(method, path, body, allow_not_found=allow_not_found)
            raise RuntimeError(f"{method} {path} returned HTTP {self.status}: ")
        return super().request(method, path, body, allow_not_found=allow_not_found)


@pytest.mark.parametrize("status", [500, 502, 503, 504])
def test_a_server_error_on_a_delete_or_read_is_repeated(status: int) -> None:
    for method, suffix in (("DELETE", r"^/ns/[^/]+$"), ("POST", r"/search$"), ("GET", r"/document/[^/]+$")):
        server, clock = ServerError(method, suffix, status=status), Clock()
        adapter = _adapter(server, clock, recall="profile+search")
        adapter.reset("world")
        adapter.observe(_event("s1", 2, "the pilot budget is 32k"), 2)
        adapter.close_session("s1", 2)

        result = adapter.retrieve("pilot budget", RetrievalBudget(8, 1200), 5)

        assert "32k" in "\n".join(_texts(result)), (method, suffix)
        assert server.times == 0, (method, suffix)
        # A trial's counters start after its reset, so a repeated reset delete is not counted.
        assert adapter.usage_report().metadata["server_errors_repeated"] == (method != "DELETE")


@pytest.mark.parametrize("served", [True, False])
def test_a_server_error_on_add_sends_it_again_only_if_it_did_not_arrive(served: bool) -> None:
    server = ServerError("POST", r"/document$", served=served)
    adapter = _adapter(server)
    adapter.reset("world")
    adapter.observe(_event("s1", 2, "the pilot budget is 32k"), 2)
    adapter.close_session("s1", 2)

    result = adapter.retrieve("pilot budget", RetrievalBudget(8, 1200), 5)

    adds = [path for method, path in server.attempts if method == "POST" and path.endswith("/document")]
    # The fake refuses a reused document id, so a blind repeat would have failed the test.
    assert len(adds) == (1 if served else 2)
    assert len(server.namespaces[_tag(adapter)]) == 1
    assert "32k" in "\n".join(_texts(result))
    assert adapter.usage_report().metadata["server_errors_repeated"] == 1


def test_a_lasting_server_error_still_fails_and_other_errors_are_not_repeated() -> None:
    server = ServerError("POST", r"/search$", times=99)
    adapter = _adapter(server, recall="profile+search")
    adapter.reset("world")
    adapter.observe(_event("s1", 2, "x"), 2)
    adapter.close_session("s1", 2)
    with pytest.raises(RuntimeError, match="HTTP 503"):
        adapter.retrieve("x", RetrievalBudget(8, 1200), 5)

    server = ServerError("POST", r"/search$", status=400)
    adapter = _adapter(server, recall="profile+search")
    adapter.reset("world")
    adapter.observe(_event("s1", 2, "x"), 2)
    adapter.close_session("s1", 2)
    with pytest.raises(RuntimeError, match="HTTP 400"):
        adapter.retrieve("x", RetrievalBudget(8, 1200), 5)
    assert server.searches == 1
