"""Read a saved MindGraph graph again and score the tested agent on it, without re-extraction.

Generalized from ``scripts/rd1-replay.py``, which stays as the script the 2026-11-15 record
cites. The preset ``rd1`` reproduces its three arms and live settings.

What a replay changes, by design: nothing is ingested (the adapter's write path is a no-op) and
nothing is cleared (``reset`` never calls ``POST /clear``). The transport refuses ``/clear`` and
``/ingest*``. The saved graph also holds what the live run wrote after each checkpoint,
including the live agent's own answers, as in every earlier bank replay.

Cost: with ``deterministic-v1`` no agent call is made, but the server still embeds each query
when it has an embedding key.
"""

from __future__ import annotations

import copy
import ipaddress
import json
import os
import platform
import shutil
import subprocess
import time
import urllib.parse
import uuid
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field, fields
from pathlib import Path
from typing import Any

from ..agents import CognitiveAgentTrialExecutor
from ..agents.read_tools import MEMORY_SEARCH, NativeReadTools
from ..evaluators import evaluate_outcome_v2
from ..evaluators.outcome_v2 import (
    SCORING_VERSION,
    SCORING_VERSIONS,
    UNVERSIONED_SCORING_VERSION,
)
from ..substrate import (
    COGNITIVE_V2_CONDITIONS,
    DIAGNOSTIC_CONDITIONS,
    MindGraphNaturalAdapter,
    NaturalSettings,
)
from ..substrate.mindgraph_natural import working_set_summary
from ..substrate.vendors import HTTPJSONTransport
from ..telemetry import EventLog
from ..telemetry.tokens import count_tokens
from .server import LocalMindGraphServer
from .store import RUNNER_ENV_SOURCE, SavedGraph, safe_env, verify_saved_graph


class RecordingTransport:
    """Passes requests through and keeps every ``/retrieve/context`` request and response."""

    def __init__(self, inner: Any) -> None:
        self.inner = inner
        self.reads: list[dict[str, Any]] = []

    def request(self, method: str, path: str, body: Any = None, *, allow_not_found: bool = False):
        if path == "/clear" or path.startswith("/ingest"):
            raise AssertionError(f"the replay must not call {path}")
        started = time.perf_counter()
        result = self.inner.request(method, path, body, allow_not_found=allow_not_found)
        wall_ms = (time.perf_counter() - started) * 1000
        if path == "/retrieve/context":
            read = {"path": path, "body": copy.deepcopy(body), "wall_ms": wall_ms,
                    "context_text": (result or {}).get("context_text")}
            block = (result or {}).get("working_set")
            if isinstance(block, dict):
                # Counts only: what entered, stayed and left, and what the walk did.
                read["working_set"] = working_set_summary(block)
            self.reads.append(read)
        elif path == "/navigate":
            redacted = copy.deepcopy(body) if isinstance(body, dict) else body
            if isinstance(redacted, dict) and "token" in redacted:
                redacted["token"] = "<redacted>"
            read = {"path": path, "body": redacted, "wall_ms": wall_ms}
            if isinstance(result, dict):
                if "move" in result:
                    read["move"] = result["move"]
                if "state" in result:
                    read["state"] = result["state"]
                if "shown" in result:
                    read["shown"] = result["shown"]
                block = result.get("working_set")
                if isinstance(block, dict):
                    read["working_set"] = working_set_summary(block)
            self.reads.append(read)
        return result


class SavedGraphAdapter(MindGraphNaturalAdapter):
    """The natural adapter on a saved graph: reads only, no ``/clear``, no ingestion."""

    def reset(self, namespace: str) -> None:
        self._namespace = namespace
        self._start_trial()

    def _submit(self, session_id: str, events: list) -> None:
        return None


@dataclass(frozen=True)
class ReplayArm:
    """One replay arm: the adapter settings it reads with and how the tested agent reads.

    ``executor`` holds the agent-side keys (:data:`ARM_EXECUTOR_KEYS`): ``condition``
    (``automatic-passive``, the default, or ``automatic-active``), ``read_budget_multiplier``,
    ``read_tools``, ``passive_query_window``, ``passive_query_cap`` and
    ``passive_query_merge``. Everything else in an arm is a
    ``NaturalSettings`` key.
    """

    name: str
    settings: Mapping[str, Any]
    executor: Mapping[str, Any] = field(default_factory=dict)


