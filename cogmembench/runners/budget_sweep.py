"""Budget sweep: the controls and named systems at several read budgets on the same worlds.

Plan, for read budgets B (default 300, 600, 1,200 and 2,400 tokens):

- Per budget, bundle ``<sweep_id>-b<B>`` (``run_standard_controls`` with ``retrieval_tokens=B``):
  ``bm25-content``, ``dense-content`` and ``transcript`` (the transcript cut to B). Each named
  system runs at B as ``<sweep_id>-b<B>-<name>``.
- Once, bundle ``<sweep_id>-free``: ``stateless`` and ``transcript-full``. They ignore B.

The retrieval depth k grows with B under ``fill`` (k = 8 x B / 300: 8, 16, 32, 64) and stays at
8 under ``fixed``. ``transcript`` keeps whole messages, newest first, up to B tokens
(``CognitiveAgentTrialExecutor._bounded_prior``); ``transcript-full`` reads the whole history
and is a ceiling over budget, never the best control.

Guard (p3's campaign guard): a ``CampaignEstimate`` whose units are (arm, budget) cells is
printed first. A paid sweep exits 2 unless ``--acknowledge-estimate`` covers the estimate and
``--max-sweep-usd`` covers ``required_cap`` over the runner runs (blocks), the unit the
between-run check uses. The cap is split between runner runs in proportion to their estimates,
and ``must_stop_before`` is checked before each one. The estimate counts tokens: a read arm
sends about ``o + min(B, H)`` input tokens per call, ``transcript-full`` ``o + H``. Named
systems ingest the history once per world and per budget in today's runner, so they are
refused unless ``allow_reingestion``; a priced one runs under an extraction token cap derived
from its share (``campaign_cost.unit_limits``), and its agent cap is the agent part only.

Worlds must be efficiency worlds (``efficiency_history``) unless ``allow_plain_worlds``, and
no budget may pass their ``ratio_budget`` or leave the history under ``ratio x budget``.
"""

from __future__ import annotations

import hashlib
import json
import math
import os
import sys
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, TextIO

from ..config import ROOT, load_config
from ..evaluators.outcome_v2 import SCORING_VERSION
from ..reports.capture_cost import load_prices
from ..scenarios.history import observed_tokens
from ..scenarios.schema import Scenario, load_jsonl
from ..substrate.dense_content import DENSE_CONTENT_MODEL, DENSE_CONTENT_PRICE_PER_MILLION
from ..telemetry.tokens import count_tokens
from ..validation.efficiency import K_POLICIES, k_for_budget
from ..validation.reader_qualification import DEFAULT_POLICY, DETERMINISTIC_MODEL
from .campaign import (
    MINDGRAPH_SETTINGS_ENV,
    SUPERMEMORY_SETTINGS_ENV,
    USER_PREFIX_SETTINGS_ENVS,
    WorldRef,
    _canonical,
    _patched_env,
)
from .campaign_cost import (
    CampaignEstimate,
    CampaignRefused,
    UnitEstimate,
    check_acknowledgement,
    estimate_agent_calls,
    estimate_unit,
    extraction_fidelity,
    load_rates,
    must_stop_before,
    read_usage_ledger,
    render_estimate,
    required_cap,
    unit_limits,
    worst_fidelity,
)
from .cognitive_v2 import COGNITIVE_V2_ADAPTERS, CognitiveV2Runner
from .controls import ControlsSpec, _dense_embedding, run_standard_controls

SWEEP_KIND = "cogmembench-budget-sweep"
SWEEP_SCHEMA_VERSION = 1
DEFAULT_BUDGETS = (300, 600, 1200, 2400)
BUDGET_ARMS = ("bm25-content", "dense-content", "transcript")
FREE_ARMS = ("stateless", "transcript-full")
# Assumed until measured from committed rows: prompt tokens around the context, answer tokens.
PROMPT_OVERHEAD_TOKENS = 500
ANSWER_TOKENS = 150
TRUNCATION_RULE = (
    (
        "transcript: whole messages, newest first, counted with count_tokens; a message that "
        "would pass min(checkpoint budget, B) is skipped and older ones are still tried "
        "(CognitiveAgentTrialExecutor._bounded_prior, the window check-efficiency uses)."
    ),
    "transcript-full: the whole history; a ceiling over budget, never the best control.",
    "stateless and transcript-full run once; every other arm runs at each budget.",
)


