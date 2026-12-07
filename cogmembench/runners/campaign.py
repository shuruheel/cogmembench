"""Repeated-extraction campaigns: E extractions of each world, each on a fresh graph.

A campaign runs one *unit* per (extraction index, world). A unit is one cognitive-v2 run of
one world file under every requested condition. Each unit gets its own isolation:

- ``server`` adapters (``mindgraph-natural``) get a fresh server process on a new database
  directory (:class:`SubprocessServer`), or a whole-graph clear on an operator's dedicated
  server (:class:`ExternalServer`, recorded as ``isolation: "clear"``);
- ``namespace`` adapters get a namespace prefix (``supermemory-natural``) or a user prefix
  (``mem0-natural``, ``zep-natural``) ending in ``-x{e}``;
- every other adapter builds its store from the rows alone, so it runs one extraction.

Trial ids carry the extraction index (see ``CognitiveV2Runner``), so the E copies of a trial
never collide. The run id of a unit is ``{campaign_id}-{world_id}-x{e}``.

The campaign is resumable. ``campaign.json`` pins the plan by hash, and ``ledger.jsonl`` is
an append-only log of unit events. Running the same campaign again skips finished units whose
rows are complete and valid, and retries an interrupted or failed unit as a new attempt after
moving its old run files to ``attempts/``.
"""

from __future__ import annotations

import atexit
import hashlib
import json
import os
import shutil
import signal
import socket
import subprocess
import sys
import time
from collections.abc import Callable, Iterator, Mapping
from contextlib import contextmanager
from dataclasses import asdict, dataclass, field, replace
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Protocol, TextIO

from ..artifacts import check_free_space, default_artifacts_root, graphs_root, wait_for_health
from ..config import ROOT
from ..evaluators.outcome_v2 import (
    SCORING_VERSION,
    SCORING_VERSIONS,
    UNVERSIONED_SCORING_VERSION,
)
from ..scenarios.schema import Scenario, load_jsonl
from ..substrate.conditions import COGNITIVE_V2_CONDITIONS, CaptureMode, RetrievalPolicy
from ..substrate.mem0_natural import SETTINGS_ENV as MEM0_SETTINGS_ENV
from ..substrate.zep_natural import SETTINGS_ENV as ZEP_SETTINGS_ENV
from ..validation.reader_qualification import (
    DEFAULT_POLICY,
    DETERMINISTIC_MODEL,
    QUALIFICATION_DIR,
    QUALIFICATION_POLICIES,
    check_qualification,
    suite_answer_schema,
)
from .campaign_cost import (
    DEFAULT_SAFETY,
    CampaignEstimate,
    CampaignRefused,
    UnitEstimate,
    UnitLimits,
    check_acknowledgement,
    estimate_campaign,
    extraction_fidelity,
    load_rates,
    must_stop_before,
    read_usage_ledger,
    render_estimate,
    unit_limits,
)

EXTRACTING_ADAPTERS: dict[str, str] = {
    "mindgraph-natural": "server",
    "supermemory-natural": "namespace",
    "mem0-natural": "namespace",
    "zep-natural": "namespace",
}
# Adapters whose namespace is a user: the campaign suffixes ``user_prefix`` per extraction.
USER_PREFIX_SETTINGS_ENVS = {
    "mem0-natural": MEM0_SETTINGS_ENV,
    "zep-natural": ZEP_SETTINGS_ENV,
}
# The adapter setting that caps the session tokens one run submits (natural_common).
INGEST_CAP_SETTING = "max_ingest_tokens"
# The natural adapters' capability manifests expose automatic capture only
# (agent_directed_capture=False, oracle_capture=False). A condition that needs another
# capture mode would write capability_absent rows, so the unit could never complete.
NATURAL_CAPTURE_MODES = {CaptureMode.NONE, CaptureMode.AUTOMATIC}
CAMPAIGN_SCHEMA = "cogmembench-campaign-v1"
UNIT_SCHEMA = "cogmembench-campaign-unit-v1"
GRAPH_SCHEMA = "cogmembench-campaign-graph-v1"
MINDGRAPH_SETTINGS_ENV = "COGMEMBENCH_MINDGRAPH_NATURAL"
MINDGRAPH_DEDICATED_ENV = "COGMEMBENCH_MINDGRAPH_DEDICATED"
SUPERMEMORY_SETTINGS_ENV = "COGMEMBENCH_SUPERMEMORY_NATURAL"
# Working graphs sit beside the saved graphs (same filesystem), so saving one is a rename.
CAMPAIGN_WORK_DIR = ".campaign-work"


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _canonical(value: Any) -> str:
    return json.dumps(value, sort_keys=True, separators=(",", ":"))


def _check_count(name: str, value: Any, minimum: int) -> None:
    if isinstance(value, bool) or not isinstance(value, int) or value < minimum:
        raise ValueError(f"{name} must be an integer >= {minimum}")


# ── worlds ────────────────────────────────────────────────────────────────────


@dataclass(frozen=True)
class WorldRef:
    """One world file the campaign runs, pinned by its public hash."""

    world_id: str
    family: str
    path: str
    public_hash: str
    sessions: int
    checkpoints: int
    events: int | None = None

    @classmethod
    def from_scenario(cls, scenario: Scenario, path: Path) -> WorldRef:
        events = scenario.public.events
        return cls(
            world_id=scenario.public.scenario_id,
            family=scenario.public.family,
            path=str(path),
            public_hash=scenario.public_hash(),
            sessions=len({event.session_id for event in events}),
            checkpoints=sum(1 for event in events if event.evaluate),
            events=len(events),
        )


