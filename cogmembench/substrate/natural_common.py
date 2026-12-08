"""Shared parts of the ``mem0-natural`` and ``zep-natural`` adapters.

Both give a hosted memory service only what a deployed agent would give it, the public events
as session transcripts, and read back only what the service's documented read path returns.
This module holds what the two have in common: settings loading, the https-or-loopback rule,
logical-time-to-date mapping, session buffering, the ingest budget, request retries and the
canonical capabilities they declare absent. The two older natural adapters
(``mindgraph-natural``, ``supermemory-natural``) are not built on it.
"""

from __future__ import annotations

import hashlib
import json
import re
import urllib.error
import urllib.parse
from collections.abc import Callable
from contextlib import nullcontext
from dataclasses import fields
from datetime import date, datetime, timedelta, timezone
from typing import Any

from ..scenarios.schema import Event
from ..telemetry.tokens import count_words, joined_tokens, truncate_joined
from .adapter import (
    ClockOrderError,
    IsolationError,
    SnapshotResult,
    SubstrateError,
    UnsupportedCapabilityError,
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
from .vendors import JSONTransport

LOOPBACK_HOSTS = frozenset({"127.0.0.1", "localhost", "::1"})
PREFIX_PATTERN = re.compile(r"^[a-zA-Z0-9_-]{1,40}$")
# The documented rate limit answers 429; a request is repeated this many times.
RATE_LIMIT_ATTEMPTS = 5
# A request that stalls (a timeout or a dropped connection) is tried this many times.
STALL_ATTEMPTS = 8
# A search needs a query; this one only asks whether anything is stored.
EMPTINESS_PROBE = "any stored content"
DATE_FIELD = "session_date"
TIMESTAMP_FIELD = "session_timestamp"
PART_FIELD = "session_part"


class IngestBudgetExceeded(SubstrateError):
    """More session text was submitted than ``max_ingest_tokens`` allows."""


def settings_from_json(cls: type, raw: str | None, env_name: str) -> Any:
    """A settings dataclass from one JSON object; unknown keys are refused."""
    if not raw or not raw.strip():
        return cls()
    data = json.loads(raw)
    if not isinstance(data, dict):
        raise TypeError(f"{env_name} must be a JSON object")
    unknown = sorted(set(data) - {item.name for item in fields(cls)})
    if unknown:
        raise ValueError(f"unknown {env_name} settings: {unknown}")
    return cls(**data)


def settings_manifest(settings: Any) -> dict[str, Any]:
    return {item.name: getattr(settings, item.name) for item in fields(settings)}


def check_common_settings(settings: Any, prefix_field: str = "user_prefix") -> None:
    """Validation every natural vendor setting object shares."""
    if int(settings.evidence_max_tokens) <= 0:
        raise ValueError("evidence_max_tokens must be positive")
    if settings.max_ingest_tokens is not None and int(settings.max_ingest_tokens) <= 0:
        raise ValueError("max_ingest_tokens must be positive")
    for name in ("processing_timeout_seconds", "reset_timeout_seconds"):
        if float(getattr(settings, name)) <= 0:
            raise ValueError(f"{name} must be positive")
    if float(settings.poll_seconds) < 0:
        raise ValueError("poll_seconds cannot be negative")
    if not PREFIX_PATTERN.match(getattr(settings, prefix_field)):
        raise ValueError(f"{prefix_field} must be 1 to 40 letters, digits, '_' or '-'")
    date.fromisoformat(settings.base_date)


def check_extra(extra: Any, reserved: frozenset[str], name: str) -> None:
    if not isinstance(extra, dict):
        raise TypeError(f"{name} must be a JSON object")
    clash = sorted(set(extra) & reserved)
    if clash:
        raise ValueError(f"{name} cannot set {clash}; the adapter sets them")


def require_safe_base_url(base_url: str, adapter_name: str) -> str:
    """The host of ``base_url``; a key is only ever sent over https or to a loopback address."""
    parsed = urllib.parse.urlparse(base_url)
    host = parsed.hostname or ""
    if parsed.scheme != "https" and host not in LOOPBACK_HOSTS:
        raise ValueError(
            f"{adapter_name} sends an API key and only uses https, or a loopback address"
        )
    return host


def external_id(prefix: str, namespace: str) -> str:
    """A neutral, repeatable service-side name for a benchmark namespace."""
    return f"{prefix}-{hashlib.sha256(namespace.encode()).hexdigest()[:32]}"


def fit_texts(texts: list[str], max_items: int, token_budget: int) -> tuple[list[str], bool]:
    """The longest prefix of ``texts`` that fits the item and token budget.

    Texts are taken in the order given. The first that does not fit is cut to the tokens
    that remain and nothing after it is used, so a lower-ranked text never takes the place
    of a higher-ranked one. Tokens are counted as the executor counts the context it builds:
    the texts joined by newlines.
    """
    kept: list[str] = []
    used = 0
    truncated = len(texts) > max_items
    for text in texts[:max_items]:
        total = joined_tokens(used, kept, text)
        if total <= token_budget:
            kept.append(text)
            used = total
            continue
        remainder = truncate_joined(used, kept, text, token_budget)
        if remainder:
            kept.append(remainder)
        truncated = True
        break
    return kept, truncated


def parse_instant(value: Any) -> datetime | None:
    """An aware datetime from an RFC 3339 / ISO 8601 string, else ``None``."""
    if not isinstance(value, str) or not value.strip():
        return None
    text = value.strip().replace("Z", "+00:00")
    # Python before 3.11 cannot parse more than six fractional digits.
    text = re.sub(r"(\.\d{6})\d+", r"\1", text)
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError:
        return None
    return parsed if parsed.tzinfo is not None else parsed.replace(tzinfo=timezone.utc)


def rfc3339(moment: datetime) -> str:
    return moment.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


class NaturalVendorBase:
    """Trial state, time mapping, buffering and retries for a hosted natural adapter.

    Subclasses set ``adapter_name`` and implement ``_submit`` (one session part to the
    service), ``_drain_inflight`` (wait for submitted parts) and the read path.
    """

    adapter_name = "natural-vendor"
    ingest_tokens_submitted = 0
    # Paths of requests that add content; they are never repeated blindly after a stall.
    _write_suffixes: tuple[str, ...] = ()

    def _init_common(
        self,
        settings: Any,
        transport: JSONTransport,
        sleep: Callable[[float], None],
        monotonic: Callable[[], float],
    ) -> None:
        self.settings = settings
        self.http = transport
        self._sleep = sleep
        self._monotonic = monotonic
        self._base_date = date.fromisoformat(settings.base_date)
        self._namespace: str | None = None
        self._external: str | None = None

    def _start_common(self) -> None:
        self._last_logical_time = 0
        self._open: dict[str, list[Event]] = {}
        self._inflight: dict[str, float] = {}
        self._session_parts: dict[str, int] = {}
        self._tokens_submitted = 0
        self._parts_submitted = 0
        self._status_polls = 0
        self._reads = 0
        self._retrieval_sequence = 0
        self._stalled_requests = 0
        self._latest_submitted = 0
        self._dropped: dict[str, int] = {}
        self._timer = CaptureTimer(self._monotonic)

    def _require_namespace(self) -> tuple[str, str]:
        if self._namespace is None or self._external is None:
            raise IsolationError("reset(namespace) must be called before use")
        return self._namespace, self._external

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

    def _midnight(self, logical_time: int) -> datetime:
        day = self._date(logical_time)
        return datetime(day.year, day.month, day.day, tzinfo=timezone.utc)

    def _timestamp(self, logical_time: int) -> int:
        """Unix seconds at 00:00 UTC of the logical time's date."""
        return int(self._midnight(logical_time).timestamp())

    def _drop(self, reason: str) -> None:
        self._dropped[reason] = self._dropped.get(reason, 0) + 1

    def _request(
        self, method: str, path: str, body: Any = None, *, allow_not_found: bool = False
    ) -> Any:
        """One API request, repeated while the rate limit answers 429 or a read stalls."""
        repeatable = not any(path.split("?")[0].endswith(suffix) for suffix in self._write_suffixes)
        limited = stalled = 0
        while True:
            try:
                return self.http.request(method, path, body, allow_not_found=allow_not_found)
            except RuntimeError as exc:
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

    # ── write path shared by both vendors ───────────────────────────────────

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
            self._submit_session(session_id, events)

    def quiesce(self) -> None:
        """Deliberately lazy: ingestion is awaited by the next read, not after every event.

        The barrier the contract needs is "a read sees everything observed", which
        ``_drain`` gives.
        """

    def _next_part(self, session_id: str) -> int:
        part = self._session_parts.get(session_id, 0) + 1
        self._session_parts[session_id] = part
        return part

    def _check_ingest_budget(self) -> None:
        limit = self.settings.max_ingest_tokens
        used = type(self).ingest_tokens_submitted
        if limit is not None and used >= limit:
            raise IngestBudgetExceeded(
                f"{used} tokens of session text have been submitted, at or over the "
                f"{limit}-token budget; no further sessions will be submitted in this run"
            )

    def _submit_session(self, session_id: str, events: list[Event]) -> None:
        self._check_ingest_budget()
        logical_time = int(events[0].report_time or self._last_logical_time)
        part = self._next_part(session_id)
        tokens = sum(count_words(event.content) for event in events)
        self._submit(session_id, part, events, logical_time)
        self._parts_submitted += 1
        self._tokens_submitted += tokens
        type(self).ingest_tokens_submitted += tokens
        self._latest_submitted = max(self._latest_submitted, logical_time)

    def _drain(self, *, read: bool = True) -> None:
        """Submit open sessions, then wait until every submission is readable.

        ``read=False`` is the final drain in ``usage_report``: no read waits on it, so the
        wait is not counted as read wait.
        """
        self._require_namespace()
        with self._timer.waiting() if read else nullcontext():
            for session_id in list(self._open):
                self._submit_session(session_id, self._open.pop(session_id))
            self._drain_inflight()

    def _wait_or_fail(self, key: str, state: str) -> None:
        if self._monotonic() - self._inflight[key] > self.settings.processing_timeout_seconds:
            raise SubstrateError(
                f"{self.adapter_name}: submission {key} was not ready within "
                f"{self.settings.processing_timeout_seconds:.0f}s (status {state or 'unknown'})"
            )

    def _artifact(self, namespace: str, logical_time: int, index: int, text: str) -> CognitiveArtifact:
        return CognitiveArtifact(
            artifact_id=f"{namespace}:{self.adapter_name}:{self._retrieval_sequence}:{index}",
            kind=ArtifactKind.SOURCE,
            content=text,
            scenario_id=namespace,
            valid_time=TimeInterval(logical_time),
            transaction_time=TimeInterval(logical_time),
            actor_id=self.adapter_name,
            visibility=Visibility.PUBLIC,
        )

    def _wait(self) -> None:
        self._sleep(self.settings.poll_seconds)

    def _deadline(self) -> float:
        return self._monotonic() + self.settings.reset_timeout_seconds

    def _past(self, deadline: float) -> bool:
        return self._monotonic() > deadline

    # ── declared-absent capabilities ─────────────────────────────────────────

    def commit(self, artifact: CognitiveArtifact, logical_time: int) -> CognitiveArtifact:
        raise UnsupportedCapabilityError(
            f"{self.adapter_name} writes only public events; canonical commits are unsupported"
        )

    def revise(
        self, artifact_id: str, revision: CognitiveArtifact, logical_time: int
    ) -> CognitiveArtifact:
        raise UnsupportedCapabilityError(
            f"{self.adapter_name} writes only public events; canonical revisions are unsupported"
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
            f"{self.adapter_name} writes only public events; canonical relations are unsupported"
        )

    def snapshot(self, valid_at: int | None = None, known_at: int | None = None) -> SnapshotResult:
        raise UnsupportedCapabilityError(
            f"{self.adapter_name} does not map extracted memories back to canonical artifacts"
        )

    def export_audit(self, decision_ref: str) -> AuditReceipt:
        raise UnsupportedCapabilityError(f"{self.adapter_name} has no canonical audit export")