def truncation_rule(worlds: list[Scenario], budgets: tuple[int, ...]) -> list[str]:
    """``TRUNCATION_RULE`` with the history-to-budget ratio these worlds and budgets give."""
    histories = [observed_tokens(world) for world in worlds]
    if not histories:
        return list(TRUNCATION_RULE)
    low = min(histories) / max(budgets)
    high = max(histories) / min(budgets)
    full = (
        f"transcript-full: the whole history, {low:.0f}x to {high:.0f}x the budget; a ceiling "
        "over budget, never the best control."
    )
    return [TRUNCATION_RULE[0], full, *TRUNCATION_RULE[2:]]


_SETTINGS_ENVS = {
    "mindgraph-natural": MINDGRAPH_SETTINGS_ENV,
    "supermemory-natural": SUPERMEMORY_SETTINGS_ENV,
    **USER_PREFIX_SETTINGS_ENVS,
}


@dataclass(frozen=True)
class SweepSystem:
    """A named system: an adapter and, for the natural adapters, its settings JSON."""

    name: str
    adapter: str
    settings: Mapping[str, Any] = field(default_factory=dict)

    @classmethod
    def parse(cls, text: str) -> SweepSystem:
        """``NAME=ADAPTER`` or ``NAME=ADAPTER:SETTINGS_JSON``."""
        name, sep, rest = text.partition("=")
        if not sep or not name.strip() or not rest.strip():
            raise ValueError(f"--system needs NAME=ADAPTER[:SETTINGS_JSON], got {text!r}")
        adapter, _, raw = rest.partition(":")
        settings = json.loads(raw) if raw.strip() else {}
        if not isinstance(settings, dict):
            raise TypeError(f"--system {name}: settings must be a JSON object")
        return cls(name.strip(), adapter.strip(), settings)

    def env(self) -> dict[str, str]:
        if not self.settings:
            return {}
        return {_SETTINGS_ENVS[self.adapter]: _canonical(dict(self.settings))}


@dataclass(frozen=True)
class SweepSpec:
    scenarios: Path
    sweep_id: str
    model: str = DETERMINISTIC_MODEL
    budgets: tuple[int, ...] = DEFAULT_BUDGETS
    k_policy: str = "fill"
    retrieval_k: int = 8
    systems: tuple[SweepSystem, ...] = ()
    max_sweep_usd: float | None = None
    acknowledge_estimate: float | None = None
    allow_reingestion: bool = False
    allow_plain_worlds: bool = False
    context_window_tokens: int | None = None
    usage_log: Path | None = None
    seed: int = 42
    results_root: Path | None = None
    operating_mode: str = "natural"
    observation_turns: str = "silent"
    scaffold: str = "canonical-v1"
    model_config: str = "models.yaml"
    provider_base_url: str | None = None
    prompt_overhead_tokens: int = PROMPT_OVERHEAD_TOKENS
    answer_tokens: int = ANSWER_TOKENS
    scoring_version: str = SCORING_VERSION
    reader_qualification: str = DEFAULT_POLICY
    reader_qualification_record: Path | None = None

    def __post_init__(self) -> None:
        if not self.budgets or any(int(b) <= 0 for b in self.budgets):
            raise ValueError("budgets must be positive integers")
        if len(set(self.budgets)) != len(self.budgets):
            raise ValueError("budgets must be distinct")
        if self.k_policy not in K_POLICIES:
            raise ValueError(f"k policy must be one of {K_POLICIES}")
        if self.retrieval_k <= 0:
            raise ValueError("retrieval_k must be positive")
        names = [system.name for system in self.systems]
        if len(set(names)) != len(names):
            raise ValueError("system names must be distinct")
        for system in self.systems:
            if system.name in (*BUDGET_ARMS, *FREE_ARMS):
                raise ValueError(f"system name {system.name!r} is a control arm")
            if not system.name.replace("-", "").replace("_", "").isalnum():
                raise ValueError(f"system name {system.name!r}: letters, digits, - and _ only")
            if system.adapter not in COGNITIVE_V2_ADAPTERS:
                raise ValueError(f"system {system.name}: unknown adapter {system.adapter}")
            if system.settings and system.adapter not in _SETTINGS_ENVS:
                raise ValueError(
                    f"system {system.name}: settings apply only to {sorted(_SETTINGS_ENVS)}"
                )


class SweepRefused(CampaignRefused):
    """The sweep may not start. Nothing was run. The CLI exits 2."""


def bundle_id(sweep_id: str, budget: int | None) -> str:
    return f"{sweep_id}-free" if budget is None else f"{sweep_id}-b{budget}"