def load_worlds(
    path: Path, *, world_ids: list[str] | None = None, split_dir: Path | None = None
) -> tuple[WorldRef, ...]:
    """Worlds from a directory of JSONL files or from one JSONL file.

    A file that holds one world is used in place. A file with several worlds is split into
    ``split_dir/<world_id>.jsonl``, each a byte copy of its line, so every unit runs one world.
    """
    files = sorted(path.glob("*.jsonl")) if path.is_dir() else [path]
    if not files:
        raise ValueError(f"no world files under {path}")
    worlds: dict[str, WorldRef] = {}
    seen: set[str] = set()
    for file in files:
        lines = [line for line in file.read_bytes().splitlines(keepends=True) if line.strip()]
        for line in lines:
            scenario = Scenario.from_dict(json.loads(line))
            world_id = scenario.public.scenario_id
            if world_id in seen:
                raise ValueError(f"world {world_id!r} appears more than once")
            seen.add(world_id)
            if world_ids is not None and world_id not in world_ids:
                continue
            if len(lines) == 1:
                world_path = file
            else:
                if split_dir is None:
                    raise ValueError(f"{file} holds several worlds; give split_dir")
                split_dir.mkdir(parents=True, exist_ok=True)
                world_path = split_dir / f"{world_id}.jsonl"
                body = line if line.endswith(b"\n") else line + b"\n"
                if not world_path.exists() or world_path.read_bytes() != body:
                    world_path.write_bytes(body)
            worlds[world_id] = WorldRef.from_scenario(scenario, world_path)
    if world_ids is not None:
        missing = sorted(set(world_ids) - set(worlds))
        if missing:
            raise ValueError(f"unknown world ids: {missing}")
        return tuple(worlds[world_id] for world_id in world_ids)
    return tuple(worlds.values())


# ── plan ──────────────────────────────────────────────────────────────────────


@dataclass(frozen=True)
class CampaignSpec:
    campaign_id: str
    arm: str
    worlds: tuple[WorldRef, ...]
    adapter: str
    conditions: tuple[str, ...]
    extractions: int
    agent_trials: int = 1
    model: str = "deterministic-v1"
    model_config: str = "models.yaml"
    operating_mode: str = "natural"
    observation_turns: str = "silent"
    adapter_settings: Mapping[str, Any] = field(default_factory=dict)
    seed: int = 42
    max_extraction_tokens: int | None = None
    max_inference_cost_usd: float | None = None
    scoring_version: str = SCORING_VERSION
    reader_qualification: str = DEFAULT_POLICY
    reader_qualification_record: str | None = None

    def __post_init__(self) -> None:
        if not self.campaign_id or "/" in self.campaign_id or self.campaign_id.startswith("."):
            raise ValueError("campaign_id must be a plain, non-empty name")
        if not self.worlds:
            raise ValueError("a campaign needs at least one world")
        _check_count("extractions", self.extractions, 1)
        _check_count("agent_trials", self.agent_trials, 1)
        if self.scoring_version not in SCORING_VERSIONS:
            raise ValueError(f"unknown scoring version: {self.scoring_version}")
        if self.reader_qualification not in QUALIFICATION_POLICIES:
            raise ValueError(f"unknown reader qualification policy: {self.reader_qualification}")
        unknown = set(self.conditions) - set(COGNITIVE_V2_CONDITIONS)
        if not self.conditions or unknown:
            raise ValueError(f"unknown or empty conditions: {sorted(unknown)}")
        if self.adapter_settings and self.adapter not in EXTRACTING_ADAPTERS:
            raise ValueError(f"adapter_settings apply only to {sorted(EXTRACTING_ADAPTERS)}")
        if self.extractions > 1 and self.adapter not in EXTRACTING_ADAPTERS:
            raise ValueError(
                f"repeated extraction (extractions={self.extractions}) needs a fresh, isolated "
                f"extraction per unit; campaigns provide that only for "
                f"{sorted(EXTRACTING_ADAPTERS)}, not {self.adapter!r}"
            )
        if self.agent_trials > 1:
            dependent = [
                condition
                for condition in self.conditions
                if condition == "oracle-passive"
                or COGNITIVE_V2_CONDITIONS[condition].retrieval_policy
                is RetrievalPolicy.ACTIVE_PULL
            ]
            if dependent:
                raise ValueError(
                    f"agent_trials > 1 needs a context that does not depend on the answer; "
                    f"refused conditions: {dependent}"
                )
        if self.adapter in EXTRACTING_ADAPTERS:
            unsupported = [
                condition
                for condition in self.conditions
                if COGNITIVE_V2_CONDITIONS[condition].capture_mode not in NATURAL_CAPTURE_MODES
            ]
            if unsupported:
                raise ValueError(
                    f"{self.adapter} captures automatically only; it cannot run {unsupported}"
                )
        if self.max_extraction_tokens is not None:
            _check_count("max_extraction_tokens", self.max_extraction_tokens, 1)

    @property
    def isolation(self) -> str:
        return EXTRACTING_ADAPTERS.get(self.adapter, "none")

    @property
    def effective_extractions(self) -> int:
        """Repeated extraction only means something for adapters that extract.

        ``__post_init__`` refuses ``extractions > 1`` for any other adapter, so this equals
        ``extractions``; it stays a property for specs read back from older campaign.json.
        """
        return self.extractions if self.adapter in EXTRACTING_ADAPTERS else 1

    def to_dict(self) -> dict[str, Any]:
        data = asdict(self)
        data["worlds"] = [asdict(world) for world in self.worlds]
        data["conditions"] = list(self.conditions)
        data["adapter_settings"] = dict(self.adapter_settings)
        return data

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> CampaignSpec:
        values = dict(data)
        values["worlds"] = tuple(WorldRef(**world) for world in values["worlds"])
        values["conditions"] = tuple(values["conditions"])
        # A campaign.json written before the field existed was scored under natural-v1.
        values.setdefault("scoring_version", UNVERSIONED_SCORING_VERSION)
        return cls(**values)

    def plan_hash(self) -> str:
        """sha256 of the canonical spec, world public hashes included, paths excluded.

        The reader-qualification policy and record gate a run but do not change it, so they
        are left out; ``scoring_version`` counts only when it is not natural-v1, so the hash
        of a plan written before the field existed (or before natural-v2 became the default)
        is unchanged.
        """
        data = self.to_dict()
        del data["reader_qualification"], data["reader_qualification_record"]
        if data["scoring_version"] == UNVERSIONED_SCORING_VERSION:
            del data["scoring_version"]
        data["worlds"] = [
            {key: value for key, value in world.items() if key != "path"}
            for world in data["worlds"]
        ]
        return hashlib.sha256(_canonical(data).encode()).hexdigest()


