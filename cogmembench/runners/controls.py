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

from ..config import ROOT, load_config
from ..evaluators.outcome_v2 import SCORING_VERSION
from ..scenarios.history import observed_tokens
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
from .cognitive_v2 import CognitiveV2Runner, call_headroom_usd

CONTROL_ARMS = ("stateless", "bm25-content", "dense-content", "transcript-full")
MATCHED_TRANSCRIPT_ARM = "transcript"
BUNDLE_KIND = "cogmembench-standard-controls"
BUNDLE_SCHEMA_VERSION = 1
# Assumed prompt tokens around the read context of one agent call (the budget sweep's too).
PROMPT_OVERHEAD_TOKENS = 500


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
    # Prompt tokens around the read context, for each run's guard headroom.
    prompt_overhead_tokens: int = PROMPT_OVERHEAD_TOKENS
    # Agent answers per read (``CognitiveV2Runner.agent_trials``).
    agent_trials: int = 1


class ControlsRefused(RuntimeError):
    """A paid controls bundle was refused before anything ran."""


def largest_request_tokens(
    worlds: list[Any],
    conditions: list[str] | tuple[str, ...],
    read_tokens: int,
    prompt_overhead_tokens: int = PROMPT_OVERHEAD_TOKENS,
) -> int:
    """Input tokens of the largest request a runner run sends: ``o`` plus its read context.

    The context is ``min(B, H)`` for a read condition (``B`` the read budget, ``H`` the longest
    observed history), ``H`` for ``transcript-full`` and nothing for ``stateless``.
    """
    longest = max((observed_tokens(world) for world in worlds), default=0)
    context = 0
    for condition in conditions:
        if condition == "stateless":
            continue
        read = longest if condition == "transcript-full" else min(int(read_tokens), longest)
        context = max(context, read)
    return int(prompt_overhead_tokens) + context


def run_headroom_usd(
    worlds: list[Any],
    conditions: list[str] | tuple[str, ...],
    read_tokens: int,
    *,
    model: str,
    model_config: str = "models.yaml",
    prompt_overhead_tokens: int = PROMPT_OVERHEAD_TOKENS,
) -> float:
    """The guard headroom of one runner run: one conservative call at its largest request.

    Priced as the runtime guard prices it (``cognitive_v2.call_headroom_usd``, the model's
    catalog prices from ``model_config``, safety 2). 0 for a free or unpriced model, which
    runs without a guard.
    """
    config = load_config(model_config).get(model) or {}
    return call_headroom_usd(
        largest_request_tokens(worlds, conditions, read_tokens, prompt_overhead_tokens),
        input_cost_per_million=float(config.get("input_cost_per_million") or 0),
        output_cost_per_million=float(config.get("output_cost_per_million") or 0),
    )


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

    ``headroom_usd`` is not expected spend: it is one conservative guard call per run
    (:func:`run_headroom_usd`), which the cap must cover on top of ``usd`` so that no run's
    guard refuses its last calls.
    """
    agent = [
        estimate_agent_calls(
            worlds,
            conditions,
            spec.model,
            rates,
            agent_trials=spec.agent_trials,
            observation_turns=spec.observation_turns,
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
    headroom = {
        adapter: run_headroom_usd(
            worlds,
            conditions,
            spec.retrieval_tokens,
            model=spec.model,
            model_config=spec.model_config,
            prompt_overhead_tokens=spec.prompt_overhead_tokens,
        )
        for adapter, conditions in plan
    }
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
        "headroom_usd": sum(headroom.values()),
        "headroom_usd_by_adapter": headroom,
        "fidelity": worst_fidelity(fidelities),
    }


def required_controls_cap(estimate: Mapping[str, Any]) -> float:
    """The smallest ``--max-inference-cost-usd``: the estimate plus every run's guard headroom."""
    return float(estimate["usd"]) + float(estimate.get("headroom_usd") or 0.0)


def check_controls_estimate(estimate: Mapping[str, Any], cap_usd: float | None) -> None:
    """Refuse unless ``--max-inference-cost-usd`` covers the estimate plus the guard headroom.

    With ``unknown`` fidelity the estimate's ``usd`` counts only what is priced; the cap must
    still cover that part. The headroom is one conservative call per run
    (``headroom_usd``); without it a run whose share is its estimate refuses its last calls.
    """
    if estimate["fidelity"] == "free":
        return
    required = required_controls_cap(estimate)
    headroom = float(estimate.get("headroom_usd") or 0.0)
    plus = f" plus ${headroom:.4f} guard headroom" if headroom else ""
    if cap_usd is None:
        raise ControlsRefused(
            f"Nothing was run. Estimated cost ${estimate['usd']:.4f} "
            f"({estimate['fidelity']}){plus}; pass --max-inference-cost-usd of at least "
            f"{cents_up(required):.2f}."
        )
    if cap_usd < required:
        priced = " (its priced part)" if estimate["fidelity"] == "unknown" else ""
        raise ControlsRefused(
            f"Nothing was run. --max-inference-cost-usd {cap_usd:.2f} is below the estimate"
            f"{priced} ${estimate['usd']:.4f}{plus}; pass at least {cents_up(required):.2f}."
        )


def cap_shares(
    cap_usd: float | None,
    estimate: Mapping[str, Any] | None,
    adapters: list[str],
) -> dict[str, float | None]:
    """Each runner run's share of ``--max-inference-cost-usd``; the shares sum to the cap.

    The cap is the total exposure of the bundle, not a per-run cap. The estimated dense
    embedding spend is reserved first (the runtime guard wraps only the agent provider), then
    each run's guard headroom (one conservative call, ``headroom_usd_by_adapter``) goes to that
    run. The rest is split in proportion to each run's estimated agent spend, or evenly without
    an estimate. A cap that covers the estimate plus the headroom gives each run at least its
    own estimate plus its headroom, so its guard never refuses a call the estimate expects.
    """
    if cap_usd is None:
        return {adapter: None for adapter in adapters}
    headroom = {
        adapter: float(((estimate or {}).get("headroom_usd_by_adapter") or {}).get(adapter, 0.0))
        for adapter in adapters
    }
    agent_cap = (
        cap_usd - (float(estimate["embedding_usd"]) if estimate else 0.0) - sum(headroom.values())
    )
    if agent_cap <= 0:
        raise ControlsRefused(
            f"Nothing was run. --max-inference-cost-usd {cap_usd:.2f} leaves nothing for the "
            "agent after the estimated embedding spend and the guard headroom."
        )
    weights = dict((estimate or {}).get("agent_usd_by_adapter") or {})
    total = sum(float(weights.get(adapter, 0.0)) for adapter in adapters)
    if total <= 0:
        return {adapter: agent_cap / len(adapters) + headroom[adapter] for adapter in adapters}
    shares = {adapter: agent_cap * float(weights.get(adapter, 0.0)) / total for adapter in adapters}
    # A run with no estimated agent spend still needs a positive cap for its guard.
    floor = agent_cap * 1e-6
    return {adapter: max(share, floor) + headroom[adapter] for adapter, share in shares.items()}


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
        **({"agent_trials": spec.agent_trials} if spec.agent_trials > 1 else {}),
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
        print(
            f"Guard headroom: ${estimate['headroom_usd']:.4f} (one conservative call per run, "
            "not expected spend); the cap must cover the estimate plus it: "
            f"${required_controls_cap(estimate):.4f}.",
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