def cell_id(arm: str, budget: int | None) -> str:
    return arm if budget is None else f"{arm}@{budget}"


def sweep_path(results_root: Path, sweep_id: str) -> Path:
    return results_root / "raw" / f"{sweep_id}.sweep.json"


@dataclass(frozen=True)
class Cell:
    """One (arm, budget) cell; ``budget`` is ``None`` for the budget-free arms."""

    arm: str
    budget: int | None
    k: int | None
    run: str  # the runner run, or block, the cell belongs to
    adapter: str
    condition: str
    system: SweepSystem | None = None

    @property
    def cell_id(self) -> str:
        return cell_id(self.arm, self.budget)


def plan_sweep(spec: SweepSpec) -> list[Cell]:
    """Budget cells in budget order (controls, then systems), then the budget-free arms."""
    cells: list[Cell] = []
    for budget in spec.budgets:
        k = k_for_budget(budget, spec.k_policy, spec.retrieval_k)
        block = bundle_id(spec.sweep_id, budget)
        cells += [
            Cell("bm25-content", budget, k, block, "bm25-content", "automatic-passive"),
            Cell("dense-content", budget, k, block, "dense-content", "automatic-passive"),
            Cell("transcript", budget, k, block, "bm25-content", "transcript"),
        ]
        cells += [
            Cell(
                system.name,
                budget,
                k,
                f"{block}-{system.name}",
                system.adapter,
                "automatic-passive",
                system,
            )
            for system in spec.systems
        ]
    block = bundle_id(spec.sweep_id, None)
    cells += [
        Cell("stateless", None, None, block, "bm25-content", "stateless"),
        Cell("transcript-full", None, None, block, "bm25-content", "transcript-full"),
    ]
    return cells


# ── estimate ─────────────────────────────────────────────────────────────────


def _model_prices(spec: SweepSpec, rates: Mapping[str, Any]) -> tuple[float, float, str]:
    """(input, output) USD per token and the fidelity: free, measured (list price) or unknown."""
    if spec.model in set(rates.get("free_models") or ()):
        return 0.0, 0.0, "free"
    config = load_config(spec.model_config).get(spec.model) or {}
    p_in = float(config.get("input_cost_per_million") or 0) / 1_000_000
    p_out = float(config.get("output_cost_per_million") or 0) / 1_000_000
    if p_in <= 0 or p_out <= 0:
        return 0.0, 0.0, "unknown"
    return p_in, p_out, "measured"


def _context_window(spec: SweepSpec) -> int | None:
    """The model's context window: ``--context-window-tokens``, else ``models.yaml``."""
    if spec.context_window_tokens:
        return int(spec.context_window_tokens)
    config = load_config(spec.model_config).get(spec.model) or {}
    value = config.get("context_window_tokens")
    return int(value) if value else None


def _world_ref(world: Scenario, path: Path) -> WorldRef:
    return WorldRef.from_scenario(world, path)


def _capture_price(adapter: str, prices: Mapping[str, Any]) -> tuple[float, str] | None:
    """USD per submitted token from a capture price per 1,000 tokens (Supermemory), if any."""
    price = ((prices.get("adapters") or {}).get(adapter)) or {}
    if price.get("kind") == "per_1k_submitted_tokens" and price.get("usd") is not None:
        fidelity = "lower_bound" if price.get("lower_bound") else "measured"
        return float(price["usd"]) / 1000, fidelity
    return None


def extraction_rate(
    adapter: str, rates: Mapping[str, Any], prices: Mapping[str, Any], path: Path = Path(".")
) -> tuple[Callable[[Scenario], float], float, str]:
    """USD to ingest one world's history with ``adapter``, the sentinel per run, the fidelity.

    A free adapter costs 0. A capture price per 1,000 submitted tokens (Supermemory) is used
    first, as a lower bound when the price file says so. Otherwise the campaign's estimate
    (``campaign_cost.estimate_unit``: sessions x the family rate, one preflight sentinel per
    run); an adapter with no rate is ``unknown``.
    """
    if adapter in set(rates.get("free_adapters") or ()):
        return (lambda _world: 0.0), 0.0, "free"
    capture = _capture_price(adapter, prices)
    if capture is not None:
        usd_per_token, fidelity = capture
        return (lambda world: observed_tokens(world) * usd_per_token), 0.0, fidelity
    unit_spec = _ExtractionSpec(adapter)
    fidelity = extraction_fidelity(unit_spec, rates)
    if fidelity not in ("measured", "lower_bound"):
        return (lambda _world: 0.0), 0.0, "unknown"
    sentinel = float(((rates.get("extraction") or {}).get(adapter) or {}).get("sentinel_usd", 0))

    def usd(world: Scenario) -> float:
        return estimate_unit(_world_ref(world, path), unit_spec, rates).extraction_usd

    return usd, sentinel, fidelity


