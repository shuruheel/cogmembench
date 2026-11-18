"""Mem0 Platform in natural mode: documented add, read through the documented search.

This adapter gives Mem0 only what a deployed agent would give it, the public events as session
conversations, and reads back only what its public search returns:

    observe        buffers the event in its session
    close_session  POST /v3/memories/add/  (Mem0 extracts memories; the call answers PENDING)
    retrieve       waits for the add events, then POST /v3/memories/search/

Nothing canonical is written, so the treatments that need canonical writes (agent-directed
capture, oracle capture) and the instrumented track (snapshot, audit export) are declared
absent in the capability manifest and raise ``UnsupportedCapabilityError``.

API basis. Every call follows the public Mem0 Platform documentation as read on 2026-11-17.
No request was made to the service while this adapter was written, and no live run has been
made with it. Every request and response shape below is unverified until the first live call.

    POST /v3/memories/add/  (``messages``, ``user_id``, ``metadata``, ``infer``,
        ``observation_date``, ``timestamp`` in Unix seconds; answers ``{event_id, status}``)
        https://docs.mem0.ai/api-reference/memory/add-memories
    GET /v1/event/{event_id}/  (``status`` PENDING | RUNNING | SUCCEEDED | FAILED, ``results``,
        ``latency`` in milliseconds, ``error``)
        https://docs.mem0.ai/api-reference/events/get-event
    POST /v3/memories/search/  (``query``, ``filters`` with ``AND``/``OR`` and ``gte``/``lte``,
        ``top_k`` default 10, ``threshold``, ``rerank``, ``reference_date``)
        https://docs.mem0.ai/api-reference/memory/search-memories
    POST /v3/memories/  (list; ``filters``, ``page``, ``page_size``; ``{count, next, results}``)
        https://docs.mem0.ai/api-reference/memory/get-memories
    DELETE /v1/memories/?user_id=  (delete a user's memories; asynchronous)
        https://docs.mem0.ai/api-reference/memory/delete-memories
    Token authentication: ``Authorization: Token <key>``

Each call lives in one small method (``_add``, ``_event``, ``_search``, ``_list_count``,
``_part_listed``, ``_delete_user_memories``) so that a correction after the first live call touches one place.

Isolation is one Mem0 user per benchmark namespace, ``<user_prefix>-<sha256(namespace)[:32]>``.
``reset`` deletes that user's memories, waits for the delete event, and then confirms that the
list endpoint counts nothing and a search returns nothing.

Logical time is mapped to calendar dates (``base_date`` + N days). A session's date is the date
of its first event; it is sent as ``observation_date``, as ``timestamp`` (which backdates the
memory's ``created_at``) and as metadata. A read's as-of time is ``known_at`` when the
checkpoint names one, else the read's own time. The search filters on ``created_at`` up to the
as-of date and sets ``reference_date`` to it; the adapter then checks every result again,
because the documentation does not say how a memory that a later session updated is dated.
Mem0 search has no valid-time parameter, so ``valid_at`` is not sent.
"""

from __future__ import annotations

import os
import time
import urllib.error
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

from ..scenarios.schema import Event
from .adapter import (
    CapabilityManifest,
    ClockMode,
    EvidenceMode,
    IsolationError,
    RetrievalBudget,
    RetrievalRepresentation,
    RetrievalResult,
    RetrievedArtifact,
    SubstrateError,
    UsageFidelity,
    UsageReport,
)
from .natural_common import (
    DATE_FIELD,
    EMPTINESS_PROBE,
    PART_FIELD,
    STALL_ATTEMPTS,
    TIMESTAMP_FIELD,
    NaturalVendorBase,
    check_common_settings,
    check_extra,
    external_id,
    fit_texts,
    parse_instant,
    require_safe_base_url,
    settings_from_json,
    settings_manifest,
)
from .vendors import HTTPJSONTransport, JSONTransport

