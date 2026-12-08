"""Supermemory in natural mode: documented ingestion, read through the documented search.

This adapter gives Supermemory only what a deployed agent would give it, the public events as
session transcripts, and reads back only what its public search returns:

    observe        buffers the event in its session
    close_session  POST /ns/{namespace}/document  (Supermemory chunks, embeds and extracts memories)
    retrieve       waits for processing, then POST /ns/{namespace}/search

Nothing canonical is written, so the treatments that need canonical writes (agent-directed
capture, oracle capture) and the instrumented track (snapshot, audit export) are declared
absent in the capability manifest and raise ``UnsupportedCapabilityError``.

API basis. Every call follows the public Supermemory documentation as read on 2026-11-11 and
checked again, field by field, on 2026-11-12. The documentation's OpenAPI is ``version: 5.0.0``
and has renamed the v3/v4 "container tag" to "namespace"; the values are the same and the
namespace is part of the URL path. The request bodies of add and search reject unknown keys.
No request was made to the service while this adapter was written, and no live run has been
made with it.

    POST /ns/{namespace}/document  (API v5; add a document, ``date``, ``metadata``, ``dreaming``)
        https://supermemory.ai/docs/v5/api-reference/ingest/add-document
        https://supermemory.ai/docs/ingestion/add-memories
    GET /ns/{namespace}/document/{id}  (API v5; ``system.status``, ``system.dreamingStatus``)
        https://supermemory.ai/docs/v5/api-reference/content-management/get-document
        https://supermemory.ai/docs/concepts/how-it-works
        https://supermemory.ai/docs/ingestion/batch-ingest-historical-data
    POST /ns/{namespace}/search  (API v5; ``filter``, ``searchMode``, ``include``)
        https://supermemory.ai/docs/v5/api-reference/recall-search/search-memories
        https://supermemory.ai/docs/recall/search
        https://supermemory.ai/docs/concepts/filtering
    DELETE /ns/{namespace}  (API v5; delete a namespace and its content)
        https://supermemory.ai/docs/v5/api-reference/namespaces/delete-namespace
    POST /ns/{namespace}/list/documents  (API v5; list the documents of a namespace)
        https://supermemory.ai/docs/v5/api-reference/content-management/list-resources
    Bearer authentication, key scopes and the 429 rate limit
        https://supermemory.ai/docs/authentication
    Meters and list prices
        https://supermemory.ai/docs/overview/billing

Each call lives in one small method (``_add_document``, ``_document_state``, ``_search``,
``_delete_namespace``, ``_namespace_empty``) so that a correction after the first live run
touches one place.

Isolation is one Supermemory namespace per benchmark namespace. ``reset`` deletes that
namespace, then confirms that it lists no document and that a search returns nothing.

Logical time is mapped to calendar dates (``base_date`` + N days), as in the MindGraph natural
adapter. A session's date is the date of its first event; it is sent as the document ``date``
and as numeric metadata. A read's as-of date is the date of ``known_at`` when the checkpoint
names one, else of the read itself. The search carries a metadata filter for that date, and the
adapter checks the date of every returned result again, because the documentation does not say
whether the filter covers memories derived from more than one document.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import time
import urllib.error
import urllib.parse
from collections.abc import Callable
from contextlib import nullcontext
from dataclasses import dataclass, field, fields
from datetime import date, datetime, timedelta, timezone
from typing import Any

from ..scenarios.schema import Event
from ..telemetry.tokens import count_tokens, count_words, joined_tokens, truncate_joined
from .adapter import (
    CapabilityManifest,
    ClockMode,
    ClockOrderError,
    EvidenceMode,
    IsolationError,
    RetrievalBudget,
    RetrievalRepresentation,
    RetrievalResult,
    RetrievedArtifact,
    SnapshotResult,
    SubstrateError,
    UnsupportedCapabilityError,
    UsageFidelity,
    UsageReport,
)
from .capture_timing import CaptureTimer
from .schema import (
    ArtifactKind,
    AuditReceipt,
    CognitiveArtifact,
    CognitiveRelation,
    EpistemicStatus,
    RelationKind,
    TimeInterval,
    Visibility,
)
from .vendors import HTTPJSONTransport, JSONTransport

SETTINGS_ENV = "COGMEMBENCH_SUPERMEMORY_NATURAL"
API_KEY_ENV = "SUPERMEMORY_API_KEY"
BASE_URL_ENV = "SUPERMEMORY_BASE_URL"
DEFAULT_BASE_URL = "https://api.supermemory.ai"
LOOPBACK_HOSTS = frozenset({"127.0.0.1", "localhost", "::1"})

SEARCH_MODES = ("hybrid", "memories", "chunks")
DREAMING_MODES = ("dynamic", "instant")
# How a read gives the agent its memory. The documentation's "full context pattern" calls the
# profile and the search together and lays them out under these three headings.
RECALL_MODES = ("profile+search", "search")
STATIC_HEADING = "User Background:"
DYNAMIC_HEADING = "Current Context:"
SEARCH_HEADING = "Relevant Memories:"
# A dynamic profile entry starts with the date it was formed: "[2026-10-02] ...".
DYNAMIC_DATE = re.compile(r"^\[(\d{4}-\d{2}-\d{2})\]")
# Search fields the adapter sets itself. Letting a setting replace one would change the
# namespace scope, the as-of filter or the date check without saying so.
RESERVED_SEARCH_FIELDS = frozenset({"query", "filter", "include", "limit", "searchMode"})
NAMESPACE_PATTERN = re.compile(r"^[a-zA-Z0-9_:-]+$")
NAMESPACE_MAX_LENGTH = 100
# Metadata written on every session document. The numeric field exists because the search
# filter compares numbers only; the documentation's own example filters on a Unix timestamp.
DATE_FIELD = "session_date"
TIMESTAMP_FIELD = "session_timestamp"
# A search needs a query. With ``threshold: 0`` every stored memory or chunk qualifies, so this
# query is only a way to ask whether the namespace still holds anything.
EMPTINESS_PROBE = "any stored content"
# The API key's documented default rate limit is 500 requests per minute, answered with 429.
RATE_LIMIT_ATTEMPTS = 5
# A request that stalls (a timeout or a dropped connection) is tried this many times.
STALL_ATTEMPTS = 8
# A transient server error (HTTP 500, 502, 503 or 504) is tried this many times. On 2026-12-07
# one benchmark ingestion ended on a 500 from a namespace delete and the next on a 503 from a
# document add; the third attempt, unchanged, completed.
SERVER_ERROR_ATTEMPTS = 6
_SERVER_ERROR = re.compile(r"HTTP (?:500|502|503|504)\b")


class TransientServerError(RuntimeError):
    """A document add answered with a transient server error: it may or may not have arrived."""


@dataclass(frozen=True)
class SupermemoryNaturalSettings:
    """Read and write shape. Defaults are the documented product defaults."""

    # ``profile+search`` is the documented way to give an agent its memory: the profile
    # (static and dynamic facts) is put in the context and a search supplies what is relevant
    # to the question. ``search`` reads the search alone.
    recall: str = "profile+search"
    # The profile takes at most this share of the read budget; the search gets the rest, and
    # whatever the search leaves goes back to the profile. The documentation gives no rule.
    profile_budget_share: float = 0.5
    # ``hybrid`` returns extracted memories and source chunks together.
    search_mode: str = "hybrid"
    search_limit: int = 10
    # Read budget when a checkpoint supplies none.
    evidence_max_tokens: int = 1200
    # ``dynamic`` is the documented default and the mode the documentation prefers for
    # quality: related documents are grouped before memories are formed, which can take
    # minutes. ``instant`` forms memories for each document on its own, finishes sooner and
    # bills one extra operation per document.
    dreaming: str = "dynamic"
    # Stop submitting sessions once this many tokens of session text have been sent in this
    # process, counted with the benchmark's token counter (Supermemory bills with its own).
    # The tested agent's cost cap does not cover ingestion. ``None`` disables the guard.
    max_ingest_tokens: int | None = None
    processing_timeout_seconds: float = 900.0
    reset_timeout_seconds: float = 120.0
    poll_seconds: float = 5.0
    base_date: str = "2030-01-01"
    # The Supermemory namespace is "<namespace_prefix>-<hash of the benchmark namespace>".
    # Neutral on purpose: the name is visible to the service, and it should not say what the
    # documents are for.
    namespace_prefix: str = "sessions"
    # Extra search fields, forwarded verbatim (for example {"rerank": "order"}).
    search_extra: dict[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        if self.search_mode not in SEARCH_MODES:
            raise ValueError(f"search_mode must be one of {SEARCH_MODES}")
        if self.dreaming not in DREAMING_MODES:
            raise ValueError(f"dreaming must be one of {DREAMING_MODES}")
        if self.recall not in RECALL_MODES:
            raise ValueError(f"recall must be one of {RECALL_MODES}")
        if not 0.0 <= float(self.profile_budget_share) <= 1.0:
            raise ValueError("profile_budget_share must be between 0 and 1")
        if not 1 <= int(self.search_limit) <= 100:
            raise ValueError("search_limit must be between 1 and 100")
        if int(self.evidence_max_tokens) <= 0:
            raise ValueError("evidence_max_tokens must be positive")
        if self.max_ingest_tokens is not None and int(self.max_ingest_tokens) <= 0:
            raise ValueError("max_ingest_tokens must be positive")
        for name in ("processing_timeout_seconds", "reset_timeout_seconds"):
            if float(getattr(self, name)) <= 0:
                raise ValueError(f"{name} must be positive")
        if float(self.poll_seconds) < 0:
            raise ValueError("poll_seconds cannot be negative")
        if not NAMESPACE_PATTERN.match(self.namespace_prefix) or len(self.namespace_prefix) > 60:
            raise ValueError("namespace_prefix must be 1 to 60 letters, digits, '_', ':' or '-'")
        if not isinstance(self.search_extra, dict):
            raise TypeError("search_extra must be a JSON object")
        reserved = sorted(set(self.search_extra) & RESERVED_SEARCH_FIELDS)
        if reserved:
            raise ValueError(f"search_extra cannot set {reserved}; the adapter sets them")
        date.fromisoformat(self.base_date)

    @classmethod
    def from_json(cls, raw: str | None) -> SupermemoryNaturalSettings:
        if not raw or not raw.strip():
            return cls()
        data = json.loads(raw)
        if not isinstance(data, dict):
            raise TypeError(f"{SETTINGS_ENV} must be a JSON object")
        unknown = sorted(set(data) - {item.name for item in fields(cls)})
        if unknown:
            raise ValueError(f"unknown {SETTINGS_ENV} settings: {unknown}")
        return cls(**data)

    def to_manifest(self) -> dict[str, Any]:
        return {item.name: getattr(self, item.name) for item in fields(self)}


class IngestBudgetExceeded(SubstrateError):
    """More session text was submitted than ``max_ingest_tokens`` allows."""


class SupermemoryNaturalAdapter:
    """Automatic-capture substrate backed by Supermemory's own write and read paths."""

    # Process-wide, because the runner builds a new adapter for every trial and the budget
    # is for the run. Once exceeded, every later trial fails before it submits anything.
    ingest_tokens_submitted = 0

    adapter_name = "supermemory-natural"
    adapter_version = "v5-document+search-v1"

    def __init__(
        self,
        base_url: str = DEFAULT_BASE_URL,
        *,
        api_key: str | None = None,
        settings: SupermemoryNaturalSettings | None = None,
        transport: JSONTransport | None = None,
        sleep: Callable[[float], None] = time.sleep,
        monotonic: Callable[[], float] = time.monotonic,
    ) -> None:
        parsed = urllib.parse.urlparse(base_url)
        self._host = parsed.hostname or ""
        if parsed.scheme != "https" and self._host not in LOOPBACK_HOSTS:
            raise ValueError(
                "supermemory-natural sends an API key and only uses https, or a loopback address"
            )
        if transport is None and not api_key:
            raise RuntimeError(f"supermemory-natural requires {API_KEY_ENV}")
        self.settings = settings or SupermemoryNaturalSettings()
        # The key is handed to the transport and is not kept on the adapter, so it cannot
        # reach a manifest, a usage report or an error message built here.
        self.http = transport or HTTPJSONTransport(
            base_url,
            headers={
                "Authorization": f"Bearer {api_key}",
                "User-Agent": "memory-adapter/1.0 (python-urllib)",
            },
            timeout=120,
        )
        self._sleep = sleep
        self._monotonic = monotonic
        self._base_date = date.fromisoformat(self.settings.base_date)
        self._namespace: str | None = None
        self._tag: str | None = None
        self._start_trial()

    @classmethod
    def from_env(cls, base_url: str | None = None) -> SupermemoryNaturalAdapter:
        api_key = os.getenv(API_KEY_ENV, "").strip()
        if not api_key:
            raise RuntimeError(f"supermemory-natural requires {API_KEY_ENV}")
        return cls(
            base_url or os.getenv(BASE_URL_ENV) or DEFAULT_BASE_URL,
            api_key=api_key,
            settings=SupermemoryNaturalSettings.from_json(os.getenv(SETTINGS_ENV)),
        )

    # ── trial state ──────────────────────────────────────────────────────────

    def _start_trial(self) -> None:
        self._last_logical_time = 0
        self._open: dict[str, list[Event]] = {}
        self._inflight: dict[str, float] = {}
        self._session_parts: dict[str, int] = {}
        self._documents_submitted = 0
        self._tokens_submitted = 0
        self._status_polls = 0
        self._reads = 0
        self._retrieval_sequence = 0
        self._results = {"memory": 0, "chunk": 0}
        self._dropped_after_as_of = 0
        self._dropped_undated = 0
        self._latest_submitted = 0
        self._stalled_requests = 0
        self._server_errors = 0
        self._profile_reads = 0
        self._profile_entries = {"static": 0, "dynamic": 0}
        self._profile_dropped_later = 0
        self._timer = CaptureTimer(self._monotonic)

    def _require_namespace(self) -> tuple[str, str]:
        if self._namespace is None or self._tag is None:
            raise IsolationError("reset(namespace) must be called before use")
        return self._namespace, self._tag

    def _advance(self, logical_time: int) -> None:
        if isinstance(logical_time, bool) or not isinstance(logical_time, int) or logical_time < 0:
            raise ClockOrderError("logical_time must be a non-negative integer")
        if logical_time < self._last_logical_time:
            raise ClockOrderError(
                f"logical time moved backward: {logical_time} < {self._last_logical_time}"
            )
        self._last_logical_time = logical_time

    def _date(self, logical_time: int) -> date:
        return self._base_date + timedelta(days=int(logical_time))

    def _timestamp(self, logical_time: int) -> int:
        """Unix seconds at 00:00 UTC of the logical time's date."""
        day = self._date(logical_time)
        return int(datetime(day.year, day.month, day.day, tzinfo=timezone.utc).timestamp())

    def _tag_for(self, namespace: str) -> str:
        """The Supermemory namespace for a benchmark namespace.

        Benchmark namespaces are free text; Supermemory allows letters, digits, ``_``, ``:``
        and ``-``, up to 100 characters. A hash keeps the mapping one-to-one and repeatable,
        so a later ``reset`` of the same benchmark namespace finds what an earlier trial left.
        """
        digest = hashlib.sha256(namespace.encode()).hexdigest()[:32]
        return f"{self.settings.namespace_prefix}-{digest}"

    def _request(
        self, method: str, path: str, body: Any = None, *, allow_not_found: bool = False
    ) -> Any:
        """One API request, repeated while the rate limit answers 429 or a read stalls.

        A request that changes nothing (a status poll, a search, a profile read, a listing,
        a delete of what is already gone) is repeated when the connection times out or drops:
        on the first live call, 2026-11-12, one status poll hung for over a minute and the
        next answered in 0.2 s. A transient server error (500, 502, 503, 504) is repeated the
        same way, with a longer wait. Adding a document is not repeated here; ``_add_document``
        checks whether it arrived first.
        """
        repeatable = method in {"GET", "DELETE"} or not path.endswith("/document")
        limited = stalled = failed = 0
        while True:
            try:
                return self.http.request(method, path, body, allow_not_found=allow_not_found)
            except RuntimeError as exc:
                if _SERVER_ERROR.search(str(exc)):
                    if not repeatable:
                        raise TransientServerError(str(exc)) from exc
                    failed += 1
                    if failed >= SERVER_ERROR_ATTEMPTS:
                        raise
                    self._server_errors += 1
                    self._sleep(min(60.0, max(self.settings.poll_seconds, 1.0) * 2**failed))
                    continue
                limited += 1
                if "HTTP 429" not in str(exc) or limited >= RATE_LIMIT_ATTEMPTS:
                    raise
                self._sleep(max(self.settings.poll_seconds, 1.0) * limited)
            except (TimeoutError, urllib.error.URLError, ConnectionError):
                stalled += 1
                if not repeatable or stalled >= STALL_ATTEMPTS:
                    raise
                self._stalled_requests += 1
                self._sleep(max(self.settings.poll_seconds, 1.0) * stalled)

    # ── isolation ────────────────────────────────────────────────────────────

    def reset(self, namespace: str) -> None:
        if not namespace.strip():
            raise IsolationError("namespace must be non-empty")
        tag = self._tag_for(namespace)
        deadline = self._monotonic() + self.settings.reset_timeout_seconds
        self._delete_namespace(tag, deadline)
        while not self._namespace_empty(tag):
            if self._monotonic() > deadline:
                raise IsolationError(
                    f"Supermemory namespace {tag} still holds content "
                    f"{self.settings.reset_timeout_seconds:.0f}s after it was deleted"
                )
            self._sleep(self.settings.poll_seconds)
        self._namespace = namespace
        self._tag = tag
        self._start_trial()

    def _delete_namespace(self, tag: str, deadline: float) -> None:
        """``DELETE /ns/{namespace}``: permanently delete the namespace and its content.

        404 means the namespace never existed or is already gone. 409 means it is busy, for
        example while documents are still being processed, and is retried until the deadline.
        The documentation requires an organization owner or admin key for this call.
        """
        while True:
            try:
                result = self._request("DELETE", f"/ns/{tag}", allow_not_found=True)
            except RuntimeError as exc:
                if "HTTP 409" not in str(exc) or self._monotonic() > deadline:
                    raise
                self._sleep(self.settings.poll_seconds)
                continue
            if result is None:
                return
            if not isinstance(result, dict) or result.get("status") != "deleted":
                raise IsolationError(
                    f"DELETE /ns/{tag} did not confirm the deletion: {str(result)[:300]}"
                )
            return

    def _namespace_empty(self, tag: str) -> bool:
        """No document is listed and a search at threshold 0 returns nothing.

        The listing counts documents exactly; a semantic search alone could miss content
        that scores low against the probe. The search is still made, because it is the read
        path a later checkpoint uses and it also covers memories.
        """
        listing = self._request(
            "POST", f"/ns/{tag}/list/documents?limit=1", {}, allow_not_found=True
        )
        if isinstance(listing, dict) and listing.get("documents"):
            return False
        found = self._request(
            "POST",
            f"/ns/{tag}/search",
            {
                "query": EMPTINESS_PROBE,
                "searchMode": "hybrid",
                "limit": 1,
                "threshold": 0,
                "include": {"forgotten": True},
            },
            allow_not_found=True,
        )
        return not (isinstance(found, dict) and found.get("results"))

    # ── write path ───────────────────────────────────────────────────────────

    def observe(self, event: Event, logical_time: int) -> CognitiveArtifact:
        namespace, _ = self._require_namespace()
        if event.report_time is not None and event.report_time != logical_time:
            raise ClockOrderError("event.report_time must match the observe logical_time")
        self._advance(logical_time)
        self._open.setdefault(event.session_id, []).append(event)
        event_id = event.event_id or f"event:{event.session_id}:{event.turn_id}"
        return CognitiveArtifact(
            artifact_id=event_id,
            kind=ArtifactKind.OBSERVATION,
            content=event.content,
            scenario_id=namespace,
            valid_time=TimeInterval(
                event.event_time if event.event_time is not None else logical_time
            ),
            transaction_time=TimeInterval(logical_time),
            epistemic_status=EpistemicStatus.ACCEPTED,
            actor_id=event.role,
            session_id=event.session_id,
            turn_id=event.turn_id,
            provenance_event_ids=(event_id,),
            visibility=Visibility.PUBLIC,
        )

    def close_session(self, session_id: str, logical_time: int) -> None:
        self._require_namespace()
        self._advance(logical_time)
        events = self._open.pop(session_id, None)
        if events:
            self._submit(session_id, events)

    def _context_note(self) -> str:
        # The same sentence the MindGraph natural adapter gives its extraction.
        return (
            "This record is an operations log that counts time in integer logical times. "
            f"Logical time N is the calendar date {self.settings.base_date} plus N days; "
            f"logical time 5 is {self._date(5).isoformat()}."
        )

    def _document_id(self, session_id: str) -> str:
        """A new document for every submission of a session.

        A read submits the sessions that are still open, so one session can be submitted in
        several parts. Reusing one document ID would append the later part to the earlier
        document, and the documentation does not say whether the appended text takes the
        earlier or the later date. Separate documents keep each part under its own date.
        """
        part = self._session_parts.get(session_id, 0) + 1
        self._session_parts[session_id] = part
        readable = re.sub(r"[^A-Za-z0-9_-]+", "-", session_id).strip("-")[:60] or "session"
        digest = hashlib.sha256(session_id.encode()).hexdigest()[:8]
        return f"{readable}-{digest}-p{part}"

    def _check_ingest_budget(self) -> None:
        limit = self.settings.max_ingest_tokens
        used = SupermemoryNaturalAdapter.ingest_tokens_submitted
        if limit is not None and used >= limit:
            raise IngestBudgetExceeded(
                f"{used} tokens of session text have been submitted, at or over the "
                f"{limit}-token budget; no further sessions will be submitted in this run"
            )

    def _submit(self, session_id: str, events: list[Event]) -> None:
        _, tag = self._require_namespace()
        self._check_ingest_budget()
        logical_time = int(events[0].report_time or self._last_logical_time)
        content = "\n".join(
            f"{'assistant' if event.role == 'assistant' else 'user'}: {event.content}"
            for event in events
        )
        document_id = self._add_document(tag, self._document_id(session_id), content, logical_time)
        tokens = count_words(content)
        self._documents_submitted += 1
        self._latest_submitted = max(self._latest_submitted, logical_time)
        self._tokens_submitted += tokens
        SupermemoryNaturalAdapter.ingest_tokens_submitted += tokens
        self._inflight[document_id] = self._monotonic()
        self._timer.submitted(document_id)

    def _add_document(self, tag: str, document_id: str, content: str, logical_time: int) -> str:
        """``POST /ns/{namespace}/document``: one session transcript as one dated document."""
        body = {
            "content": content,
            "id": document_id,
            "date": self._date(logical_time).isoformat(),
            "metadata": {
                "type": "conversation",
                DATE_FIELD: self._date(logical_time).isoformat(),
                TIMESTAMP_FIELD: self._timestamp(logical_time),
            },
            "supportingContext": self._context_note(),
            "dreaming": self.settings.dreaming,
        }
        result = None
        for attempt in range(STALL_ATTEMPTS):
            try:
                result = self._request("POST", f"/ns/{tag}/document", body)
                break
            except (TimeoutError, urllib.error.URLError, ConnectionError, TransientServerError) as exc:
                # The request may or may not have been accepted. A second add under the same
                # id would append to the first, so look before sending it again. On the first
                # live run, 2026-11-12, two worlds were lost to an add that stalled twice.
                if isinstance(exc, TransientServerError):
                    self._server_errors += 1
                else:
                    self._stalled_requests += 1
                if attempt == STALL_ATTEMPTS - 1:
                    raise
                self._sleep(max(self.settings.poll_seconds, 1.0) * (attempt + 1))
                found = self._request(
                    "GET",
                    f"/ns/{tag}/document/{urllib.parse.quote(document_id, safe='')}",
                    allow_not_found=True,
                )
                if isinstance(found, dict) and found.get("id"):
                    return str(found["id"])
        if not isinstance(result, dict) or not result.get("id"):
            raise SubstrateError(f"POST /ns/{tag}/document returned {str(result)[:300]}")
        return str(result["id"])

    def _document_state(self, tag: str, document_id: str) -> tuple[str, str]:
        """``GET /ns/{namespace}/document/{id}``: (``system.status``, ``system.dreamingStatus``).

        ``status`` reaches ``done`` when the chunks are searchable. Memories are ready only
        when ``dreamingStatus`` is also ``done``, which under dynamic dreaming can be minutes
        later.
        """
        self._status_polls += 1
        result = self._request(
            "GET", f"/ns/{tag}/document/{urllib.parse.quote(document_id, safe='')}"
        )
        system = result.get("system") if isinstance(result, dict) else None
        if not isinstance(system, dict):
            raise SubstrateError(f"GET /ns/{tag}/document/{document_id} returned no system block")
        return str(system.get("status") or ""), str(system.get("dreamingStatus") or "")

    def quiesce(self) -> None:
        """Deliberately lazy: processing is awaited by the next read, not after every event.

        The barrier the contract needs is "a read sees everything observed", which ``_drain``
        gives. Not waiting here also lets dynamic dreaming group the sessions that arrive
        between two reads, which is how the product is meant to be used.
        """

    def _drain(self, *, read: bool = True) -> None:
        """Submit open sessions, then wait until every document and its memories are ready.

        Only a read's wait counts as read wait; the drain before the usage report does not.
        """
        _, tag = self._require_namespace()
        with self._timer.waiting() if read else nullcontext():
            self._drain_inflight(tag)

    def _drain_inflight(self, tag: str) -> None:
        for session_id in list(self._open):
            self._submit(session_id, self._open.pop(session_id))
        while self._inflight:
            document_id, submitted_at = next(iter(self._inflight.items()))
            status, dreaming = self._document_state(tag, document_id)
            # Supermemory's document has no processing time in its documented shape.
            self._timer.polled(document_id, ready=status == "done" and dreaming == "done")
            if status == "failed" or dreaming == "failed":
                raise SubstrateError(
                    f"Supermemory failed to process document {document_id} "
                    f"(status {status or 'unknown'}, dreamingStatus {dreaming or 'unknown'})"
                )
            if status == "done" and dreaming == "done":
                del self._inflight[document_id]
                continue
            if self._monotonic() - submitted_at > self.settings.processing_timeout_seconds:
                raise SubstrateError(
                    f"document {document_id} was not ready within "
                    f"{self.settings.processing_timeout_seconds:.0f}s "
                    f"(status {status or 'unknown'}, dreamingStatus {dreaming or 'unknown'})"
                )
            self._sleep(self.settings.poll_seconds)

    # ── read path ────────────────────────────────────────────────────────────

    def retrieve(
        self,
        query: str,
        budget: RetrievalBudget,
        logical_time: int,
        valid_at: int | None = None,
        known_at: int | None = None,
    ) -> RetrievalResult:
        namespace, tag = self._require_namespace()
        self._advance(logical_time)
        self._drain()
        token_budget = budget.max_context_tokens or self.settings.evidence_max_tokens
        # What was known by then: sessions reported later are outside the answer. The search
        # API has no valid-time parameter, so ``valid_at`` reaches Supermemory only through
        # the wording of the query; the capability manifest says so.
        as_of_time = known_at if known_at is not None else logical_time
        as_of = self._timestamp(as_of_time)
        rows = self._admit(self._search(tag, query, as_of), as_of)
        self._retrieval_sequence += 1
        if self.settings.recall == "search":
            kept, truncated = _fit(rows, budget.max_items, token_budget)
            shown = [
                (
                    text,
                    "memory" if row.get("memory") else "chunk",
                    str(row.get("id") or ""),
                    _similarity(row, index),
                )
                for index, (text, row) in enumerate(kept)
            ]
        else:
            static, dynamic = self._profile(tag, as_of_time)
            shown, truncated = _compose(
                static,
                dynamic,
                rows[: budget.max_items],
                token_budget,
                self.settings.profile_budget_share,
            )
            truncated = truncated or len(rows) > budget.max_items
        items = tuple(
            RetrievedArtifact(
                CognitiveArtifact(
                    artifact_id=f"{namespace}:supermemory:{self._retrieval_sequence}:{index}",
                    kind=ArtifactKind.SOURCE,
                    content=text,
                    scenario_id=namespace,
                    valid_time=TimeInterval(logical_time),
                    transaction_time=TimeInterval(logical_time),
                    actor_id="supermemory",
                    visibility=Visibility.PUBLIC,
                ),
                score=score,
                metadata={
                    "rendered_by": f"supermemory {self.settings.recall}",
                    "result_type": kind,
                    "result_id": result_id,
                },
            )
            for index, (text, kind, result_id, score) in enumerate(shown)
        )
        return RetrievalResult(query, logical_time, items, truncated=truncated)

    def _profile(
        self, tag: str, as_of_time: int
    ) -> tuple[list[dict[str, str]], list[dict[str, str]]]:
        """``POST /ns/{namespace}/profile``: the static and dynamic entries a read may show.

        The request carries the same session-date filter as the search. A profile entry has
        only an id and its text, so the bound cannot be checked on it as it is on a search
        result. When a session later than the as-of date has been ingested, the read is a
        look back in time and the profile is the present: static entries are left out, and a
        dynamic entry is kept only when the date it starts with is inside the bound. When
        nothing later has been ingested the profile cannot hold later knowledge and is shown
        whole. Custom buckets are not read; the documented prompt layout uses these two.
        """
        self._profile_reads += 1
        result = self._request(
            "POST",
            f"/ns/{tag}/profile",
            {
                "filter": {
                    "field": TIMESTAMP_FIELD,
                    "operator": "lte",
                    "value": self._timestamp(as_of_time),
                }
            },
            allow_not_found=True,
        )
        if result is None:
            return [], []
        profile = result.get("profile") if isinstance(result, dict) else None
        if not isinstance(profile, dict):
            raise SubstrateError(f"POST /ns/{tag}/profile returned no profile")

        def entries(name: str) -> list[dict[str, str]]:
            rows = profile.get(name)
            return [
                {"id": str(row.get("id") or ""), "memory": row["memory"].strip()}
                for row in (rows if isinstance(rows, list) else [])
                if isinstance(row, dict)
                and isinstance(row.get("memory"), str)
                and row["memory"].strip()
            ]

        static, dynamic = entries("static"), entries("dynamic")
        if self._latest_submitted > as_of_time:
            bound = self._date(as_of_time).isoformat()
            inside = []
            for entry in dynamic:
                stated = DYNAMIC_DATE.match(entry["memory"])
                if stated and stated.group(1) <= bound:
                    inside.append(entry)
            self._profile_dropped_later += len(static) + len(dynamic) - len(inside)
            static, dynamic = [], inside
        self._profile_entries["static"] += len(static)
        self._profile_entries["dynamic"] += len(dynamic)
        return static, dynamic

    def _search(self, tag: str, query: str, as_of: int) -> list[dict[str, Any]]:
        """``POST /ns/{namespace}/search``, restricted to sessions dated at or before ``as_of``.

        ``include.documents`` asks for each result's source document. It is used only to read
        that document's date for the check in ``_admit``; none of its text is shown.
        """
        self._reads += 1
        result = self._request(
            "POST",
            f"/ns/{tag}/search",
            {
                **self.settings.search_extra,
                "query": query,
                "searchMode": self.settings.search_mode,
                "limit": self.settings.search_limit,
                "include": {"documents": True},
                "filter": {"field": TIMESTAMP_FIELD, "operator": "lte", "value": as_of},
            },
            allow_not_found=True,
        )
        if result is None:
            # No such namespace: nothing has been ingested into it.
            return []
        if not isinstance(result, dict) or not isinstance(result.get("results"), list):
            raise SubstrateError(f"POST /ns/{tag}/search returned no results list")
        return [row for row in result["results"] if isinstance(row, dict)]

    def _admit(self, rows: list[dict[str, Any]], as_of: int) -> list[tuple[str, dict[str, Any]]]:
        """Results with text whose every known date is at or before ``as_of``, in API order.

        The request already carries the filter. This second check exists because the
        documentation does not state that the filter is applied to a memory formed from
        several documents, or to a memory that a later document updated. A result is dated by
        its own metadata and by its source document's metadata; the later of the two counts.
        A result with neither cannot be shown to be inside the bound and is dropped. Both
        kinds of drop are counted in the usage report.
        """
        admitted: list[tuple[str, dict[str, Any]]] = []
        for row in rows:
            text = row.get("memory") or row.get("chunk")
            if not isinstance(text, str) or not text.strip():
                continue
            stamps = _timestamps(row)
            if not stamps:
                self._dropped_undated += 1
                continue
            if max(stamps) > as_of:
                self._dropped_after_as_of += 1
                continue
            self._results["memory" if row.get("memory") else "chunk"] += 1
            admitted.append((text, row))
        return admitted

    # ── declared-absent capabilities ─────────────────────────────────────────

    def commit(self, artifact: CognitiveArtifact, logical_time: int) -> CognitiveArtifact:
        raise UnsupportedCapabilityError(
            "supermemory-natural writes only public events; canonical commits are unsupported"
        )

    def revise(
        self,
        artifact_id: str,
        revision: CognitiveArtifact,
        logical_time: int,
    ) -> CognitiveArtifact:
        raise UnsupportedCapabilityError(
            "supermemory-natural writes only public events; canonical revisions are unsupported"
        )

    def link(
        self,
        source_id: str,
        relation: RelationKind,
        target_id: str,
        logical_time: int,
        *,
        strength: float | None = None,
        metadata: dict[str, Any] | None = None,
    ) -> CognitiveRelation:
        raise UnsupportedCapabilityError(
            "supermemory-natural writes only public events; canonical relations are unsupported"
        )

    def snapshot(
        self,
        valid_at: int | None = None,
        known_at: int | None = None,
    ) -> SnapshotResult:
        raise UnsupportedCapabilityError(
            "supermemory-natural does not map extracted memories back to canonical artifacts"
        )

    def export_audit(self, decision_ref: str) -> AuditReceipt:
        raise UnsupportedCapabilityError("supermemory-natural has no canonical audit export")

    # ── reporting ────────────────────────────────────────────────────────────

    def usage_report(self) -> UsageReport:
        # Sessions closed after the last read are still being processed. Wait for them, so
        # the namespace is not busy when the next reset deletes it.
        if self._namespace is not None:
            self._drain(read=False)
        return UsageReport(
            fidelity=UsageFidelity.LOWER_BOUND,
            read_operations=self._reads,
            write_operations=self._documents_submitted,
            reason=(
                "Supermemory does not report extraction, embedding or search tokens per "
                "request; only the adapter's own operation counts are known"
            ),
            metadata={
                "supermemory_namespace": self._tag,
                "status_polls": self._status_polls,
                # The benchmark's counter, not Supermemory's billing tokenizer.
                "submitted_content_tokens": self._tokens_submitted,
                "results_admitted": dict(self._results),
                "results_dropped_after_as_of": self._dropped_after_as_of,
                "results_dropped_undated": self._dropped_undated,
                "stalled_requests_repeated": self._stalled_requests,
                "server_errors_repeated": self._server_errors,
                "profile_reads": self._profile_reads,
                "profile_entries_shown_or_offered": dict(self._profile_entries),
                "profile_entries_dropped_as_later": self._profile_dropped_later,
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
                    "public events are ingested as dated session transcripts through "
                    "POST /ns/{namespace}/document and processed by Supermemory "
                    f"(dreaming: {settings.dreaming}); no canonical benchmark record is written"
                ),
                (
                    f"recall is {settings.recall}: reads return "
                    + (
                        "the profile (static and dynamic entries) and "
                        if settings.recall == "profile+search"
                        else ""
                    )
                    + f"the {settings.search_mode} search results (memory or chunk text) in "
                    "the order the API returns them, within the read's item and token "
                    "budget; nothing is re-ranked"
                ),
                f"logical time N is mapped to {settings.base_date} + N days",
                (
                    "as-of time: the search carries a metadata filter on the session date "
                    "(lte the read's as-of date); the adapter also drops any returned result "
                    "whose own or source-document date is later, or that carries no date"
                ),
                (
                    "the search API has no valid-time parameter; valid_at is not sent and "
                    "reaches Supermemory only through the wording of the query"
                ),
                "isolation is one Supermemory namespace per trial, deleted at reset",
                f"API v5 at {self._host}, implemented from the public documentation",
            ),
            evidence_mode=EvidenceMode.NATIVE,
            automatic_capture=True,
            revision=False,
            relations=False,
            retrieval_representation=RetrievalRepresentation.CONTENT,
        )


