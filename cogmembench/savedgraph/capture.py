"""The runner hook that keeps each MindGraph world's graph after its trial.

Attached mode: the runner does not own the server, so the graph is copied while the server is
idle. The executor's ``usage_report()`` has already waited for every extraction job the adapter
submitted. The hook then checks ``GET /jobs`` and copies the database only if no file changes
between the hashes taken before and after the copy. Such a copy is crash-consistent (RocksDB
replays its write-ahead log on open); the manifest says ``idle-copy-verified``. For a stopped
server's database, use ``saved-graphs import``.

The hook runs after the trial and before the next trial's ``reset`` clears the graph. It never
raises: a failed save is recorded on the row and in the run manifest, and the trial stays valid.
"""

from __future__ import annotations

import os
import time
from collections.abc import Callable, Mapping
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from ..substrate.mindgraph_natural import TERMINAL_JOB_STATES
from .store import DEFAULT_MIN_FREE_BYTES, RUNNER_ENV_SOURCE, safe_env, save_graph

NATURAL_ADAPTER = "mindgraph-natural"
SAVED_CONDITION = "automatic-passive"
DB_PATH_ENV = "COGMEMBENCH_MINDGRAPH_DB_PATH"


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def artifact_id_for(run_id: str, trial_id: str, extraction_index: Any = None) -> str:
    suffix = f"--x{int(extraction_index)}" if extraction_index is not None else ""
    return f"{run_id}--{trial_id}{suffix}"


def _job_list(response: Any) -> list[dict[str, Any]] | None:
    if isinstance(response, list):
        return [row for row in response if isinstance(row, dict)]
    if isinstance(response, dict) and isinstance(response.get("jobs"), list):
        return [row for row in response["jobs"] if isinstance(row, dict)]
    return None


