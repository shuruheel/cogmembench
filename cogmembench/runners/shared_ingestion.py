"""Shared group ingestion for the budget sweep: one extraction of a history group's prefix.

The members of an efficiency group open with the same history H, byte for byte, and then ask
their own checkpoints (``scenarios.efficiency``). A named system in today's sweep extracts H
again for every world at every budget. Here it is extracted once per group:

1. **Plan.** A world's ingestion units are its maximal runs of events with one session id;
   the adapter submits each run as one ``POST /ingest/session``. The shared prefix is the
   longest run of units every member has, unit for unit and byte for byte, before any
   checkpoint. On efficiency worlds it is H.
2. **Snapshot.** A fresh server on a new database ingests the prefix, as a trial would, waits
   for every job, stops, and the database is kept with p6's store (``savedgraph.save_graph``)
   under the artifacts root, never in the repository.
3. **Members.** Each member gets a copy of the snapshot and a server on it. The trial runs as
   usual, but the adapter (:class:`SharedIngestionAdapter`) never clears the graph, skips the
   sessions the server already holds, and submits the member's own sessions only when a
   later read needs them. A member with one read point serves every budget from one server:
   its reads all happen on the same graph, at the same logical time. A member with more read
   points gets one server per budget, because the agent's answer at each checkpoint is
   written back and the next read sees it; the answers differ by budget.

What a read sees is what an unshared run of the member would see: the same sessions, sent in
the same order, nothing from the member's own future and nothing from another member. Two
things differ by design. A session after the last read is not ingested, since no read can
see it. And the extraction of the prefix is one sample shared by every member and budget.
"""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import time
from collections.abc import Callable, Iterable, Mapping, Sequence
from contextlib import nullcontext
from dataclasses import dataclass, field
from datetime import datetime, timezone
from itertools import groupby
from pathlib import Path
from typing import Any, TextIO

from ..artifacts import graphs_root
from ..evaluators.outcome_v2 import SCORING_VERSION
from ..scenarios.schema import Event, Scenario
from ..substrate.adapter import IsolationError
from ..substrate.mindgraph_natural import (
    TERMINAL_JOB_STATES,
    MindGraphNaturalAdapter,
    NaturalSettings,
)
from ..substrate.supermemory_natural import (
    API_KEY_ENV as SUPERMEMORY_API_KEY_ENV,
    BASE_URL_ENV as SUPERMEMORY_BASE_URL_ENV,
    DEFAULT_BASE_URL as SUPERMEMORY_DEFAULT_BASE_URL,
    SupermemoryNaturalAdapter,
    SupermemoryNaturalSettings,
)
from ..validation import audit_adapter_portability

# Adapters whose state is a database directory a server can open again.
SNAPSHOT_ADAPTERS = frozenset({"mindgraph-natural"})
# Hosted adapters whose prefix lives in a remote namespace and can be shared strictly
# read-only when every member has before_reads == 0 and reads == 1.
READONLY_NAMESPACE_ADAPTERS = frozenset({"supermemory-natural"})
SHARED_ADAPTERS = SNAPSHOT_ADAPTERS | READONLY_NAMESPACE_ADAPTERS
NAMESPACE_SNAPSHOT_FILE = "namespace_snapshot.json"
SWEEP_WORK_DIR = ".sweep-work"
ROW_KEY = "shared_ingestion"
# The run manifests' portability audit until the first snapshot server has run it.
PENDING_AUDIT = {
    "passed": None,
    "deferred": "shared ingestion audits each history group's snapshot server before ingesting",
}


class SharedIngestionError(RuntimeError):
    """The shared ingestion cannot go on; rows already written stay."""


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


# ── plan ─────────────────────────────────────────────────────────────────────


def session_key(session_id: str, events: Sequence[Event]) -> str:
    """What one ``POST /ingest/session`` is made of: session, first report time, turns."""
    first = events[0]
    payload = [
        session_id,
        int(first.report_time or 0),
        [[event.role, event.content] for event in events],
    ]
    return hashlib.sha256(json.dumps(payload, separators=(",", ":")).encode()).hexdigest()


def ingestion_units(events: Iterable[Event]) -> list[tuple[str, tuple[Event, ...]]]:
    """Maximal runs of events with one session id, in order: one submission each."""
    return [(sid, tuple(run)) for sid, run in groupby(events, key=lambda e: e.session_id)]


def _unit_bytes(unit: tuple[str, tuple[Event, ...]]) -> str:
    return json.dumps([event.to_dict(2) for event in unit[1]], sort_keys=True)


def prefix_sha256(events: Iterable[Event]) -> str:
    """``efficiency.history_sha256`` of the prefix events (equal to it when the prefix is H)."""
    payload = json.dumps([event.to_dict(2) for event in events], sort_keys=True)
    return hashlib.sha256(payload.encode()).hexdigest()


def member_submissions(remainder: Sequence[Event], last_prefix_session: str | None) -> dict:
    """Reads and submissions of one member after the prefix, as the shared adapter makes them.

    Walks the executor's order: a session is closed when the next event's session differs,
    a checkpoint reads first and then writes its question and the agent's answer, and every
    read first submits what was closed or still open. Returns ``reads``, ``before_reads``
    (submissions some read waits for) and ``after_last_read`` (never submitted).
    """
    previous = last_prefix_session
    open_sessions: dict[str, bool] = {}
    pending = reads = before = 0
    for event in remainder:
        closing = previous is not None and previous != event.session_id
        if closing and open_sessions.pop(previous, False):
            pending += 1
        if event.evaluate:
            reads += 1
            before += pending + sum(1 for held in open_sessions.values() if held)
            pending = 0
            open_sessions.clear()
        open_sessions[event.session_id] = True
        previous = event.session_id
    after = pending + sum(1 for held in open_sessions.values() if held)
    return {"reads": reads, "before_reads": before, "after_last_read": after}