@dataclass(frozen=True)
class UnitSpec:
    unit_id: str
    run_id: str
    world: WorldRef
    extraction_index: int
    runner_kwargs: dict[str, Any]
    adapter_env: dict[str, str]
    isolation: str

    def to_dict(self) -> dict[str, Any]:
        return {"schema": UNIT_SCHEMA, **asdict(self)}

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> UnitSpec:
        values = {key: value for key, value in data.items() if key != "schema"}
        values["world"] = WorldRef(**values["world"])
        return cls(**values)


def _round_robin_by_family(worlds: tuple[WorldRef, ...]) -> list[WorldRef]:
    families: dict[str, list[WorldRef]] = {}
    for world in worlds:
        families.setdefault(world.family, []).append(world)
    ordered: list[WorldRef] = []
    for depth in range(max(len(group) for group in families.values())):
        ordered.extend(group[depth] for group in families.values() if depth < len(group))
    return ordered


def _adapter_env(
    spec: CampaignSpec, extraction_index: int, max_extraction_tokens: int | None = None
) -> dict[str, str]:
    settings = dict(spec.adapter_settings)
    if spec.adapter == "mindgraph-natural":
        tokens = max_extraction_tokens
        if tokens is None:
            tokens = spec.max_extraction_tokens
        if tokens is not None:
            settings["max_extraction_tokens"] = tokens
        return {
            MINDGRAPH_DEDICATED_ENV: "1",
            MINDGRAPH_SETTINGS_ENV: _canonical(settings),
        }
    if spec.adapter == "supermemory-natural":
        # A separate namespace per extraction. The prefix names neither the benchmark nor
        # the operator.
        prefix = str(settings.get("namespace_prefix", "sessions"))
        settings["namespace_prefix"] = f"{prefix}-x{extraction_index}"
        return {SUPERMEMORY_SETTINGS_ENV: _canonical(settings)}
    if spec.adapter in USER_PREFIX_SETTINGS_ENVS:
        # A separate vendor user per extraction, named like the Supermemory namespace.
        prefix = str(settings.get("user_prefix", "sessions"))
        settings["user_prefix"] = f"{prefix}-x{extraction_index}"
        return {USER_PREFIX_SETTINGS_ENVS[spec.adapter]: _canonical(settings)}
    return {}


def check_unpriced_adapter(spec: CampaignSpec, rates: Mapping[str, Any], *, allow: bool) -> None:
    """Refuse an extracting adapter with no extraction price unless it is allowed and capped.

    Mem0 and Zep bill by plan or credit, so ``configs/campaign_rates.json`` gives them fidelity
    ``unknown``. Such a campaign runs only with ``--allow-unpriced-adapter`` and the adapter
    setting ``max_ingest_tokens``, the session tokens one run may submit.
    """
    if spec.adapter not in EXTRACTING_ADAPTERS or extraction_fidelity(spec, rates) != "unknown":
        return
    if not allow:
        raise CampaignRefused(
            f"Nothing was run. {spec.adapter} has no extraction price; pass "
            f"--allow-unpriced-adapter with an ingest-token cap in --adapter-settings "
            f"('{INGEST_CAP_SETTING}')."
        )
    cap = spec.adapter_settings.get(INGEST_CAP_SETTING)
    if isinstance(cap, bool) or not isinstance(cap, int) or cap <= 0:
        raise CampaignRefused(
            f"Nothing was run. An unpriced adapter ({spec.adapter}) needs a positive integer "
            f'"{INGEST_CAP_SETTING}" in --adapter-settings, the session tokens one unit may '
            "submit."
        )


def plan_units(spec: CampaignSpec) -> list[UnitSpec]:
    """Extraction index outer, worlds inner with families round-robin.

    A campaign stopped part way then holds complete E=1 data before any E=2.
    """
    worlds = _round_robin_by_family(spec.worlds)
    units = []
    for extraction_index in range(spec.effective_extractions):
        for world in worlds:
            unit_id = f"{world.world_id}-x{extraction_index}"
            run_id = f"{spec.campaign_id}-{unit_id}"
            units.append(
                UnitSpec(
                    unit_id=unit_id,
                    run_id=run_id,
                    world=world,
                    extraction_index=extraction_index,
                    runner_kwargs={
                        "model": spec.model,
                        "model_config": spec.model_config,
                        "conditions": list(spec.conditions),
                        "adapter": spec.adapter,
                        "base_seed": spec.seed,
                        "operating_mode": spec.operating_mode,
                        "observation_turns": spec.observation_turns,
                        "max_inference_cost_usd": spec.max_inference_cost_usd,
                        "run_id": run_id,
                        "extraction_index": extraction_index,
                        "agent_trials": spec.agent_trials,
                        "scoring_version": spec.scoring_version,
                        "reader_qualification": spec.reader_qualification,
                        "reader_qualification_record": spec.reader_qualification_record,
                    },
                    adapter_env=_adapter_env(spec, extraction_index),
                    isolation=spec.isolation,
                )
            )
    return units


# ── ledger ────────────────────────────────────────────────────────────────────


@dataclass
class UnitState:
    status: str = "planned"  # planned | started | finished | failed
    attempts: int = 0
    spend_usd: float = 0.0


