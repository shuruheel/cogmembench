"""Zep Cloud in natural mode: documented thread messages, read through the documented context block.

This adapter gives Zep only what a deployed agent would give it, the public events as thread
messages, and reads back only what its context-assembly endpoint returns:

    observe        buffers the event in its session
    close_session  POST /api/v4/threads, then POST /api/v4/threads/{uuid}/messages
                   (Zep extracts facts and entities; the call answers 202 with a task)
    retrieve       waits for the tasks, then POST /api/v4/graphs/{graph_uuid}/context

Nothing canonical is written, so the treatments that need canonical writes (agent-directed
capture, oracle capture) and the instrumented track (snapshot, audit export) are declared
absent in the capability manifest and raise ``UnsupportedCapabilityError``.

API basis. Every call follows the public Zep v4 reference (help.getzep.com, v4 is the
documented default) as read on 2026-11-17. No request was made to the service while this
adapter was written, and no live run has been made with it. Every request and response shape
below is unverified until the first live call.

    POST /api/v4/users/lookup  (``user_id``; answers the user with ``uuid``, ``graph_uuid``)
        https://help.getzep.com/sdk-reference/user/lookup
    POST /api/v4/users  (``user_id``, ``time_zone``; 201 with ``uuid``, ``graph_uuid``)
        https://help.getzep.com/sdk-reference/user/create
    DELETE /api/v4/users/{user_uuid}  (202 ``{task}``; threads, messages and graph go with it)
        https://help.getzep.com/sdk-reference/user/delete
    POST /api/v4/threads  (``user_uuid``; 201 with ``uuid``)
        https://help.getzep.com/sdk-reference/thread/create
    POST /api/v4/threads/{thread_uuid}/messages  (``messages[{role, content, metadata (at most
        10 keys), reference_time}]``; answers ``{messages[{uuid}], task{uuid}}``)
        https://help.getzep.com/sdk-reference/thread/add-messages
    GET /api/v4/tasks/{task_uuid}  (``status`` pending | processing | succeeded | partial |
        failed, ``created_at``, ``started_at``, ``completed_at``, ``error``,
        ``result.episodes[{episode_uuid}]``)
        https://help.getzep.com/sdk-reference/task/get
    POST /api/v4/graphs/{graph_uuid}/context  (``query``, ``filters.date_filters.any_of[{all_of[
        {field, operator, value}]}]``, ``include_results``, ``max_characters``, ``recency_bias``,
        ``template_uuid``; answers ``{context, results{edges, nodes, observations,
        thread_summaries, episodes}, truncated}``)
        https://help.getzep.com/sdk-reference/graph/get-context
    POST /api/v4/graphs/{graph_uuid}/search/edges and /search/episodes  (``query``; answers
        ``{items}``; used only to confirm a reset graph is empty)
        https://help.getzep.com/sdk-reference/graph/search-edges
    Authentication: ``Authorization: Api-Key <key>``

Each call lives in one small method so that a correction after the first live call touches one
place.

Isolation is one Zep user per benchmark namespace, external ``user_id``
``<user_prefix>-<sha256(namespace)[:32]>``. ``reset`` deletes that user if it exists, waits for
the delete task, creates the user again and confirms its graph has no edges and no episodes.

Logical time is mapped to calendar dates (``base_date`` + N days). Each session part is one Zep
thread; every message carries the session date as ``reference_time`` (Zep's time for temporal
reasoning) and as metadata.

As-of handling. Zep stamps ``created_at`` with wall-clock time, so a world date cannot be
compared with it directly. For a read as of time A the adapter uses a fence: the server
``started_at`` (else ``created_at``) of the first add task whose session is dated after A. Under
the assumption that Zep processes one user's messages in order, everything an earlier session
produced was created before that time. The request carries ``created_at < fence``. The client
then checks the returned results again: it drops an edge created at or after the fence, and a
node, observation or thread summary that is linked to a later session's episode or that carries
no episode list it can check, because those summaries are rewritten as later sessions arrive.
When there is no later-dated session there is no fence and the service's block is used as
returned. When the checkpoint names a valid time V, the request also asks for facts valid at V.
"""