@dataclass(frozen=True)
class MemberPlan:
    world: Scenario
    index: int
    reads: int
    before_reads: int
    after_last_read: int

    @property
    def scenario_id(self) -> str:
        return self.world.public.scenario_id

    @property
    def one_server(self) -> bool:
        """One read point: every budget reads the same graph. Else one server per budget."""
        return self.reads <= 1

    def servers(self, budgets: Sequence[int]) -> list[tuple[int, ...]]:
        return [tuple(budgets)] if self.one_server else [(budget,) for budget in budgets]

    def submissions(self, budgets: Sequence[int]) -> int:
        """Member sessions extracted over the sweep: once per server."""
        return self.before_reads * len(self.servers(budgets))


@dataclass(frozen=True)
class GroupPlan:
    group_id: str
    index: int
    family: str
    members: tuple[MemberPlan, ...]
    prefix: tuple[Event, ...]
    prefix_units: int
    prefix_keys: frozenset[str]
    prefix_sha256: str
    history_sha256: str | None
    group_sha256: str

    @property
    def reads_per_ingestion(self) -> int:
        """Checkpoints one extraction of the prefix serves at one budget (K x c)."""
        return sum(member.reads for member in self.members)

    @property
    def prefix_sessions(self) -> int:
        """Distinct session ids in the prefix: what the campaign's per-session rate counts."""
        return len({event.session_id for event in self.prefix})


def _group_id(world: Scenario) -> str:
    history = world.hidden_world.get("efficiency_history")
    if not isinstance(history, dict) or not history.get("group_id"):
        raise ValueError(
            f"{world.public.scenario_id} is not an efficiency world; shared ingestion needs "
            "history groups (generate-efficiency)"
        )
    return str(history["group_id"])


def plan_groups(worlds: Sequence[Scenario]) -> list[GroupPlan]:
    """History groups in the order they first appear, each with its shared prefix.

    Raises ``ValueError`` for a world outside a group, or a group whose members share no
    unit before their first checkpoint.
    """
    grouped: dict[str, list[Scenario]] = {}
    for world in worlds:
        grouped.setdefault(_group_id(world), []).append(world)
    plans = []
    for index, (group_id, members) in enumerate(grouped.items()):
        units = [ingestion_units(member.public.events) for member in members]
        length = 0
        while all(len(row) > length for row in units):
            first = units[0][length]
            if any(event.evaluate for event in first[1]):
                break
            if any(_unit_bytes(row[length]) != _unit_bytes(first) for row in units[1:]):
                break
            length += 1
        if length == 0:
            raise ValueError(f"{group_id}: the members share no session before a checkpoint")
        prefix_units = units[0][:length]
        prefix = tuple(event for _sid, run in prefix_units for event in run)
        member_plans = []
        for position, member in enumerate(members):
            remainder = member.public.events[len(prefix) :]
            counted = member_submissions(remainder, prefix_units[-1][0])
            if counted["reads"] == 0:
                raise ValueError(f"{member.public.scenario_id}: no checkpoint after the prefix")
            member_plans.append(
                MemberPlan(
                    member,
                    int((member.hidden_world.get("efficiency_history") or {}).get(
                        "member_index", position
                    )),
                    counted["reads"],
                    counted["before_reads"],
                    counted["after_last_read"],
                )
            )
        history = members[0].hidden_world["efficiency_history"]
        digest = prefix_sha256(prefix)
        group_hash = hashlib.sha256(
            json.dumps(
                [digest, sorted(member.public_hash() for member in members)],
                separators=(",", ":"),
            ).encode()
        ).hexdigest()
        plans.append(
            GroupPlan(
                group_id=group_id,
                index=index,
                family=members[0].public.family,
                members=tuple(member_plans),
                prefix=prefix,
                prefix_units=length,
                prefix_keys=frozenset(session_key(sid, run) for sid, run in prefix_units),
                prefix_sha256=digest,
                history_sha256=history.get("history_sha256"),
                group_sha256=group_hash,
            )
        )
    return plans


# ── adapter ──────────────────────────────────────────────────────────────────


class SharedIngestionAdapter(MindGraphNaturalAdapter):
    """The natural adapter on a server that already holds the shared prefix.

    ``reset`` does not clear. A session whose key is in ``ingested`` (the prefix, and what an
    earlier trial on this server sent) is not sent again. Other sessions wait until the next
    read and are then sent in the order they closed, before that read waits for extraction;
    sessions no read follows are never sent. ``ingested`` is shared by the trials of one
    server.
    """

    def __init__(
        self,
        base_url: str,
        *,
        settings: NaturalSettings,
        ingested: set[str],
        transport: Any | None = None,
        sleep: Callable[[float], None] = time.sleep,
        monotonic: Callable[[], float] = time.monotonic,
    ) -> None:
        self._ingested = ingested
        super().__init__(
            base_url,
            dedicated=True,
            settings=settings,
            transport=transport,
            sleep=sleep,
            monotonic=monotonic,
        )

    def _start_trial(self) -> None:
        super()._start_trial()
        self._deferred: list[tuple[str, list[Event]]] = []
        self._flushing = False
        self.sessions_already_held = 0
        self.sessions_ingested = 0
        self.sessions_not_ingested = 0

    def reset(self, namespace: str) -> None:
        if not namespace.strip():
            raise IsolationError("namespace must be non-empty")
        self._namespace = namespace
        self._start_trial()

    def _submit(self, session_id: str, events: list[Event]) -> None:
        key = session_key(session_id, events)
        if key in self._ingested:
            self.sessions_already_held += 1
            return
        if not self._flushing:
            self._deferred.append((session_id, events))
            return
        super()._submit(session_id, events)
        self._ingested.add(key)
        self.sessions_ingested += 1

    def _drain(self, *, read: bool = True) -> None:
        with self._timer.waiting() if read else nullcontext():
            for session_id in list(self._open):
                self._submit(session_id, self._open.pop(session_id))
            deferred, self._deferred = self._deferred, []
            if read:
                self._flushing = True
                try:
                    for session_id, events in deferred:
                        self._submit(session_id, events)
                finally:
                    self._flushing = False
            else:
                self.sessions_not_ingested += len(deferred)
            while self._inflight:
                self._poll(block=True)

    def counts(self) -> dict[str, int]:
        return {
            "sessions_already_held": self.sessions_already_held,
            "sessions_ingested": self.sessions_ingested,
            "sessions_not_ingested": self.sessions_not_ingested,
        }