class CampaignLedger:
    """``ledger.jsonl``: append-only unit events, one fsynced JSON line each."""

    def __init__(self, path: Path) -> None:
        self.path = path

    def record(self, unit_id: str, event: str, **fields: Any) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        line = json.dumps({"at": _now(), "unit_id": unit_id, "event": event, **fields})
        with self.path.open("a", encoding="utf-8") as handle:
            handle.write(line + "\n")
            handle.flush()
            os.fsync(handle.fileno())

    def events(self) -> list[dict[str, Any]]:
        if not self.path.exists():
            return []
        events = []
        for line in self.path.read_text(encoding="utf-8").splitlines():
            if not line.strip():
                continue
            try:
                events.append(json.loads(line))
            except json.JSONDecodeError:
                # A line cut short by a crash. Everything before it is intact.
                continue
        return events

    def state(self) -> dict[str, UnitState]:
        states: dict[str, UnitState] = {}
        for event in self.events():
            state = states.setdefault(event["unit_id"], UnitState())
            kind = event["event"]
            if kind == "started":
                state.status = "started"
                state.attempts = max(state.attempts, int(event.get("attempt", 1)))
            elif kind in {"finished", "failed"}:
                state.status = kind
            elif kind == "abandoned":
                state.status = "failed"
            state.spend_usd += float(event.get("spend_usd") or 0.0)
        return states

    def spent_usd(self) -> float:
        return sum(state.spend_usd for state in self.state().values())


# ── servers ───────────────────────────────────────────────────────────────────


class ServerLauncher(Protocol):
    isolation: str

    def start(self, unit_dir: Path, db_dir: Path, port: int) -> str: ...

    def stop(self) -> dict[str, Any]: ...


class _ExitedDuringStartup(RuntimeError):
    def __init__(self, code: int | None) -> None:
        super().__init__(f"server exited during startup with code {code}")


def _port_free(host: str, port: int) -> bool:
    """True when nothing accepts connections on ``host:port``."""
    try:
        with socket.create_connection((host, port), timeout=1):
            return False
    except OSError:
        return True


def _file_sha256(path: Path) -> str | None:
    if not path.is_file():
        return None
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


class SubprocessServer:
    """A fresh MindGraph server process on a new database directory, one per unit.

    Mirrors ``start_server``/``stop_server`` in the rd1 ``server-env.sh``: the server gets
    ``MINDGRAPH_DB_PATH``, ``MINDGRAPH_PORT`` and ``MINDGRAPH_LLM_USAGE_LOG``; startup checks
    free disk (``artifacts.check_free_space``, at least ``min_free_bytes`` left) and waits for
    ``/health`` (``artifacts.wait_for_health``); stop sends TERM, then KILL after
    ``stop_timeout`` seconds.
    """

    isolation = "server"

    def __init__(
        self,
        command: list[str],
        env: Mapping[str, str] | None = None,
        *,
        health_timeout: float = 120.0,
        stop_timeout: float = 60.0,
        host: str = "127.0.0.1",
        poll_interval: float = 1.0,
        min_free_bytes: int = 1 << 30,
    ) -> None:
        if not command:
            raise ValueError("server command is empty")
        self.command = list(command)
        self.env = dict(env or {})
        self.health_timeout = health_timeout
        self.stop_timeout = stop_timeout
        self.host = host
        self.poll_interval = poll_interval
        self.min_free_bytes = min_free_bytes
        self._process: subprocess.Popen[bytes] | None = None
        self._log: Any = None

    def provenance(self) -> dict[str, Any]:
        binary = shutil.which(self.command[0]) or self.command[0]
        return {
            "server_build_sha": self.env.get("MINDGRAPH_SERVER_SOURCE_SHA")
            or os.environ.get("MINDGRAPH_SERVER_SOURCE_SHA"),
            "server_binary_sha256": _file_sha256(Path(binary)),
        }

    def start(self, unit_dir: Path, db_dir: Path, port: int, *, reuse_db: bool = False) -> str:
        """Start on a new ``db_dir``; with ``reuse_db``, on a copy the caller already made."""
        if reuse_db and not db_dir.is_dir():
            raise FileNotFoundError(f"no database directory to open: {db_dir}")
        if db_dir.exists() and not reuse_db:
            raise FileExistsError(f"refusing to reuse a database directory: {db_dir}")
        if not _port_free(self.host, port):
            # Another server (perhaps an orphan of a killed campaign) would answer /health,
            # get this unit's POST /clear and be recorded as its fresh database.
            raise RuntimeError(
                f"port {port} on {self.host} is already in use; stop that server first"
            )
        check_free_space(db_dir, min_free_bytes=self.min_free_bytes)
        db_dir.parent.mkdir(parents=True, exist_ok=True)
        unit_dir.mkdir(parents=True, exist_ok=True)
        from ..providers.bedrock import rewrite_server_env_for_bedrock

        env = rewrite_server_env_for_bedrock(
            {
                **os.environ,
                **self.env,
                "MINDGRAPH_DB_PATH": str(db_dir),
                "MINDGRAPH_PORT": str(port),
                "MINDGRAPH_LLM_USAGE_LOG": str(unit_dir / "llm-usage.jsonl"),
            }
        )
        self._log = (unit_dir / "server.log").open("ab")
        # Its own process group, so stop() (and exit of this process) reaches the server's
        # children too, and no orphan keeps the port or the database open.
        self._process = subprocess.Popen(
            self.command,
            env=env,
            stdout=self._log,
            stderr=subprocess.STDOUT,
            start_new_session=True,
        )
        atexit.register(self._kill_at_exit)
        base_url = f"http://{self.host}:{port}"
        process = self._process

        def pause(seconds: float) -> None:
            if process.poll() is not None:
                raise _ExitedDuringStartup(process.returncode)
            time.sleep(seconds)

        try:
            wait_for_health(
                base_url, timeout=self.health_timeout, poll=self.poll_interval, sleep=pause
            )
        except _ExitedDuringStartup as exited:
            self.stop()
            raise RuntimeError(str(exited)) from None
        except TimeoutError:
            self.stop()
            raise RuntimeError(
                f"server did not become healthy within {self.health_timeout:g} s"
            ) from None
        return base_url

    @staticmethod
    def _signal_group(process: subprocess.Popen[bytes], sig: int) -> None:
        try:
            os.killpg(process.pid, sig)
        except (ProcessLookupError, PermissionError):
            pass

    def _kill_at_exit(self) -> None:
        process = self._process
        if process is not None and process.poll() is None:
            self._signal_group(process, signal.SIGKILL)

    def stop(self) -> dict[str, Any]:
        process, self._process = self._process, None
        atexit.unregister(self._kill_at_exit)
        result: dict[str, Any] = {"server_exit_code": None, "stopped_cleanly": None}
        if process is not None:
            clean = True
            if process.poll() is None:
                self._signal_group(process, signal.SIGTERM)
                try:
                    process.wait(timeout=self.stop_timeout)
                except subprocess.TimeoutExpired:
                    clean = False
                    self._signal_group(process, signal.SIGKILL)
                    process.wait()
            else:
                self._signal_group(process, signal.SIGKILL)  # children left behind
            result = {"server_exit_code": process.returncode, "stopped_cleanly": clean}
        if self._log is not None:
            self._log.close()
            self._log = None
        return result