# A replay reads only. These are the cells that capture automatically and write nothing.
REPLAY_CONDITIONS = {
    "automatic-passive": COGNITIVE_V2_CONDITIONS["automatic-passive"],
    "automatic-active": DIAGNOSTIC_CONDITIONS["automatic-active"],
}
ARM_EXECUTOR_KEYS = frozenset(
    {"condition", "read_budget_multiplier", "read_tools", "prefetch_working_set",
     "prefetch_budget_fraction", "passive_query_window",
     "passive_query_cap", "passive_query_merge"}
)


def _check_arm_executor(executor: Mapping[str, Any], where: str) -> None:
    unknown = sorted(set(executor) - ARM_EXECUTOR_KEYS)
    if unknown:
        raise ValueError(f"unknown agent keys in {where}: {unknown}")
    condition = executor.get("condition", "automatic-passive")
    if condition not in REPLAY_CONDITIONS:
        raise ValueError(
            f"{where}: condition must be one of {sorted(REPLAY_CONDITIONS)}, got {condition!r}"
        )
    multiplier = executor.get("read_budget_multiplier", 1)
    if isinstance(multiplier, bool) or not isinstance(multiplier, (int, float)) or multiplier <= 0:
        raise ValueError(f"{where}: read_budget_multiplier must be a positive number")
    window = executor.get("passive_query_window", 0)
    if isinstance(window, bool) or not isinstance(window, int) or window < 0:
        raise ValueError(f"{where}: passive_query_window must be a non-negative integer")
    if window and condition != "automatic-passive":
        raise ValueError(f"{where}: passive_query_window needs condition automatic-passive")
    cap = executor.get("passive_query_cap", 0)
    if isinstance(cap, bool) or not isinstance(cap, int) or cap < 0:
        raise ValueError(f"{where}: passive_query_cap must be a non-negative integer")
    merge = executor.get("passive_query_merge", False)
    if merge is not True and merge is not False:
        raise ValueError(f"{where}: passive_query_merge must be true or false")
    if merge and not window:
        raise ValueError(f"{where}: passive_query_merge needs a passive_query_window")
    if (cap or merge) and condition != "automatic-passive":
        raise ValueError(f"{where}: passive query settings need condition automatic-passive")
    tools = executor.get("read_tools")
    if tools is not None:
        if condition != "automatic-active":
            raise ValueError(f"{where}: read_tools needs condition automatic-active")
        if not isinstance(tools, list) or not tools or not all(isinstance(t, str) for t in tools):
            raise ValueError(f"{where}: read_tools must be a non-empty list of tool names")
    prefetch = executor.get("prefetch_working_set", False)
    if prefetch is not True and prefetch is not False:
        raise ValueError(f"{where}: prefetch_working_set must be true or false")
    if prefetch and condition != "automatic-active":
        raise ValueError(f"{where}: prefetch_working_set needs condition automatic-active")
    if "prefetch_budget_fraction" in executor:
        if condition != "automatic-active":
            raise ValueError(f"{where}: prefetch_budget_fraction needs condition automatic-active")
        frac = executor["prefetch_budget_fraction"]
        if isinstance(frac, bool) or not isinstance(frac, (int, float)) or not 0 < float(frac) <= 1:
            raise ValueError(f"{where}: prefetch_budget_fraction must be in (0, 1]")


ARM_PRESETS: dict[str, tuple[ReplayArm, ...]] = {
    "as-run": (ReplayArm("as-run", {}),),
    "rd1": (
        ReplayArm("omitted", {"chunk_limit": None}),
        ReplayArm("zero", {"chunk_limit": 0}),
        ReplayArm("five", {"chunk_limit": 5}),
    ),
}
# The bank4/bank5 live settings the RD1 replay used, except chunk_limit (the arm).
RD1_LIVE_SETTINGS = {"node_limit": 40, "graph_expansion_limit": 9, "article_limit": 0,
                     "evidence_max_tokens": 1200, "session_window": 4, "base_date": "2030-01-01"}