class SharedSupermemoryAdapter(SupermemoryNaturalAdapter):
    """Read-only Supermemory adapter over a namespace that already holds the shared prefix.

    ``reset`` re-binds to the shared namespace tag without deleting it. Prefix sessions are
    recognized by ``session_key`` and skipped while advancing ``_latest_submitted`` so
    as-of profile filtering matches an unshared run. Any non-prefix session that a read would
    need fails closed with :class:`SharedIngestionError`; post-checkpoint sessions after the
    sole read are discarded unread.
    """

    def __init__(
        self,
        *,
        namespace_tag: str,
        ingested: frozenset[str],
        latest_logical_time: int,
        base_url: str = SUPERMEMORY_DEFAULT_BASE_URL,
        api_key: str | None = None,
        settings: SupermemoryNaturalSettings | None = None,
        transport: Any | None = None,
        sleep: Callable[[float], None] = time.sleep,
        monotonic: Callable[[], float] = time.monotonic,
    ) -> None:
        if not namespace_tag.strip():
            raise ValueError("namespace_tag must be non-empty")
        self._shared_tag = namespace_tag
        self._ingested = frozenset(ingested)
        self._prefix_latest_logical_time = int(latest_logical_time)
        super().__init__(
            base_url,
            api_key=api_key,
            settings=settings,
            transport=transport,
            sleep=sleep,
            monotonic=monotonic,
        )

    def _start_trial(self) -> None:
        super()._start_trial()
        self._latest_submitted = self._prefix_latest_logical_time
        self._deferred: list[tuple[str, list[Event]]] = []
        self.sessions_already_held = 0
        self.sessions_ingested = 0
        self.sessions_not_ingested = 0

    def reset(self, namespace: str) -> None:
        if not namespace.strip():
            raise IsolationError("namespace must be non-empty")
        self._namespace = namespace
        self._tag = self._shared_tag
        self._start_trial()

    def _submit(self, session_id: str, events: list[Event]) -> None:
        key = session_key(session_id, events)
        if key in self._ingested:
            logical_time = int(events[0].report_time or self._last_logical_time)
            self._latest_submitted = max(self._latest_submitted, logical_time)
            self.sessions_already_held += 1
            return
        self._deferred.append((session_id, events))

    def _drain(self, *, read: bool = True) -> None:
        self._require_namespace()
        with self._timer.waiting() if read else nullcontext():
            for session_id in list(self._open):
                self._submit(session_id, self._open.pop(session_id))
            deferred, self._deferred = self._deferred, []
            if read:
                if deferred:
                    raise SharedIngestionError(
                        "read-only shared namespace refused to submit "
                        f"{len(deferred)} non-prefix session(s) before a read "
                        f"(first: {deferred[0][0]!r})"
                    )
            else:
                self.sessions_not_ingested += len(deferred)

    def counts(self) -> dict[str, int]:
        return {
            "sessions_already_held": self.sessions_already_held,
            "sessions_ingested": self.sessions_ingested,
            "sessions_not_ingested": self.sessions_not_ingested,
        }


# ── snapshot ─────────────────────────────────────────────────────────────────


@dataclass
class NamespaceSnapshot:
    group_id: str
    artifact_id: str
    path: Path
    namespace: str
    namespace_tag: str
    prefix_sha256: str
    latest_logical_time: int
    documents_submitted: int
    submitted_content_tokens: int
    reused: bool
    portability_audit: dict[str, Any] | None
    capture_timing: dict[str, Any] | None
    settings: dict[str, Any]

    def record(self) -> dict[str, Any]:
        return {
            "artifact_id": self.artifact_id,
            "path": str(self.path),
            "namespace": self.namespace,
            "namespace_tag": self.namespace_tag,
            "prefix_sha256": self.prefix_sha256,
            "latest_logical_time": self.latest_logical_time,
            "documents_submitted": self.documents_submitted,
            "submitted_content_tokens": self.submitted_content_tokens,
            "reused": self.reused,
            "portability_passed": (self.portability_audit or {}).get("passed"),
            "capture_timing": self.capture_timing,
        }


@dataclass
class Snapshot:
    artifact_id: str
    path: Path
    db_path: Path
    db_sha256: str
    reused: bool
    extraction_by_model: dict[str, Any]
    ledger_usd: float | None
    portability_audit: dict[str, Any] | None
    jobs_check: str | None

    def record(self) -> dict[str, Any]:
        return {
            "artifact_id": self.artifact_id,
            "path": str(self.path),
            "db_sha256": self.db_sha256,
            "reused": self.reused,
            "extraction_by_model": self.extraction_by_model,
            "ledger_usd": self.ledger_usd,
            "portability_passed": (self.portability_audit or {}).get("passed"),
            "jobs_check": self.jobs_check,
        }


def snapshot_artifact_id(sweep_id: str, system: str) -> str:
    return f"{sweep_id}--{system}--prefix"


def _settings_without_caps(settings: Mapping[str, Any]) -> dict[str, Any]:
    return {
        key: value
        for key, value in settings.items()
        if key not in {"max_extraction_tokens", "max_ingest_tokens"}
    }


def _graph_write_settings(settings: Mapping[str, Any]) -> dict[str, Any]:
    """The MindGraph settings a saved graph depends on: no spending caps, no read settings."""
    from ..substrate.mindgraph_natural import READ_SETTINGS

    return {
        key: value
        for key, value in _settings_without_caps(settings).items()
        if key not in READ_SETTINGS
    }


def _jobs_check(http: Any, *, wait_seconds: float, poll: float, sleep, monotonic) -> str:
    deadline = monotonic() + wait_seconds
    while True:
        try:
            response = http.request("GET", "/jobs")
        except Exception:  # noqa: BLE001 - a stopped server's database is consistent anyway
            return "unavailable"
        jobs = response.get("jobs") if isinstance(response, dict) else response
        if not isinstance(jobs, list):
            return "unavailable"
        running = [
            job
            for job in jobs
            if isinstance(job, dict) and str(job.get("status") or "") not in TERMINAL_JOB_STATES
        ]
        if not running:
            return "no-running-jobs"
        if monotonic() >= deadline:
            return "running-jobs-at-stop"
        sleep(poll)


