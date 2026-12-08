"""MindGraph in natural mode: real ingestion and extraction, read through ``/retrieve/context``.

The mapped MindGraph adapters store the benchmark's own canonical records as plain nodes and
read them back by keyword search. They measure MindGraph as a record store. This adapter gives
MindGraph only what a deployed agent would give it, the public events as session transcripts,
and reads back only what its public read path returns:

    observe        buffers the event in its session
    close_session  POST /ingest/session  (the server chunks, extracts typed nodes, deduplicates)
    retrieve       waits for extraction, then POST /retrieve/context with ``format: "text"``

Nothing canonical is written, so the treatments that need canonical writes (agent-directed
capture, oracle capture) and the instrumented track (snapshot, audit export) are declared
absent in the capability manifest and raise ``UnsupportedCapabilityError``.

Isolation is a whole-graph ``POST /clear`` at ``reset``. That destroys every node on the
server, so the adapter refuses to construct unless the caller states the server is dedicated
to the benchmark and its address is a loopback address.

Logical time is mapped to calendar dates (``base_date`` + N days): a session's ``occurred_at``
is the date of its first event, and a read's ``as_of`` is the date of ``known_at`` when the
checkpoint names one, else of the read itself. Extraction is told the mapping through the
session ``context`` so "logical time 5" in an event can be resolved to a date.
"""

from __future__ import annotations

import json
import math
import os
import re
import time
import urllib.parse
from collections.abc import Callable
from contextlib import nullcontext
from dataclasses import dataclass, field, fields
from datetime import date, datetime, timedelta, timezone
from typing import TYPE_CHECKING, Any

from ..scenarios.schema import Event

if TYPE_CHECKING:
    from ..agents.read_tools import ReadToolResult
from ..telemetry.tokens import count_tokens, truncate_tokens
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

DEDICATED_ENV = "COGMEMBENCH_MINDGRAPH_DEDICATED"
SETTINGS_ENV = "COGMEMBENCH_MINDGRAPH_NATURAL"
LOOPBACK_HOSTS = frozenset({"127.0.0.1", "localhost", "::1"})
TERMINAL_JOB_STATES = frozenset({"completed", "completed_with_errors", "failed", "cancelled"})
FAILED_JOB_STATES = frozenset({"failed", "cancelled"})
# The server refuses a text budget below this; smaller read budgets are filled item by item.
SERVER_MIN_TEXT_TOKENS = 256
# With ``fill_budget``, at least one graph item per this many budget tokens and one transcript
# window per ``FILL_TOKENS_PER_WINDOW``. Rendered items average about 30 tokens and windows
# about 200 (long-history tier, 2026-12-08), so the budget ends the read before either count
# does. The server admits by rank, so a candidate below the cut is never shown.
FILL_TOKENS_PER_NODE = 40
FILL_TOKENS_PER_WINDOW = 240
# The server refuses a larger node_limit (``NODE_LIMIT_CAP``, mindgraph-rs evidence plan D6).
SERVER_MAX_NODE_LIMIT = 96
CLEAR_ATTEMPTS = 5
LAYERS = ("reality", "epistemic", "intent", "action", "memory")

# A rendered graph item: "[<dates and markers>] <NodeType> — <label>: <summary>".
_ITEM_LINE = re.compile(r"^\[[^\]]*\] [A-Za-z]+ — ")
_TRANSCRIPT_BLOCK = re.compile(r"^\[transcript ")


# Settings that shape only reads. A saved graph does not depend on them, so a sweep may read
# a graph it saved under other values of these.
READ_SETTINGS = frozenset(
    {
        "node_limit",
        "graph_expansion_limit",
        "article_limit",
        "chunk_limit",
        "evidence_max_tokens",
        "strict_final_budget",
        "recall_extra",
        "working_set",
        "navigate",
        "fill_budget",
    }
)


@dataclass(frozen=True)
class NaturalSettings:
    """Read and write shape. Defaults follow the published BEAM-100K configuration."""

    node_limit: int = 40
    graph_expansion_limit: int = 9
    article_limit: int = 0
    # Transcript windows requested on block reads. ``None`` omits the field, so the server's
    # own default decides (``MINDGRAPH_CONTEXT_SOURCE_DEFAULT``, rs #171); ``0`` opts out.
    # Reads under the server's text minimum always send 0 (see ``_read_items``).
    chunk_limit: int | None = 5
    # Read budget when a checkpoint supplies none.
    evidence_max_tokens: int = 1200
    # E0 exact-final-context procedure; off preserves historical adapter artifacts.
    strict_final_budget: bool = False
    # Extraction layers to run; ``None`` runs the server default (all of them). Naming a
    # subset is the write-side layer ablation.
    layers: tuple[str, ...] | None = None
    # Sessions extracting at once. Later sessions can revise earlier ones, so keep this small.
    session_window: int = 4
    # Stop submitting sessions once extraction has used this many tokens (prompt plus
    # completion) in this process. The tested agent's cost cap does not cover extraction, and
    # the server has no cap of its own. ``None`` disables the guard.
    max_extraction_tokens: int | None = None
    job_timeout_seconds: float = 900.0
    poll_seconds: float = 1.0
    base_date: str = "2030-01-01"
    # Extra /retrieve/context fields, forwarded verbatim (for example {"rerank": true}).
    recall_extra: dict[str, Any] = field(default_factory=dict)
    # Read through the session working set (``effort: "minimal"``): the server's token is
    # carried from one read of a world to the next, and the session's earlier hits rank the
    # candidates of later reads. The first read of a world is the ordinary read. The
    # server must run with ``MINDGRAPH_WORKING_SET=on``; it refuses the read otherwise.
    working_set: bool = False
    # Expose POST /navigate native read moves (open, around, follow, walk, lookup, check,
    # more, context) on ``automatic-active`` and serve ``memory_search`` through the
    # ``search`` move's plain handle-based rendering (recursive-navigation spec §5 fairness
    # condition). Passive reads (/retrieve/context) are unaffected.
    navigate: bool = False
    # Raise ``node_limit``, ``graph_expansion_limit`` and ``chunk_limit`` with the read budget
    # (``_filled_limits``), so a large budget is not cut short by fixed counts. With the
    # defaults the counts end a block read at about 3,500 tokens whatever the budget. Off
    # keeps the published runs' reads; budgets up to 1,200 tokens read the same either way.
    fill_budget: bool = False

    def __post_init__(self) -> None:
        for name in ("node_limit", "evidence_max_tokens", "session_window"):
            if int(getattr(self, name)) <= 0:
                raise ValueError(f"{name} must be positive")
        for name in ("graph_expansion_limit", "article_limit", "chunk_limit"):
            value = getattr(self, name)
            if name == "chunk_limit" and value is None:
                continue
            if int(value) < 0:
                raise ValueError(f"{name} cannot be negative")
        if self.layers is not None:
            unknown = sorted(set(self.layers) - set(LAYERS))
            if unknown or not self.layers:
                raise ValueError(f"layers must be a non-empty subset of {LAYERS}; got {unknown}")
        date.fromisoformat(self.base_date)

    @classmethod
    def from_json(cls, raw: str | None) -> NaturalSettings:
        if not raw or not raw.strip():
            return cls()
        data = json.loads(raw)
        if not isinstance(data, dict):
            raise TypeError(f"{SETTINGS_ENV} must be a JSON object")
        known = {item.name for item in fields(cls)}
        unknown = sorted(set(data) - known)
        if unknown:
            raise ValueError(f"unknown {SETTINGS_ENV} settings: {unknown}")
        if data.get("layers") is not None:
            data["layers"] = tuple(str(layer).lower() for layer in data["layers"])
        return cls(**data)

    def to_manifest(self) -> dict[str, Any]:
        return {
            item.name: (
                list(value) if isinstance(value := getattr(self, item.name), tuple) else value
            )
            for item in fields(self)
        }