class ExternalServer:
    """A dedicated server the operator started. Isolation is the adapter's ``POST /clear``.

    That is a fresh graph, not a fresh database: the ledger records ``isolation: "clear"``.
    """

    isolation = "clear"

    def __init__(self, base_url: str) -> None:
        self.base_url = base_url.rstrip("/")

    def provenance(self) -> dict[str, Any]:
        return {"server_build_sha": None, "server_binary_sha256": None}

    def start(self, unit_dir: Path, db_dir: Path, port: int) -> str:
        return self.base_url

    def stop(self) -> dict[str, Any]:
        return {"server_exit_code": None, "stopped_cleanly": None}


# ── unit execution ────────────────────────────────────────────────────────────


class UnitExecutor(Protocol):
    def execute(
        self, unit: UnitSpec, *, unit_dir: Path, results_root: Path, env: Mapping[str, str]
    ) -> dict[str, Any]: ...


@contextmanager
def _patched_env(env: Mapping[str, str]) -> Iterator[None]:
    saved = {key: os.environ.get(key) for key in env}
    os.environ.update(env)
    try:
        yield
    finally:
        for key, value in saved.items():
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value


def build_unit_runner(
    unit: UnitSpec, results_root: Path, factory: Callable[..., Any] | None = None
):
    if factory is None:
        from .cognitive_v2 import CognitiveV2Runner

        factory = CognitiveV2Runner
    return factory(**unit.runner_kwargs, results_root=results_root)


class InProcessUnitExecutor:
    """Runs a unit in this process. For tests and for adapters that need no environment."""

    def __init__(self, runner_factory: Callable[..., Any] | None = None) -> None:
        self.runner_factory = runner_factory

    def execute(
        self, unit: UnitSpec, *, unit_dir: Path, results_root: Path, env: Mapping[str, str]
    ) -> dict[str, Any]:
        if unit.runner_kwargs.get("adapter") == "mindgraph-natural":
            # The adapter's extraction token count is process-wide (one run per process).
            # A unit is one run: start its max_extraction_tokens budget from zero, as a
            # SubprocessUnitExecutor process does.
            from ..substrate.mindgraph_natural import MindGraphNaturalAdapter

            MindGraphNaturalAdapter.extraction_tokens_used = 0
        with _patched_env(env):
            runner = build_unit_runner(unit, results_root, self.runner_factory)
            return runner.run(Path(unit.world.path))


class SubprocessUnitExecutor:
    """Runs each unit in its own Python process, so its ``COGMEMBENCH_*`` env and any crash
    stay inside the unit."""

    def __init__(self, python: str = sys.executable) -> None:
        self.python = python

    def execute(
        self, unit: UnitSpec, *, unit_dir: Path, results_root: Path, env: Mapping[str, str]
    ) -> dict[str, Any]:
        python_path = os.pathsep.join(
            part for part in (str(ROOT), os.environ.get("PYTHONPATH", "")) if part
        )
        command = [
            self.python,
            "-m",
            "cogmembench.runners.campaign_unit",
            "--spec",
            str(unit_dir / "unit.json"),
            "--results-root",
            str(results_root),
        ]
        with (unit_dir / "run.out").open("wb") as out, (unit_dir / "run.err").open("wb") as err:
            completed = subprocess.run(
                command,
                env={**os.environ, **env, "PYTHONPATH": python_path},
                stdout=out,
                stderr=err,
                check=False,
            )
        if completed.returncode != 0:
            tail = (unit_dir / "run.err").read_text(errors="replace").strip().splitlines()[-1:]
            raise RuntimeError(f"unit exited with code {completed.returncode}: {tail}")
        lines = (unit_dir / "run.out").read_text().strip().splitlines()
        return json.loads(lines[-1]) if lines else {}


# ── campaign ──────────────────────────────────────────────────────────────────


@dataclass
class CampaignResult:
    campaign_id: str
    planned: int
    finished: list[str] = field(default_factory=list)
    skipped: list[str] = field(default_factory=list)
    failed: list[str] = field(default_factory=list)
    stopped_reason: str | None = None
    stopped_at_cap: bool = False
    spent_usd: float = 0.0
    estimate: CampaignEstimate | None = None

    @property
    def exit_code(self) -> int:
        """0 finished, 3 stopped at the cap, 1 a unit failed. A refusal raises (exit 2)."""
        if self.stopped_at_cap:
            return 3
        return 1 if self.failed else 0