def ingest_prefix(adapter: MindGraphNaturalAdapter, plan: GroupPlan) -> dict[str, Any]:
    """Send the prefix as the executor does, wait for every job; returns extraction by model."""
    adapter.reset(plan.group_id)
    previous: str | None = None
    for event in plan.prefix:
        time_ = int(event.report_time or 0)
        if previous is not None and previous != event.session_id:
            adapter.close_session(previous, time_)
        adapter.observe(event, time_)
        adapter.quiesce()
        previous = event.session_id
    if previous is not None:
        adapter.close_session(previous, int(plan.prefix[-1].report_time or 0))
    usage = adapter.usage_report()
    return dict((usage.metadata or {}).get("extraction_by_model") or {})


# ── orchestration ────────────────────────────────────────────────────────────


@dataclass
class SharedRunContext:
    """Everything one system's shared run needs from the sweep."""

    sweep_id: str
    system_name: str
    adapter: str
    settings: dict[str, Any]  # the natural settings, with the extraction cap
    budgets: tuple[int, ...]
    runners: Mapping[int, Any]  # budget -> CognitiveV2Runner (opened by the caller)
    states: Mapping[int, Any]  # budget -> RunState
    launcher: Any  # SubprocessServer-like: start(unit_dir, db_dir, port, reuse_db=), stop()
    artifacts_root: Path
    work_root: Path
    server_env: Mapping[str, str] = field(default_factory=dict)
    min_free_bytes: int = 1 << 30
    port_factory: Callable[[], int] | None = None
    clone: Callable[[Path, Path], str] | None = None
    jobs_wait_seconds: float = 120.0
    jobs_poll_seconds: float = 2.0
    sleep: Callable[[float], None] = time.sleep
    monotonic: Callable[[], float] = time.monotonic
    out: TextIO | None = None
    namespace_transport: Any | None = None


def _port(context: SharedRunContext) -> int:
    if context.port_factory is not None:
        return context.port_factory()
    from ..savedgraph.server import free_loopback_port

    return free_loopback_port()


def _clone(context: SharedRunContext, source: Path, destination: Path) -> str:
    if context.clone is not None:
        return context.clone(source, destination)
    from ..savedgraph.replay import clone_database

    return clone_database(source, destination)


def _ledger_usd(path: Path) -> float | None:
    from .campaign_cost import read_usage_ledger

    ledger = read_usage_ledger(path)
    return None if ledger is None else float(ledger["usd"])


def build_snapshot(context: SharedRunContext, plan: GroupPlan) -> Snapshot:
    """The group's prefix as a saved graph: reused when this sweep already made it."""
    from ..savedgraph.store import (
        RUNNER_ENV_SOURCE,
        load_saved_graph,
        safe_env,
        save_graph,
        verify_saved_graph,
    )

    settings = NaturalSettings(**_natural_kwargs(context.settings))
    artifact_id = snapshot_artifact_id(context.sweep_id, context.system_name)
    final = graphs_root(context.artifacts_root) / plan.group_id / artifact_id
    if final.exists():
        saved = load_saved_graph(final)
        world = saved.manifest.get("world") or {}
        recorded = _graph_write_settings((saved.manifest.get("adapter") or {}).get("settings") or {})
        wanted = _graph_write_settings(settings.to_manifest())
        if world.get("prefix_sha256") != plan.prefix_sha256 or recorded != wanted:
            raise SharedIngestionError(
                f"{final} exists for another prefix or other settings; use a new --sweep-id"
            )
        check = verify_saved_graph(saved)
        if not check["passed"]:
            raise SharedIngestionError(
                f"{final} does not match its manifest (changed: {check['changed_files'][:5]})"
            )
        return Snapshot(
            artifact_id=artifact_id,
            path=saved.path,
            db_path=saved.db_path,
            db_sha256=saved.manifest["database"]["sha256"],
            reused=True,
            extraction_by_model=dict(saved.manifest.get("extraction_usage") or {}),
            ledger_usd=0.0,
            portability_audit=(saved.manifest.get("run") or {}).get("portability_audit"),
            jobs_check=(saved.manifest.get("capture") or {}).get("jobs_check"),
        )
    unit_dir = _fresh_dir(context.work_root / plan.group_id / "prefix")
    db_dir = unit_dir / "db"
    port = _port(context)
    url = context.launcher.start(unit_dir, db_dir, port)
    stopped: dict[str, Any] = {}
    try:
        audit = audit_adapter_portability(
            MindGraphNaturalAdapter(url, dedicated=True, settings=settings)
        )
        if not audit["passed"]:
            raise SharedIngestionError(
                "adapter portability preflight failed on the snapshot server: "
                + json.dumps(audit, sort_keys=True, default=str)[:2000]
            )
        adapter = MindGraphNaturalAdapter(url, dedicated=True, settings=settings)
        by_model = ingest_prefix(adapter, plan)
        jobs_check = _jobs_check(
            adapter.http,
            wait_seconds=context.jobs_wait_seconds,
            poll=context.jobs_poll_seconds,
            sleep=context.sleep,
            monotonic=context.monotonic,
        )
    finally:
        stopped = context.launcher.stop()
    if stopped.get("stopped_cleanly") is False:
        raise SharedIngestionError(
            f"the snapshot server for {plan.group_id} did not stop cleanly; nothing was saved"
        )
    ledger = unit_dir / "llm-usage.jsonl"
    provenance = getattr(context.launcher, "provenance", dict)()
    saved = save_graph(
        db_dir,
        root=context.artifacts_root,
        artifact_id=artifact_id,
        world={
            "scenario_id": plan.group_id,
            "kind": "shared-prefix",
            "family": plan.family,
            "members": [member.scenario_id for member in plan.members],
            "member_public_hashes": {
                member.scenario_id: member.world.public_hash() for member in plan.members
            },
            "prefix_sha256": plan.prefix_sha256,
            "history_sha256": plan.history_sha256,
            "group_sha256": plan.group_sha256,
            "prefix_events": len(plan.prefix),
            "prefix_units": plan.prefix_units,
        },
        run={
            "sweep_id": context.sweep_id,
            "system": context.system_name,
            "role": "budget-sweep shared prefix",
            "portability_audit": audit,
        },
        executor={"observation_turns": "silent"},
        adapter={
            "name": MindGraphNaturalAdapter.adapter_name,
            "version": MindGraphNaturalAdapter.adapter_version,
            "settings": settings.to_manifest(),
        },
        server={
            "build_sha": provenance.get("server_build_sha"),
            "binary_sha256": provenance.get("server_binary_sha256"),
            "env": safe_env({**os.environ, **context.server_env}),
            "env_source": RUNNER_ENV_SOURCE,
            "stop": stopped,
        },
        capture_mode="import-move",
        consistency="stopped-server",
        created_at=_utc_now(),
        extraction_usage=by_model,
        extra_files={"llm-usage.jsonl": ledger},
        jobs_check=jobs_check,
        min_free_bytes=context.min_free_bytes,
    )
    return Snapshot(
        artifact_id=artifact_id,
        path=saved.path,
        db_path=saved.db_path,
        db_sha256=saved.manifest["database"]["sha256"],
        reused=False,
        extraction_by_model=by_model,
        ledger_usd=_ledger_usd(ledger),
        portability_audit=audit,
        jobs_check=jobs_check,
    )