def require_dedicated_server(base_url: str, dedicated: bool) -> None:
    """Refuse a server this adapter could damage: ``reset`` clears the whole graph."""
    host = urllib.parse.urlparse(base_url).hostname or ""
    if host not in LOOPBACK_HOSTS:
        raise IsolationError(
            f"mindgraph-natural clears the whole graph at every reset and only runs against a "
            f"loopback server; {base_url!r} is not one"
        )
    if not dedicated:
        raise IsolationError(
            f"mindgraph-natural clears the whole graph at every reset. Start a server with an "
            f"empty data directory for the benchmark and set {DEDICATED_ENV}=1 to confirm that "
            f"{base_url} holds nothing you need."
        )


class ExtractionBudgetExceeded(SubstrateError):
    """Extraction used more tokens than ``max_extraction_tokens`` allows."""


def working_set_summary(block: dict[str, Any]) -> dict[str, Any]:
    """Counts and flags of a server ``working_set`` block; the token and item text stay out."""
    strength = block.get("strength") if isinstance(block.get("strength"), dict) else {}
    walk = block.get("walk") if isinstance(block.get("walk"), dict) else {}
    return {
        "turn": block.get("turn"),
        **{name: len(block.get(name) or []) for name in ("entered", "kept", "left", "changed")},
        "nothing_strong": strength.get("nothing_strong"),
        "strongest_session": strength.get("strongest_session"),
        "seeds_admitted": walk.get("seeds_admitted"),
        # Candidates the session's ranking brought into the read, and chosen items added.
        "promoted": walk.get("promoted"),
        "chosen_added": walk.get("chosen_added"),
        "relays_per_round": walk.get("relays_per_round"),
        "max_fanout": walk.get("max_fanout"),
    }