class GraphSaver:
    def __init__(
        self,
        *,
        root: Path,
        db_path: Path,
        server_build_sha: str | None,
        binary_sha256: str | None,
        min_free_bytes: int = DEFAULT_MIN_FREE_BYTES,
        attempts: int = 3,
        settle_seconds: float = 2.0,
        jobs_wait_seconds: float = 60.0,
        jobs_poll_seconds: float = 2.0,
        clock: Callable[[], str] = _utc_now,
        sleep: Callable[[float], None] = time.sleep,
        monotonic: Callable[[], float] = time.monotonic,
        env: Mapping[str, str] | None = None,
        save: Callable[..., Any] = save_graph,
    ) -> None:
        self.root = Path(root)
        self.db_path = Path(db_path)
        self.server_build_sha = server_build_sha
        self.binary_sha256 = binary_sha256
        self.min_free_bytes = min_free_bytes
        self.attempts = attempts
        self.settle_seconds = settle_seconds
        self.jobs_wait_seconds = jobs_wait_seconds
        self.jobs_poll_seconds = jobs_poll_seconds
        self._clock = clock
        self._sleep = sleep
        self._monotonic = monotonic
        self._env = dict(os.environ if env is None else env)
        self._save = save
        self.saved: list[str] = []
        self.failed: list[dict[str, str]] = []

    def _jobs_check(self, http: Any) -> str:
        deadline = self._monotonic() + self.jobs_wait_seconds
        while True:
            try:
                jobs = _job_list(http.request("GET", "/jobs"))
            except Exception:  # noqa: BLE001 - the copy check still decides
                return "unavailable"
            if jobs is None:
                return "unavailable"
            running = [job for job in jobs if str(job.get("status") or "") not in TERMINAL_JOB_STATES]
            if not running:
                return "no-running-jobs"
            if self._monotonic() >= deadline:
                return "running-jobs-at-save"
            self._sleep(self.jobs_poll_seconds)

    @staticmethod
    def _stats(http: Any) -> Any:
        try:
            return http.request("GET", "/stats")
        except Exception:  # noqa: BLE001 - best effort
            return None

    def after_trial(
        self,
        *,
        runner: Any,
        scenario: Any,
        condition_id: str,
        trial_id: str,
        adapter: Any,
        trial: dict[str, Any],
        evaluation: dict[str, Any],
    ) -> dict[str, Any] | None:
        if getattr(runner, "adapter_name", None) != NATURAL_ADAPTER:
            return None
        if condition_id != SAVED_CONDITION or adapter is None:
            return None
        try:
            http = getattr(adapter, "http", None)
            if http is None:
                raise RuntimeError("the adapter exposes no HTTP transport")
            jobs_check = self._jobs_check(http)
            stats = self._stats(http)
            usage = trial.get("usage") if isinstance(trial.get("usage"), dict) else {}
            usage_metadata = usage.get("metadata") if isinstance(usage.get("metadata"), dict) else {}
            settings = getattr(adapter, "settings", None)
            artifact_id = artifact_id_for(runner.run_id, trial_id, trial.get("extraction_index"))
            public = scenario.public
            saved = self._save(
                self.db_path,
                root=self.root,
                artifact_id=artifact_id,
                world={
                    "scenario_id": public.scenario_id,
                    "scenario_public_hash": scenario.public_hash(),
                    "family": public.family,
                    "difficulty_tier": trial.get("difficulty_tier"),
                    "variant": public.variant,
                },
                run={
                    "run_id": runner.run_id,
                    "trial_id": trial_id,
                    "condition": condition_id,
                    "repetition": getattr(runner, "base_seed", None),
                    "extraction_index": trial.get("extraction_index"),
                    "model": getattr(runner, "model", None),
                    "operating_mode": getattr(runner, "operating_mode", None),
                    "scoring_version": evaluation.get("scoring_version"),
                    "answer_accuracy": (evaluation.get("metrics") or {}).get("answer_accuracy"),
                },
                executor={
                    "retrieval_k": runner.retrieval_k,
                    "retrieval_tokens": runner.retrieval_tokens,
                    "scaffold_version": runner.scaffold_version,
                    "recursive_lifecycle_policy": runner.recursive_lifecycle_policy,
                    "recursive_selection_policy": runner.recursive_selection_policy,
                    "observation_turns": runner.observation_turns,
                    "temperature": float(runner.model_config.get("temperature", 0)),
                    "max_output_tokens": int(runner.model_config.get("max_output_tokens", 1024)),
                },
                adapter={
                    "name": getattr(adapter, "adapter_name", NATURAL_ADAPTER),
                    "version": getattr(adapter, "adapter_version", None),
                    "settings": settings.to_manifest() if settings is not None else None,
                },
                server={
                    "build_sha": self.server_build_sha,
                    "binary_sha256": self.binary_sha256,
                    "env": safe_env(self._env),
                    "env_source": RUNNER_ENV_SOURCE,
                    "stats_at_save": stats,
                },
                capture_mode="attached-copy",
                # The copy check proves no file changed while copying. "Idle" also needs /jobs to
                # have shown no running job; otherwise the graph's state is not known.
                consistency=(
                    "idle-copy-verified" if jobs_check == "no-running-jobs" else "unknown"
                ),
                created_at=self._clock(),
                extraction_usage=usage_metadata.get("extraction_by_model"),
                jobs_check=jobs_check,
                min_free_bytes=self.min_free_bytes,
                attempts=self.attempts,
                settle_seconds=self.settle_seconds,
                sleep=self._sleep,
            )
        except Exception as exc:  # noqa: BLE001 - a failed save never invalidates a trial
            error = f"{type(exc).__name__}: {exc}"
            self.failed.append({"trial_id": trial_id, "error": error})
            return {"error": error}
        self.saved.append(saved.artifact_id)
        return {
            "artifact_id": saved.artifact_id,
            "path": str(saved.path),
            "db_sha256": saved.manifest["database"]["sha256"],
            "size_bytes": saved.manifest["database"]["size_bytes"],
        }

    def finish(self) -> dict[str, Any]:
        return {
            "root": str(self.root),
            "mode": "attached-copy",
            "saved": list(self.saved),
            "failed": list(self.failed),
        }