def _fresh_dir(path: Path) -> Path:
    """``path``, after moving what an earlier attempt left there to ``<path>.attempt-<n>``.

    Nothing an earlier attempt wrote (a partial database, server logs) is deleted.
    """
    if path.exists():
        attempt = 1
        while path.with_name(f"{path.name}.attempt-{attempt}").exists():
            attempt += 1
        path.rename(path.with_name(f"{path.name}.attempt-{attempt}"))
    return path


def _natural_kwargs(settings: Mapping[str, Any]) -> dict[str, Any]:
    data = dict(settings)
    if data.get("layers") is not None:
        data["layers"] = tuple(str(layer).lower() for layer in data["layers"])
    return data


def run_member(
    context: SharedRunContext,
    plan: GroupPlan,
    member: MemberPlan,
    snapshot: Snapshot,
) -> dict[str, Any]:
    """Every budget's trial of one member, on copies of the snapshot. Returns its record."""
    settings = NaturalSettings(**_natural_kwargs(context.settings))
    servers = []
    for budgets in member.servers(context.budgets):
        name = "all-budgets" if member.one_server else f"b{budgets[0]}"
        unit_dir = _fresh_dir(context.work_root / plan.group_id / member.scenario_id / name)
        db_dir = unit_dir / "db"
        unit_dir.mkdir(parents=True)
        ingested = set(plan.prefix_keys)
        trials = []
        try:
            clone = _clone(context, snapshot.db_path, db_dir)
            url = context.launcher.start(unit_dir, db_dir, _port(context), reuse_db=True)
            for budget in budgets:
                adapter = SharedIngestionAdapter(url, settings=settings, ingested=ingested)

                def extra(adapter=adapter, budget=budget, budgets=budgets) -> dict[str, Any]:
                    return {
                        ROW_KEY: {
                            "group_id": plan.group_id,
                            "group_sha256": plan.group_sha256,
                            "prefix_sha256": plan.prefix_sha256,
                            "prefix_units": plan.prefix_units,
                            "snapshot_artifact_id": snapshot.artifact_id,
                            "snapshot_db_sha256": snapshot.db_sha256,
                            "snapshot_reused": snapshot.reused,
                            "snapshot_extraction_by_model": snapshot.extraction_by_model,
                            "extraction_counted_once": True,
                            "member_index": member.index,
                            "member_server": "one-for-all-budgets"
                            if member.one_server
                            else "one-per-budget",
                            "budgets_on_server": list(budgets),
                            "budgets_served_by_snapshot": list(context.budgets),
                            "reads_per_ingestion": plan.reads_per_ingestion,
                            **adapter.counts(),
                        }
                    }

                row = context.runners[budget].run_trial(
                    context.states[budget],
                    member.world,
                    "automatic-passive",
                    adapter_override=adapter,
                    row_extra=extra,
                )
                trials.append(
                    {
                        "budget": budget,
                        "trial_id": row.get("trial_id"),
                        "valid": bool(row.get("valid")),
                        **adapter.counts(),
                    }
                )
        finally:
            stopped = context.launcher.stop()
            shutil.rmtree(db_dir, ignore_errors=True)  # this run's own copy of the snapshot
        ledger_usd = _ledger_usd(unit_dir / "llm-usage.jsonl")
        if ledger_usd is None and not any(trial["sessions_ingested"] for trial in trials):
            ledger_usd = 0.0  # nothing was sent, so the server wrote no log
        servers.append(
            {
                "server": name,
                "unit_dir": str(unit_dir),
                "budgets": list(budgets),
                "clone": clone,
                "stop": stopped,
                "ledger_usd": ledger_usd,
                "trials": trials,
            }
        )
    return {
        "scenario_id": member.scenario_id,
        "reads": member.reads,
        "member_server": "one-for-all-budgets" if member.one_server else "one-per-budget",
        "servers": servers,
    }


def _supermemory_settings(settings: Mapping[str, Any]) -> SupermemoryNaturalSettings:
    return SupermemoryNaturalSettings(**dict(settings))


def _supermemory_connection(context: SharedRunContext) -> tuple[str, str | None]:
    base_url = os.getenv(SUPERMEMORY_BASE_URL_ENV) or SUPERMEMORY_DEFAULT_BASE_URL
    if context.namespace_transport is not None:
        return base_url, None
    api_key = os.getenv(SUPERMEMORY_API_KEY_ENV, "").strip()
    if not api_key:
        raise RuntimeError(f"supermemory-natural requires {SUPERMEMORY_API_KEY_ENV}")
    return base_url, api_key


def _ingest_namespace_prefix(
    adapter: SupermemoryNaturalAdapter, logical_namespace: str, plan: GroupPlan
) -> Any:
    """Ingest the shared prefix into a fresh remote namespace and wait until ready."""
    adapter.reset(logical_namespace)
    previous: str | None = None
    for event in plan.prefix:
        time_ = int(event.report_time or 0)
        if previous is not None and previous != event.session_id:
            adapter.close_session(previous, time_)
        adapter.observe(event, time_)
        adapter.quiesce()
        previous = event.session_id
    if previous is not None:
        adapter.close_session(previous, int(plan.prefix[-1].report_time or 0))
    return adapter.usage_report()