class MindGraphNaturalAdapter:
    """Automatic-capture substrate backed by MindGraph's own write and read paths."""

    # Process-wide, because the runner builds a new adapter for every trial and the budget
    # is for the run. Once exceeded, every later trial fails before it submits anything.
    extraction_tokens_used = 0

    adapter_name = "mindgraph-natural"
    adapter_version = "ingest-session+retrieve-context-v1"
    # ``retrieve`` takes ``also_search``: a second text the server searches with and fuses.
    supports_also_search = True

    def __init__(
        self,
        base_url: str = "http://127.0.0.1:18790",
        *,
        api_key: str | None = None,
        dedicated: bool = False,
        settings: NaturalSettings | None = None,
        transport: JSONTransport | None = None,
        sleep: Callable[[float], None] = time.sleep,
        monotonic: Callable[[], float] = time.monotonic,
    ) -> None:
        require_dedicated_server(base_url, dedicated)
        self.settings = settings or NaturalSettings()
        headers = {"Authorization": f"Bearer {api_key}"} if api_key else {}
        self.http = transport or HTTPJSONTransport(base_url, headers=headers, timeout=120)
        self._sleep = sleep
        self._monotonic = monotonic
        self._base_date = date.fromisoformat(self.settings.base_date)
        self._namespace: str | None = None
        self._start_trial()

    @classmethod
    def from_env(cls) -> MindGraphNaturalAdapter:
        return cls(
            os.getenv("MINDGRAPH_BASE_URL", "http://127.0.0.1:18790"),
            api_key=os.getenv("MINDGRAPH_API_KEY"),
            dedicated=os.getenv(DEDICATED_ENV, "").strip() == "1",
            settings=NaturalSettings.from_json(os.getenv(SETTINGS_ENV)),
        )

    # ── trial state ──────────────────────────────────────────────────────────

    def _start_trial(self) -> None:
        self._last_logical_time = 0
        self._open: dict[str, list[Event]] = {}
        self._inflight: dict[str, float] = {}
        self._sessions_submitted = 0
        self._sessions_deduplicated = 0
        self._jobs_with_errors = 0
        self._reads = 0
        self._retrieval_sequence = 0
        # The working-set token of the last finished read, and the block of the read in
        # progress. A read may ask the server several times (a smaller budget, fewer nodes);
        # every one of those is the same turn, so the token moves only when the read ends.
        self._also_search: str | None = None
        self._working_set_token: str | None = None
        self._working_set_block: dict[str, Any] | None = None
        self._navigate_more_token: str | None = None
        # Per-trial compact aliases for long server UUID handles (e.g. n:<uuid> -> n:1),
        # applied identically across all /navigate moves (c, d, w) so tight budgets are not
        # starved by 38-char UUIDs while preserving the server's zero-enumeration full handles.
        self._handle_to_short: dict[str, str] = {}
        self._short_to_handle: dict[str, str] = {}
        self._handle_seq: dict[str, int] = {}
        self._read_seconds = 0.0
        self._by_model: dict[str, dict[str, float]] = {}
        self._timer = CaptureTimer(self._monotonic)

    def _require_namespace(self) -> str:
        if self._namespace is None:
            raise IsolationError("reset(namespace) must be called before use")
        return self._namespace

    def _advance(self, logical_time: int) -> None:
        if isinstance(logical_time, bool) or not isinstance(logical_time, int) or logical_time < 0:
            raise ClockOrderError("logical_time must be a non-negative integer")
        if logical_time < self._last_logical_time:
            raise ClockOrderError(
                f"logical time moved backward: {logical_time} < {self._last_logical_time}"
            )
        self._last_logical_time = logical_time

    def _date(self, logical_time: int) -> str:
        return (self._base_date + timedelta(days=int(logical_time))).isoformat()

    # ── write path ───────────────────────────────────────────────────────────

    def reset(self, namespace: str) -> None:
        if not namespace.strip():
            raise IsolationError("namespace must be non-empty")
        result = self._clear()
        if not isinstance(result, dict) or result.get("cleared") is not True:
            raise IsolationError(f"POST /clear did not confirm an empty graph: {result!r}")
        self._namespace = namespace
        self._start_trial()

    def _clear(self) -> Any:
        """``POST /clear``, retried while the server is still draining cancelled extraction."""
        for attempt in range(CLEAR_ATTEMPTS):
            try:
                return self.http.request("POST", "/clear", {})
            except RuntimeError as exc:
                if "ingestion_drain_timeout" not in str(exc) or attempt == CLEAR_ATTEMPTS - 1:
                    raise
                self._sleep(self.settings.poll_seconds)
        return None

    def observe(self, event: Event, logical_time: int) -> CognitiveArtifact:
        namespace = self._require_namespace()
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
        return (
            "This record is an operations log that counts time in integer logical times. "
            f"Logical time N is the calendar date {self.settings.base_date} plus N days; "
            f"logical time 5 is {self._date(5)}."
        )

    def _check_extraction_budget(self) -> None:
        limit = self.settings.max_extraction_tokens
        used = MindGraphNaturalAdapter.extraction_tokens_used
        if limit is not None and used >= limit:
            raise ExtractionBudgetExceeded(
                f"extraction has used {used} tokens, at or over the {limit}-token budget; "
                "no further sessions will be submitted in this run"
            )

    def _submit(self, session_id: str, events: list[Event]) -> None:
        while len(self._inflight) >= self.settings.session_window:
            self._poll(block=True)
        self._check_extraction_budget()
        first = events[0]
        logical_time = int(first.report_time or self._last_logical_time)
        body: dict[str, Any] = {
            "content": "\n\n".join(
                f"{'Assistant' if event.role == 'assistant' else 'User'}: {event.content}"
                for event in events
            ),
            "title": f"Session {session_id} (logical time {logical_time})",
            "occurred_at": self._date(logical_time),
            "participants": [
                {"name": "User", "role": "user"},
                {"name": "Assistant", "role": "assistant"},
            ],
            "context": self._context_note(),
        }
        if self.settings.layers is not None:
            body["layers"] = list(self.settings.layers)
        result = self.http.request("POST", "/ingest/session", body)
        if not isinstance(result, dict):
            raise SubstrateError(f"POST /ingest/session returned {result!r}")
        self._sessions_submitted += 1
        job_id = str(result.get("job_id") or "")
        if result.get("deduplicated") or not job_id:
            # Identical content is already stored; there is nothing to extract or wait for.
            self._sessions_deduplicated += 1
            return
        self._inflight[job_id] = self._monotonic()
        self._timer.submitted(job_id)

    def _poll(self, *, block: bool) -> None:
        """Record finished jobs. With ``block``, return only once at least one has finished."""
        while True:
            finished = 0
            for job_id in list(self._inflight):
                job = self.http.request("GET", f"/jobs/{job_id}")
                status = str((job or {}).get("status") or "")
                self._timer.polled(
                    job_id,
                    ready=status in TERMINAL_JOB_STATES,
                    server_seconds=_job_seconds(job),
                )
                if status not in TERMINAL_JOB_STATES:
                    if self._monotonic() - self._inflight[job_id] > self.settings.job_timeout_seconds:
                        raise SubstrateError(
                            f"extraction job {job_id} did not finish within "
                            f"{self.settings.job_timeout_seconds:.0f}s (status {status or 'unknown'})"
                        )
                    continue
                del self._inflight[job_id]
                finished += 1
                self._record_job(job_id, status, job)
            if finished or not block or not self._inflight:
                return
            self._sleep(self.settings.poll_seconds)

    def _record_job(self, job_id: str, status: str, job: dict[str, Any]) -> None:
        result = job.get("result") if isinstance(job.get("result"), dict) else {}
        if status in FAILED_JOB_STATES:
            detail = job.get("error") or (result.get("errors") or ["no detail"])[0]
            raise SubstrateError(f"extraction job {job_id} {status}: {str(detail)[:500]}")
        if status == "completed_with_errors" or result.get("errors"):
            self._jobs_with_errors += 1
        telemetry = result.get("provider_telemetry")
        extraction = telemetry.get("extraction") if isinstance(telemetry, dict) else None
        by_model = extraction.get("by_model") if isinstance(extraction, dict) else None
        for model, usage in (by_model or {}).items():
            if not isinstance(usage, dict):
                continue
            total = self._by_model.setdefault(str(model), {})
            for key, value in usage.items():
                if isinstance(value, (int, float)) and not isinstance(value, bool):
                    total[key] = total.get(key, 0) + value
                    if key in {"prompt_tokens", "completion_tokens"}:
                        MindGraphNaturalAdapter.extraction_tokens_used += int(value)

    def quiesce(self) -> None:
        """Deliberately lazy: extraction is awaited by the next read, not after every event.

        Awaiting it here would serialize every session behind the one before it. The barrier
        the contract needs is "a read sees everything observed", which ``_drain`` gives.
        """

    def _drain(self, *, read: bool = True) -> None:
        # Only a read's wait counts as read wait; the drain before the usage report does not.
        with self._timer.waiting() if read else nullcontext():
            for session_id in list(self._open):
                self._submit(session_id, self._open.pop(session_id))
            while self._inflight:
                self._poll(block=True)

    # ── read path ────────────────────────────────────────────────────────────

    def retrieve(
        self,
        query: str,
        budget: RetrievalBudget,
        logical_time: int,
        valid_at: int | None = None,
        known_at: int | None = None,
        also_search: str | None = None,
    ) -> RetrievalResult:
        namespace = self._require_namespace()
        self._advance(logical_time)
        self._drain()
        # A second text to search with, fused by the server (an experimental server
        # option); the read is still rendered for ``query``.
        self._also_search = also_search or None
        token_budget = budget.max_context_tokens or self.settings.evidence_max_tokens
        self._working_set_block = None
        self._read_seconds = 0.0
        if token_budget >= SERVER_MIN_TEXT_TOKENS:
            read_path = "block"
            texts, truncated = self._read_block(query, token_budget, logical_time, valid_at, known_at)
        else:
            read_path = "items"
            texts, truncated = self._read_items(
                query, token_budget, budget.max_items, logical_time, valid_at, known_at
            )
        self._retrieval_sequence += 1
        metadata: dict[str, Any] = {
            "rendered_by": "mindgraph /retrieve/context",
            "read_path": read_path,
            "read_ms": round(self._read_seconds * 1000.0, 1),
        }
        if self.settings.working_set:
            block = self._working_set_block
            if block is None or not isinstance(block.get("token"), str):
                raise SubstrateError("a working-set read returned no working_set token")
            self._working_set_token = block["token"]
            metadata["working_set"] = working_set_summary(block)
        items = tuple(
            RetrievedArtifact(
                CognitiveArtifact(
                    artifact_id=f"{namespace}:context:{self._retrieval_sequence}:{index}",
                    kind=ArtifactKind.SOURCE,
                    content=text,
                    scenario_id=namespace,
                    valid_time=TimeInterval(logical_time),
                    transaction_time=TimeInterval(logical_time),
                    actor_id="mindgraph",
                    visibility=Visibility.PUBLIC,
                ),
                score=1.0 / (index + 1),
                metadata=metadata,
            )
            for index, text in enumerate(texts)
        )
        return RetrievalResult(query, logical_time, items, truncated=truncated)

    def _context(
        self,
        query: str,
        max_tokens: int,
        logical_time: int,
        valid_at: int | None,
        known_at: int | None,
        **overrides: int,
    ) -> dict[str, Any]:
        settings = self.settings
        limits = _filled_limits(settings, max_tokens)
        body: dict[str, Any] = {
            "query": query,
            "node_limit": limits["node_limit"],
            "graph_expansion_limit": limits["graph_expansion_limit"],
            "article_limit": settings.article_limit,
            "include_graph": True,
            "format": "text",
            "max_tokens": max(int(max_tokens), SERVER_MIN_TEXT_TOKENS),
            # What was known by then: sessions reported later are outside the answer.
            "as_of": self._date(known_at if known_at is not None else logical_time),
            **settings.recall_extra,
            **overrides,
        }
        if limits["chunk_limit"] is not None and "chunk_limit" not in body:
            body["chunk_limit"] = limits["chunk_limit"]
        if valid_at is not None:
            body["valid_at"] = self._date(valid_at)
        if self._also_search:
            body["also_search"] = self._also_search
        if settings.working_set:
            # The session ranks the read's candidates; everything else, the graph
            # expansion included, stays as the arm's settings say.
            body["effort"] = "minimal"
            if self._working_set_token is not None:
                body["token"] = self._working_set_token
        self._reads += 1
        started = self._monotonic()
        result = self.http.request("POST", "/retrieve/context", body)
        self._read_seconds += self._monotonic() - started
        if not isinstance(result, dict) or not isinstance(result.get("context_text"), str):
            raise SubstrateError("POST /retrieve/context returned no context_text")
        if settings.working_set:
            block = result.get("working_set")
            self._working_set_block = block if isinstance(block, dict) else None
        return result

    @staticmethod
    def _is_empty(context: dict[str, Any]) -> bool:
        graph = context.get("graph") if isinstance(context.get("graph"), dict) else {}
        return not (graph.get("nodes") or context.get("chunks") or context.get("articles"))

    def _read_block(
        self,
        query: str,
        token_budget: int,
        logical_time: int,
        valid_at: int | None,
        known_at: int | None,
    ) -> tuple[list[str], bool]:
        """The server's own rendering, as every MindGraph surface shows it, within the budget."""
        if self.settings.strict_final_budget:
            from ..experiments.subject_resolution import strict_context
            artifact = strict_context(
                lambda maximum: self._context(query, maximum, logical_time, valid_at, known_at),
                token_budget,
            )
            self.last_strict_context = artifact
            return [artifact["context_text"]], bool(artifact["response"].get("truncated"))
        context = self._context(query, token_budget, logical_time, valid_at, known_at)
        if self._is_empty(context):
            return [], False
        text = context["context_text"]
        truncated = bool(context.get("truncated"))
        counted = count_tokens(text)
        if counted > token_budget:
            # The server estimates tokens differently from the benchmark counter. Ask once
            # more for proportionally less, so the server chooses what to drop.
            scaled = int(token_budget * token_budget / counted * 0.95)
            if scaled >= SERVER_MIN_TEXT_TOKENS:
                context = self._context(query, scaled, logical_time, valid_at, known_at)
                text = context["context_text"]
                truncated = truncated or bool(context.get("truncated"))
        if count_tokens(text) > token_budget:
            text = truncate_tokens(text, token_budget)
            truncated = True
        return [text], truncated

    def _read_items(
        self,
        query: str,
        token_budget: int,
        max_items: int,
        logical_time: int,
        valid_at: int | None,
        known_at: int | None,
    ) -> tuple[list[str], bool]:
        """A read budget below the server's minimum: the top-ranked graph items alone.

        At its 256-token minimum the server spends the whole budget on the legend and reader
        rule and renders no evidence (seen live, 2026-11-10). So the text is requested at the
        normal budget for only a few top-ranked nodes, and the framing is removed here: each
        item's own line is kept, without the legend, headers, quoted source lines or
        transcript windows. The server is asked for fewer nodes until those lines fit, so the
        ranking stays the server's.
        """
        limit = max(1, min(max_items, self.settings.node_limit, token_budget // 20))
        while True:
            context = self._context(
                query,
                self.settings.evidence_max_tokens,
                logical_time,
                valid_at,
                known_at,
                node_limit=limit,
                graph_expansion_limit=0,
                chunk_limit=0,
                article_limit=0,
            )
            if self._is_empty(context):
                return [], False
            items = _graph_items(context["context_text"], with_quotes=False)
            if not items:
                return [], True
            if count_tokens("\n".join(items)) <= token_budget:
                return items, bool(context.get("truncated"))
            if limit == 1:
                return [truncate_tokens(items[0], token_budget)], True
            limit -= 1

    # ── native navigation read tools (NativeReadTools) ───────────────────────

    @property
    def handles_memory_search(self) -> bool:
        """Serve ``memory_search`` through ``POST /navigate`` when ``navigate`` is enabled."""
        return bool(self.settings.navigate)

    def begin_read_checkpoint(self) -> None:
        """Clear per-checkpoint listing continuation while keeping the session working-set token."""
        self._navigate_more_token = None

    def read_tools(self) -> list[dict[str, Any]]:
        """Native read moves backed by ``POST /navigate`` (empty unless ``navigate=True``)."""
        if not self.settings.navigate:
            return []
        return [dict(spec) for spec in _NAVIGATE_READ_TOOLS]

    def call_read_tool(
        self,
        name: str,
        arguments: dict[str, Any],
        *,
        max_tokens: int,
        logical_time: int,
        valid_at: int | None,
        known_at: int | None,
    ) -> ReadToolResult:
        from ..agents.read_tools import MEMORY_SEARCH, ReadToolResult

        self._require_namespace()
        self._advance(logical_time)
        self._drain()
        if not self.settings.navigate:
            raise SubstrateError(f"native navigation tool {name!r} requires navigate=True")

        if name == MEMORY_SEARCH:
            query = str(arguments.get("query") or "").strip()
            if not query:
                return ReadToolResult(
                    "memory_search needs a non-empty query.",
                    metadata={"read_path": "navigate:search", "error": "bad_arguments"},
                )
            body: dict[str, Any] = {
                "action": "search",
                "query": query,
                "budget_tokens": _navigate_budget(max_tokens),
            }
            if isinstance(arguments.get("source"), str):
                body["source"] = arguments["source"]
            if isinstance(arguments.get("node_types"), list):
                body["node_types"] = arguments["node_types"]
            return self._call_navigate_listing("search", body, max_tokens=max_tokens)

        if name == "context":
            return self._call_navigate_context(arguments, max_tokens=max_tokens, valid_at=valid_at)

        if name == "more":
            token = arguments.get("token")
            if not isinstance(token, str) or not token.strip():
                token = self._navigate_more_token
            if not token:
                return ReadToolResult(
                    "There is no move to continue. Repeat a move, then call more.",
                    metadata={"read_path": "navigate:more", "error": "nothing_to_continue"},
                )
            return self._call_navigate_listing(
                "more",
                {"action": "more", "token": token},
                max_tokens=max_tokens,
            )

        if name == "lookup":
            lookup_name = str(arguments.get("name") or "").strip()
            if not lookup_name:
                return ReadToolResult(
                    "lookup needs a non-empty name.",
                    metadata={"read_path": "navigate:lookup", "error": "bad_arguments"},
                )
            body = {
                "action": "lookup",
                "name": lookup_name,
                "budget_tokens": _navigate_budget(max_tokens),
            }
            if isinstance(arguments.get("limit"), int) and not isinstance(
                arguments.get("limit"), bool
            ):
                body["limit"] = arguments["limit"]
            return self._call_navigate_listing("lookup", body, max_tokens=max_tokens)

        if name in {"open", "around", "follow", "walk", "check"}:
            handles = arguments.get("handles")
            if isinstance(handles, str) and handles.strip():
                handles = [handles.strip()]
            if not isinstance(handles, list) or not handles or not all(
                isinstance(h, str) and h.strip() for h in handles
            ):
                return ReadToolResult(
                    f"{name} needs a non-empty list of handles.",
                    metadata={"read_path": f"navigate:{name}", "error": "bad_arguments"},
                )
            body = {"action": name, "handles": [self._expand_handle(h) for h in handles]}
            if name != "check":
                body["budget_tokens"] = _navigate_budget(max_tokens)
            for key in ("range", "window", "relations", "direction", "depth", "rounds", "limit"):
                if key in arguments and arguments[key] is not None:
                    body[key] = arguments[key]
            return self._call_navigate_listing(name, body, max_tokens=max_tokens)

        raise SubstrateError(f"unknown MindGraph native read tool: {name!r}")

    def _post_navigate(self, move: str, body: dict[str, Any]) -> tuple[dict[str, Any] | None, str | None, float]:
        self._reads += 1
        started = self._monotonic()
        try:
            result = self.http.request("POST", "/navigate", body)
        except RuntimeError as exc:
            wall_ms = round((self._monotonic() - started) * 1000.0, 1)
            msg = str(exc)
            # 4xx / 501 errors are returned as tool observations; transport/5xx errors abort.
            if any(code in msg for code in ("HTTP 400", "HTTP 404", "HTTP 422", "HTTP 501")):
                return None, msg, wall_ms
            raise
        wall_ms = round((self._monotonic() - started) * 1000.0, 1)
        if not isinstance(result, dict):
            raise SubstrateError(f"POST /navigate ({move}) returned {result!r}")
        return result, None, wall_ms

    def _alias_handle(self, full_handle: str) -> str:
        """Map a long server handle (`x:<uid>` with `len(uid) >= 16`) to a short per-trial alias."""
        raw = full_handle.strip()
        if ":" not in raw:
            return raw
        letter, uid = raw.split(":", 1)
        if letter not in ("c", "d", "e", "n") or len(uid) < 16:
            return raw
        existing = self._handle_to_short.get(raw)
        if existing is not None:
            return existing
        seq = self._handle_seq.get(letter, 0) + 1
        self._handle_seq[letter] = seq
        short = f"{letter}:{seq}"
        self._handle_to_short[raw] = short
        self._short_to_handle[short] = raw
        return short

    def _expand_handle(self, handle_or_alias: str) -> str:
        raw = handle_or_alias.strip()
        bare = raw[1:-1] if raw.startswith("[") and raw.endswith("]") else raw
        return self._short_to_handle.get(bare, raw)

    def _register_server_handles(self, result: dict[str, Any]) -> None:
        """Register short aliases strictly from structured server handle fields (never bad_handles or content)."""
        bad = {
            str(h).strip().strip("[]")
            for h in (result.get("bad_handles") or [])
            if isinstance(h, str)
        }

        def reg(raw: Any) -> None:
            if isinstance(raw, str):
                h = raw.strip().strip("[]")
                if h and h not in bad:
                    self._alias_handle(h)

        for h in result.get("from") or []:
            reg(h)
        for item in result.get("items") or []:
            if not isinstance(item, dict):
                continue
            reg(item.get("handle"))
            st = item.get("standing")
            if isinstance(st, dict):
                reg(st.get("by"))
                reg(st.get("root_premise"))
            sup = item.get("support")
            if isinstance(sup, dict):
                for chain in sup.get("chains") or []:
                    if isinstance(chain, list):
                        for h in chain:
                            reg(h)
            head = item.get("head")
            if isinstance(head, dict):
                for h in head.get("heads") or []:
                    reg(h)
        for nxt in result.get("next") or []:
            if isinstance(nxt, dict):
                for h in nxt.get("handles") or []:
                    reg(h)

    def _compact_handles_in_text(self, text: str) -> str:
        """Substitute only server-registered handles; never alias echoed bad_handles or item content."""
        if not self._handle_to_short:
            return text
        return _LONG_HANDLE_RE.sub(
            lambda m: f"[{self._handle_to_short.get(m.group(1), m.group(1))}]",
            text,
        )

    def _call_navigate_listing(
        self, move: str, body: dict[str, Any], *, max_tokens: int
    ) -> ReadToolResult:
        from ..agents.read_tools import ReadToolResult

        # Compensate server-side full-UUID token counting (38-char UUID vs 3-char alias)
        # so active listing arms (c, d) pack to the same compact-handle density as context (w).
        req_body = dict(body)
        if move not in ("more", "check") and "budget_tokens" in req_body:
            req_body["budget_tokens"] = _navigate_budget(int(max_tokens * 1.6) + 40)

        result, err, wall_ms = self._post_navigate(move, req_body)
        if err is not None:
            return ReadToolResult(
                f"{move} failed: {err}",
                metadata={"read_path": f"navigate:{move}", "move": move, "error": "server_error", "read_ms": wall_ms},
            )
        assert result is not None
        token = result.get("token")
        if move != "check":
            self._navigate_more_token = token if isinstance(token, str) and token else None
        self._register_server_handles(result)
        text = self._compact_handles_in_text(str(result.get("text") or ""))
        truncated = bool(result.get("more_available"))
        if count_tokens(text) > max_tokens:
            text = _truncate_lines_cleanly(text, max_tokens)
            truncated = True
        meta: dict[str, Any] = {
            "read_path": f"navigate:{move}",
            "move": result.get("move", move),
            "state": result.get("state"),
            "shown": result.get("shown"),
            "more_available": result.get("more_available"),
            "stopped": result.get("stopped"),
            "read_ms": wall_ms,
        }
        return ReadToolResult(text=text, truncated=truncated, metadata=meta)

    def _call_navigate_context(
        self,
        arguments: dict[str, Any],
        *,
        max_tokens: int,
        valid_at: int | None,
    ) -> ReadToolResult:
        from ..agents.read_tools import ReadToolResult

        body: dict[str, Any] = {
            "action": "context",
            # Request enough room for the server to populate graph.nodes, chunks, and
            # working_set without tripping /retrieve/context's legend floor, then render
            # dated, standing-marked plain items cleanly within ``max_tokens``.
            "budget_tokens": max(512, _navigate_budget(max_tokens)),
        }
        if isinstance(arguments.get("text"), str) and arguments["text"].strip():
            body["text"] = arguments["text"].strip()
        for key in ("focus", "pin", "drop"):
            val = arguments.get(key)
            if isinstance(val, list) and val:
                body[key] = [self._expand_handle(str(v)) for v in val if str(v).strip()]
        rel = arguments.get("relations")
        if isinstance(rel, list) and rel:
            body["relations"] = [str(v).strip() for v in rel if str(v).strip()]
        if isinstance(arguments.get("rounds"), int) and not isinstance(
            arguments.get("rounds"), bool
        ):
            body["rounds"] = arguments["rounds"]
        if valid_at is not None:
            body["valid_at"] = self._date(valid_at)
        if arguments.get("new_session") is True:
            self._working_set_token = None
        elif self._working_set_token is not None:
            body["token"] = self._working_set_token

        result, err, wall_ms = self._post_navigate("context", body)
        if err is not None:
            return ReadToolResult(
                f"context failed: {err}",
                metadata={"read_path": "navigate:context", "move": "context", "error": "server_error", "read_ms": wall_ms},
            )
        assert result is not None
        block = result.get("working_set")
        if not isinstance(block, dict) or not isinstance(block.get("token"), str):
            raise SubstrateError("POST /navigate context returned no working_set token")
        self._working_set_token = block["token"]
        text, truncated = _render_working_set_plain(
            result,
            block,
            max_tokens=max_tokens,
            alias_handle=self._alias_handle,
            query_text=body.get("text"),
        )
        return ReadToolResult(
            text=text,
            truncated=truncated,
            metadata={
                "read_path": "navigate:context",
                "move": "context",
                "working_set": working_set_summary(block),
                "read_ms": wall_ms,
            },
        )

    # ── declared-absent capabilities ─────────────────────────────────────────

    def commit(self, artifact: CognitiveArtifact, logical_time: int) -> CognitiveArtifact:
        raise UnsupportedCapabilityError(
            "mindgraph-natural writes only public events; canonical commits are unsupported"
        )

    def revise(
        self,
        artifact_id: str,
        revision: CognitiveArtifact,
        logical_time: int,
    ) -> CognitiveArtifact:
        raise UnsupportedCapabilityError(
            "mindgraph-natural writes only public events; canonical revisions are unsupported"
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
            "mindgraph-natural writes only public events; canonical relations are unsupported"
        )

    def snapshot(
        self,
        valid_at: int | None = None,
        known_at: int | None = None,
    ) -> SnapshotResult:
        raise UnsupportedCapabilityError(
            "mindgraph-natural does not map extracted nodes back to canonical artifacts"
        )

    def export_audit(self, decision_ref: str) -> AuditReceipt:
        raise UnsupportedCapabilityError("mindgraph-natural has no canonical audit export")

    # ── reporting ────────────────────────────────────────────────────────────

    def usage_report(self) -> UsageReport:
        # Sessions closed after the last read are still extracting. Wait for them, so the
        # trial's extraction cost is complete and nothing is in flight at the next reset.
        if self._namespace is not None:
            self._drain(read=False)

        def total(*keys: str) -> int | None:
            values = [
                usage[key] for usage in self._by_model.values() for key in keys if key in usage
            ]
            return int(sum(values)) if values else None

        return UsageReport(
            fidelity=UsageFidelity.LOWER_BOUND,
            model_calls=total("calls", "requests"),
            input_tokens=total("prompt_tokens", "input_tokens"),
            output_tokens=total("completion_tokens", "output_tokens"),
            read_operations=self._reads,
            write_operations=self._sessions_submitted,
            reason=(
                "extraction tokens come from job telemetry; embedding calls, dedup review and "
                "storage are not reported by the server"
            ),
            metadata={
                "extraction_by_model": self._by_model,
                "sessions_deduplicated": self._sessions_deduplicated,
                "jobs_with_errors": self._jobs_with_errors,
                "capture_timing": self._timer.summary(),
                "settings": self.settings.to_manifest(),
            },
        )

    def capability_manifest(self) -> CapabilityManifest:
        layers = self.settings.layers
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
                    "public events are ingested as session transcripts and extracted by "
                    "MindGraph; no canonical benchmark record is written"
                ),
                (
                    "reads return the server's /retrieve/context text rendering; below a "
                    f"{SERVER_MIN_TEXT_TOKENS}-token budget only the top-ranked graph item lines"
                ),
                f"logical time N is mapped to {self.settings.base_date} + N days",
                "extraction layers: " + (", ".join(layers) if layers else "server default (all)"),
                "isolation is a whole-graph clear on a dedicated loopback server",
            ),
            evidence_mode=EvidenceMode.NATIVE,
            automatic_capture=True,
            revision=False,
            relations=False,
            retrieval_representation=RetrievalRepresentation.CONTENT,
        )