def _timestamps(row: dict[str, Any]) -> list[float]:
    """Session timestamps on a search result and on its included source document."""
    included = row.get("included") if isinstance(row.get("included"), dict) else {}
    document = included.get("document") if isinstance(included.get("document"), dict) else {}
    stamps: list[float] = []
    for metadata in (row.get("metadata"), document.get("metadata")):
        value = metadata.get(TIMESTAMP_FIELD) if isinstance(metadata, dict) else None
        if isinstance(value, (int, float)) and not isinstance(value, bool):
            stamps.append(value)
    return stamps


def _similarity(row: dict[str, Any], index: int) -> float:
    value = row.get("similarity")
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return float(value)
    return 1.0 / (index + 1)


def _compose(
    static: list[dict[str, str]],
    dynamic: list[dict[str, str]],
    rows: list[tuple[str, dict[str, Any]]],
    token_budget: int,
    profile_share: float,
) -> tuple[list[tuple[str, str, str, float]], bool]:
    """The profile and the search results under the documentation's three headings.

    Returns one item per non-empty section (text, kind, ids, score) and whether anything was
    left out. Entries keep the order the API returned them in. The profile is admitted first,
    up to ``profile_share`` of the budget; then the search results, skipping one whose id or
    text the profile already shows; then whatever profile entries the remaining budget holds.
    An entry is never cut: the first one that does not fit ends its pass. The budget is
    checked on the text the executor builds, the items joined by newlines.
    """
    sections: dict[str, list[tuple[str, str]]] = {"static": [], "dynamic": [], "search": []}
    headings = {"static": STATIC_HEADING, "dynamic": DYNAMIC_HEADING, "search": SEARCH_HEADING}

    def render() -> list[str]:
        return [
            "\n".join([headings[name], *(text for text, _ in entries)])
            for name, entries in sections.items()
            if entries
        ]

    def admit(name: str, text: str, result_id: str, cap: int) -> bool:
        sections[name].append((text, result_id))
        if count_tokens("\n".join(render())) <= cap:
            return True
        sections[name].pop()
        return False

    truncated = False
    pending = [("static", entry) for entry in static] + [("dynamic", entry) for entry in dynamic]
    profile_cap = int(token_budget * profile_share)
    while pending and admit(
        pending[0][0], pending[0][1]["memory"], pending[0][1]["id"], profile_cap
    ):
        pending.pop(0)
    shown_ids = {
        result_id
        for name in ("static", "dynamic")
        for _, result_id in sections[name]
        if result_id
    }
    shown_texts = {
        text
        for name in ("static", "dynamic")
        for text, _ in sections[name]
    }
    scores: list[float] = []
    for index, (text, row) in enumerate(rows):
        result_id = str(row.get("id") or "")
        cleaned = text.strip()
        if (result_id and result_id in shown_ids) or cleaned in shown_texts:
            continue
        if not admit("search", cleaned, result_id, token_budget):
            truncated = True
            break
        if result_id:
            shown_ids.add(result_id)
        shown_texts.add(cleaned)
        scores.append(_similarity(row, index))
    while pending:
        name, entry = pending[0]
        if (entry["id"] and entry["id"] in shown_ids) or entry["memory"] in shown_texts:
            pending.pop(0)
            continue
        if not admit(name, entry["memory"], entry["id"], token_budget):
            break
        if entry["id"]:
            shown_ids.add(entry["id"])
        shown_texts.add(entry["memory"])
        pending.pop(0)
    truncated = truncated or bool(pending)
    items = []
    for name, text in zip((name for name, entries in sections.items() if entries), render()):
        ids = ",".join(result_id for _, result_id in sections[name] if result_id)
        score = max(scores) if name == "search" and scores else 1.0
        items.append(
            (
                text,
                {"static": "profile_static", "dynamic": "profile_dynamic", "search": "search"}[
                    name
                ],
                ids,
                score,
            )
        )
    return items, truncated


def _fit(
    rows: list[tuple[str, dict[str, Any]]], max_items: int, token_budget: int
) -> tuple[list[tuple[str, dict[str, Any]]], bool]:
    """The longest prefix of the results that fits the item and token budget.

    Results are taken in the order given. The first one that does not fit is cut to the
    tokens that remain and nothing after it is used, so a lower-ranked result never takes the
    place of a higher-ranked one. Tokens are counted as the executor counts the context it
    builds: the item texts joined by newlines.
    """
    kept: list[tuple[str, dict[str, Any]]] = []
    used = 0
    truncated = len(rows) > max_items
    for text, row in rows[:max_items]:
        texts = [kept_text for kept_text, _ in kept]
        total = joined_tokens(used, texts, text)
        if total <= token_budget:
            kept.append((text, row))
            used = total
            continue
        remainder = truncate_joined(used, texts, text, token_budget)
        if remainder:
            kept.append((remainder, row))
        truncated = True
        break
    return kept, truncated