def load_namespace_snapshot(path: Path) -> NamespaceSnapshot:
    """Load a saved shared-namespace snapshot from its directory or manifest file."""
    manifest_path = path / NAMESPACE_SNAPSHOT_FILE if path.is_dir() else path
    data = json.loads(manifest_path.read_text())
    if data.get("kind") != "shared-namespace-snapshot" or data.get("schema_version") != 1:
        raise SharedIngestionError(f"{manifest_path} is not a shared-namespace snapshot manifest")
    world = data.get("world") or {}
    ns = data.get("namespace") or {}
    ingestion = data.get("ingestion") or {}
    adapter_info = data.get("adapter") or {}
    run = data.get("run") or {}
    tag = str(ns.get("tag") or "")
    if not tag:
        raise SharedIngestionError(f"{manifest_path} is missing namespace.tag")
    return NamespaceSnapshot(
        group_id=str(world["scenario_id"]),
        artifact_id=str(data["artifact_id"]),
        path=manifest_path.parent,
        namespace=str(ns.get("logical_namespace") or ""),
        namespace_tag=tag,
        prefix_sha256=str(world["prefix_sha256"]),
        latest_logical_time=int(world.get("latest_logical_time") or 0),
        documents_submitted=int(ingestion.get("documents_submitted") or 0),
        submitted_content_tokens=int(ingestion.get("submitted_content_tokens") or 0),
        reused=True,
        portability_audit=run.get("portability_audit"),
        capture_timing=ingestion.get("capture_timing"),
        settings=dict(adapter_info.get("settings") or {}),
    )


def build_namespace_snapshot(context: SharedRunContext, plan: GroupPlan) -> NamespaceSnapshot:
    """Ingest a group's shared prefix once into a remote namespace, or reuse it if saved."""
    if context.adapter not in READONLY_NAMESPACE_ADAPTERS:
        raise SharedIngestionError(
            f"adapter {context.adapter} does not support read-only shared namespaces"
        )
    settings = _supermemory_settings(context.settings)
    artifact_id = snapshot_artifact_id(context.sweep_id, context.system_name)
    final = graphs_root(context.artifacts_root) / plan.group_id / artifact_id
    manifest_path = final / NAMESPACE_SNAPSHOT_FILE
    if manifest_path.exists():
        saved = load_namespace_snapshot(manifest_path)
        if saved.prefix_sha256 != plan.prefix_sha256 or _settings_without_caps(
            saved.settings
        ) != _settings_without_caps(settings.to_manifest()):
            raise SharedIngestionError(
                f"{final} exists for another prefix or other settings; use a new --sweep-id"
            )
        return saved

    base_url, api_key = _supermemory_connection(context)

    def make_adapter() -> SupermemoryNaturalAdapter:
        return SupermemoryNaturalAdapter(
            base_url,
            api_key=api_key,
            settings=settings,
            transport=context.namespace_transport,
            sleep=context.sleep,
            monotonic=context.monotonic,
        )

    audit = audit_adapter_portability(make_adapter())
    if not audit["passed"]:
        raise SharedIngestionError(
            "adapter portability preflight failed before shared namespace ingestion: "
            + json.dumps(audit, sort_keys=True, default=str)[:2000]
        )
    # Do not charge the portability probe's sentinel tokens against the prefix ingest cap.
    SupermemoryNaturalAdapter.ingest_tokens_submitted = 0

    logical_namespace = f"{context.sweep_id}--{context.system_name}--{plan.group_id}"
    adapter = make_adapter()
    usage = _ingest_namespace_prefix(adapter, logical_namespace, plan)
    metadata = usage.metadata or {}
    namespace_tag = str(metadata.get("supermemory_namespace") or "")
    if not namespace_tag:
        raise SharedIngestionError("Supermemory prefix ingestion returned no namespace tag")
    latest_logical_time = max((int(event.report_time or 0) for event in plan.prefix), default=0)
    submitted_tokens = int(metadata.get("submitted_content_tokens") or 0)
    capture_timing = metadata.get("capture_timing")
    document = {
        "schema_version": 1,
        "kind": "shared-namespace-snapshot",
        "artifact_id": artifact_id,
        "created_at": _utc_now(),
        "world": {
            "scenario_id": plan.group_id,
            "kind": "shared-prefix",
            "family": plan.family,
            "members": [member.scenario_id for member in plan.members],
            "member_public_hashes": {
                member.scenario_id: member.world.public_hash() for member in plan.members
            },
            "prefix_sha256": plan.prefix_sha256,
            "history_sha256": plan.history_sha256,
            "group_sha256": plan.group_sha256,
            "prefix_events": len(plan.prefix),
            "prefix_units": plan.prefix_units,
            "latest_logical_time": latest_logical_time,
        },
        "adapter": {
            "name": adapter.adapter_name,
            "version": adapter.adapter_version,
            "settings": settings.to_manifest(),
        },
        "namespace": {
            "logical_namespace": logical_namespace,
            "tag": namespace_tag,
        },
        "run": {
            "sweep_id": context.sweep_id,
            "system": context.system_name,
            "role": "budget-sweep shared prefix (read-only namespace)",
            "portability_audit": audit,
        },
        "ingestion": {
            "documents_submitted": int(usage.write_operations),
            "submitted_content_tokens": submitted_tokens,
            "status_polls": int(metadata.get("status_polls") or 0),
            "stalled_requests_repeated": int(metadata.get("stalled_requests_repeated") or 0),
            "capture_timing": capture_timing,
        },
    }
    final.mkdir(parents=True, exist_ok=True)
    tmp_path = final / f".{NAMESPACE_SNAPSHOT_FILE}.tmp.{os.getpid()}"
    tmp_path.write_text(json.dumps(document, indent=2, sort_keys=True) + "\n")
    os.replace(tmp_path, manifest_path)
    return NamespaceSnapshot(
        group_id=plan.group_id,
        artifact_id=artifact_id,
        path=final,
        namespace=logical_namespace,
        namespace_tag=namespace_tag,
        prefix_sha256=plan.prefix_sha256,
        latest_logical_time=latest_logical_time,
        documents_submitted=int(usage.write_operations),
        submitted_content_tokens=submitted_tokens,
        reused=False,
        portability_audit=audit,
        capture_timing=capture_timing,
        settings=settings.to_manifest(),
    )


