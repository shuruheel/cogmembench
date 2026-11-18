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
import sys
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, TextIO

from ..config import ROOT
from ..evaluators.outcome_v2 import SCORING_VERSION
from ..scenarios.schema import load_jsonl
from ..substrate.dense_content import (
    DENSE_CONTENT_DIMENSIONS,
    DENSE_CONTENT_MODEL,
    DENSE_CONTENT_PRICE_PER_MILLION,
    build_dense_content_adapter,
    is_scientific,
)
from ..telemetry.tokens import count_tokens
from ..validation.reader_qualification import DEFAULT_POLICY, DETERMINISTIC_MODEL
from .campaign_cost import cents_up, estimate_agent_calls, load_rates, worst_fidelity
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
    scoring_version: str = SCORING_VERSION
    reader_qualification: str = DEFAULT_POLICY
    reader_qualification_record: Path | None = None
    # The conditions of the bm25-content run; ``None`` keeps the standard plan. The budget
    # sweep runs ``("transcript", "automatic-passive")`` per budget and
    # ``("stateless", "transcript-full")`` once.
    keyword_conditions: tuple[str, ...] | None = None
    # The conditions of the dense-content run; ``None`` keeps ``automatic-passive`` and an empty
    # tuple skips the run (and its embedding spend).
    dense_conditions: tuple[str, ...] | None = None


class ControlsRefused(RuntimeError):
    """A paid controls bundle was refused before anything ran."""


def estimate_controls(
    worlds: list[Any],
    plan: tuple[tuple[str, list[str]], ...],
    spec: ControlsSpec,
    dense_embedding: Mapping[str, Any],
    rates: Mapping[str, Any],
) -> dict[str, Any]:
    """Agent calls (p3's ``estimate_agent_calls``) plus dense embedding tokens at the pinned price.

    Embedding tokens count the text of every event once, checkpoint questions included (the
    dense run embeds the session text and each question). ``fidelity`` is ``unknown`` when the
    model or the embedding model has no price; ``usd`` then counts only what is priced.
    """
    agent = [
        estimate_agent_calls(
            worlds, conditions, spec.model, rates, observation_turns=spec.observation_turns
        )
        for _, conditions in plan
    ]
    dense = any(adapter == "dense-content" for adapter, _ in plan)
    tokens = (
        sum(count_tokens(event.content) for world in worlds for event in world.public.events)
        if dense
        else 0
    )
    pinned = dense_embedding["model"] == DENSE_CONTENT_MODEL
    price = DENSE_CONTENT_PRICE_PER_MILLION if pinned else None
    embedding_usd = tokens * price / 1_000_000 if price is not None else 0.0
    fidelities = [item["fidelity"] for item in agent]
    if dense and dense_embedding["scientific_evidence"]:
        fidelities.append("measured" if price is not None else "unknown")
    return {
        "usd": sum(item["usd"] for item in agent) + embedding_usd,
        "agent_calls": sum(item["calls"] for item in agent),
        "agent_usd": sum(item["usd"] for item in agent),
        "agent_usd_by_adapter": {
            adapter: item["usd"] for (adapter, _), item in zip(plan, agent)
        },
        "embedding_tokens": tokens,
        "embedding_usd": embedding_usd,
        "fidelity": worst_fidelity(fidelities),
    }


def check_controls_estimate(estimate: Mapping[str, Any], cap_usd: float | None) -> None:
    """Refuse unless ``--max-inference-cost-usd`` covers the estimate.

    With ``unknown`` fidelity the estimate's ``usd`` counts only what is priced; the cap must
    still cover that part.
    """
    if estimate["fidelity"] == "free":
        return
    if cap_usd is None:
        raise ControlsRefused(
            f"Nothing was run. Estimated cost ${estimate['usd']:.4f} "
            f"({estimate['fidelity']}); pass --max-inference-cost-usd of at least "
            f"{cents_up(estimate['usd']):.2f}."
        )
    if cap_usd < estimate["usd"]:
        priced = " (its priced part)" if estimate["fidelity"] == "unknown" else ""
        raise ControlsRefused(
            f"Nothing was run. --max-inference-cost-usd {cap_usd:.2f} is below the estimate"
            f"{priced} ${estimate['usd']:.4f}; pass at least {cents_up(estimate['usd']):.2f}."
        )