# Executor settings of the bank runs; used for a bare database that has no manifest.
DEFAULT_EXECUTOR = {"retrieval_k": 8, "retrieval_tokens": 1200, "scaffold_version": "canonical-v1",
                    "recursive_lifecycle_policy": "baseline",
                    "recursive_selection_policy": "adapter-default",
                    "observation_turns": "silent", "temperature": 0.0, "max_output_tokens": 1024}
_SETTING_NAMES = frozenset(item.name for item in fields(NaturalSettings))


def _check_settings(settings: Mapping[str, Any], where: str) -> None:
    unknown = sorted(set(settings) - _SETTING_NAMES)
    if unknown:
        raise ValueError(f"unknown NaturalSettings keys in {where}: {unknown}")


def parse_arm(text: str) -> ReplayArm:
    """``NAME=JSON-object``, for example ``ten={"chunk_limit": 10}``.

    Agent keys ride in the same object: ``agent={"condition": "automatic-active"}``.
    """
    name, sep, raw = text.partition("=")
    if not sep or not name.strip():
        raise ValueError(f"an arm is NAME=JSON-object, got {text!r}")
    data = json.loads(raw)
    if not isinstance(data, dict):
        raise TypeError(f"arm {name!r}: settings must be a JSON object")
    executor = {key: data[key] for key in data if key in ARM_EXECUTOR_KEYS}
    settings = {key: data[key] for key in data if key not in ARM_EXECUTOR_KEYS}
    _check_settings(settings, f"arm {name!r}")
    _check_arm_executor(executor, f"arm {name!r}")
    return ReplayArm(name.strip(), settings, executor)


def build_settings(*layers: Mapping[str, Any] | None) -> NaturalSettings:
    merged: dict[str, Any] = {}
    for layer in layers:
        if layer:
            merged.update(layer)
    _check_settings(merged, "replay settings")
    if merged.get("layers") is not None:
        merged["layers"] = tuple(merged["layers"])
    return NaturalSettings(**merged)


def transcript_windows(text: str) -> int:
    return sum(1 for line in text.split("\n") if line.startswith("[transcript "))