def run_readonly_namespace_member(
    context: SharedRunContext,
    plan: GroupPlan,
    member: MemberPlan,
    snapshot: NamespaceSnapshot,
) -> dict[str, Any]:
    """Every budget's trial of one member against a frozen read-only remote namespace."""
    if member.before_reads != 0 or member.reads != 1:
        raise SharedIngestionError(
            f"{member.scenario_id} requires before_reads == 0 and reads == 1 for read-only "
            f"shared namespace (got before_reads={member.before_reads}, reads={member.reads})"
        )
    settings = _supermemory_settings(context.settings)
    base_url, api_key = _supermemory_connection(context)
    trials = []
    for budget in context.budgets:
        adapter = SharedSupermemoryAdapter(
            namespace_tag=snapshot.namespace_tag,
            ingested=plan.prefix_keys,
            latest_logical_time=snapshot.latest_logical_time,
            base_url=base_url,
            api_key=api_key,
            settings=settings,
            transport=context.namespace_transport,
            sleep=context.sleep,
            monotonic=context.monotonic,
        )

        def extra(adapter=adapter, budget=budget) -> dict[str, Any]:
            return {
                ROW_KEY: {
                    "mode": "readonly-namespace",
                    "group_id": plan.group_id,
                    "group_sha256": plan.group_sha256,
                    "prefix_sha256": plan.prefix_sha256,
                    "prefix_units": plan.prefix_units,
                    "snapshot_artifact_id": snapshot.artifact_id,
                    "snapshot_namespace_tag": snapshot.namespace_tag,
                    "snapshot_reused": snapshot.reused,
                    "snapshot_submitted_content_tokens": snapshot.submitted_content_tokens,
                    "snapshot_documents_submitted": snapshot.documents_submitted,
                    "extraction_counted_once": True,
                    "member_index": member.index,
                    "member_server": "shared-readonly-namespace",
                    "budgets_on_server": list(context.budgets),
                    "budgets_served_by_snapshot": list(context.budgets),
                    "reads_per_ingestion": plan.reads_per_ingestion,
                    **adapter.counts(),
                }
            }

        row = context.runners[budget].run_trial(
            context.states[budget],
            member.world,
            "automatic-passive",
            adapter_override=adapter,
            row_extra=extra,
        )
        trials.append(
            {
                "budget": budget,
                "trial_id": row.get("trial_id"),
                "valid": bool(row.get("valid")),
                **adapter.counts(),
            }
        )
    return {
        "scenario_id": member.scenario_id,
        "reads": member.reads,
        "member_server": "shared-readonly-namespace",
        "servers": [
            {
                "server": "readonly-namespace",
                "namespace_tag": snapshot.namespace_tag,
                "budgets": list(context.budgets),
                "trials": trials,
            }
        ],
    }