def default_graphs_dir(campaign_id: str) -> Path:
    """Outside the repository: ``<artifacts root>/graphs/.campaign-work/<campaign_id>``.

    The root is ``artifacts.default_artifacts_root()`` (``$COGMEMBENCH_ARTIFACTS_DIR``, else
    ``~/.local/share/cogmembench``).
    """
    return graphs_root(default_artifacts_root()) / CAMPAIGN_WORK_DIR / campaign_id


def _run_files(results_root: Path, run_id: str) -> list[Path]:
    return [
        results_root / "raw" / f"{run_id}.jsonl",
        results_root / "raw" / f"{run_id}.manifest.json",
        results_root / "evaluated" / f"{run_id}.jsonl",
        results_root / "traces" / f"{run_id}.jsonl",
        results_root / "aggregated" / f"{run_id}-steering.json",
        results_root / "aggregated" / f"{run_id}-steering.md",
    ]


def _evaluated_rows(results_root: Path, run_id: str) -> list[dict[str, Any]]:
    path = results_root / "evaluated" / f"{run_id}.jsonl"
    if not path.exists():
        return []
    return [json.loads(line) for line in path.read_text().splitlines() if line.strip()]


def unit_complete(campaign_dir: Path, unit: UnitSpec) -> bool:
    """Every planned trial of the unit has a valid evaluated row."""
    rows = _evaluated_rows(campaign_dir, unit.run_id)
    expected = len(unit.runner_kwargs["conditions"])
    return len(rows) == expected and all(row.get("valid") for row in rows)


def _unit_spend(
    unit_dir: Path, rows: list[dict[str, Any]], estimate: UnitEstimate | None = None
) -> dict[str, Any]:
    """Spend of one attempt: agent cost from the rows, extraction from the server usage ledger.

    Without a ledger, an extracting unit is charged its full extraction and sentinel
    estimate (a lower bound when the rate is one, as for Supermemory).
    """
    ledger = read_usage_ledger(unit_dir / "llm-usage.jsonl")
    metrics = [row.get("metrics") or {} for row in rows]
    agent = sum(
        float(m.get("estimated_inference_cost_usd") or 0.0)
        + float(m.get("replicate_inference_cost_usd") or 0.0)
        for m in metrics
    )
    agent_source = "provider"
    calls = sum(int(m.get("model_calls") or 0) for m in metrics)
    reported = sum(int(m.get("provider_cost_observations") or 0) for m in metrics)
    if estimate is not None and estimate.agent_usd > 0 and calls and reported == 0:
        # A paid model whose provider reports no cost would otherwise count as $0 and the
        # between-unit guard would never see it. Charge the estimate instead.
        agent, agent_source = estimate.agent_usd, "estimate"
    extraction: float | None = None
    source = None
    if ledger is not None:
        extraction, source = ledger["usd"], ledger["source"]
    elif estimate is not None and estimate.extraction_runs:
        extraction = estimate.extraction_usd + estimate.sentinel_usd
        source = "estimate-lower-bound" if estimate.fidelity == "lower_bound" else "estimate"
    return {
        "agent_usd": agent,
        "agent_source": agent_source,
        "extraction_usd": extraction,
        "extraction_source": source,
        "spend_usd": agent + (extraction or 0.0),
    }


def _with_limits(spec: CampaignSpec, unit: UnitSpec, limits: UnitLimits) -> UnitSpec:
    """The unit with its per-unit limits in ``runner_kwargs`` and ``adapter_env``."""
    return replace(
        unit,
        runner_kwargs={
            **unit.runner_kwargs,
            "max_inference_cost_usd": limits.max_inference_cost_usd,
        },
        adapter_env=_adapter_env(spec, unit.extraction_index, limits.max_extraction_tokens),
    )


def _done(campaign_dir: Path, unit: UnitSpec, state: UnitState) -> bool:
    """Finished, or killed after its last row was written but before the ledger said so."""
    return state.status in {"finished", "started"} and unit_complete(campaign_dir, unit)


def _remaining(campaign_dir: Path, units: list[UnitSpec], states: Mapping[str, UnitState]):
    return [
        unit
        for unit in units
        if not _done(campaign_dir, unit, states.get(unit.unit_id, UnitState()))
    ]


def _archive_attempt(campaign_dir: Path, unit: UnitSpec, attempt: int) -> None:
    target = campaign_dir / "attempts" / f"{unit.run_id}.{attempt}"
    for path in _run_files(campaign_dir, unit.run_id):
        if path.exists():
            target.mkdir(parents=True, exist_ok=True)
            shutil.move(str(path), str(target / path.name))
    unit_dir = campaign_dir / "units" / unit.unit_id
    for name in ("run.out", "run.err", "llm-usage.jsonl", "server.log", "graph.json"):
        if (unit_dir / name).exists():
            target.mkdir(parents=True, exist_ok=True)
            shutil.move(str(unit_dir / name), str(target / name))


def _write_json(path: Path, data: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, indent=2, sort_keys=True) + "\n", encoding="utf-8")


def _prepare(spec: CampaignSpec, campaign_dir: Path) -> None:
    campaign_path = campaign_dir / "campaign.json"
    plan_hash = spec.plan_hash()
    if campaign_path.exists():
        recorded = json.loads(campaign_path.read_text())
        if recorded.get("plan_hash") != plan_hash:
            raise ValueError(
                f"campaign {spec.campaign_id!r} already exists with a different plan; "
                "rerun the same plan to resume, or choose a new campaign id"
            )
        return
    _write_json(
        campaign_path,
        {
            "schema": CAMPAIGN_SCHEMA,
            "plan_hash": plan_hash,
            "created_at": _now(),
            "spec": spec.to_dict(),
        },
    )