def replay_trials(
    *,
    scenario: Any,
    base_url: str,
    provider: Any,
    executor: Mapping[str, Any],
    base_settings: Mapping[str, Any],
    arms: Sequence[ReplayArm],
    trials: int,
    trace: EventLog,
    transport_factory: Callable[[str], Any] = lambda url: HTTPJSONTransport(url, timeout=120),
    scoring_version: str = SCORING_VERSION,
) -> dict[str, Any]:
    """Score ``trials`` agent trials per arm on the graph at ``base_url``; arms rotate per trial."""
    if trials < 1:
        raise ValueError("trials must be at least 1")
    names = [arm.name for arm in arms]
    if len(set(names)) != len(names) or not names:
        raise ValueError(f"arm names must be distinct and non-empty: {names}")
    # A tool name the adapter does not offer must fail here, not after earlier arms have
    # already paid for their trials.
    for arm in arms:
        _check_arm_executor(arm.executor, f"arm {arm.name!r}")
        probe = SavedGraphAdapter(
            base_url,
            dedicated=True,
            settings=build_settings(base_settings, arm.settings),
            transport=transport_factory(base_url),
        )
        offered = {MEMORY_SEARCH}
        if isinstance(probe, NativeReadTools):
            offered |= {spec["function"]["name"] for spec in probe.read_tools()}
        unknown = sorted(set(arm.executor.get("read_tools") or ()) - offered)
        if unknown:
            raise ValueError(f"arm {arm.name!r}: read tools not offered by this adapter: {unknown}")
    results: dict[str, dict[str, Any]] = {arm.name: {"trials": [], "reads": []} for arm in arms}
    order = list(arms)
    for trial_index in range(trials):
        offset = trial_index % len(order)
        for arm in order[offset:] + order[:offset]:
            transport = RecordingTransport(transport_factory(base_url))
            settings = build_settings(base_settings, arm.settings)
            adapter = SavedGraphAdapter(base_url, dedicated=True, settings=settings,
                                        transport=transport)
            _check_arm_executor(arm.executor, f"arm {arm.name!r}")
            condition = REPLAY_CONDITIONS[arm.executor.get("condition", "automatic-passive")]
            read_tools = arm.executor.get("read_tools")
            trial = CognitiveAgentTrialExecutor(
                provider,
                condition,
                trace,
                adapter=adapter,
                retrieval_k=int(executor["retrieval_k"]),
                retrieval_tokens=int(executor["retrieval_tokens"]),
                transcript_tokens=int(executor["retrieval_tokens"]),
                temperature=float(executor.get("temperature", 0)),
                max_output_tokens=int(executor.get("max_output_tokens", 1024)),
                scaffold_version=executor["scaffold_version"],
                recursive_lifecycle_policy=executor["recursive_lifecycle_policy"],
                recursive_selection_policy=executor["recursive_selection_policy"],
                observation_turns=executor["observation_turns"],
                read_budget_multiplier=float(arm.executor.get("read_budget_multiplier", 1.0)),
                read_tools=set(read_tools) if read_tools is not None else None,
                prefetch_working_set=bool(arm.executor.get("prefetch_working_set", False)),
                prefetch_budget_fraction=float(arm.executor.get("prefetch_budget_fraction", 0.5)),
                passive_query_window=int(arm.executor.get("passive_query_window", 0)),
                passive_query_cap=int(arm.executor.get("passive_query_cap", 0)),
                passive_query_merge=bool(arm.executor.get("passive_query_merge", False)),
            ).run(scenario)
            evaluation = evaluate_outcome_v2(trial, scenario, scoring_version=scoring_version)
            results[arm.name]["trials"].append({
                "trial": trial_index,
                "answer_accuracy": evaluation["metrics"]["answer_accuracy"],
                "scoring_version": evaluation.get("scoring_version"),
                "metrics": evaluation["metrics"],
                "answers": trial.get("answers"),
                "checkpoints": {
                    checkpoint: {
                        "budget_tokens": retrieval["budget_tokens"],
                        "context_tokens": retrieval["context_tokens"],
                        "transcript_windows": transcript_windows(retrieval["context"]),
                        "context": retrieval["context"],
                        # Present on an automatic-active arm only.
                        **{
                            key: retrieval[key]
                            for key in ("tools", "moves", "model_calls", "forced_answer",
                                        "budget_exhausted")
                            if key in retrieval
                        },
                    }
                    for checkpoint, retrieval in (trial.get("retrievals") or {}).items()
                },
                "agent_metrics": trial.get("metrics"),
                "condition": condition.condition_id,
                "arm_executor": dict(arm.executor),
                "settings": settings.to_manifest(),
            })
            results[arm.name]["reads"].extend(transport.reads)
    return results


def latency_pass(
    *,
    base_url: str,
    arms_result: dict[str, Any],
    repeats: int,
    transport_factory: Callable[[str], Any] = lambda url: HTTPJSONTransport(url, timeout=120),
) -> list[dict[str, Any]]:
    """Send every distinct scored read again ``repeats`` times with ``explain: true``."""
    transport = transport_factory(base_url)
    distinct: dict[str, dict[str, Any]] = {}
    for arm, data in arms_result.items():
        for read in data["reads"]:
            if read.get("path", "/retrieve/context") != "/retrieve/context":
                continue
            key = json.dumps(read["body"], sort_keys=True)
            entry = distinct.setdefault(key, {"arm": arm, "body": read["body"],
                                              "scored_texts": set(), "scored_wall_ms": []})
            entry["scored_texts"].add(read["context_text"])
            entry["scored_wall_ms"].append(read["wall_ms"])
    rows = [{"arm": entry["arm"], "body": entry["body"], "scored_wall_ms": entry["scored_wall_ms"],
             "scored_text_variants": len(entry["scored_texts"]), "repeats": [],
             "_texts": entry["scored_texts"]} for entry in distinct.values()]
    for _ in range(repeats):
        for row in rows:
            started = time.perf_counter()
            result = transport.request("POST", "/retrieve/context", {**row["body"], "explain": True})
            wall_ms = (time.perf_counter() - started) * 1000
            text = (result or {}).get("context_text") or ""
            row["repeats"].append({
                "wall_ms": wall_ms,
                "phase_latencies_ms": result.get("phase_latencies_ms"),
                "source_default": result.get("source_default"),
                "chunks_returned": len(result.get("chunks") or []),
                "transcript_windows": transcript_windows(text),
                "rendered_tokens": count_tokens(text),
                "truncated": result.get("truncated"),
                "text_equals_scored": text in row["_texts"],
            })
    for row in rows:
        del row["_texts"]
    return rows