def replay_namespace_snapshot(
    snapshot_path: Path,
    scenarios: Path,
    *,
    run_id_prefix: str,
    trials: int = 3,
    model: str = "strong-model",
    budget: int = 1200,
    retrieval_k: int = 32,
    base_seed: int = 42,
    results_root: Path,
    model_config: str = "models.yaml",
    provider_base_url: str | None = None,
    scoring_version: str = SCORING_VERSION,
    reader_qualification: str = "warn",
    max_inference_cost_usd: float | None = 0.25,
    settings_override: Mapping[str, Any] | None = None,
    runner_factory: Callable[..., Any] | None = None,
    transport: Any | None = None,
    sleep: Callable[[float], None] = time.sleep,
    monotonic: Callable[[], float] = time.monotonic,
) -> dict[str, Any]:
    """Run ``trials`` read-only trials per world against a saved shared namespace snapshot.

    ``max_inference_cost_usd`` is enforced cumulatively across all ``trials``.
    """
    from ..scenarios.schema import load_jsonl
    from .campaign import SUPERMEMORY_SETTINGS_ENV, _canonical, _patched_env
    from .cognitive_v2 import CognitiveV2Runner

    if trials < 1:
        raise ValueError("trials must be at least 1")
    if max_inference_cost_usd is not None and max_inference_cost_usd <= 0:
        raise ValueError("max_inference_cost_usd must be positive")
    snapshot = load_namespace_snapshot(snapshot_path)
    worlds = load_jsonl(scenarios)
    plans = [p for p in plan_groups(worlds) if p.group_id == snapshot.group_id]
    if len(plans) != 1:
        raise SharedIngestionError(
            f"expected 1 group matching {snapshot.group_id!r} in {scenarios}, found {len(plans)}"
        )
    plan = plans[0]
    if plan.prefix_sha256 != snapshot.prefix_sha256:
        raise SharedIngestionError(
            f"prefix SHA-256 mismatch for {plan.group_id}: snapshot has "
            f"{snapshot.prefix_sha256}, scenarios have {plan.prefix_sha256}"
        )
    for member in plan.members:
        if member.before_reads != 0 or member.reads != 1:
            raise SharedIngestionError(
                f"{member.scenario_id} requires before_reads == 0 and reads == 1 "
                f"(got before_reads={member.before_reads}, reads={member.reads})"
            )
    merged_settings = {**snapshot.settings, **dict(settings_override or {})}
    settings = _supermemory_settings(merged_settings)
    base_url = os.getenv(SUPERMEMORY_BASE_URL_ENV) or SUPERMEMORY_DEFAULT_BASE_URL
    api_key = None
    if transport is None:
        api_key = os.getenv(SUPERMEMORY_API_KEY_ENV, "").strip()
        if not api_key:
            raise RuntimeError(f"supermemory-natural requires {SUPERMEMORY_API_KEY_ENV}")
    factory = runner_factory or CognitiveV2Runner
    per_world: dict[str, list[float | None]] = {m.scenario_id: [] for m in plan.members}
    per_trial_means: list[float | None] = []
    run_ids: list[str] = []
    invalid_trials = 0
    total_agent_usd = 0.0
    max_context_tokens = 0
    with _patched_env({SUPERMEMORY_SETTINGS_ENV: _canonical(settings.to_manifest())}):
        for trial_idx in range(trials):
            remaining_cap: float | None = None
            if max_inference_cost_usd is not None:
                remaining_cap = max_inference_cost_usd - total_agent_usd
                if remaining_cap <= 0:
                    raise SharedIngestionError(
                        f"cumulative replay inference cap ${max_inference_cost_usd:.4f} exhausted "
                        f"before trial {trial_idx + 1} (spent ${total_agent_usd:.4f})"
                    )
            run_id = f"{run_id_prefix}-t{trial_idx + 1}"
            run_ids.append(run_id)
            runner = factory(
                adapter="supermemory-natural",
                conditions=["automatic-passive"],
                run_id=run_id,
                model=model,
                base_seed=base_seed + trial_idx,
                results_root=results_root,
                provider_base_url=provider_base_url,
                retrieval_k=retrieval_k,
                retrieval_tokens=budget,
                operating_mode="natural",
                observation_turns="silent",
                max_inference_cost_usd=remaining_cap,
                model_config=model_config,
                scoring_version=scoring_version,
                reader_qualification=reader_qualification,
            )
            state = runner.open_run(
                scenarios, portability_audit=snapshot.portability_audit or dict(PENDING_AUDIT)
            )
            try:
                for member in plan.members:
                    adapter = SharedSupermemoryAdapter(
                        namespace_tag=snapshot.namespace_tag,
                        ingested=plan.prefix_keys,
                        latest_logical_time=snapshot.latest_logical_time,
                        base_url=base_url,
                        api_key=api_key,
                        settings=settings,
                        transport=transport,
                        sleep=sleep,
                        monotonic=monotonic,
                    )

                    def extra(adapter=adapter, trial_num=trial_idx + 1) -> dict[str, Any]:
                        return {
                            ROW_KEY: {
                                "mode": "readonly-namespace-replay",
                                "group_id": plan.group_id,
                                "group_sha256": plan.group_sha256,
                                "prefix_sha256": plan.prefix_sha256,
                                "prefix_units": plan.prefix_units,
                                "snapshot_artifact_id": snapshot.artifact_id,
                                "snapshot_namespace_tag": snapshot.namespace_tag,
                                "snapshot_reused": True,
                                "snapshot_submitted_content_tokens": snapshot.submitted_content_tokens,
                                "snapshot_documents_submitted": snapshot.documents_submitted,
                                "extraction_counted_once": True,
                                "replay_trial": trial_num,
                                "reads_per_ingestion": plan.reads_per_ingestion,
                                **adapter.counts(),
                            }
                        }

                    runner.run_trial(
                        state,
                        member.world,
                        "automatic-passive",
                        adapter_override=adapter,
                        row_extra=extra,
                    )
            finally:
                manifest = runner.close_run(
                    state,
                    manifest_extra={
                        "shared_ingestion": {
                            "mode": "readonly-namespace-replay",
                            "snapshot_path": str(snapshot.path),
                            "snapshot_namespace_tag": snapshot.namespace_tag,
                            "trial_index": trial_idx + 1,
                            "trials": trials,
                            "settings_override": dict(settings_override or {}),
                        }
                    },
                )
            invalid_trials += int(manifest.get("invalid_trials", 0))
            spent = (manifest.get("inference_cost") or {}).get("spent_usd")
            if spent is not None:
                total_agent_usd += float(spent)
            evaluated = results_root / "evaluated" / f"{run_id}.jsonl"
            valid_scores: list[float] = []
            for line in evaluated.read_text().splitlines():
                if not line.strip():
                    continue
                row = json.loads(line)
                sid = str(row["scenario_id"])
                for ret in (row.get("retrievals") or {}).values():
                    if isinstance(ret, dict) and isinstance(ret.get("context_tokens"), int):
                        max_context_tokens = max(max_context_tokens, ret["context_tokens"])
                raw_acc = ((row.get("evaluation") or {}).get("metrics") or {}).get("answer_accuracy")
                if not row.get("valid") or raw_acc is None:
                    per_world[sid].append(None)
                    continue
                acc = float(raw_acc)
                per_world[sid].append(acc)
                valid_scores.append(acc)
            per_trial_means.append(
                round(sum(valid_scores) / len(valid_scores), 4) if valid_scores else None
            )
    valid_trial_means = [v for v in per_trial_means if v is not None]
    overall = (
        round(sum(valid_trial_means) / len(valid_trial_means), 4) if valid_trial_means else None
    )
    spread = (
        round(max(valid_trial_means) - min(valid_trial_means), 4) if valid_trial_means else None
    )
    return {
        "group_id": plan.group_id,
        "snapshot_path": str(snapshot.path),
        "namespace_tag": snapshot.namespace_tag,
        "budget": budget,
        "retrieval_k": retrieval_k,
        "settings": settings.to_manifest(),
        "trials": trials,
        "run_ids": run_ids,
        "invalid_trials": invalid_trials,
        "total_agent_usd": round(total_agent_usd, 6),
        "max_context_tokens": max_context_tokens,
        "overall_mean": overall,
        "per_trial_means": per_trial_means,
        "spread": spread,
        "per_world": {
            sid: {
                "mean": (
                    round(sum(valid) / len(valid), 4)
                    if (valid := [v for v in vals if v is not None])
                    else None
                ),
                "valid_trials": len([v for v in vals if v is not None]),
                "trials": [round(v, 4) if v is not None else None for v in vals],
            }
            for sid, vals in per_world.items()
        },
    }


def combine_ledgers(paths: Iterable[Path], destination: Path) -> Path | None:
    """One usage log for the system: every server's log, appended in run order."""
    lines: list[str] = []
    for path in paths:
        if path.is_file():
            lines.extend(line for line in path.read_text(errors="replace").splitlines() if line)
    if not lines:
        return None
    destination.parent.mkdir(parents=True, exist_ok=True)
    destination.write_text("\n".join(lines) + "\n")
    return destination