def _graph_items(context_text: str, *, with_quotes: bool = True) -> list[str]:
    """Graph item lines of a rendered context, optionally with their indented quote lines."""
    items: list[str] = []
    in_item = False
    for line in context_text.split("\n"):
        if _ITEM_LINE.match(line) and not _TRANSCRIPT_BLOCK.match(line):
            items.append(line)
            in_item = True
        elif in_item and line.startswith("  "):
            if with_quotes:
                items[-1] += "\n" + line
        else:
            in_item = False
    return items


def _job_seconds(job: Any) -> float | None:
    """Server processing time of a job, when it reports two parseable ISO timestamps.

    The field names are not documented for ``/jobs/{id}``; ``started_at`` with ``finished_at``
    or ``completed_at`` is read when present, and anything else gives ``None``.
    """
    if not isinstance(job, dict):
        return None
    started = _parse_instant(job.get("started_at"))
    finished = _parse_instant(job.get("finished_at") or job.get("completed_at"))
    if started is None or finished is None or finished < started:
        return None
    return (finished - started).total_seconds()


def _parse_instant(value: Any) -> datetime | None:
    if not isinstance(value, str) or not value.strip():
        return None
    try:
        parsed = datetime.fromisoformat(value.strip().replace("Z", "+00:00"))
    except ValueError:
        return None
    return parsed if parsed.tzinfo is not None else parsed.replace(tzinfo=timezone.utc)