@dataclass(frozen=True)
class _ExtractionSpec:
    """What ``campaign_cost`` reads from a campaign spec, for one extraction of a world."""

    adapter: str
    conditions: tuple[str, ...] = ("automatic-passive",)
    model: str = DETERMINISTIC_MODEL
    agent_trials: int = 1
    observation_turns: str = "silent"
    max_extraction_tokens: int | None = None
    max_inference_cost_usd: float | None = None


def _calls(world: Scenario, condition: str, spec: SweepSpec) -> int:
    counted = estimate_agent_calls(
        [world],
        [condition],
        spec.model,
        {"agent": {spec.model: {"usd_per_call": {"default": 1.0}}}},
        observation_turns=spec.observation_turns,
    )
    return int(counted["calls"])


def _context_tokens(cell: Cell, history: int) -> int:
    if cell.arm == "stateless":
        return 0
    if cell.arm == "transcript-full":
        return history
    return min(int(cell.budget or 0), history)


def estimate_sweep(
    spec: SweepSpec,
    worlds: list[Scenario],
    cells: list[Cell],
    *,
    dense_embedding: Mapping[str, Any],
    rates: Mapping[str, Any],
    prices: Mapping[str, Any],
) -> tuple[CampaignEstimate, dict[str, dict[str, Any]]]:
    """A ``CampaignEstimate`` with one unit per cell, and per-cell detail.

    Per world w with ``c_w`` agent calls and ``H_w`` observed history tokens, one call costs
    ``(o + context) x p_in + a x p_out``; context is ``min(B, H_w)`` for a read arm, ``H_w`` for
    ``transcript-full`` and 0 for ``stateless``. ``dense-content`` also embeds the text of
    every event (questions included) at each budget. A named system ingests each world once per
    budget (``extraction_rate``), plus one preflight sentinel per runner run.
    """
    p_in, p_out, agent_fidelity = _model_prices(spec, rates)
    o, a = spec.prompt_overhead_tokens, spec.answer_tokens
    pinned = dense_embedding.get("model") == DENSE_CONTENT_MODEL
    embed_price = DENSE_CONTENT_PRICE_PER_MILLION / 1_000_000 if pinned else None
    embed_tokens = sum(count_tokens(e.content) for world in worlds for e in world.public.events)
    histories = {id(world): observed_tokens(world) for world in worlds}
    units: dict[str, UnitEstimate] = {}
    detail: dict[str, dict[str, Any]] = {}
    by_family: dict[str, float] = {}
    for cell in cells:
        calls = agent_usd = 0.0
        family_usd: dict[str, float] = {}
        for world in worlds:
            n = _calls(world, cell.condition, spec)
            per_call = (o + _context_tokens(cell, histories[id(world)])) * p_in + a * p_out
            calls += n
            agent_usd += n * per_call
            family_usd[world.public.family] = family_usd.get(world.public.family, 0.0) + (
                n * per_call
            )
        fidelities = [agent_fidelity]
        extraction_usd = sentinel_usd = 0.0
        if cell.arm == "dense-content" and dense_embedding.get("scientific_evidence"):
            fidelities.append("measured" if embed_price is not None else "unknown")
            extraction_usd = embed_tokens * (embed_price or 0.0)
        if cell.system is not None:
            usd, sentinel_usd, fidelity = extraction_rate(
                cell.adapter, rates, prices, Path(spec.scenarios)
            )
            if cell.adapter == "dense-content" and not dense_embedding.get("scientific_evidence"):
                usd, sentinel_usd, fidelity = (lambda _world: 0.0), 0.0, "free"  # hash embedder
            fidelities.append(fidelity)
            for world in worlds:
                spent = usd(world)
                extraction_usd += spent
                family = world.public.family
                family_usd[family] = family_usd.get(family, 0.0) + spent
        if cell.arm == "dense-content":
            per_world = extraction_usd / len(worlds) if worlds else 0.0
            for world in worlds:
                family = world.public.family
                family_usd[family] = family_usd.get(family, 0.0) + per_world
        units[cell.cell_id] = UnitEstimate(
            extraction_usd=extraction_usd,
            agent_usd=agent_usd,
            sentinel_usd=sentinel_usd,
            fidelity=worst_fidelity(fidelities),
            sessions=(
                sum(_world_ref(world, Path(spec.scenarios)).sessions for world in worlds)
                if cell.system
                else 0
            ),
            extraction_runs=1 if cell.system else 0,
            agent_calls=int(calls),
        )
        if sentinel_usd and worlds:
            first = worlds[0].public.family
            by_family[first] = by_family.get(first, 0.0) + sentinel_usd
        for family, usd_value in family_usd.items():
            by_family[family] = by_family.get(family, 0.0) + usd_value
        detail[cell.cell_id] = {
            "arm": cell.arm,
            "budget": cell.budget,
            "k": cell.k,
            "run": cell.run,
            "agent_calls": int(calls),
            "agent_usd": agent_usd,
            "extraction_usd": extraction_usd,
            "sentinel_usd": sentinel_usd,
            "total_usd": units[cell.cell_id].total_usd,
            "fidelity": units[cell.cell_id].fidelity,
        }
    estimate = CampaignEstimate(
        units=units, worlds=len(worlds), extractions=1, agent_trials=1, by_family=by_family
    )
    return estimate, detail