SETTINGS_ENV = "COGMEMBENCH_MEM0_NATURAL"
API_KEY_ENV = "MEM0_API_KEY"
# MEM0_BASE_URL already names the self-hosted OSS server used by ``mem0-oss``.
BASE_URL_ENV = "MEM0_PLATFORM_BASE_URL"
DEFAULT_BASE_URL = "https://api.mem0.ai"
RESERVED_SEARCH_FIELDS = frozenset({"query", "filters", "top_k", "reference_date"})
RESERVED_ADD_FIELDS = frozenset(
    {"messages", "user_id", "metadata", "observation_date", "timestamp", "infer"}
)
EVENT_DONE = "SUCCEEDED"
EVENT_FAILED = "FAILED"
MEMORY_EVENTS = ("ADD", "UPDATE", "DELETE", "NONE")


@dataclass(frozen=True)
class Mem0NaturalSettings:
    """Read and write shape. Defaults are the documented product defaults."""

    search_limit: int = 10
    infer: bool = True
    # Prefix each memory with its session date, as "[YYYY-MM-DD] memory".
    show_dates: bool = True
    send_reference_date: bool = True
    evidence_max_tokens: int = 1200
    # Stop submitting sessions once this many tokens of session text have been sent in this
    # process, counted with the benchmark's counter. ``None`` disables the guard.
    max_ingest_tokens: int | None = None
    processing_timeout_seconds: float = 900.0
    reset_timeout_seconds: float = 300.0
    poll_seconds: float = 5.0
    # Mem0 documents that SUCCEEDED can arrive before temporal ranking signals are ready.
    settle_seconds: float = 0.0
    base_date: str = "2030-01-01"
    user_prefix: str = "sessions"
    search_extra: dict[str, Any] = field(default_factory=dict)
    # Extra add fields, for example {"enable_graph": true}; reserved keys are refused.
    add_extra: dict[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        if not 1 <= int(self.search_limit) <= 100:
            raise ValueError("search_limit must be between 1 and 100")
        if float(self.settle_seconds) < 0:
            raise ValueError("settle_seconds cannot be negative")
        check_common_settings(self)
        check_extra(self.search_extra, RESERVED_SEARCH_FIELDS, "search_extra")
        check_extra(self.add_extra, RESERVED_ADD_FIELDS, "add_extra")

    @classmethod
    def from_json(cls, raw: str | None) -> Mem0NaturalSettings:
        return settings_from_json(cls, raw, SETTINGS_ENV)

    def to_manifest(self) -> dict[str, Any]:
        return settings_manifest(self)


class Mem0NaturalAdapter(NaturalVendorBase):
    """Automatic-capture substrate backed by Mem0 Platform's own write and read paths."""

    adapter_name = "mem0-natural"
    adapter_version = "platform-v3-add+search-v1"
    # Process-wide: the runner builds a new adapter for every trial and the budget is per run.
    ingest_tokens_submitted = 0
    _write_suffixes = ("/memories/add/",)

    def __init__(
        self,
        base_url: str = DEFAULT_BASE_URL,
        *,
        api_key: str | None = None,
        settings: Mem0NaturalSettings | None = None,
        transport: JSONTransport | None = None,
        sleep: Callable[[float], None] = time.sleep,
        monotonic: Callable[[], float] = time.monotonic,
    ) -> None:
        self._host = require_safe_base_url(base_url, self.adapter_name)
        if transport is None and not api_key:
            raise RuntimeError(f"mem0-natural requires {API_KEY_ENV}")
        # The key goes to the transport only, so no manifest, usage report or error built
        # here can contain it.
        http = transport or HTTPJSONTransport(
            base_url,
            headers={
                "Authorization": f"Token {api_key}",
                "Accept": "application/json",
                "User-Agent": "memory-adapter/1.0 (python-urllib)",
            },
            timeout=120,
        )
        self._init_common(settings or Mem0NaturalSettings(), http, sleep, monotonic)
        self._start_trial()

    @classmethod
    def from_env(cls, base_url: str | None = None) -> Mem0NaturalAdapter:
        api_key = os.getenv(API_KEY_ENV, "").strip()
        if not api_key:
            raise RuntimeError(f"mem0-natural requires {API_KEY_ENV}")
        return cls(
            base_url or os.getenv(BASE_URL_ENV) or DEFAULT_BASE_URL,
            api_key=api_key,
            settings=Mem0NaturalSettings.from_json(os.getenv(SETTINGS_ENV)),
        )

    def _start_trial(self) -> None:
        self._start_common()
        self._events_polled = 0
        self._memory_events = dict.fromkeys(MEMORY_EVENTS, 0)
        # Memory id -> latest session timestamp that added or updated it.
        self._touched: dict[str, int] = {}
        self._event_session: dict[str, int] = {}
        self._touch_map_unverified = False
        # Latest session timestamp whose add event named no memory ids: it may have updated
        # any memory, so no earlier-dated read can show a result once it has been submitted.
        self._unverified_through = 0
        self._adds_assumed_accepted = 0
        self._results_admitted = 0

    # ── isolation ────────────────────────────────────────────────────────────

    def reset(self, namespace: str) -> None:
        if not namespace.strip():
            raise IsolationError("namespace must be non-empty")
        user_id = external_id(self.settings.user_prefix, namespace)
        deadline = self._deadline()
        self._delete_user_memories(user_id, deadline)
        while not self._user_empty(user_id):
            if self._past(deadline):
                raise IsolationError(
                    f"Mem0 user {user_id} still holds memories "
                    f"{self.settings.reset_timeout_seconds:.0f}s after they were deleted"
                )
            self._wait()
        self._namespace = namespace
        self._external = user_id
        self._start_trial()

    def _delete_user_memories(self, user_id: str, deadline: float) -> None:
        """``DELETE /v1/memories/?user_id=``; asynchronous, so its event is awaited."""
        result = self._request("DELETE", f"/v1/memories/?user_id={user_id}", allow_not_found=True)
        event_id = result.get("event_id") if isinstance(result, dict) else None
        if not event_id:
            return
        while True:
            event = self._event(str(event_id))
            status = str(event.get("status") or "")
            if status == EVENT_DONE:
                return
            if status == EVENT_FAILED:
                raise IsolationError(
                    f"deleting the memories of Mem0 user {user_id} failed: "
                    f"{str(event.get('error'))[:300]}"
                )
            if self._past(deadline):
                raise IsolationError(f"deleting the memories of Mem0 user {user_id} timed out")
            self._wait()

    def _user_empty(self, user_id: str) -> bool:
        if self._list_count(user_id):
            return False
        found = self._search_raw(
            {"query": EMPTINESS_PROBE, "filters": {"AND": [{"user_id": user_id}]}, "top_k": 1,
             "threshold": 0}
        )
        return not found

    def _list_count(self, user_id: str) -> int:
        """``POST /v3/memories/``: how many memories the user holds."""
        result = self._request(
            "POST",
            "/v3/memories/",
            {"filters": {"AND": [{"user_id": user_id}]}, "page": 1, "page_size": 1},
            allow_not_found=True,
        )
        if result is None:
            return 0
        if isinstance(result, list):
            return len(result)
        if not isinstance(result, dict):
            raise SubstrateError("POST /v3/memories/ returned no listing")
        count = result.get("count")
        if isinstance(count, int) and not isinstance(count, bool):
            return count
        return len(result.get("results") or [])

    def _part_listed(self, user_id: str, part: str) -> bool | None:
        """Whether the user lists a memory of this session part; ``None`` when it cannot tell.

        The listing is filtered on the part, but whether the service applies a metadata filter
        is unverified. A listed row counts only when its own metadata names the part; rows that
        do not carry the part mean the filter was ignored or the metadata was dropped.
        """
        result = self._request(
            "POST",
            "/v3/memories/",
            {
                "filters": {"AND": [{"user_id": user_id}, {"metadata": {PART_FIELD: part}}]},
                "page": 1,
                "page_size": 1,
            },
            allow_not_found=True,
        )
        if result is None:
            return False
        rows = result if isinstance(result, list) else (result or {}).get("results")
        if not isinstance(rows, list):
            raise SubstrateError("POST /v3/memories/ returned no listing")
        if not rows:
            return False
        for row in rows:
            metadata = row.get("metadata") if isinstance(row, dict) else None
            if isinstance(metadata, dict) and metadata.get(PART_FIELD) == part:
                return True
        return None

    # ── write path ───────────────────────────────────────────────────────────

    def _submit(self, session_id: str, part: int, events: list[Event], logical_time: int) -> None:
        _, user_id = self._require_namespace()
        part_key = f"{session_id}#p{part}"
        body = {
            **self.settings.add_extra,
            "messages": [
                {
                    "role": "assistant" if event.role == "assistant" else "user",
                    "content": event.content,
                }
                for event in events
            ],
            "user_id": user_id,
            "metadata": {
                DATE_FIELD: self._date(logical_time).isoformat(),
                TIMESTAMP_FIELD: self._timestamp(logical_time),
                PART_FIELD: part_key,
            },
            "infer": self.settings.infer,
            "observation_date": self._date(logical_time).isoformat(),
            "timestamp": self._timestamp(logical_time),
        }
        event_id = self._add(user_id, part_key, body)
        if event_id is None:
            # The stalled add was taken as accepted because the user already lists a memory
            # of this part. Its event is unknown: nothing is polled or timed, and what it
            # updated is not in the touch map.
            self._adds_assumed_accepted += 1
            self._touch_map_unverified = True
            self._unverified_through = max(self._unverified_through, self._timestamp(logical_time))
            return
        self._inflight[event_id] = self._monotonic()
        self._event_session[event_id] = self._timestamp(logical_time)
        self._timer.submitted(event_id)

    def _add(self, user_id: str, part_key: str, body: dict[str, Any]) -> str | None:
        """``POST /v3/memories/add/``; returns the event id to poll.

        An add that stalls may or may not have been accepted. It is sent again only when the
        user lists no memory of that session part, and taken as accepted only when a listed
        memory names the part. A listing that cannot tell stops the trial rather than risk a
        lost or doubled session. Unverified: whether the list endpoint filters on metadata,
        and whether a pending add is listed at all.
        """
        result = None
        for attempt in range(STALL_ATTEMPTS):
            try:
                result = self._request("POST", "/v3/memories/add/", body)
                break
            except (TimeoutError, urllib.error.URLError, ConnectionError):
                self._stalled_requests += 1
                if attempt == STALL_ATTEMPTS - 1:
                    raise
                self._sleep(max(self.settings.poll_seconds, 1.0) * (attempt + 1))
                listed = self._part_listed(user_id, part_key)
                if listed is None:
                    raise SubstrateError(
                        f"Mem0: an add of {part_key} stalled and the memory listing cannot "
                        "show whether it was accepted (no listed memory names the part)"
                    ) from None
                if listed:
                    return None
        row = result[0] if isinstance(result, list) and result else result
        if not isinstance(row, dict) or not row.get("event_id"):
            raise SubstrateError(f"POST /v3/memories/add/ returned {str(result)[:300]}")
        return str(row["event_id"])

    def _event(self, event_id: str) -> dict[str, Any]:
        """``GET /v1/event/{event_id}/``."""
        self._status_polls += 1
        result = self._request("GET", f"/v1/event/{event_id}/")
        if not isinstance(result, dict):
            raise SubstrateError(f"GET /v1/event/{event_id}/ returned {str(result)[:300]}")
        return result

    def _drain_inflight(self) -> None:
        finished = 0
        while self._inflight:
            event_id = next(iter(self._inflight))
            event = self._event(event_id)
            self._events_polled += 1
            status = str(event.get("status") or "")
            latency = event.get("latency")
            server = (
                float(latency) / 1000.0
                if isinstance(latency, (int, float)) and not isinstance(latency, bool)
                else None
            )
            self._timer.polled(event_id, ready=status in {EVENT_DONE, EVENT_FAILED}, server_seconds=server)
            if status == EVENT_FAILED:
                raise SubstrateError(
                    f"Mem0 failed to process add event {event_id}: {str(event.get('error'))[:300]}"
                )
            if status == EVENT_DONE:
                del self._inflight[event_id]
                self._record_results(event_id, event.get("results"))
                finished += 1
                continue
            self._wait_or_fail(event_id, status)
            self._wait()
        if finished and self.settings.settle_seconds:
            self._sleep(self.settings.settle_seconds)

    def _record_results(self, event_id: str, results: Any) -> None:
        """Note which memories each session added or updated, by the session's date."""
        session = self._event_session.pop(event_id, 0)
        rows = results if isinstance(results, list) else []
        # Results with no rows, or a row without a memory id, leave the touch map incomplete.
        if not rows or not all(isinstance(row, dict) and row.get("id") for row in rows):
            self._touch_map_unverified = True
            self._unverified_through = max(self._unverified_through, session)
        for row in rows:
            if not isinstance(row, dict) or not row.get("id"):
                continue
            kind = str(row.get("event") or (row.get("metadata") or {}).get("event") or "NONE")
            kind = kind.upper() if kind.upper() in MEMORY_EVENTS else "NONE"
            self._memory_events[kind] += 1
            if kind in {"ADD", "UPDATE"}:
                memory_id = str(row["id"])
                self._touched[memory_id] = max(self._touched.get(memory_id, 0), session)

    # ── read path ────────────────────────────────────────────────────────────

    def retrieve(
        self,
        query: str,
        budget: RetrievalBudget,
        logical_time: int,
        valid_at: int | None = None,
        known_at: int | None = None,
    ) -> RetrievalResult:
        namespace, user_id = self._require_namespace()
        self._advance(logical_time)
        self._drain()
        as_of_time = known_at if known_at is not None else logical_time
        rows = self._admit(self._search(user_id, query, as_of_time), as_of_time)
        self._retrieval_sequence += 1
        token_budget = budget.max_context_tokens or self.settings.evidence_max_tokens
        texts, truncated = fit_texts(
            [text for text, _ in rows], min(budget.max_items, self.settings.search_limit),
            token_budget,
        )
        items = tuple(
            RetrievedArtifact(
                self._artifact(namespace, logical_time, index, text),
                score=_score(rows[index][1], index),
                metadata={"rendered_by": "mem0 search", "result_id": str(rows[index][1].get("id") or "")},
            )
            for index, text in enumerate(texts)
        )
        return RetrievalResult(query, logical_time, items, truncated=truncated)

    def _search(self, user_id: str, query: str, as_of_time: int) -> list[dict[str, Any]]:
        """``POST /v3/memories/search/``, restricted to memories created by the as-of date."""
        self._reads += 1
        as_of_date = self._date(as_of_time).isoformat()
        body: dict[str, Any] = {
            **self.settings.search_extra,
            "query": query,
            "filters": {"AND": [{"user_id": user_id}, {"created_at": {"lte": as_of_date}}]},
            "top_k": self.settings.search_limit,
        }
        if self.settings.send_reference_date:
            body["reference_date"] = as_of_date
        return self._search_raw(body)

    def _search_raw(self, body: dict[str, Any]) -> list[dict[str, Any]]:
        result = self._request("POST", "/v3/memories/search/", body, allow_not_found=True)
        if result is None:
            return []
        rows = result.get("results") if isinstance(result, dict) else result
        if not isinstance(rows, list):
            raise SubstrateError("POST /v3/memories/search/ returned no results list")
        return [row for row in rows if isinstance(row, dict)]

    def _admit(self, rows: list[dict[str, Any]], as_of_time: int) -> list[tuple[str, dict[str, Any]]]:
        """Results whose every known date is at or before the as-of time, in API order."""
        as_of = self._timestamp(as_of_time)
        as_of_date = self._date(as_of_time).isoformat()
        admitted: list[tuple[str, dict[str, Any]]] = []
        for row in rows:
            text = row.get("memory")
            if not isinstance(text, str) or not text.strip():
                continue
            metadata = row.get("metadata") if isinstance(row.get("metadata"), dict) else {}
            stamp = metadata.get(TIMESTAMP_FIELD)
            stamp = stamp if isinstance(stamp, (int, float)) and not isinstance(stamp, bool) else None
            created = parse_instant(row.get("created_at"))
            if stamp is None and created is None:
                self._drop("undated")
                continue
            if stamp is not None and stamp > as_of:
                self._drop("session_after_as_of")
                continue
            if created is not None and created.date().isoformat() > as_of_date:
                self._drop("created_after_as_of")
                continue
            if self._touched.get(str(row.get("id") or ""), 0) > as_of:
                self._drop("updated_by_later_session")
                continue
            if self._unverified_through > as_of:
                # A later session's add named no memory ids, so this memory may hold its value.
                self._drop("later_update_unverified")
                continue
            shown = text.strip()
            if self.settings.show_dates:
                day = metadata.get(DATE_FIELD) if isinstance(metadata.get(DATE_FIELD), str) else None
                day = day or (created.date().isoformat() if created else None)
                shown = f"[{day}] {shown}" if day else shown
            self._results_admitted += 1
            admitted.append((shown, row))
        return admitted

    # ── reporting ────────────────────────────────────────────────────────────

    def usage_report(self) -> UsageReport:
        if self._namespace is not None:
            self._drain(read=False)
        return UsageReport(
            fidelity=UsageFidelity.LOWER_BOUND,
            read_operations=self._reads,
            write_operations=self._parts_submitted,
            reason=(
                "Mem0 does not report extraction, embedding or search tokens per request; "
                "only the adapter's own operation counts are known"
            ),
            metadata={
                "mem0_user_id": self._external,
                "events_polled": self._events_polled,
                "status_polls": self._status_polls,
                "submitted_content_tokens": self._tokens_submitted,
                "memory_events": dict(self._memory_events),
                "results_admitted": self._results_admitted,
                "results_dropped": dict(self._dropped),
                "touch_map_unverified": self._touch_map_unverified,
                "stalled_requests_repeated": self._stalled_requests,
                "adds_assumed_accepted": self._adds_assumed_accepted,
                "capture_timing": self._timer.summary(),
                "settings": self.settings.to_manifest(),
            },
        )

    def capability_manifest(self) -> CapabilityManifest:
        settings = self.settings
        return CapabilityManifest(
            adapter_name=self.adapter_name,
            adapter_version=self.adapter_version,
            clock_mode=ClockMode.MAPPED,
            snapshot=False,
            branching=False,
            audit_export=False,
            agent_directed_capture=False,
            oracle_capture=False,
            usage_fidelity=UsageFidelity.LOWER_BOUND,
            asynchronous_ingestion=True,
            notes=(
                (
                    "public events are sent as dated session conversations through "
                    f"POST /v3/memories/add/ (infer: {str(settings.infer).lower()}) and "
                    "processed by Mem0; no canonical benchmark record is written"
                ),
                (
                    f"recall is POST /v3/memories/search/ with top_k {settings.search_limit} and "
                    "the service's default threshold and rerank; results are shown in API order "
                    "within the read's item and token budget"
                ),
                f"logical time N is mapped to {settings.base_date} + N days",
                (
                    "as-of time: the search filters created_at up to the as-of date and sets "
                    "reference_date to it; the adapter also drops any result dated later, "
                    "updated by a later session, or carrying no date"
                ),
                "Mem0 search has no valid-time parameter; valid_at is not sent",
                "isolation is one Mem0 user per trial, emptied and verified at reset",
                (
                    f"API v3 at {self._host}, implemented from the public documentation; "
                    "no live call has been made"
                ),
            ),
            evidence_mode=EvidenceMode.NATIVE,
            automatic_capture=True,
            revision=False,
            relations=False,
            retrieval_representation=RetrievalRepresentation.CONTENT,
        )


def _score(row: dict[str, Any], index: int) -> float:
    value = row.get("score")
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return float(value)
    return 1.0 / (index + 1)