_ENTITY_TYPES = frozenset({"Entity", "Person", "Organization", "Nation", "Place"})
_LONG_HANDLE_RE = re.compile(r"\[([cden]:[A-Za-z0-9._:-]{16,200})\]")
_WS_STOPWORDS = frozenset(
    {
        "the", "a", "an", "is", "are", "was", "were", "of", "to", "in",
        "on", "at", "for", "by", "as", "with", "that", "this", "it",
        "from", "and", "or",
    }
)
_WS_ID_RE = re.compile(r"(?i)\b(?:[a-z]+[-_]?[0-9][a-z0-9_-]*|[0-9]+[a-z][a-z0-9_-]*)\b")


def _filled_limits(settings: NaturalSettings, max_tokens: int) -> dict[str, Any]:
    """The read's counts: the settings', or with ``fill_budget`` enough to fill ``max_tokens``.

    Graph expansion keeps its share of ``node_limit``. An omitted ``chunk_limit`` stays
    omitted, so the server's own default still decides.
    """
    nodes = settings.node_limit
    expansion = settings.graph_expansion_limit
    windows = settings.chunk_limit
    if settings.fill_budget:
        nodes = max(nodes, min(SERVER_MAX_NODE_LIMIT, math.ceil(max_tokens / FILL_TOKENS_PER_NODE)))
        expansion = math.ceil(settings.graph_expansion_limit * nodes / settings.node_limit)
        if windows is not None and windows > 0:
            windows = max(windows, math.ceil(max_tokens / FILL_TOKENS_PER_WINDOW))
    return {"node_limit": nodes, "graph_expansion_limit": expansion, "chunk_limit": windows}