def check_campaign_reader(
    spec: CampaignSpec, *, directory: Path | None = None, factory: Callable[..., Any] | None = None
) -> dict[str, Any]:
    """Check the campaign's reader once, before anything is spent (p2 ``check_qualification``).

    Units write their results under the campaign directory, where no qualification record
    lives, so the record found here is handed to every unit. ``directory`` defaults to
    ``results/qualification``. Under ``require`` an unqualified reader raises
    ``ReaderQualificationError``; under ``warn`` a warning is printed once here.
    """
    needs_config = (
        spec.operating_mode == "natural"
        and spec.model != DETERMINISTIC_MODEL
        and spec.reader_qualification != "off"
    )
    config: dict[str, Any] = {}
    answer_schema = None
    if needs_config:
        if factory is None:
            from .cognitive_v2 import CognitiveV2Runner

            factory = CognitiveV2Runner
        config = factory(**plan_units(spec)[0].runner_kwargs).reader_config()
        answer_schema = suite_answer_schema(
            [scenario for world in spec.worlds for scenario in load_jsonl(Path(world.path))]
        )
    record = spec.reader_qualification_record
    return check_qualification(
        policy=spec.reader_qualification,
        operating_mode=spec.operating_mode,
        model=spec.model,
        config=config,
        scoring_version=spec.scoring_version,
        directory=directory or ROOT / "results" / QUALIFICATION_DIR,
        record=Path(record) if record else None,
        answer_schema=answer_schema,
    )


def run_campaign(
    spec: CampaignSpec,
    *,
    campaign_dir: Path,
    executor: UnitExecutor,
    launcher: ServerLauncher | None = None,
    graphs_dir: Path | None = None,
    base_port: int = 18800,
    cap_usd: float | None = None,
    acknowledged_usd: float | None = None,
    rates: Mapping[str, Any] | None = None,
    safety: float = DEFAULT_SAFETY,
    allow_unknown_cost: bool = False,
    stop_on_invalid: bool = True,
    keep_failed_graphs: bool = False,
    discard_graphs: bool = False,
    dry_run: bool = False,
    stdout: TextIO = sys.stdout,
    qualification_dir: Path | None = None,
) -> CampaignResult:
    """Run (or resume) every unit of ``spec`` in plan order, one at a time.

    The estimate of the units still to run is printed first. A paid campaign then needs
    ``acknowledged_usd`` of at least that estimate and a ``cap_usd`` (see
    :func:`~cogmembench.runners.campaign_cost.check_acknowledgement`); otherwise
    :class:`~cogmembench.runners.campaign_cost.CampaignRefused` is raised and nothing runs.
    Between units the campaign stops when ``spent + safety x unit estimate`` would pass the
    cap; inside a unit, the remaining budget is the unit's token and agent-cost limit. The
    reader is checked once (:func:`check_campaign_reader`) before the estimate is acknowledged.
    """
    if spec.isolation == "server" and launcher is None and not dry_run:
        raise ValueError(f"{spec.adapter} needs a server launcher: one fresh graph per unit")
    if spec.isolation != "server" and launcher is not None:
        raise ValueError(f"{spec.adapter} does not run against a launched server")
    if safety < 1:
        raise ValueError("safety must be at least 1")
    rates = load_rates() if rates is None else rates
    graphs_dir = graphs_dir or default_graphs_dir(spec.campaign_id)
    units = plan_units(spec)
    estimate = estimate_campaign(units, spec, rates)
    result = CampaignResult(spec.campaign_id, planned=len(units), estimate=estimate)
    if dry_run:
        for unit in units:
            usd = estimate.units[unit.unit_id].total_usd
            print(f"{unit.unit_id}\t{unit.run_id}\t{unit.isolation}\t${usd:.4f}", file=stdout)
        print(render_estimate(estimate, cap_usd), file=stdout)
        print("Dry run: nothing was run.", file=stdout)
        return result
    if (campaign_dir / "campaign.json").exists():
        _prepare(spec, campaign_dir)  # refuses a different plan before anything else
    check_unpriced_adapter(spec, rates, allow=allow_unknown_cost)
    qualification = check_campaign_reader(spec, directory=qualification_dir)
    ledger = CampaignLedger(campaign_dir / "ledger.jsonl")
    states = ledger.state()
    spent = ledger.spent_usd()
    remaining = estimate_campaign(_remaining(campaign_dir, units, states), spec, rates)
    rendered = render_estimate(remaining, cap_usd, spent_usd=spent, resumed=bool(states))
    print(rendered, file=stdout)
    check_acknowledgement(
        remaining,
        acknowledged_usd,
        cap_usd,
        spent_usd=spent,
        allow_unknown=allow_unknown_cost,
        rendered=rendered,
        safety=safety,
    )
    campaign_dir.mkdir(parents=True, exist_ok=True)
    _prepare(spec, campaign_dir)
    with (campaign_dir / "estimates.jsonl").open("a", encoding="utf-8") as handle:
        record = {
            "at": _now(),
            "acknowledged_usd": acknowledged_usd,
            "cap_usd": cap_usd,
            "safety": safety,
            "spent_usd": spent,
            "remaining": remaining.to_dict(),
            "reader_qualification": qualification,
        }
        handle.write(json.dumps(record, sort_keys=True) + "\n")
    for unit in units:
        unit_estimate = estimate.units[unit.unit_id]
        unit_dir = campaign_dir / "units" / unit.unit_id
        db_dir = graphs_dir / unit.unit_id / "db"
        state = states.get(unit.unit_id, UnitState())
        if _done(campaign_dir, unit, state):
            if state.status == "started":
                # Every row is there: keep them and the graph instead of paying again.
                rows = _evaluated_rows(campaign_dir, unit.run_id)
                ledger.record(
                    unit.unit_id,
                    "finished",
                    attempt=state.attempts,
                    valid_trials=len(rows),
                    invalid_trials=0,
                    recovered=True,
                    **_unit_spend(unit_dir, rows, unit_estimate),
                )
            result.skipped.append(unit.unit_id)
            continue
        if state.attempts:
            # An earlier attempt was interrupted, failed or left incomplete rows.
            if state.status == "started":
                rows = _evaluated_rows(campaign_dir, unit.run_id)
                spend = _unit_spend(unit_dir, rows, unit_estimate)
                ledger.record(unit.unit_id, "abandoned", attempt=state.attempts, **spend)
            _archive_attempt(campaign_dir, unit, state.attempts)
            if db_dir.exists() and not keep_failed_graphs:
                shutil.rmtree(db_dir.parent)
            elif db_dir.exists():
                db_dir.parent.rename(db_dir.parent.with_name(f"{unit.unit_id}.{state.attempts}"))
        spent = ledger.spent_usd()
        left = None if cap_usd is None else cap_usd - spent
        limits = unit_limits(unit_estimate, left, rates, spec)
        cannot_fit = any(
            value is not None and value <= 0
            for value in (limits.max_extraction_tokens, limits.max_inference_cost_usd)
        )
        if cap_usd is not None and (
            spent >= cap_usd
            or cannot_fit
            or must_stop_before(spent, unit_estimate, cap_usd, safety)
        ):
            result.stopped_at_cap = True
            result.stopped_reason = (
                f"stopped_at_cap: spent {spent:.4f} + {safety} x unit estimate "
                f"{unit_estimate.total_usd:.4f} would pass the {cap_usd:.4f} USD cap"
            )
            ledger.record(
                unit.unit_id,
                "stopped_at_cap",
                spent_usd=spent,
                unit_estimate_usd=unit_estimate.total_usd,
                cap_usd=cap_usd,
                safety=safety,
            )
            print(result.stopped_reason, file=stdout)
            break
        unit = _with_limits(spec, unit, limits)
        if qualification.get("record"):
            unit = replace(
                unit,
                runner_kwargs={
                    **unit.runner_kwargs,
                    "reader_qualification_record": qualification["record"],
                },
            )
        attempt = state.attempts + 1
        _write_json(unit_dir / "unit.json", unit.to_dict())
        ledger.record(
            unit.unit_id,
            "started",
            attempt=attempt,
            isolation=_isolation(launcher, unit),
            estimate_usd=unit_estimate.total_usd,
            estimate_fidelity=unit_estimate.fidelity,
            max_extraction_tokens=limits.max_extraction_tokens,
            max_inference_cost_usd=limits.max_inference_cost_usd,
        )
        server: dict[str, Any] = {"server_exit_code": None, "stopped_cleanly": None}
        error = None
        try:
            env = dict(unit.adapter_env)
            if launcher is not None:
                env["MINDGRAPH_BASE_URL"] = launcher.start(unit_dir, db_dir, base_port)
            try:
                executor.execute(unit, unit_dir=unit_dir, results_root=campaign_dir, env=env)
            finally:
                if launcher is not None:
                    server = launcher.stop()
        except Exception as exc:  # noqa: BLE001 - recorded in the ledger, retried on resume
            error = f"{type(exc).__name__}: {exc}"
        rows = _evaluated_rows(campaign_dir, unit.run_id)
        spend = _unit_spend(unit_dir, rows, unit_estimate)
        invalid = sum(1 for row in rows if not row.get("valid"))
        if launcher is not None or unit.isolation != "none":
            _write_json(
                unit_dir / "graph.json",
                _graph_record(spec, unit, launcher, db_dir, unit_dir, server),
            )
        if error is None and unit_complete(campaign_dir, unit):
            ledger.record(
                unit.unit_id,
                "finished",
                attempt=attempt,
                valid_trials=len(rows),
                invalid_trials=0,
                **spend,
            )
            result.finished.append(unit.unit_id)
            if discard_graphs and db_dir.exists():
                shutil.rmtree(db_dir.parent)
            continue
        error = error or f"{invalid} invalid of {len(rows)} rows"
        ledger.record(
            unit.unit_id,
            "failed",
            attempt=attempt,
            error=error,
            valid_trials=len(rows) - invalid,
            invalid_trials=invalid,
            **spend,
        )
        result.failed.append(unit.unit_id)
        print(f"unit {unit.unit_id} failed: {error}", file=stdout)
        if stop_on_invalid:
            result.stopped_reason = f"unit {unit.unit_id} failed: {error}"
            break
    result.spent_usd = ledger.spent_usd()
    return result