def render_sweep_estimate(
    spec: SweepSpec,
    estimate: CampaignEstimate,
    detail: Mapping[str, Mapping[str, Any]],
    worlds: list[Scenario],
    cells: list[Cell] | None = None,
) -> str:
    """``render_estimate`` plus one line per cell and the re-ingestion multiplier."""
    cells = plan_sweep(spec) if cells is None else cells
    lines = [render_estimate(estimate, spec.max_sweep_usd).replace("units (", "cells (", 1)]
    lines.append(
        f"Assumed {spec.prompt_overhead_tokens} prompt and {spec.answer_tokens} answer tokens "
        "per call; history read in full only by transcript-full."
    )
    for cell, row in detail.items():
        lines.append(
            f"  {cell}: ${row['total_usd']:.4f} ({row['fidelity']}), {row['agent_calls']} calls"
            + (f", k {row['k']}" if row["k"] is not None else "")
        )
    if spec.systems:
        lines.append(
            f"Named systems ingest the history {len(spec.budgets)} x per world "
            f"({len(worlds)} worlds x {len(spec.budgets)} budgets = "
            f"{len(worlds) * len(spec.budgets)} ingestions per system) in today's runner."
        )
    lines.append(
        f"Required cap: ${required_cap(block_estimate(estimate, cells)):.2f} (--max-sweep-usd: "
        "the estimate plus 0.25 x the largest runner run)."
    )
    return "\n".join(lines)


def _derived_rates(
    spec: SweepSpec, estimate: CampaignEstimate, cells: list[Cell]
) -> dict[str, Any]:
    """Rates for ``run_standard_controls`` that reproduce this estimate for one block.

    Its own estimate then equals the block's cells, so the block's cap share covers it.
    """
    per_call: dict[str, float] = {}
    for cell in cells:
        unit = estimate.units[cell.cell_id]
        if unit.agent_calls and cell.condition not in per_call:
            per_call[cell.condition] = unit.agent_usd / unit.agent_calls
    per_call["default"] = max(per_call.values(), default=0.0)
    return {
        "schema_version": 1,
        "agent": {spec.model: {"usd_per_call": per_call}},
        "free_models": [DETERMINISTIC_MODEL],
    }


def _block_unit(estimate: CampaignEstimate, cells: list[Cell]) -> UnitEstimate:
    units = [estimate.units[cell.cell_id] for cell in cells]
    return UnitEstimate(
        extraction_usd=sum(u.extraction_usd for u in units),
        agent_usd=sum(u.agent_usd for u in units),
        sentinel_usd=sum(u.sentinel_usd for u in units),
        fidelity=worst_fidelity(u.fidelity for u in units),
        sessions=sum(u.sessions for u in units),
        extraction_runs=sum(u.extraction_runs for u in units),
        agent_calls=sum(u.agent_calls for u in units),
    )


def _blocks(cells: list[Cell]) -> dict[str, list[Cell]]:
    """Cells by runner run (block), in plan order."""
    blocks: dict[str, list[Cell]] = {}
    for cell in cells:
        blocks.setdefault(cell.run, []).append(cell)
    return blocks