from __future__ import annotations

import os
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime, timezone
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
    TIMESTAMP_FIELD,
    NaturalVendorBase,
    check_common_settings,
    check_extra,
    external_id,
    fit_texts,
    parse_instant,
    require_safe_base_url,
    rfc3339,
    settings_from_json,
    settings_manifest,
)
from .vendors import HTTPJSONTransport, JSONTransport

SETTINGS_ENV = "COGMEMBENCH_ZEP_NATURAL"
API_KEY_ENV = "ZEP_API_KEY"
BASE_URL_ENV = "ZEP_API_URL"
DEFAULT_BASE_URL = "https://api.getzep.com"
API = "/api/v4"
RESERVED_CONTEXT_FIELDS = frozenset({"query", "filters", "include_results", "max_characters"})
RECENCY_BIAS = (None, "off", "mild", "strong")
TASK_DONE = "succeeded"
TASK_PARTIAL = "partial"
TASK_FAILED = "failed"
# Context results whose text Zep rewrites as later sessions arrive.
SUMMARY_KINDS = ("nodes", "observations", "thread_summaries")


@dataclass(frozen=True)
class ZepNaturalSettings:
    """Read and write shape. Defaults are the documented product defaults."""

    # Send the checkpoint's valid time as a valid_at / invalid_at date filter.
    send_valid_time: bool = True
    # None leaves the field out, so the service default applies.
    recency_bias: str | None = None
    template_uuid: str | None = None
    # max_characters = token budget * this; the token budget is enforced again after the read.
    chars_per_token: int = 4
    # Messages per add call. Zep does not document a limit here.
    message_batch: int = 30
    evidence_max_tokens: int = 1200
    # Stop submitting sessions once this many tokens of session text have been sent in this
    # process, counted with the benchmark's counter. ``None`` disables the guard.
    max_ingest_tokens: int | None = None
    processing_timeout_seconds: float = 900.0
    reset_timeout_seconds: float = 300.0
    poll_seconds: float = 2.0
    base_date: str = "2030-01-01"
    user_prefix: str = "sessions"
    time_zone: str = "UTC"
    context_extra: dict[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        if self.recency_bias not in RECENCY_BIAS:
            raise ValueError(f"recency_bias must be one of {RECENCY_BIAS}")
        if not 1 <= int(self.chars_per_token) <= 16:
            raise ValueError("chars_per_token must be between 1 and 16")
        if not 1 <= int(self.message_batch) <= 500:
            raise ValueError("message_batch must be between 1 and 500")
        if not str(self.time_zone).strip():
            raise ValueError("time_zone must be non-empty")
        check_common_settings(self)
        check_extra(self.context_extra, RESERVED_CONTEXT_FIELDS, "context_extra")

    @classmethod
    def from_json(cls, raw: str | None) -> ZepNaturalSettings:
        return settings_from_json(cls, raw, SETTINGS_ENV)

    def to_manifest(self) -> dict[str, Any]:
        return settings_manifest(self)


class ZepNaturalAdapter(NaturalVendorBase):
    """Automatic-capture substrate backed by Zep Cloud's own write and read paths."""

    adapter_name = "zep-natural"
    adapter_version = "v4-threads+graph-context-v1"
    # Process-wide: the runner builds a new adapter for every trial and the budget is per run.
    ingest_tokens_submitted = 0
    _write_suffixes = ("/messages", "/threads", "/users")

    def __init__(
        self,
        base_url: str = DEFAULT_BASE_URL,
        *,
        api_key: str | None = None,
        settings: ZepNaturalSettings | None = None,
        transport: JSONTransport | None = None,
        sleep: Callable[[float], None] = time.sleep,
        monotonic: Callable[[], float] = time.monotonic,
    ) -> None:
        self._host = require_safe_base_url(base_url, self.adapter_name)
        if transport is None and not api_key:
            raise RuntimeError(f"zep-natural requires {API_KEY_ENV}")
        # The key goes to the transport only, so no manifest, usage report or error built
        # here can contain it.
        http = transport or HTTPJSONTransport(
            base_url,
            headers={
                "Authorization": f"Api-Key {api_key}",
                "Accept": "application/json",
                "User-Agent": "memory-adapter/1.0 (python-urllib)",
            },
            timeout=120,
        )
        self._init_common(settings or ZepNaturalSettings(), http, sleep, monotonic)
        self._user_uuid: str | None = None
        self._graph_uuid: str | None = None
        self._start_trial()

    @classmethod
    def from_env(cls, base_url: str | None = None) -> ZepNaturalAdapter:
        api_key = os.getenv(API_KEY_ENV, "").strip()
        if not api_key:
            raise RuntimeError(f"zep-natural requires {API_KEY_ENV}")
        return cls(
            base_url or os.getenv(BASE_URL_ENV) or DEFAULT_BASE_URL,
            api_key=api_key,
            settings=ZepNaturalSettings.from_json(os.getenv(SETTINGS_ENV)),
        )

    def _start_trial(self) -> None:
        self._start_common()
        self._threads = 0
        self._tasks_polled = 0
        self._tasks_partial = 0
        self._partial_errors: list[str] = []
        # Task uuid -> logical time of its session, and the message uuids it carried.
        self._task_session: dict[str, int] = {}
        self._task_messages: dict[str, list[str]] = {}
        # (session logical time, server time the task started) for every finished task.
        self._task_starts: list[tuple[int, datetime]] = []
        # Episode (or message) uuid -> logical time of its session.
        self._episode_time: dict[str, int] = {}
        self._episodes_from_tasks = 0
        self._episode_lists_seen = 0
        self._episode_matches = 0
        # Logical time of every submitted session part.
        self._session_times: list[int] = []
        self._rerendered = 0
        self._results_admitted = 0

    # ── isolation ────────────────────────────────────────────────────────────

    def reset(self, namespace: str) -> None:
        if not namespace.strip():
            raise IsolationError("namespace must be non-empty")
        user_id = external_id(self.settings.user_prefix, namespace)
        deadline = self._deadline()
        existing = self._lookup_user(user_id)
        if existing is not None:
            self._delete_user(user_id, str(existing["uuid"]), deadline)
        user = self._create_user(user_id, deadline)
        self._user_uuid = str(user["uuid"])
        self._graph_uuid = str(user.get("graph_uuid") or user["uuid"])
        while not self._graph_empty():
            if self._past(deadline):
                raise IsolationError(
                    f"Zep user {user_id} still has graph content "
                    f"{self.settings.reset_timeout_seconds:.0f}s after it was recreated"
                )
            self._wait()
        self._namespace = namespace
        self._external = user_id
        self._start_trial()

    def _lookup_user(self, user_id: str) -> dict[str, Any] | None:
        """``POST /api/v4/users/lookup``; ``None`` when the user does not exist (404)."""
        result = self._request("POST", f"{API}/users/lookup", {"user_id": user_id},
                               allow_not_found=True)
        if result is None:
            return None
        if not isinstance(result, dict) or not result.get("uuid"):
            raise SubstrateError(f"POST {API}/users/lookup returned {str(result)[:300]}")
        return result

    def _delete_user(self, user_id: str, user_uuid: str, deadline: float) -> None:
        """``DELETE /api/v4/users/{uuid}``; waits for its task, then for the lookup to miss."""
        result = self._request("DELETE", f"{API}/users/{user_uuid}", allow_not_found=True)
        task = result.get("task") if isinstance(result, dict) else None
        task_uuid = task.get("uuid") if isinstance(task, dict) else None
        while task_uuid:
            status = str(self._task(str(task_uuid)).get("status") or "")
            if status == TASK_DONE:
                break
            if status in {TASK_FAILED, TASK_PARTIAL}:
                raise IsolationError(f"deleting Zep user {user_id} ended {status}")
            if self._past(deadline):
                raise IsolationError(f"deleting Zep user {user_id} timed out")
            self._wait()
        while self._lookup_user(user_id) is not None:
            if self._past(deadline):
                raise IsolationError(f"Zep user {user_id} still exists after its delete finished")
            self._wait()

    def _create_user(self, user_id: str, deadline: float) -> dict[str, Any]:
        """``POST /api/v4/users``; a 409 (the old user not yet gone) is retried to the deadline."""
        body = {"user_id": user_id, "time_zone": self.settings.time_zone}
        while True:
            try:
                result = self._request("POST", f"{API}/users", body)
            except RuntimeError as exc:
                if "HTTP 409" not in str(exc) or self._past(deadline):
                    raise
                self._wait()
                continue
            if not isinstance(result, dict) or not result.get("uuid"):
                raise SubstrateError(f"POST {API}/users returned {str(result)[:300]}")
            return result

    def _graph_empty(self) -> bool:
        """Edge and episode search for a probe query both return nothing."""
        for kind in ("edges", "episodes"):
            result = self._request(
                "POST",
                f"{API}/graphs/{self._graph_uuid}/search/{kind}?page_size=1",
                {"query": EMPTINESS_PROBE},
                allow_not_found=True,
            )
            if isinstance(result, dict) and result.get("items"):
                return False
        return True

    # ── write path ───────────────────────────────────────────────────────────

    def _submit(self, session_id: str, part: int, events: list[Event], logical_time: int) -> None:
        self._require_namespace()
        thread_uuid = self._create_thread()
        self._session_times.append(logical_time)
        reference = rfc3339(self._midnight(logical_time))
        metadata = {
            DATE_FIELD: self._date(logical_time).isoformat(),
            TIMESTAMP_FIELD: self._timestamp(logical_time),
            PART_FIELD: f"{session_id}#p{part}",
        }
        messages = [
            {
                "role": "assistant" if event.role == "assistant" else "user",
                "content": event.content,
                "metadata": metadata,
                "reference_time": reference,
            }
            for event in events
        ]
        size = int(self.settings.message_batch)
        for start in range(0, len(messages), size):
            task_uuid, message_uuids = self._add_messages(thread_uuid, messages[start : start + size])
            for message_uuid in message_uuids:
                self._episode_time[message_uuid] = logical_time
            if task_uuid is None:
                continue
            self._inflight[task_uuid] = self._monotonic()
            self._task_session[task_uuid] = logical_time
            self._task_messages[task_uuid] = message_uuids
            self._timer.submitted(task_uuid)

    def _create_thread(self) -> str:
        """``POST /api/v4/threads``: one thread per benchmark session part."""
        result = self._request("POST", f"{API}/threads", {"user_uuid": self._user_uuid})
        if not isinstance(result, dict) or not result.get("uuid"):
            raise SubstrateError(f"POST {API}/threads returned {str(result)[:300]}")
        self._threads += 1
        return str(result["uuid"])

    def _add_messages(
        self, thread_uuid: str, messages: list[dict[str, Any]]
    ) -> tuple[str | None, list[str]]:
        """``POST /api/v4/threads/{uuid}/messages``; returns the task uuid and message uuids.

        An add that stalls is not repeated: the messages may already be stored, and Zep has no
        documented way to look them up by content.
        """
        result = self._request("POST", f"{API}/threads/{thread_uuid}/messages", {"messages": messages})
        if not isinstance(result, dict):
            raise SubstrateError(f"POST {API}/threads/.../messages returned {str(result)[:300]}")
        task = result.get("task")
        task_uuid = task.get("uuid") if isinstance(task, dict) else None
        stored = result.get("messages") if isinstance(result.get("messages"), list) else []
        uuids = [str(row["uuid"]) for row in stored if isinstance(row, dict) and row.get("uuid")]
        return (str(task_uuid) if task_uuid else None), uuids

    def _task(self, task_uuid: str) -> dict[str, Any]:
        """``GET /api/v4/tasks/{uuid}``."""
        self._status_polls += 1
        result = self._request("GET", f"{API}/tasks/{task_uuid}")
        if not isinstance(result, dict):
            raise SubstrateError(f"GET {API}/tasks/{task_uuid} returned {str(result)[:300]}")
        return result

    def _drain_inflight(self) -> None:
        while self._inflight:
            task_uuid = next(iter(self._inflight))
            task = self._task(task_uuid)
            self._tasks_polled += 1
            status = str(task.get("status") or "")
            done = status in {TASK_DONE, TASK_PARTIAL, TASK_FAILED}
            self._timer.polled(task_uuid, ready=done, server_seconds=_task_seconds(task))
            if status == TASK_FAILED:
                raise SubstrateError(
                    f"Zep failed to process add task {task_uuid}: {str(task.get('error'))[:300]}"
                )
            if done:
                del self._inflight[task_uuid]
                if status == TASK_PARTIAL:
                    self._tasks_partial += 1
                    self._partial_errors.append(str(task.get("error"))[:200])
                self._record_task(task_uuid, task)
                continue
            self._wait_or_fail(task_uuid, status)
            self._wait()

    def _record_task(self, task_uuid: str, task: dict[str, Any]) -> None:
        """Remember when the task started on the server and which episodes it added."""
        logical_time = self._task_session.pop(task_uuid, self._last_logical_time)
        self._task_messages.pop(task_uuid, None)
        started = parse_instant(task.get("started_at")) or parse_instant(task.get("created_at"))
        if started is not None:
            self._task_starts.append((logical_time, started))
        result = task.get("result") if isinstance(task.get("result"), dict) else {}
        for row in result.get("episodes") or []:
            if isinstance(row, dict) and row.get("episode_uuid"):
                self._episode_time[str(row["episode_uuid"])] = logical_time
                self._episodes_from_tasks += 1

    # ── read path ────────────────────────────────────────────────────────────

    def retrieve(
        self,
        query: str,
        budget: RetrievalBudget,
        logical_time: int,
        valid_at: int | None = None,
        known_at: int | None = None,
    ) -> RetrievalResult:
        namespace, _ = self._require_namespace()
        self._advance(logical_time)
        self._drain()
        as_of_time = known_at if known_at is not None else logical_time
        token_budget = budget.max_context_tokens or self.settings.evidence_max_tokens
        fence = self._fence(as_of_time)
        response = self._context(query, token_budget, fence, valid_at)
        lines = self._admitted_lines(response, fence, as_of_time)
        self._retrieval_sequence += 1
        texts, truncated = fit_texts(lines, budget.max_items, token_budget)
        truncated = truncated or bool(response.get("truncated"))
        items = tuple(
            RetrievedArtifact(
                self._artifact(namespace, logical_time, index, text),
                score=1.0 / (index + 1),
                metadata={"rendered_by": "zep context"},
            )
            for index, text in enumerate(texts)
        )
        return RetrievalResult(query, logical_time, items, truncated=truncated)

    def _fence(self, as_of_time: int) -> datetime | None:
        """The server start of the first add task whose session is dated after the as-of time."""
        later = [started for session, started in self._task_starts if session > as_of_time]
        return min(later) if later else None

    def _context(
        self, query: str, token_budget: int, fence: datetime | None, valid_at: int | None
    ) -> dict[str, Any]:
        """``POST /api/v4/graphs/{graph_uuid}/context``."""
        self._reads += 1
        body: dict[str, Any] = {
            **self.settings.context_extra,
            "query": query,
            "include_results": True,
            "max_characters": token_budget * int(self.settings.chars_per_token),
        }
        if self.settings.recency_bias is not None:
            body["recency_bias"] = self.settings.recency_bias
        if self.settings.template_uuid is not None:
            body["template_uuid"] = self.settings.template_uuid
        groups = self._date_groups(fence, valid_at)
        if groups:
            body["filters"] = {"date_filters": {"any_of": [{"all_of": group} for group in groups]}}
        result = self._request("POST", f"{API}/graphs/{self._graph_uuid}/context", body,
                               allow_not_found=True)
        if result is None:
            return {}
        if not isinstance(result, dict):
            raise SubstrateError(f"POST {API}/graphs/.../context returned {str(result)[:300]}")
        return result

    def _date_groups(self, fence: datetime | None, valid_at: int | None) -> list[list[dict]]:
        """OR of AND groups: the fence, and facts valid at the checkpoint's valid time."""
        # The fence keeps the server's sub-second precision, so nothing created in the same
        # second before it is cut off.
        fenced = fence.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%fZ") if fence else ""
        base = [{"field": "created_at", "operator": "lt", "value": fenced}] if fence else []
        if not (self.settings.send_valid_time and valid_at is not None):
            return [base] if base else []
        valid = rfc3339(self._midnight(valid_at))
        starts = (
            {"field": "valid_at", "operator": "lte", "value": valid},
            {"field": "valid_at", "operator": "is_null"},
        )
        ends = (
            {"field": "invalid_at", "operator": "gt", "value": valid},
            {"field": "invalid_at", "operator": "is_null"},
        )
        return [[*base, start, end] for start in starts for end in ends]

    def _admitted_lines(
        self, response: dict[str, Any], fence: datetime | None, as_of_time: int
    ) -> list[str]:
        """The service's block as returned, or re-rendered from the results that pass the check."""
        context = response.get("context") if isinstance(response.get("context"), str) else ""
        results = response.get("results") if isinstance(response.get("results"), dict) else None
        if results is not None and not any(_rows(results, kind) for kind in ("edges", *SUMMARY_KINDS)):
            # A block of section headings with nothing selected under them.
            return []
        if fence is None and not any(time > as_of_time for time in self._session_times):
            return _lines(context)
        if results is None:
            # Nothing to check the block against: it is not shown.
            if context.strip():
                self._drop("unchecked_context")
            return []
        as_of = self._midnight(as_of_time)
        kept: list[str] = []
        # The block is re-rendered when anything is dropped, or when a kept fact shows an end
        # date that a later session set.
        changed = False
        for row in _rows(results, "edges"):
            if not self._edge_admitted(row, fence, as_of_time):
                changed = True
                continue
            end = parse_instant(row.get("invalid_at"))
            changed = changed or (end is not None and end > as_of)
            text = _render_edge(row, as_of)
            if text:
                kept.append(text)
        for kind in SUMMARY_KINDS:
            for row in _rows(results, kind):
                if not self._summary_admitted(row, fence, as_of_time):
                    changed = True
                    continue
                text = _summary_text(row)
                if text:
                    kept.append(text)
        self._results_admitted += len(kept)
        if not changed:
            return _lines(context)
        self._rerendered += 1
        return kept

    def _later_episode(self, row: dict[str, Any], as_of_time: int) -> bool | None:
        """Whether the row is linked to a later session's episode; ``None`` if it has no list."""
        episodes = row.get("episode_uuids", row.get("episodes"))
        if not isinstance(episodes, list):
            return None
        self._episode_lists_seen += 1
        known = [self._episode_time[str(uuid)] for uuid in episodes if str(uuid) in self._episode_time]
        self._episode_matches += len(known)
        return any(session > as_of_time for session in known)

    def _edge_admitted(self, row: dict[str, Any], fence: datetime | None, as_of_time: int) -> bool:
        created = parse_instant(row.get("created_at"))
        if created is not None and fence is not None:
            if created >= fence:
                self._drop("created_after_fence")
                return False
            return True
        later = self._later_episode(row, as_of_time)
        if later is None:
            self._drop("undated")
            return False
        if later:
            self._drop("linked_to_later_session")
            return False
        return True

    def _summary_admitted(self, row: dict[str, Any], fence: datetime | None, as_of_time: int) -> bool:
        created = parse_instant(row.get("created_at"))
        if created is not None and fence is not None and created >= fence:
            self._drop("created_after_fence")
            return False
        later = self._later_episode(row, as_of_time)
        if later is None:
            self._drop("summary_without_episodes")
            return False
        if later:
            self._drop("linked_to_later_session")
            return False
        return True

    # ── reporting ────────────────────────────────────────────────────────────

    def usage_report(self) -> UsageReport:
        if self._namespace is not None:
            self._drain(read=False)
        return UsageReport(
            fidelity=UsageFidelity.LOWER_BOUND,
            read_operations=self._reads,
            write_operations=self._parts_submitted,
            reason=(
                "Zep does not report extraction, embedding or retrieval tokens or credits per "
                "request; only the adapter's own operation counts are known"
            ),
            metadata={
                "zep_user_id": self._external,
                "threads": self._threads,
                "tasks_polled": self._tasks_polled,
                "status_polls": self._status_polls,
                "tasks_partial": self._tasks_partial,
                "partial_task_errors": list(self._partial_errors),
                "submitted_content_tokens": self._tokens_submitted,
                "results_admitted": self._results_admitted,
                "results_dropped": dict(self._dropped),
                "rerendered_reads": self._rerendered,
                "episodes_from_tasks": self._episodes_from_tasks,
                # Results carried episode lists, but none named an episode or message uuid
                # this adapter saw at write time.
                "episode_mapping_unverified": self._episode_lists_seen > 0
                and self._episode_matches == 0,
                "stalled_requests_repeated": self._stalled_requests,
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
                    "public events are sent as dated thread messages, one Zep thread per session "
                    "part, through POST /api/v4/threads/{uuid}/messages with reference_time set "
                    "to the session date; no canonical benchmark record is written"
                ),
                (
                    "recall is the context block of POST /api/v4/graphs/{uuid}/context for the "
                    "checkpoint question, sized to the read's token budget"
                ),
                f"logical time N is mapped to {settings.base_date} + N days",
                (
                    "as-of time: a created_at fence at the server start of the first later-dated "
                    "session; results created after it, or summaries linked to a later session "
                    "or carrying no episode list, are dropped and the block is re-rendered"
                ),
                (
                    "valid_at is sent as a valid_at / invalid_at date filter"
                    if settings.send_valid_time
                    else "valid_at is not sent (send_valid_time is off)"
                ),
                (
                    "a fact a later session expired may be missing from an earlier-dated read; "
                    "context assembly selects no episodes, so raw session text is never read"
                ),
                "isolation is one Zep user per trial, deleted, recreated and verified at reset",
                (
                    f"API v4 at {self._host}, implemented from the public documentation; "
                    "no live call has been made"
                ),
            ),
            evidence_mode=EvidenceMode.NATIVE,
            automatic_capture=True,
            revision=False,
            relations=False,
            retrieval_representation=RetrievalRepresentation.CONTENT,
        )


