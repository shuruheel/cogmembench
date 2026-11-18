"""The standard controls bundle: four control arms on the same worlds, in one command.

The arms are ``stateless`` (no memory), ``bm25-content`` (keyword search over the text of what
was said), ``dense-content`` (dense search over the same text) and ``transcript-full`` (the
whole transcript in the prompt). They take two runner runs on one scenario file:

1. ``<bundle_id>-bm25-content``: adapter ``bm25-content`` with the conditions ``stateless``,
   ``transcript-full`` and ``automatic-passive`` (plus ``transcript`` when asked).
2. ``<bundle_id>-dense-content``: adapter ``dense-content`` with ``automatic-passive``.

The dense adapter is built once before the first run, so a real-model run with no embedding
key fails before the tested agent is paid. The bundle manifest is written to
``results/raw/<bundle_id>.controls.json``. A deterministic-v1 bundle uses the hash embedder for
``dense-content``; the manifest says ``scientific_evidence: false`` and the comparison report
labels the arm as not evidence.
"""

from __future__ import annotations

import hashlib
import json
import os
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from ..config import ROOT
from ..substrate.dense_content import (
    DENSE_CONTENT_DIMENSIONS,
    DENSE_CONTENT_MODEL,
    build_dense_content_adapter,
    is_scientific,
)
from .cognitive_v2 import CognitiveV2Runner

CONTROL_ARMS = ("stateless", "bm25-content", "dense-content", "transcript-full")
MATCHED_TRANSCRIPT_ARM = "transcript"
BUNDLE_KIND = "cogmembench-standard-controls"
BUNDLE_SCHEMA_VERSION = 1


@dataclass(frozen=True)
class ControlsSpec:
    scenarios: Path
    model: str = "deterministic-v1"
    bundle_id: str | None = None
    seed: int = 42
    results_root: Path | None = None
    retrieval_k: int = 8
    retrieval_tokens: int = 1200
    operating_mode: str = "natural"
    observation_turns: str = "silent"
    scaffold: str = "canonical-v1"
    model_config: str = "models.yaml"
    provider_base_url: str | None = None
    max_inference_cost_usd: float | None = None
    include_matched_transcript: bool = False


def bundle_path(results_root: Path, bundle_id: str) -> Path:
    return results_root / "raw" / f"{bundle_id}.controls.json"


def _dense_embedding(model: str, env: Mapping[str, str]) -> dict[str, Any]:
    """Build the dense adapter once, before any spend, and describe its embedder."""
    adapter = build_dense_content_adapter(model, env)
    telemetry = adapter.embedding_provider.telemetry()
    embedding_model = telemetry.get("embedding_model", "unknown")
    dimensions = telemetry.get("embedding_dimensions")
    if dimensions is None and embedding_model == DENSE_CONTENT_MODEL:
        dimensions = DENSE_CONTENT_DIMENSIONS
    return {
        "provider": telemetry.get("embedding_provider", "openai"),
        "model": embedding_model,
        "dimensions": dimensions,
        "scientific_evidence": is_scientific(telemetry),
    }


def run_standard_controls(
    spec: ControlsSpec,
    *,
    runner_factory: Callable[..., Any] = CognitiveV2Runner,
    env: Mapping[str, str] | None = None,
) -> dict[str, Any]:
    """Run the four control arms on ``spec.scenarios`` and write the bundle manifest."""
    env = os.environ if env is None else env
    scenarios = Path(spec.scenarios)
    if not scenarios.is_file():
        raise FileNotFoundError(f"scenario file not found: {scenarios}")
    created_at = datetime.now(timezone.utc)
    bundle_id = spec.bundle_id or created_at.strftime("%Y%m%dT%H%M%SZ") + "-controls"
    results_root = Path(spec.results_root) if spec.results_root is not None else ROOT / "results"
    dense_embedding = _dense_embedding(spec.model, env)

    common = {
        "model": spec.model,
        "base_seed": spec.seed,
        "results_root": results_root,
        "provider_base_url": spec.provider_base_url,
        "retrieval_k": spec.retrieval_k,
        "retrieval_tokens": spec.retrieval_tokens,
        "operating_mode": spec.operating_mode,
        "scaffold_version": spec.scaffold,
        "observation_turns": spec.observation_turns,
        "max_inference_cost_usd": spec.max_inference_cost_usd,
        "model_config": spec.model_config,
    }
    keyword_conditions = ["stateless", "transcript-full", "automatic-passive"]
    if spec.include_matched_transcript:
        keyword_conditions.insert(1, MATCHED_TRANSCRIPT_ARM)
    plan = (
        ("bm25-content", keyword_conditions),
        ("dense-content", ["automatic-passive"]),
    )
    runs: dict[str, str] = {}
    manifests: dict[str, str] = {}
    invalid = 0
    for adapter, conditions in plan:
        run_id = f"{bundle_id}-{adapter}"
        runner = runner_factory(adapter=adapter, conditions=conditions, run_id=run_id, **common)
        manifest = runner.run(scenarios)
        runs[adapter] = run_id
        manifests[adapter] = str(runner.manifest_path)
        invalid += int(manifest.get("invalid_trials", 0))

    arms = list(CONTROL_ARMS)
    if spec.include_matched_transcript:
        arms.append(MATCHED_TRANSCRIPT_ARM)
    document = {
        "kind": BUNDLE_KIND,
        "schema_version": BUNDLE_SCHEMA_VERSION,
        "bundle_id": bundle_id,
        "created_at": created_at.isoformat(),
        "finished_at": datetime.now(timezone.utc).isoformat(),
        "scenario_file": str(scenarios),
        "scenario_sha256": hashlib.sha256(scenarios.read_bytes()).hexdigest(),
        "model": spec.model,
        "seed": spec.seed,
        "operating_mode": spec.operating_mode,
        "observation_turns": spec.observation_turns,
        "scaffold": spec.scaffold,
        "retrieval_k": spec.retrieval_k,
        "retrieval_tokens": spec.retrieval_tokens,
        "arms": arms,
        "runs": runs,
        "run_manifests": manifests,
        "dense_embedding": dense_embedding,
        "invalid_trials": invalid,
    }
    path = bundle_path(results_root, bundle_id)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(document, indent=2, sort_keys=True) + "\n")
    return document