def clone_database(source: Path, destination: Path) -> str:
    """Copy a database for a replay server. On macOS an APFS clone costs no disk."""
    destination.parent.mkdir(parents=True, exist_ok=True)
    if platform.system() == "Darwin":
        done = subprocess.run(["cp", "-c", "-R", str(source), str(destination)],
                              capture_output=True, check=False)
        if done.returncode == 0:
            return "apfs-clone"
        shutil.rmtree(destination, ignore_errors=True)
    shutil.copytree(source, destination)
    return "copy"


def is_loopback_url(url: str) -> bool:
    """True when ``url``'s host is localhost or a loopback IP address."""
    host = urllib.parse.urlsplit(str(url)).hostname
    if host is None:
        return False
    if host == "localhost":
        return True
    try:
        return ipaddress.ip_address(host).is_loopback
    except ValueError:
        return False


def replay_saved_graph(
    *,
    artifact: SavedGraph | None,
    db_path: Path | None,
    scenario: Any,
    provider: Any,
    provider_name: str,
    cost_report: Callable[[], dict[str, Any] | None],
    arms: Sequence[ReplayArm],
    trials: int,
    latency_repeats: int,
    output: Path,
    created_at: str,
    work_root: Path,
    server_binary: Path | None = None,
    base_url: str | None = None,
    server_env: Mapping[str, str] | None = None,
    extra_server_env: Mapping[str, str] | None = None,
    keep_work_dir: bool = False,
    settings_override: Mapping[str, Any] | None = None,
    model: str = "deterministic-v1",
    server_factory: Callable[..., Any] = LocalMindGraphServer,
    transport_factory: Callable[[str], Any] = lambda url: HTTPJSONTransport(url, timeout=120),
    clone: Callable[[Path, Path], str] = clone_database,
    scoring_version: str | None = None,
) -> dict[str, Any]:
    """Replay a saved graph and score each arm's trials.

    ``scoring_version`` defaults to the one the graph's run was scored under (the manifest's
    ``run.scoring_version``), else the default, so replay arms are comparable with the rows of
    the run the graph came from. The document records both.
    """
    if (server_binary is None) == (base_url is None):
        raise ValueError("give exactly one of server_binary and base_url")
    if (artifact is None) == (db_path is None):
        raise ValueError("give exactly one of artifact and db_path")
    if artifact is not None:
        expected = artifact.manifest["world"].get("scenario_public_hash")
        actual = scenario.public_hash()
        if expected != actual:
            raise ValueError(
                f"the scenario is not the saved graph's world: manifest {expected}, scenario {actual}"
            )
        executor = {**DEFAULT_EXECUTOR, **(artifact.manifest.get("executor") or {})}
        saved_settings = dict((artifact.manifest.get("adapter") or {}).get("settings") or {})
        source_db = artifact.db_path
    else:
        executor = dict(DEFAULT_EXECUTOR)
        saved_settings = {**NaturalSettings().to_manifest(), **RD1_LIVE_SETTINGS}
        source_db = Path(db_path)  # type: ignore[arg-type]
    # A saved run that records no version predates natural-v2: it was scored under natural-v1.
    captured_version = (
        (artifact.manifest.get("run") or {}).get("scoring_version") or UNVERSIONED_SCORING_VERSION
        if artifact
        else None
    )
    scoring_version = scoring_version or captured_version or SCORING_VERSION
    if scoring_version not in SCORING_VERSIONS:
        raise ValueError(f"unknown scoring version {scoring_version!r}")
    if base_url is not None and not is_loopback_url(base_url):
        raise ValueError(f"--base-url must be a loopback address, not {base_url!r}")
    base_settings = {**saved_settings, **(settings_override or {})}
    _check_settings(base_settings, "replay settings")
    for arm in arms:
        _check_settings(arm.settings, f"arm {arm.name!r}")
        _check_arm_executor(arm.executor, f"arm {arm.name!r}")

    verified_before: bool | None = None
    unchanged_after: bool | None = None
    server_record: dict[str, Any] = {
        "build_sha": (artifact.manifest.get("server") or {}).get("build_sha") if artifact else None,
        "binary_sha256": None,
        "env": safe_env(dict(os.environ if server_env is None else server_env)
                        | dict(extra_server_env or {})),
    }
    if base_url is not None:
        server_record["env_source"] = RUNNER_ENV_SOURCE
    output = Path(output)
    output.parent.mkdir(parents=True, exist_ok=True)
    trace = EventLog(output.with_suffix(".trace.jsonl"))
    started = time.time()
    work_dir: Path | None = None
    server = None
    try:
        if server_binary is not None:
            if artifact is not None:
                check = verify_saved_graph(artifact)
                if not check["passed"]:
                    raise ValueError(
                        f"saved graph {artifact.artifact_id} does not match its manifest; "
                        f"changed files: {check['changed_files']}"
                    )
                verified_before = True
            work_dir = Path(work_root) / uuid.uuid4().hex
            clone(source_db, work_dir / "db")
            server = server_factory(server_binary, work_dir / "db", env=server_env,
                                    extra_env=extra_server_env,
                                    log_path=work_dir / "server.log")
            url = server.start()
            server_record["binary_sha256"] = getattr(server, "binary_sha256", None)
        else:
            url = str(base_url)
        arms_result = replay_trials(
            scenario=scenario, base_url=url, provider=provider, executor=executor,
            base_settings=base_settings, arms=arms, trials=trials, trace=trace,
            transport_factory=transport_factory, scoring_version=scoring_version,
        )
        reads = latency_pass(base_url=url, arms_result=arms_result, repeats=latency_repeats,
                             transport_factory=transport_factory)
    finally:
        if server is not None:
            server.stop()
        if work_dir is not None and not keep_work_dir:
            shutil.rmtree(work_dir, ignore_errors=True)
    if artifact is not None and server_binary is not None:
        unchanged_after = bool(verify_saved_graph(artifact)["passed"])
    for data in arms_result.values():
        for read in data["reads"]:
            read.pop("context_text", None)
    arm_means = {
        name: round(sum(t["answer_accuracy"] for t in data["trials"]) / len(data["trials"]), 4)
        for name, data in arms_result.items()
    }
    scoring_versions = sorted({str(t.get("scoring_version")) for data in arms_result.values()
                               for t in data["trials"]})
    document = {
        "schema": "cogmembench-graph-replay-v1",
        "created_at": created_at,
        "world": scenario.public.scenario_id,
        "scenario_public_hash": scenario.public_hash(),
        "scoring_version": scoring_versions[0] if len(scoring_versions) == 1 else scoring_versions,
        "captured_scoring_version": captured_version,
        "model": model,
        "provider_model_id": getattr(provider, "model_id", None),
        "provider": provider_name,
        "base_url": url,
        "executor": executor,
        "base_settings": base_settings,
        "trials_per_arm": trials,
        "latency_repeats": latency_repeats,
        "arms": arms_result,
        "arm_means": arm_means,
        "latency_reads": reads,
        "agent_cost": cost_report(),
        "elapsed_seconds": time.time() - started,
        "manifest": artifact.manifest if artifact is not None else None,
        "saved_graph": {
            "artifact_id": artifact.artifact_id if artifact is not None else None,
            "db_sha256": artifact.manifest["database"]["sha256"] if artifact is not None else None,
            "db_path": str(source_db),
            "verified_before": verified_before,
            "unchanged_after": unchanged_after,
            # With --base-url nothing ties the attached server to this artifact: the artifact id
            # and db_sha256 above name what was asked for, not what the server read.
            "served_graph_verified": server_binary is not None and artifact is not None,
            "work_dir_kept": str(work_dir) if (work_dir is not None and keep_work_dir) else None,
        },
        "server": server_record,
    }
    output.write_text(json.dumps(document, indent=1, sort_keys=True, default=str) + "\n")
    return document