def cap_shares(
    cap_usd: float | None,
    estimate: Mapping[str, Any] | None,
    adapters: list[str],
) -> dict[str, float | None]:
    """Each runner run's share of ``--max-inference-cost-usd``; the shares sum to the cap.

    The cap is the total exposure of the bundle, not a per-run cap. The estimated dense
    embedding spend is reserved first (the runtime guard wraps only the agent provider), and
    the rest is split in proportion to each run's estimated agent spend, or evenly without an
    estimate. A cap that covers the estimate gives each run at least its own estimate.
    """
    if cap_usd is None:
        return {adapter: None for adapter in adapters}
    agent_cap = cap_usd - (float(estimate["embedding_usd"]) if estimate else 0.0)
    if agent_cap <= 0:
        raise ControlsRefused(
            f"Nothing was run. --max-inference-cost-usd {cap_usd:.2f} leaves nothing for the "
            "agent after the estimated embedding spend."
        )
    weights = dict((estimate or {}).get("agent_usd_by_adapter") or {})
    total = sum(float(weights.get(adapter, 0.0)) for adapter in adapters)
    if total <= 0:
        return {adapter: agent_cap / len(adapters) for adapter in adapters}
    shares = {adapter: agent_cap * float(weights.get(adapter, 0.0)) / total for adapter in adapters}
    # A run with no estimated agent spend still needs a positive cap for its guard.
    floor = agent_cap * 1e-6
    return {adapter: max(share, floor) for adapter, share in shares.items()}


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
    rates: Mapping[str, Any] | None = None,
    stdout: TextIO | None = None,
) -> dict[str, Any]:
    """Run the four control arms on ``spec.scenarios`` and write the bundle manifest.

    With a model other than ``deterministic-v1`` the estimate is printed first, and
    :class:`ControlsRefused` is raised unless ``spec.max_inference_cost_usd`` covers it.
    """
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
        "scoring_version": spec.scoring_version,
        "reader_qualification": spec.reader_qualification,
        "reader_qualification_record": spec.reader_qualification_record,
    }
    keyword_conditions = ["stateless", "transcript-full", "automatic-passive"]
    if spec.include_matched_transcript:
        keyword_conditions.insert(1, MATCHED_TRANSCRIPT_ARM)
    if spec.keyword_conditions is not None:
        keyword_conditions = list(spec.keyword_conditions)
    dense_conditions = (
        ["automatic-passive"] if spec.dense_conditions is None else list(spec.dense_conditions)
    )
    plan = tuple(
        (adapter, conditions)
        for adapter, conditions in (
            ("bm25-content", keyword_conditions),
            ("dense-content", dense_conditions),
        )
        if conditions
    )
    estimate = None
    if spec.model != DETERMINISTIC_MODEL:
        rates = load_rates() if rates is None else rates
        estimate = estimate_controls(load_jsonl(scenarios), plan, spec, dense_embedding, rates)
        print(
            f"Estimate: ${estimate['usd']:.4f} ({estimate['fidelity']}): "
            f"{estimate['agent_calls']} agent calls ${estimate['agent_usd']:.4f}, "
            f"{estimate['embedding_tokens']} embedding tokens ${estimate['embedding_usd']:.4f}",
            file=stdout or sys.stdout,
        )
        check_controls_estimate(estimate, spec.max_inference_cost_usd)
    shares = cap_shares(spec.max_inference_cost_usd, estimate, [adapter for adapter, _ in plan])
    runs: dict[str, str] = {}
    manifests: dict[str, str] = {}
    invalid = 0
    for adapter, conditions in plan:
        run_id = f"{bundle_id}-{adapter}"
        runner = runner_factory(
            adapter=adapter,
            conditions=conditions,
            run_id=run_id,
            **{**common, "max_inference_cost_usd": shares[adapter]},
        )
        manifest = runner.run(scenarios)
        runs[adapter] = run_id
        manifests[adapter] = str(runner.manifest_path)
        invalid += int(manifest.get("invalid_trials", 0))

    arms = list(CONTROL_ARMS)
    if spec.include_matched_transcript:
        arms.append(MATCHED_TRANSCRIPT_ARM)
    if spec.keyword_conditions is not None or spec.dense_conditions is not None:
        arms = [
            adapter if condition == "automatic-passive" else condition
            for adapter, conditions in plan
            for condition in conditions
        ]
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
        "scoring_version": spec.scoring_version,
        "estimate": estimate,
    }
    path = bundle_path(results_root, bundle_id)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(document, indent=2, sort_keys=True) + "\n")
    return document