def _navigate_budget(max_tokens: int) -> int:
    # Server clamps /navigate listing budgets to [64, 8000].
    return max(64, min(int(max_tokens), 8000))


def _truncate_lines_cleanly(text: str, max_tokens: int) -> str:
    """Drop trailing lines to fit ``max_tokens`` while preserving at least one body line."""
    lines = text.splitlines()
    if len(lines) <= 1:
        return truncate_tokens(text, max_tokens)
    kept: list[str] = []
    for line in lines:
        candidate = "\n".join((*kept, line)) if kept else line
        if count_tokens(candidate) <= max_tokens:
            kept.append(line)
        else:
            break
    # Never strip a listing response down to a bare header line when body lines exist.
    body_lines = [ln for ln in lines[1:] if ln.strip()]
    kept_body = [ln for ln in kept[1:] if ln.strip()]
    if kept_body or not body_lines:
        if kept:
            return "\n".join(kept)
    # Tight budget (e.g., 33-token recursive reuse): drop the header and fit the first item.
    if body_lines:
        return truncate_tokens(body_lines[0], max_tokens)
    return truncate_tokens(text, max_tokens)


def _ws_chunk_window(content: str, query: str | None, window_chars: int = 220) -> str:
    flat = " ".join(content.split())
    if len(flat) <= window_chars:
        return flat
    if not query:
        return flat[:window_chars]
    low = flat.lower()
    terms = [t for t in re.split(r"[^a-z0-9]+", query.lower()) if len(t) >= 4]
    hits = [low.find(t) for t in terms if low.find(t) >= 0]
    if not hits:
        return flat[:window_chars]
    pos = min(hits)
    start = max(0, pos - window_chars // 3)
    end = min(len(flat), start + window_chars)
    start = max(0, end - window_chars)
    out = flat[start:end]
    if start > 0:
        out = "…" + out
    if end < len(flat):
        out = out + "…"
    return out


def _handle_for_node(node: dict[str, Any] | None, uid: str) -> str:
    node_type = str((node or {}).get("node_type") or "")
    if node_type == "Chunk":
        letter = "c"
    elif node_type == "Document":
        letter = "d"
    elif node_type in _ENTITY_TYPES:
        letter = "e"
    else:
        letter = "n"
    return f"{letter}:{uid}"


def _node_snippet(node: dict[str, Any] | None) -> str:
    if not isinstance(node, dict):
        return ""
    props = node.get("props")
    if isinstance(props, dict):
        for key in ("content", "text", "statement", "description", "body"):
            val = props.get(key)
            if isinstance(val, str) and val.strip():
                return " ".join(val.split())[:220]
    summary = node.get("summary")
    if isinstance(summary, str) and summary.strip():
        return " ".join(summary.split())[:220]
    return ""


def _ws_content_words(text: str) -> set[str]:
    return {
        w
        for w in re.split(r"[^a-z0-9_-]+", text.lower())
        if len(w) >= 2 and w not in _WS_STOPWORDS
    }


def _fold_working_set_text(label: str, snippet: str) -> str | None:
    """Fold redundant ``label`` + ``snippet`` into one line when one restates the other."""
    l_clean = " ".join(label.split())
    s_clean = " ".join(snippet.split())
    if not s_clean:
        return l_clean
    if not l_clean:
        return s_clean
    l_low, s_low = l_clean.lower(), s_clean.lower()
    if l_low == s_low or l_low in s_low:
        return s_clean
    if s_low in l_low:
        return l_clean
    l_words, s_words = _ws_content_words(l_clean), _ws_content_words(s_clean)
    if len(l_words) <= len(s_words):
        short_str, long_str, short_w, long_w, long_low = l_clean, s_clean, l_words, s_words, s_low
    else:
        short_str, long_str, short_w, long_w, long_low = s_clean, l_clean, s_words, l_words, l_low
    if len(short_w) < 3:
        return None
    for ident in _WS_ID_RE.findall(short_str.lower()):
        if ident not in long_low:
            return None
    covered = sum(1 for w in short_w if w in long_w)
    if covered * 5 >= len(short_w) * 4:
        return long_str
    return None


def _node_date_tag(node: dict[str, Any] | None) -> str:
    if not isinstance(node, dict):
        return ""
    first = node.get("first_stated_at")
    last = node.get("last_stated_at")
    if isinstance(first, str) and first.strip():
        start = first.strip()
        end = last.strip() if isinstance(last, str) and last.strip() else start
        return f"[{start}]" if start == end else f"[{start}..{end}]"
    stated = node.get("stated_at")
    if isinstance(stated, list) and stated and isinstance(stated[0], str) and stated[0].strip():
        start = stated[0].strip()
        end = stated[-1].strip() if isinstance(stated[-1], str) and stated[-1].strip() else start
        return f"[{start}]" if start == end else f"[{start}..{end}]"
    return ""


def _node_is_inactive(node: dict[str, Any] | None) -> bool:
    if not isinstance(node, dict):
        return False
    return node.get("superseded") is not None or node.get("invalidated") is not None


def _node_markers(node: dict[str, Any] | None) -> list[str]:
    if not isinstance(node, dict):
        return []
    markers: list[str] = []
    if node.get("current") is True:
        markers.append("[current]")
    sup = node.get("superseded")
    if isinstance(sup, dict):
        date = str(sup.get("head_stated_at") or "later")
        head = str(sup.get("head_label") or "a later statement")[:64]
        markers.append(f"[superseded {date} → {head}]")
    inv = node.get("invalidated")
    if inv is not None:
        tag = "[invalidated]"
        if isinstance(inv, dict):
            derived = inv.get("derived")
            if isinstance(derived, list) and derived and isinstance(derived[0], dict):
                verdict = str(derived[0].get("verdict") or "invalidated")
                tag = f"[invalidated: premise {verdict}]"
            elif isinstance(inv.get("reason"), str) and inv["reason"].strip():
                tag = f"[invalidated: {inv['reason'].strip()[:64]}]"
        markers.append(tag)
    if node.get("conflict") is not None:
        markers.append("[conflict: unresolved]")
    if node.get("latest_on_subject") is True:
        markers.append("[latest on this subject]")
    later = node.get("later_statements")
    if isinstance(later, list) and later and isinstance(later[0], dict):
        ldate = str(later[0].get("stated_at") or "later")
        markers.append(f"[later {ldate}]")
    return markers


def _format_ws_entry(
    uid: str,
    item: dict[str, Any],
    node: dict[str, Any] | None,
    *,
    kept_only: bool,
    alias_handle: Callable[[str], str],
) -> tuple[str, tuple[str, str, bool]]:
    handle = alias_handle(_handle_for_node(node, uid))
    label = " ".join(str(item.get("label") or (node or {}).get("label") or uid).split())
    date_tag = _node_date_tag(node)
    markers = _node_markers(node)
    inactive = _node_is_inactive(node)
    prefix = f"[{handle}] {date_tag}" if date_tag else f"[{handle}]"
    marker_str = (" " + " ".join(markers)) if markers else ""
    if kept_only:
        line = f"{prefix} {label}{marker_str} (kept)"
        return line, (label.lower(), date_tag, inactive)
    snippet = _node_snippet(node)
    folded = _fold_working_set_text(label, snippet)
    if folded is not None:
        line = f"{prefix} {folded}{marker_str}"
        return line, (folded.lower(), date_tag, inactive)
    line = f'{prefix} {label}{marker_str}\n  "{snippet}"'
    return line, (f"{label} {snippet}".lower(), date_tag, inactive)


def _render_working_set_plain(
    response: dict[str, Any],
    block: dict[str, Any],
    *,
    max_tokens: int,
    alias_handle: Callable[[str], str] = lambda h: h,
    query_text: str | None = None,
) -> tuple[str, bool]:
    """Render a ``context`` working-set response with dates, standing marks, dedup, and compact handles.

    Preserves ``/retrieve/context``'s evidence contract:
    - Dates and standing/restatement markers (`[current]`, `[latest on this subject]`,
      `[superseded …]`, `[invalidated …]`, `[later …]`, `[conflict: unresolved]`) are kept.
    - Active/current items render first; superseded/invalidated items are demoted to the end
      under an explicit not-current header so tight budgets never surface stale conclusions
      ahead of current evidence.
    - Redundant label+snippet pairs fold to one line, exact duplicates collapse, `kept` items
      render compactly by title+date+standing (spec D21), and line-level token packing avoids
      chopping evidence mid-sentence.
    """
    turn = block.get("turn", 1)
    entered = block.get("entered") or []
    kept = block.get("kept") or []
    left = block.get("left") or []
    changed = block.get("changed") or []
    strength = block.get("strength") if isinstance(block.get("strength"), dict) else {}

    graph = response.get("graph") if isinstance(response.get("graph"), dict) else {}
    raw_nodes = graph.get("nodes") if isinstance(graph.get("nodes"), list) else []
    nodes_by_uid: dict[str, dict[str, Any]] = {
        str(n["uid"]): n for n in raw_nodes if isinstance(n, dict) and n.get("uid")
    }

    lines: list[str] = [
        f"working set  ·  turn {turn}  ·  {len(entered)} entered, {len(kept)} kept, {len(left)} left"
    ]
    if strength.get("nothing_strong"):
        lines.append("Nothing in memory is strongly related to this.")

    # Partition entered & kept into active vs superseded/invalidated, surfacing any
    # visible supersession head referenced by a superseded item if not already listed.
    active_entries: list[tuple[str, dict[str, Any], bool]] = []
    inactive_entries: list[tuple[str, dict[str, Any], bool]] = []
    listed_uids: set[str] = set()
    for group, kept_only in ((entered, False), (kept, True)):
        for item in group:
            if not isinstance(item, dict) or not item.get("uid"):
                continue
            uid = str(item["uid"])
            if uid in listed_uids:
                continue
            listed_uids.add(uid)
            node = nodes_by_uid.get(uid)
            if _node_is_inactive(node):
                sup = (node or {}).get("superseded")
                if isinstance(sup, dict):
                    head_uid = sup.get("head_uid")
                    if (
                        isinstance(head_uid, str)
                        and head_uid in nodes_by_uid
                        and head_uid not in listed_uids
                        and not _node_is_inactive(nodes_by_uid[head_uid])
                    ):
                        listed_uids.add(head_uid)
                        active_entries.append(
                            (head_uid, {"uid": head_uid, "label": nodes_by_uid[head_uid].get("label")}, False)
                        )
                inactive_entries.append((uid, item, kept_only))
            else:
                active_entries.append((uid, item, kept_only))

    seen_dedup: set[tuple[str, str, bool]] = set()
    truncated = False

    def try_append(entry_text: str) -> bool:
        nonlocal truncated
        candidate = "\n".join((*lines, entry_text))
        if count_tokens(candidate) <= max_tokens:
            lines.append(entry_text)
            return True
        truncated = True
        return False

    # 1. Standing changes since last turn (high signal for updated/invalidated conclusions).
    for item in changed:
        if not isinstance(item, dict) or not item.get("uid"):
            continue
        uid = str(item["uid"])
        handle = alias_handle(_handle_for_node(nodes_by_uid.get(uid), uid))
        label = str(item.get("label") or uid)
        standing = str(item.get("standing") or "changed")
        try_append(f"changed: [{handle}] {label} ({standing})")

    # 2. Active entered & kept items (entered before kept), skipping exact duplicates.
    rendered_any_item = False
    for uid, item, kept_only in active_entries:
        node = nodes_by_uid.get(uid)
        entry_text, dedup_key = _format_ws_entry(
            uid, item, node, kept_only=kept_only, alias_handle=alias_handle
        )
        if dedup_key in seen_dedup:
            continue
        seen_dedup.add(dedup_key)
        if try_append(entry_text):
            rendered_any_item = True

    # 3. Dated transcript chunks returned by /retrieve/context when budget remains.
    raw_chunks = response.get("chunks") if isinstance(response.get("chunks"), list) else []
    for ch in raw_chunks:
        if not isinstance(ch, dict):
            continue
        cuid = str(ch.get("uid") or ch.get("chunk_uid") or "")
        content = _ws_chunk_window(str(ch.get("content") or ch.get("text") or ""), query_text, 220)
        if not content:
            continue
        cdate = str(ch.get("stated_at") or "").strip()
        date_tag = f"[{cdate}]" if cdate else ""
        dedup_key = (content.lower(), date_tag, False)
        if dedup_key in seen_dedup:
            continue
        seen_dedup.add(dedup_key)
        handle = alias_handle(f"c:{cuid}") if cuid else "c:chunk"
        prefix = f"[{handle}] {date_tag}" if date_tag else f"[{handle}]"
        if try_append(f'{prefix} "{content}"'):
            rendered_any_item = True

    # 4. Demoted superseded / invalidated items only if room remains after active evidence.
    if inactive_entries:
        demoted_lines: list[str] = []
        for uid, item, kept_only in inactive_entries:
            node = nodes_by_uid.get(uid)
            entry_text, dedup_key = _format_ws_entry(
                uid, item, node, kept_only=kept_only, alias_handle=alias_handle
            )
            if dedup_key in seen_dedup:
                continue
            seen_dedup.add(dedup_key)
            demoted_lines.append(entry_text)
        if demoted_lines and try_append(f"earlier / superseded (not current):\n{demoted_lines[0]}"):
            rendered_any_item = True
            for dline in demoted_lines[1:]:
                if try_append(dline):
                    rendered_any_item = True

    # 5. Compact left summary if room remains.
    if left:
        left_parts = []
        for item in left[:6]:
            if not isinstance(item, dict) or not item.get("uid"):
                continue
            uid = str(item["uid"])
            handle = alias_handle(_handle_for_node(nodes_by_uid.get(uid), uid))
            label = str(item.get("label") or uid)
            reason = str(item.get("reason") or "faded")
            left_parts.append(f"[{handle}] {label} ({reason})")
        if left_parts:
            try_append("left: " + "; ".join(left_parts))

    # Fall back to plain graph lines from context_text when the server returned no node UIDs.
    if not nodes_by_uid and isinstance(response.get("context_text"), str) and response["context_text"].strip():
        plain = _graph_items(response["context_text"], with_quotes=False)
        for p in (plain or [response["context_text"].strip()]):
            if try_append(p):
                rendered_any_item = True

    # If tight max_tokens could not fit even one full item line, include the top active
    # item truncated cleanly to fit rather than returning only a bare header.
    if not rendered_any_item and active_entries:
        uid, item, kept_only = active_entries[0]
        entry_text, _ = _format_ws_entry(
            uid, item, nodes_by_uid.get(uid), kept_only=kept_only, alias_handle=alias_handle
        )
        text = truncate_tokens("\n".join((*lines, entry_text)), max_tokens)
        return text, True

    text = "\n".join(lines)
    if count_tokens(text) > max_tokens:
        return truncate_tokens(text, max_tokens), True
    return text, truncated


_HANDLES_PARAM: dict[str, Any] = {
    "type": "array",
    "items": {"type": "string"},
    "maxItems": 32,
}
_MAX_TOKENS_PARAM: dict[str, Any] = {
    "type": "integer",
    "minimum": 1,
    "description": "Size of this read. Defaults to a third of the checkpoint read budget.",
}

_NAVIGATE_READ_TOOLS: tuple[dict[str, Any], ...] = (
    {
        "type": "function",
        "function": {
            "name": "open",
            "description": (
                "Read the full content of one or more items by handle (copy handles exactly, "
                "e.g. n:uid or c:uid). Optionally pass range [start, end] for a character slice."
            ),
            "parameters": {
                "type": "object",
                "additionalProperties": False,
                "properties": {
                    "handles": _HANDLES_PARAM,
                    "range": {
                        "type": "array",
                        "items": {"type": "integer", "minimum": 0},
                        "minItems": 2,
                        "maxItems": 2,
                    },
                    "max_tokens": _MAX_TOKENS_PARAM,
                },
                "required": ["handles"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "around",
            "description": (
                "Read passages before and after a source chunk (c: handle) and items extracted "
                "from it, or read the source passage an item (n: handle) came from."
            ),
            "parameters": {
                "type": "object",
                "additionalProperties": False,
                "properties": {
                    "handles": _HANDLES_PARAM,
                    "window": {"type": "integer", "minimum": 1, "maximum": 3},
                    "max_tokens": _MAX_TOKENS_PARAM,
                },
                "required": ["handles"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "follow",
            "description": (
                "List items linked to the given handles, optionally filtered by relation types, "
                "direction (out, in, both), and hop depth (1 to 3)."
            ),
            "parameters": {
                "type": "object",
                "additionalProperties": False,
                "properties": {
                    "handles": _HANDLES_PARAM,
                    "relations": {
                        "type": "array",
                        "items": {"type": "string"},
                        "description": (
                            "Optional graph edge types only (e.g. SUPPORTS, DERIVED_FROM, "
                            "SUPERSEDES, CONTRADICTS, INVALIDATES, ABOUT, EXTRACTED_FROM, "
                            "CAUSES, DEPENDS_ON, RELATES_TO). Omit to follow all links."
                        ),
                    },
                    "direction": {"type": "string", "enum": ["out", "in", "both"]},
                    "depth": {"type": "integer", "minimum": 1, "maximum": 3},
                    "limit": {"type": "integer", "minimum": 1, "maximum": 50},
                    "max_tokens": _MAX_TOKENS_PARAM,
                },
                "required": ["handles"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "walk",
            "description": (
                "Run a multi-seed spreading walk from handles you chose and return the most "
                "strongly connected items with how they were reached."
            ),
            "parameters": {
                "type": "object",
                "additionalProperties": False,
                "properties": {
                    "handles": _HANDLES_PARAM,
                    "relations": {
                        "type": "array",
                        "items": {"type": "string"},
                        "description": (
                            "Optional graph edge types only (e.g. SUPPORTS, DERIVED_FROM, "
                            "SUPERSEDES, CONTRADICTS, INVALIDATES, ABOUT, EXTRACTED_FROM, "
                            "CAUSES, DEPENDS_ON, RELATES_TO). Omit to follow all links."
                        ),
                    },
                    "rounds": {"type": "integer", "minimum": 1, "maximum": 4},
                    "limit": {"type": "integer", "minimum": 1, "maximum": 50},
                    "max_tokens": _MAX_TOKENS_PARAM,
                },
                "required": ["handles"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "lookup",
            "description": "Resolve an identifier or entity name to its item handle.",
            "parameters": {
                "type": "object",
                "additionalProperties": False,
                "properties": {
                    "name": {"type": "string"},
                    "limit": {"type": "integer", "minimum": 1, "maximum": 50},
                    "max_tokens": _MAX_TOKENS_PARAM,
                },
                "required": ["name"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "check",
            "description": (
                "Check whether one or more conclusions still stand: full support chains, "
                "supersession head (current, superseded, cycle, undetermined), and cap reports."
            ),
            "parameters": {
                "type": "object",
                "additionalProperties": False,
                "properties": {
                    "handles": {
                        "type": "array",
                        "items": {"type": "string"},
                        "maxItems": 8,
                    },
                    "max_tokens": _MAX_TOKENS_PARAM,
                },
                "required": ["handles"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "more",
            "description": "Continue the previous listing move past its page or budget limit.",
            "parameters": {
                "type": "object",
                "additionalProperties": False,
                "properties": {
                    "token": {"type": "string"},
                    "max_tokens": _MAX_TOKENS_PARAM,
                },
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "context",
            "description": (
                "Read or steer the session working set. Omit text to re-read the current turn "
                "with updated focus, pin, or drop handles. The session token is held automatically."
            ),
            "parameters": {
                "type": "object",
                "additionalProperties": False,
                "properties": {
                    "text": {"type": "string"},
                    "focus": _HANDLES_PARAM,
                    "pin": _HANDLES_PARAM,
                    "drop": _HANDLES_PARAM,
                    "rounds": {"type": "integer", "minimum": 1, "maximum": 4},
                    "relations": {
                        "type": "array",
                        "items": {"type": "string"},
                        "description": (
                            "Optional graph edge types only (e.g. SUPPORTS, DERIVED_FROM, "
                            "SUPERSEDES, CONTRADICTS, INVALIDATES, ABOUT, EXTRACTED_FROM, "
                            "CAUSES, DEPENDS_ON, RELATES_TO). Omit to follow all links."
                        ),
                    },
                    "new_session": {"type": "boolean"},
                    "max_tokens": _MAX_TOKENS_PARAM,
                },
            },
        },
    },
)