def block_estimate(estimate: CampaignEstimate, cells: list[Cell]) -> CampaignEstimate:
    """The estimate with one unit per runner run: the unit ``must_stop_before`` checks.

    ``required_cap`` over it covers the 0.25 x margin on the largest run. Over cells it would
    cover only the largest cell, and the budget-free run (stateless plus transcript-full) is
    larger than any of its cells, so a sweep at that cap stopped before it.
    """
    return CampaignEstimate(
        units={block: _block_unit(estimate, rows) for block, rows in _blocks(cells).items()},
        worlds=estimate.worlds,
        extractions=estimate.extractions,
        agent_trials=estimate.agent_trials,
        by_family=estimate.by_family,
    )


def _measured_agent_spend(manifest_paths: list[str]) -> float | None:
    total = 0.0
    for path in manifest_paths:
        try:
            manifest = json.loads(Path(path).read_text())
        except (OSError, ValueError):
            return None
        spent = (manifest.get("inference_cost") or {}).get("spent_usd")
        if spent is None:
            return None
        total += float(spent)
    return total


def check_worlds(spec: SweepSpec, worlds: list[Scenario]) -> None:
    """Refuse worlds a budget sweep cannot read: not efficiency worlds, or a budget too large.

    Each budget must be at most every world's ``ratio_budget`` and leave its history at least
    ``ratio x budget`` tokens; past that, the transcript window can reach the subject's own
    events. ``allow_plain_worlds`` skips the check (worlds without ``efficiency_history``).
    """
    if spec.allow_plain_worlds:
        return
    plain = [w.public.scenario_id for w in worlds if "efficiency_history" not in w.hidden_world]
    if plain:
        raise SweepRefused(
            f"Nothing was run. {len(plain)} worlds are not efficiency worlds (e.g. {plain[0]}); "
            "generate them with generate-efficiency, or pass --allow-plain-worlds."
        )
    largest = max(spec.budgets)
    ratio_budget = min(int(w.hidden_world["efficiency_history"]["ratio_budget"]) for w in worlds)
    if largest > ratio_budget:
        raise SweepRefused(
            f"Nothing was run. Budget {largest} is above the worlds' ratio budget "
            f"{ratio_budget}; no window check covers it."
        )
    for world in worlds:
        ratio = int(world.hidden_world["efficiency_history"]["ratio"])
        if observed_tokens(world) < ratio * largest:
            raise SweepRefused(
                f"Nothing was run. {world.public.scenario_id} holds {observed_tokens(world)} "
                f"history tokens, under {ratio} x {largest}."
            )


def check_sweep(
    spec: SweepSpec,
    worlds: list[Scenario],
    estimate: CampaignEstimate,
    rates: Mapping[str, Any] | None = None,
) -> None:
    """Refusals before anything runs, on top of ``check_acknowledgement``.

    A paid sweep needs the model's context window (``context_window_tokens`` in the model
    config, or ``--context-window-tokens``), since transcript-full sends the whole history.
    """
    if spec.systems and not spec.allow_reingestion:
        raise SweepRefused(
            "Nothing was run. Named systems ingest the history once per world and per budget "
            f"in today's runner ({len(worlds) * len(spec.budgets)} ingestions per system); pass "
            "--allow-reingestion to run them anyway."
        )
    check_worlds(spec, worlds)
    _, _, agent_fidelity = _model_prices(spec, load_rates() if rates is None else rates)
    if agent_fidelity == "free":
        return
    window = _context_window(spec)
    longest = max((observed_tokens(world) for world in worlds), default=0)
    needed = longest + spec.prompt_overhead_tokens + spec.answer_tokens
    if window is None:
        raise SweepRefused(
            f"Nothing was run. {spec.model} has no known context window and transcript-full "
            f"needs about {needed} tokens; set context_window_tokens in {spec.model_config} or "
            "pass --context-window-tokens."
        )
    if needed > window:
        raise SweepRefused(
            f"Nothing was run. transcript-full needs about {needed} tokens; "
            f"{spec.model}'s context window is {window}."
        )


def _system_limits(
    system: SweepSystem,
    unit: UnitEstimate,
    share: float | None,
    rates: Mapping[str, Any],
    prices: Mapping[str, Any],
) -> tuple[dict[str, Any], float | None]:
    """Settings with the extraction cap, and the agent cost cap, for one system run.

    ``campaign_cost.unit_limits`` with the run's share as what remains: extraction tokens up
    to ``(share - agent - sentinel) / usd_per_token`` (MindGraph's ``max_extraction_tokens``),
    and agent cost up to ``min(2 x agent, share - extraction - sentinel)``. A capture price
    per token (Supermemory) caps ``max_ingest_tokens`` the same way.
    """
    settings = dict(system.settings)
    spec = _ExtractionSpec(
        system.adapter, max_extraction_tokens=settings.get("max_extraction_tokens")
    )
    limits = unit_limits(unit, share, rates, spec)
    if system.adapter == "mindgraph-natural" and limits.max_extraction_tokens is not None:
        settings["max_extraction_tokens"] = int(limits.max_extraction_tokens)
    capture = _capture_price(system.adapter, prices)
    if capture is not None and share is not None and unit.extraction_usd > 0:
        affordable = max(
            math.floor(round((share - unit.agent_usd - unit.sentinel_usd) / capture[0], 6)), 0
        )
        own = settings.get("max_ingest_tokens")
        settings["max_ingest_tokens"] = affordable if own is None else min(int(own), affordable)
    return settings, limits.max_inference_cost_usd