def _isolation(launcher: ServerLauncher | None, unit: UnitSpec) -> str:
    return launcher.isolation if launcher is not None else unit.isolation


def _graph_record(
    spec: CampaignSpec,
    unit: UnitSpec,
    launcher: ServerLauncher | None,
    db_dir: Path,
    unit_dir: Path,
    server: Mapping[str, Any],
) -> dict[str, Any]:
    provenance = getattr(launcher, "provenance", dict)() if launcher is not None else {}
    fresh_db = launcher is not None and launcher.isolation == "server"
    usage = unit_dir / "llm-usage.jsonl"
    log = unit_dir / "server.log"
    return {
        "schema": GRAPH_SCHEMA,
        "campaign_id": spec.campaign_id,
        "unit_id": unit.unit_id,
        "run_id": unit.run_id,
        "world_id": unit.world.world_id,
        "scenario_public_hash": unit.world.public_hash,
        "extraction_index": unit.extraction_index,
        "isolation": _isolation(launcher, unit),
        "db_path": str(db_dir) if fresh_db else None,
        "server_build_sha": provenance.get("server_build_sha"),
        "server_binary_sha256": provenance.get("server_binary_sha256"),
        "server_exit_code": server.get("server_exit_code"),
        "stopped_cleanly": server.get("stopped_cleanly"),
        "usage_ledger": str(usage) if usage.exists() else None,
        "server_log": str(log) if log.exists() else None,
    }