def _task_seconds(task: dict[str, Any]) -> float | None:
    created = parse_instant(task.get("created_at"))
    completed = parse_instant(task.get("completed_at"))
    if created is None or completed is None:
        return None
    return max(0.0, (completed - created).total_seconds())


def _lines(text: str) -> list[str]:
    return [line.rstrip() for line in text.splitlines() if line.strip()]


def _rows(results: dict[str, Any], kind: str) -> list[dict[str, Any]]:
    rows = results.get(kind)
    return [row for row in rows if isinstance(row, dict)] if isinstance(rows, list) else []


def _render_edge(row: dict[str, Any], as_of: datetime) -> str:
    """A fact with its valid dates; an end date after the as-of time is not shown."""
    fact = str(row.get("fact") or row.get("name") or "").strip()
    start = parse_instant(row.get("valid_at"))
    end = parse_instant(row.get("invalid_at"))
    if end is not None and end > as_of:
        end = None
    span = ""
    if start is not None:
        span = f" (valid from {start.date().isoformat()}"
        span += f" to {end.date().isoformat()})" if end is not None else ")"
    elif end is not None:
        span = f" (valid until {end.date().isoformat()})"
    return f"{fact}{span}" if fact else ""


def _summary_text(row: dict[str, Any]) -> str:
    name = str(row.get("name") or "").strip()
    summary = str(row.get("summary") or row.get("content") or row.get("fact") or "").strip()
    if name and summary:
        return f"{name}: {summary}"
    return summary or name