def _ledger_usd(path: Path | None) -> float | None:
    ledger = read_usage_ledger(path) if path is not None else None
    return None if ledger is None else float(ledger["usd"])


def run_budget_sweep(
    spec: SweepSpec,
    *,
    runner_factory: Callable[..., Any] = CognitiveV2Runner,
    env: Mapping[str, str] | None = None,
    rates: Mapping[str, Any] | None = None,
    prices: Mapping[str, Any] | None = None,
    stdout: TextIO | None = None,
) -> dict[str, Any]:
    """Plan, estimate, guard, then run every block; writes ``raw/<sweep_id>.sweep.json``.

    Raises :class:`SweepRefused` (exit 2) before anything runs. Between blocks, a block that
    could pass the cap is not started; the manifest then says ``stopped_before``.
    """
    env = os.environ if env is None else env
    out = stdout or sys.stdout
    scenarios = Path(spec.scenarios)
    if not scenarios.is_file():
        raise FileNotFoundError(f"scenario file not found: {scenarios}")
    created_at = datetime.now(timezone.utc)
    results_root = Path(spec.results_root) if spec.results_root is not None else ROOT / "results"
    worlds = load_jsonl(scenarios)
    rates = load_rates() if rates is None else rates
    prices = load_prices() if prices is None else prices
    dense_embedding = _dense_embedding(spec.model, env)
    cells = plan_sweep(spec)
    estimate, detail = estimate_sweep(
        spec, worlds, cells, dense_embedding=dense_embedding, rates=rates, prices=prices
    )
    rendered = render_sweep_estimate(spec, estimate, detail, worlds, cells)
    print(rendered, file=out)
    check_sweep(spec, worlds, estimate, rates)
    by_block = block_estimate(estimate, cells)
    check_acknowledgement(
        by_block,
        spec.acknowledge_estimate,
        spec.max_sweep_usd,
        cap_flag="--max-sweep-usd",
    )

    blocks = _blocks(cells)
    total = estimate.total_usd
    common = {
        "model": spec.model,
        "seed": spec.seed,
        "results_root": results_root,
        "operating_mode": spec.operating_mode,
        "observation_turns": spec.observation_turns,
        "scaffold": spec.scaffold,
        "model_config": spec.model_config,
        "provider_base_url": spec.provider_base_url,
        "scoring_version": spec.scoring_version,
        "reader_qualification": spec.reader_qualification,
        "reader_qualification_record": spec.reader_qualification_record,
    }
    spent = 0.0
    extraction_spent: dict[str, float] = {}
    stopped_before: str | None = None
    bundles: dict[str, str] = {}
    system_runs: dict[str, dict[str, str]] = {system.name: {} for system in spec.systems}
    invalid = 0
    for block, block_cells in blocks.items():
        unit = _block_unit(estimate, block_cells)
        if must_stop_before(spent, unit, spec.max_sweep_usd):
            stopped_before = block
            print(
                f"Stopped before {block}: spent ${spent:.2f} + 1.25 x ${unit.total_usd:.2f} "
                f"would pass the cap ${spec.max_sweep_usd:.2f}.",
                file=out,
            )
            break
        # A block estimated at $0 (free model and adapters) runs without a runtime cap.
        share = (
            spec.max_sweep_usd * unit.total_usd / total
            if spec.max_sweep_usd is not None and unit.total_usd > 0
            else None
        )
        first = block_cells[0]
        if first.system is not None:
            system = first.system
            settings, agent_cap = _system_limits(system, unit, share, rates, prices)
            if (agent_cap is not None and agent_cap <= 0) or any(
                settings.get(key) == 0 for key in ("max_extraction_tokens", "max_ingest_tokens")
            ):
                stopped_before = block
                print(f"Stopped before {block}: its share of the cap leaves nothing.", file=out)
                break
            if system.adapter == "mindgraph-natural":
                # The adapter's extraction count is process-wide; each run starts at zero.
                from ..substrate.mindgraph_natural import MindGraphNaturalAdapter

                MindGraphNaturalAdapter.extraction_tokens_used = 0
            ledger_before = _ledger_usd(spec.usage_log)
            runner = runner_factory(
                adapter=system.adapter,
                conditions=["automatic-passive"],
                run_id=block,
                model=spec.model,
                base_seed=spec.seed,
                results_root=results_root,
                provider_base_url=spec.provider_base_url,
                retrieval_k=first.k,
                retrieval_tokens=first.budget,
                operating_mode=spec.operating_mode,
                scaffold_version=spec.scaffold,
                observation_turns=spec.observation_turns,
                max_inference_cost_usd=agent_cap,
                model_config=spec.model_config,
                scoring_version=spec.scoring_version,
                reader_qualification=spec.reader_qualification,
                reader_qualification_record=spec.reader_qualification_record,
            )
            capped = SweepSystem(system.name, system.adapter, settings)
            with _patched_env(capped.env()):
                manifest = runner.run(scenarios)
            invalid += int(manifest.get("invalid_trials", 0))
            system_runs[system.name][str(first.budget)] = block
            measured = _measured_agent_spend([str(runner.manifest_path)])
            ledger_after = _ledger_usd(spec.usage_log)
            # Extraction from the server's usage ledger when there is one; else the estimate.
            extraction = (
                ledger_after - (ledger_before or 0.0)
                if ledger_after is not None
                else unit.extraction_usd + unit.sentinel_usd
            )
            extraction_spent[block] = extraction
            spent += unit.agent_usd if measured is None else measured
            spent += extraction
            continue
        else:
            budget = first.budget
            free = budget is None
            document = run_standard_controls(
                ControlsSpec(
                    scenarios=scenarios,
                    bundle_id=block,
                    retrieval_k=first.k if not free else spec.retrieval_k,
                    retrieval_tokens=budget if not free else max(spec.budgets),
                    max_inference_cost_usd=share,
                    keyword_conditions=(
                        ("stateless", "transcript-full")
                        if free
                        else ("transcript", "automatic-passive")
                    ),
                    dense_conditions=() if free else None,
                    **common,
                ),
                runner_factory=runner_factory,
                env=env,
                rates=_derived_rates(spec, estimate, block_cells),
                stdout=out,
            )
            invalid += int(document.get("invalid_trials", 0))
            bundles["free" if free else str(budget)] = block
            measured = _measured_agent_spend(list(document["run_manifests"].values()))
        spent += unit.total_usd if measured is None else measured + unit.extraction_usd

    document = {
        "kind": SWEEP_KIND,
        "schema_version": SWEEP_SCHEMA_VERSION,
        "sweep_id": spec.sweep_id,
        "created_at": created_at.isoformat(),
        "finished_at": datetime.now(timezone.utc).isoformat(),
        "scenario_file": str(scenarios),
        "scenario_sha256": hashlib.sha256(scenarios.read_bytes()).hexdigest(),
        "model": spec.model,
        "seed": spec.seed,
        "budgets": list(spec.budgets),
        "k_policy": spec.k_policy,
        "k_by_budget": {
            str(budget): k_for_budget(budget, spec.k_policy, spec.retrieval_k)
            for budget in spec.budgets
        },
        "budget_arms": list(BUDGET_ARMS),
        "free_arms": list(FREE_ARMS),
        "systems": {
            system.name: {
                "adapter": system.adapter,
                "settings": dict(system.settings),
                "runs": system_runs[system.name],
            }
            for system in spec.systems
        },
        "bundles": bundles,
        "truncation_rule": truncation_rule(worlds, spec.budgets),
        "estimate": {
            **estimate.to_dict(),
            "required_cap": required_cap(by_block),
            "cells": detail,
            "prompt_overhead_tokens": spec.prompt_overhead_tokens,
            "answer_tokens": spec.answer_tokens,
        },
        "max_sweep_usd": spec.max_sweep_usd,
        "spent_usd": spent,
        "extraction_spent_usd": extraction_spent,
        "usage_log": str(spec.usage_log) if spec.usage_log is not None else None,
        "stopped_before": stopped_before,
        "complete": stopped_before is None,
        "invalid_trials": invalid,
        "dense_embedding": dense_embedding,
        "scoring_version": spec.scoring_version,
    }
    path = sweep_path(results_root, spec.sweep_id)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(document, indent=2, sort_keys=True) + "\n")
    return document
