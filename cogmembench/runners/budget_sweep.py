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
between-run check uses, plus the guard headroom. The cap less the headroom is split between
runner runs in proportion to their estimates, and ``must_stop_before`` is checked before each
one. The estimate counts tokens: a read arm sends about ``o + min(B, H)`` input tokens per call,
``transcript-full`` ``o + H``. Named systems ingest the history once per world and per budget in
today's runner, so they are refused unless ``allow_reingestion``; a priced one runs under an
extraction token cap derived from its share (``campaign_cost.unit_limits``), and its agent cap
is the agent part only.

Guard headroom (``sweep_headroom``): the runtime guard refuses a call whose conservative bound
would cross its run's cap, so every runner run's agent cap is its old cap plus one conservative
call at the run's largest request (``controls.run_headroom_usd``). The headroom is not expected
spend; it is printed on its own line and counted in ``required_cap``.

Worlds must be efficiency worlds (``efficiency_history``) unless ``allow_plain_worlds``, and
no budget may pass their ``ratio_budget`` or leave the history under ``ratio x budget``.

With ``shared_ingestion`` (``runners.shared_ingestion``), a ``mindgraph-natural`` system
extracts each history group's shared prefix once, on servers the sweep starts, and every
member and budget reads copies of it. Its cells are then one block per group: an ingestion
cell and a read cell per budget. Its runs and rows keep today's names and shape.
"""

from __future__ import annotations

import hashlib
import json
import math
import os
import sys
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field, replace
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, TextIO

from ..artifacts import default_artifacts_root
from ..config import ROOT, load_config
from ..evaluators.outcome_v2 import SCORING_VERSION
from ..reports.capture_cost import load_prices
from ..scenarios.history import observed_tokens
from ..scenarios.schema import Scenario, load_jsonl
from ..substrate.dense_content import DENSE_CONTENT_MODEL, DENSE_CONTENT_PRICE_PER_MILLION
from ..telemetry.tokens import (
    COUNTERS,
    DEFAULT_COUNTER,
    count_tokens,
    count_words,
    using_counter,
)
from ..validation.efficiency import K_POLICIES, k_for_budget
from ..validation.reader_qualification import DEFAULT_POLICY, DETERMINISTIC_MODEL
from .campaign import (
    MINDGRAPH_DEDICATED_ENV,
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
from .controls import (
    PROMPT_OVERHEAD_TOKENS,
    ControlsSpec,
    _dense_embedding,
    run_headroom_usd,
    run_standard_controls,
)
from .shared_ingestion import (
    PENDING_AUDIT,
    READONLY_NAMESPACE_ADAPTERS,
    SHARED_ADAPTERS,
    SNAPSHOT_ADAPTERS,
    SWEEP_WORK_DIR,
    GroupPlan,
    SharedRunContext,
    build_namespace_snapshot,
    build_snapshot,
    combine_ledgers,
    plan_groups,
    run_member,
    run_readonly_namespace_member,
)

SWEEP_KIND = "cogmembench-budget-sweep"
SWEEP_SCHEMA_VERSION = 1
DEFAULT_BUDGETS = (300, 600, 1200, 2400)
BUDGET_ARMS = ("bm25-content", "dense-content", "transcript")
FREE_ARMS = ("stateless", "transcript-full")
# Assumed until measured from committed rows: prompt tokens around the context
# (``controls.PROMPT_OVERHEAD_TOKENS``, 500), answer tokens.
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
    # Agent answers per read, every arm alike. The extra answers are asked on the same read
    # and never stored or fed forward (``evaluation_replicates``): they measure the agent's
    # spread given the context, and reports score a row by the mean over its trials.
    agent_trials: int = 1
    # How read budgets are counted, every arm alike (``telemetry.tokens``): ``words`` or
    # ``o200k``. World sizes, the tier's ratio rules and the estimate stay in words.
    budget_counter: str = DEFAULT_COUNTER
    # Shared group ingestion (``shared_ingestion``): the sweep starts its own servers.
    shared_ingestion: bool = False
    server_command: tuple[str, ...] = ()
    server_env: Mapping[str, str] = field(default_factory=dict)
    artifacts_dir: Path | None = None

    def __post_init__(self) -> None:
        if not self.budgets or any(int(b) <= 0 for b in self.budgets):
            raise ValueError("budgets must be positive integers")
        if len(set(self.budgets)) != len(self.budgets):
            raise ValueError("budgets must be distinct")
        if self.k_policy not in K_POLICIES:
            raise ValueError(f"k policy must be one of {K_POLICIES}")
        if self.retrieval_k <= 0:
            raise ValueError("retrieval_k must be positive")
        if (
            isinstance(self.agent_trials, bool)
            or not isinstance(self.agent_trials, int)
            or self.agent_trials < 1
        ):
            raise ValueError("agent_trials must be a positive integer")
        if self.budget_counter not in COUNTERS:
            raise ValueError(f"budget counter must be one of {sorted(COUNTERS)}")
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
    # Shared ingestion: the history group's index, and whether this is its ingestion cell.
    group: int | None = None
    ingestion: bool = False

    @property
    def cell_id(self) -> str:
        if self.group is None:
            return cell_id(self.arm, self.budget)
        part = "ingestion" if self.ingestion else str(self.budget)
        return f"{self.arm}@{part}#g{self.group:02d}"


def shared_block_id(sweep_id: str, system: str, group: int) -> str:
    return f"{sweep_id}-shared-{system}-g{group:02d}"


def plan_sweep(spec: SweepSpec, worlds: list[Scenario] | None = None) -> list[Cell]:
    """Budget cells in budget order (controls, then systems), then the budget-free arms.

    Under shared ingestion a system's cells come after the budgets, one block per history
    group: an ingestion cell and one read cell per budget. ``worlds`` default to the file's.
    """
    cells: list[Cell] = []
    shared = spec.shared_ingestion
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
            if not shared
        ]
    if shared and spec.systems:
        plans = plan_groups(load_jsonl(Path(spec.scenarios)) if worlds is None else worlds)
        for system in spec.systems:
            for plan in plans:
                block = shared_block_id(spec.sweep_id, system.name, plan.index)
                cells.append(
                    Cell(system.name, None, None, block, system.adapter, "automatic-passive",
                         system, group=plan.index, ingestion=True)
                )
                cells += [
                    Cell(system.name, budget, k_for_budget(budget, spec.k_policy, spec.retrieval_k),
                         block, system.adapter, "automatic-passive", system, group=plan.index)
                    for budget in spec.budgets
                ]  # fmt: skip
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


def shared_extraction(
    plan: GroupPlan,
    adapter: str,
    budgets: tuple[int, ...],
    rates: Mapping[str, Any],
    path: Path = Path("."),
    *,
    prices: Mapping[str, Any] | None = None,
) -> tuple[float, float, str, int]:
    """(extraction USD, sentinel USD, fidelity, sessions) of one group's shared ingestion.

    Sessions: the prefix's once, plus each member's own sessions that a read waits for, once
    per server the member runs on. A capture price per 1,000 submitted tokens (Supermemory)
    prices the prefix tokens once. Otherwise priced like the campaign: sessions x the family
    rate, and one preflight sentinel (the portability audit on the snapshot server).
    """
    sessions = plan.prefix_sessions + sum(member.submissions(budgets) for member in plan.members)
    if adapter in set(rates.get("free_adapters") or ()):
        return 0.0, 0.0, "free", sessions
    capture = _capture_price(adapter, prices or {})
    if capture is not None:
        usd_per_token, fidelity = capture
        prefix_tokens = sum(
            count_words(
                f"{'assistant' if event.role == 'assistant' else 'user'}: {event.content}"
            )
            for event in plan.prefix
        )
        return prefix_tokens * usd_per_token, 0.0, fidelity, sessions
    unit_spec = _ExtractionSpec(adapter)
    fidelity = extraction_fidelity(unit_spec, rates)
    if fidelity not in ("measured", "lower_bound"):
        return 0.0, 0.0, "unknown", sessions
    ref = WorldRef(plan.group_id, plan.family, str(path), plan.group_sha256, sessions, 0)
    unit = estimate_unit(ref, unit_spec, rates)
    return unit.extraction_usd, unit.sentinel_usd, fidelity, sessions


def _calls(world: Scenario, condition: str, spec: SweepSpec) -> int:
    counted = estimate_agent_calls(
        [world],
        [condition],
        spec.model,
        {"agent": {spec.model: {"usd_per_call": {"default": 1.0}}}},
        agent_trials=spec.agent_trials,
        observation_turns=spec.observation_turns,
    )
    return int(counted["calls"])


def _trials(spec: SweepSpec) -> dict[str, int]:
    """The runner argument for repeated agent trials; empty for one, as every runner defaults."""
    return {"agent_trials": spec.agent_trials} if spec.agent_trials > 1 else {}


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

    Under shared ingestion a system's ingestion cell per history group counts the prefix
    sessions once and each member's own sessions once per server it runs on (one server, or
    one per budget when a later read sees an earlier answer), plus one preflight sentinel per
    snapshot server. Its read cells count the agent calls of that group's members.
    """
    p_in, p_out, agent_fidelity = _model_prices(spec, rates)
    o, a = spec.prompt_overhead_tokens, spec.answer_tokens
    pinned = dense_embedding.get("model") == DENSE_CONTENT_MODEL
    embed_price = DENSE_CONTENT_PRICE_PER_MILLION / 1_000_000 if pinned else None
    embed_tokens = sum(count_words(e.content) for world in worlds for e in world.public.events)
    histories = {id(world): observed_tokens(world) for world in worlds}
    plans = (
        {plan.index: plan for plan in plan_groups(worlds)}
        if any(cell.group is not None for cell in cells)
        else {}
    )
    units: dict[str, UnitEstimate] = {}
    detail: dict[str, dict[str, Any]] = {}
    by_family: dict[str, float] = {}
    for cell in cells:
        calls = agent_usd = 0.0
        family_usd: dict[str, float] = {}
        plan = plans[cell.group] if cell.group is not None else None
        cell_worlds = [member.world for member in plan.members] if plan is not None else worlds
        sessions = 0
        for world in [] if cell.ingestion else cell_worlds:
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
        if cell.system is not None and plan is not None:
            if cell.ingestion:
                extraction_usd, sentinel_usd, fidelity, sessions = shared_extraction(
                    plan, cell.adapter, spec.budgets, rates, Path(spec.scenarios), prices=prices
                )
                fidelities.append(fidelity)
                family_usd[plan.family] = family_usd.get(plan.family, 0.0) + extraction_usd
        elif cell.system is not None:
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
            sessions = sum(_world_ref(world, Path(spec.scenarios)).sessions for world in worlds)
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
            sessions=sessions,
            extraction_runs=1 if cell.system and (plan is None or cell.ingestion) else 0,
            agent_calls=int(calls),
        )
        if sentinel_usd and cell_worlds:
            first = cell_worlds[0].public.family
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
            **({"group": plan.group_id, "sessions": sessions} if plan is not None else {}),
        }
    estimate = CampaignEstimate(
        units=units,
        worlds=len(worlds),
        extractions=1,
        agent_trials=spec.agent_trials,
        by_family=by_family,
    )
    return estimate, detail


def _runner_run(cell: Cell, sweep_id: str) -> str | None:
    """The runner run a cell's agent calls go to; ``None`` for an ingestion cell.

    A controls block runs one run per adapter (``<block>-<adapter>``); a named system's block
    is its run; a shared system has one run per budget over all its history groups.
    """
    if cell.ingestion:
        return None
    if cell.group is not None:
        return f"{bundle_id(sweep_id, cell.budget)}-{cell.arm}"
    if cell.system is not None:
        return cell.run
    return f"{cell.run}-{cell.adapter}"


def sweep_headroom(
    spec: SweepSpec, worlds: list[Scenario], cells: list[Cell]
) -> dict[str, float]:
    """Guard headroom per runner run: one conservative call at the run's largest request.

    The run's largest request is ``o + min(B, H)`` for its read cells and ``o + H`` with
    ``transcript-full`` (H the longest observed history), priced as the runtime guard prices it
    (``controls.run_headroom_usd``). Without it, a run whose cap is close to its estimate has
    its last calls refused. 0 for a free model.
    """
    conditions: dict[str, list[str]] = {}
    budgets: dict[str, int] = {}
    for cell in cells:
        run = _runner_run(cell, spec.sweep_id)
        if run is None:
            continue
        conditions.setdefault(run, []).append(cell.condition)
        budgets[run] = int(cell.budget) if cell.budget is not None else max(spec.budgets)
    return {
        run: run_headroom_usd(
            worlds,
            run_conditions,
            budgets[run],
            model=spec.model,
            model_config=spec.model_config,
            prompt_overhead_tokens=spec.prompt_overhead_tokens,
        )
        for run, run_conditions in conditions.items()
    }


def _block_headroom(headroom: Mapping[str, float], block: str, cells: list[Cell]) -> float:
    """The headroom of the runs a (non-shared) block holds."""
    runs = {cell.run if cell.system is not None else f"{block}-{cell.adapter}" for cell in cells}
    return sum(headroom.get(run, 0.0) for run in runs)


def render_sweep_estimate(
    spec: SweepSpec,
    estimate: CampaignEstimate,
    detail: Mapping[str, Mapping[str, Any]],
    worlds: list[Scenario],
    cells: list[Cell] | None = None,
    unshared: Mapping[str, float] | None = None,
    headroom: Mapping[str, float] | None = None,
) -> str:
    """``render_estimate`` plus one line per cell and the re-ingestion multiplier.

    Shared-ingestion cells are summed per system and budget; ``unshared`` gives each such
    system's estimate if every world were ingested again at every budget. ``headroom`` (by
    runner run; default ``sweep_headroom``) is printed on its own line and counted in the
    required cap.
    """
    cells = plan_sweep(spec, worlds) if cells is None else cells
    headroom = sweep_headroom(spec, worlds, cells) if headroom is None else headroom
    lines = [render_estimate(estimate, spec.max_sweep_usd).replace("units (", "cells (", 1)]
    lines.append(
        f"Assumed {spec.prompt_overhead_tokens} prompt and {spec.answer_tokens} answer tokens "
        "per call; history read in full only by transcript-full."
    )
    shared_cells = [cell for cell in cells if cell.group is not None]
    for cell, row in detail.items():
        if "group" in row:
            continue
        lines.append(
            f"  {cell}: ${row['total_usd']:.4f} ({row['fidelity']}), {row['agent_calls']} calls"
            + (f", k {row['k']}" if row["k"] is not None else "")
        )
    for system in spec.systems if shared_cells else ():
        own = [cell for cell in shared_cells if cell.arm == system.name]
        ingestion = [detail[cell.cell_id] for cell in own if cell.ingestion]
        groups = len(ingestion)
        usd = sum(row["total_usd"] for row in ingestion)
        sessions = sum(int(row.get("sessions") or 0) for row in ingestion)
        lines.append(
            f"  {system.name} shared ingestion: ${usd:.4f}, {groups} history groups, "
            f"{sessions} sessions extracted once (prefix once per group, member sessions "
            "once per server), sentinels included"
        )
        for budget in spec.budgets:
            reads = [detail[cell.cell_id] for cell in own if cell.budget == budget]
            lines.append(
                f"  {system.name}@{budget}: ${sum(r['total_usd'] for r in reads):.4f} "
                f"(reads only), {sum(r['agent_calls'] for r in reads)} calls, "
                f"k {reads[0]['k'] if reads else '-'}"
            )
        total = sum(estimate.units[cell.cell_id].total_usd for cell in own)
        if unshared and system.name in unshared:
            lines.append(
                f"  {system.name}: ${total:.2f} with shared ingestion; "
                f"${unshared[system.name]:.2f} if each budget ingested every world again."
            )
    if spec.systems and shared_cells:
        lines.append(
            "Shared ingestion: each history group's prefix is extracted once and serves its "
            f"members' reads at all {len(spec.budgets)} budgets."
        )
    elif spec.systems:
        lines.append(
            f"Named systems ingest the history {len(spec.budgets)} x per world "
            f"({len(worlds)} worlds x {len(spec.budgets)} budgets = "
            f"{len(worlds) * len(spec.budgets)} ingestions per system) in today's runner."
        )
    margin = sum(headroom.values())
    if margin:
        largest = max(headroom, key=lambda run: headroom[run])
        lines.append(
            f"Guard headroom: ${margin:.4f}, one conservative call per runner run "
            f"({len(headroom)} runs; largest ${headroom[largest]:.4f}, {largest}). Not expected "
            "spend: room for each run's guard to allow its last call."
        )
    required = required_cap(block_estimate(estimate, cells), headroom_usd=margin)
    lines.append(
        f"Required cap: ${required:.2f} (--max-sweep-usd: the estimate plus 0.25 x the largest "
        "runner run" + (" plus the guard headroom)." if margin else ").")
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

    Those rules, and the window check the worlds passed when they were built, are in words.
    Under another budget counter the window the sweep will replay is checked here with that
    counter, at every budget: a window that reaches the member's own events is refused.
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
    if spec.budget_counter != DEFAULT_COUNTER:
        from ..validation.efficiency import window_reach

        for world in worlds:
            for budget in spec.budgets:
                _, own, _, later = window_reach(world, budget, count_tokens)
                if own or later:
                    raise SweepRefused(
                        f"Nothing was run. Counted in {spec.budget_counter}, the transcript "
                        f"window of {budget} tokens reaches {world.public.scenario_id}'s own "
                        "events; these worlds were built for the word counter."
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
    if spec.systems and not spec.allow_reingestion and not spec.shared_ingestion:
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


def check_shared(spec: SweepSpec, worlds: list[Scenario]) -> list[GroupPlan]:
    """Refuse a shared-ingestion sweep that cannot run; returns its history groups."""

    def refuse(reason: str) -> None:
        raise SweepRefused(f"Nothing was run. --shared-ingestion: {reason}")

    if not spec.systems:
        refuse(
            "it shares a named system's ingestion; give --system NAME=<adapter> "
            f"({', '.join(sorted(SHARED_ADAPTERS))})."
        )
    other = [system for system in spec.systems if system.adapter not in SHARED_ADAPTERS]
    if other:
        refuse(
            f"system {other[0].name} uses {other[0].adapter}. Only "
            f"{', '.join(sorted(SHARED_ADAPTERS))} support shared ingestion. "
            "Run that system in a sweep without --shared-ingestion (with --allow-reingestion)."
        )
    if spec.observation_turns != "silent":
        refuse(
            "--observation-turns must be silent. With respond, the history holds the agent's "
            "replies, which differ by budget, so no two runs share it."
        )
    has_snapshot = any(system.adapter in SNAPSHOT_ADAPTERS for system in spec.systems)
    if has_snapshot and spec.usage_log is not None:
        refuse(
            "drop --usage-log. The sweep sets MINDGRAPH_LLM_USAGE_LOG for every server it "
            "starts and reads each one."
        )
    if has_snapshot and not spec.server_command:
        refuse("give --server-command. The sweep starts a server per snapshot and per member.")
    from ..savedgraph.store import check_durable_root

    try:
        check_durable_root(_artifacts_root(spec))
    except ValueError as exc:
        refuse(str(exc))
    try:
        plans = plan_groups(worlds)
    except ValueError as exc:
        refuse(str(exc))
    ns_systems = [
        system for system in spec.systems if system.adapter in READONLY_NAMESPACE_ADAPTERS
    ]
    if ns_systems:
        unsafe = [
            (plan.group_id, member.scenario_id, member.before_reads, member.reads)
            for plan in plans
            for member in plan.members
            if member.before_reads != 0 or member.reads != 1
        ]
        if unsafe:
            gid, sid, before_reads, reads = unsafe[0]
            refuse(
                f"system {ns_systems[0].name} ({ns_systems[0].adapter}) shares a hosted "
                "namespace read-only and requires every member to have before_reads == 0 and "
                f"reads == 1 (got {sid} in {gid}: before_reads={before_reads}, reads={reads})."
            )
    return plans


def _artifacts_root(spec: SweepSpec) -> Path:
    return Path(spec.artifacts_dir).expanduser() if spec.artifacts_dir else default_artifacts_root()


def _guard_spent(runners: Mapping[int, Any]) -> float | None:
    """Agent spend the runners' cost guards saw; None when no runner has one (a free model)."""
    guards = [getattr(runner, "_inference_cost_guard", None) for runner in runners.values()]
    guards = [guard for guard in guards if guard is not None]
    return sum(float(guard.spent_usd) for guard in guards) if guards else None


def _run_shared_system(
    spec: SweepSpec,
    system: SweepSystem,
    cells: list[Cell],
    estimate: CampaignEstimate,
    *,
    total: float,
    spent: float,
    headroom: Mapping[str, float],
    worlds: list[Scenario],
    runner_factory: Callable[..., Any],
    launcher: Any,
    rates: Mapping[str, Any],
    prices: Mapping[str, Any],
    results_root: Path,
    out: TextIO,
    namespace_transport: Any | None = None,
) -> dict[str, Any]:
    """One system under shared ingestion: every group's snapshot and members, all budgets.

    The runs ``<sweep>-b<B>-<name>`` are opened once and filled group by group. Before each
    group, a group that could pass the cap is not started. The system's share of the cap
    gives one extraction/ingest token cap, and each budget's agent a cap of twice its estimate
    plus its guard headroom (``headroom``, by runner run).
    """
    is_namespace = system.adapter in READONLY_NAMESPACE_ADAPTERS
    plans = {plan.index: plan for plan in plan_groups(worlds)}
    # One extraction run over all groups' sessions: unit_limits multiplies sessions by runs.
    combined = replace(_block_unit(estimate, cells), extraction_runs=1)
    # The extraction cap comes from the share without headroom; the agents get theirs below.
    share = _cap_share(spec, combined.total_usd, total, headroom, 0.0)
    settings, _ = _system_limits(system, combined, share, rates, prices)
    agent = {
        budget: sum(estimate.units[c.cell_id].agent_usd for c in cells if c.budget == budget)
        for budget in spec.budgets
    }
    runs = {budget: f"{bundle_id(spec.sweep_id, budget)}-{system.name}" for budget in spec.budgets}
    caps = {
        budget: (2 * usd + headroom.get(runs[budget], 0.0) if usd > 0 else None)
        for budget, usd in agent.items()
    }
    blocks = _blocks(cells)
    root = _artifacts_root(spec)
    # Beside the store (one filesystem, so keeping a snapshot is a rename), not inside it.
    work_root = root / SWEEP_WORK_DIR / spec.sweep_id
    result: dict[str, Any] = {
        "runs": {},
        "extraction_spent": {},
        "spent_usd": 0.0,
        "stopped_before": None,
        "invalid": 0,
    }
    record: dict[str, Any] = {
        "mode": "readonly-namespace" if is_namespace else "snapshot",
        "artifacts_root": str(root),
        "work_root": str(work_root),
        "extraction_token_cap": settings.get("max_extraction_tokens"),
        **({"ingest_token_cap": settings.get("max_ingest_tokens")} if is_namespace else {}),
        "agent_caps": {str(budget): cap for budget, cap in caps.items()},
        "groups": [],
    }
    result["record"] = record
    if settings.get("max_extraction_tokens") == 0 or settings.get("max_ingest_tokens") == 0:
        result["stopped_before"] = next(iter(blocks))
        print(f"Stopped before {result['stopped_before']}: its share of the cap leaves nothing.",
              file=out)  # fmt: skip
        return result
    if is_namespace:
        from ..substrate.supermemory_natural import SupermemoryNaturalAdapter

        SupermemoryNaturalAdapter.ingest_tokens_submitted = 0
        env = {SUPERMEMORY_SETTINGS_ENV: _canonical(settings)}
    else:
        from ..substrate.mindgraph_natural import MindGraphNaturalAdapter

        MindGraphNaturalAdapter.extraction_tokens_used = 0
        env = {MINDGRAPH_DEDICATED_ENV: "1", MINDGRAPH_SETTINGS_ENV: _canonical(settings)}
    runners: dict[int, Any] = {}
    states: dict[int, Any] = {}
    audit: dict[str, Any] | None = None
    ledgers: list[Path] = []
    with _patched_env(env):
        for budget in spec.budgets:
            run_id = runs[budget]
            runners[budget] = runner_factory(
                adapter=system.adapter,
                conditions=["automatic-passive"],
                run_id=run_id,
                model=spec.model,
                base_seed=spec.seed,
                results_root=results_root,
                provider_base_url=spec.provider_base_url,
                retrieval_k=k_for_budget(budget, spec.k_policy, spec.retrieval_k),
                retrieval_tokens=budget,
                operating_mode=spec.operating_mode,
                scaffold_version=spec.scaffold,
                observation_turns=spec.observation_turns,
                max_inference_cost_usd=caps[budget],
                model_config=spec.model_config,
                scoring_version=spec.scoring_version,
                reader_qualification=spec.reader_qualification,
                reader_qualification_record=spec.reader_qualification_record,
                **_trials(spec),
            )
            states[budget] = runners[budget].open_run(
                Path(spec.scenarios), portability_audit=dict(PENDING_AUDIT)
            )
            result["runs"][str(budget)] = run_id
        context = SharedRunContext(
            sweep_id=spec.sweep_id,
            system_name=system.name,
            adapter=system.adapter,
            settings=settings,
            budgets=tuple(spec.budgets),
            runners=runners,
            states=states,
            launcher=launcher,
            artifacts_root=root,
            work_root=work_root,
            server_env=dict(spec.server_env),
            out=out,
            namespace_transport=namespace_transport,
        )
        try:
            for block, block_cells in blocks.items():
                plan = plans[int(block_cells[0].group)]  # type: ignore[arg-type]
                unit = _block_unit(estimate, block_cells)
                if must_stop_before(spent + result["spent_usd"], unit, spec.max_sweep_usd):
                    result["stopped_before"] = block
                    print(
                        f"Stopped before {block}: spent ${spent + result['spent_usd']:.2f} + "
                        f"1.25 x ${unit.total_usd:.2f} would pass the cap "
                        f"${spec.max_sweep_usd:.2f}.",
                        file=out,
                    )
                    break
                agent_before = _guard_spent(runners)
                try:
                    if is_namespace:
                        ns_snapshot = build_namespace_snapshot(context, plan)
                        members = [
                            run_readonly_namespace_member(context, plan, m, ns_snapshot)
                            for m in plan.members
                        ]
                        snapshot_obj: Any = ns_snapshot
                    else:
                        snapshot = build_snapshot(context, plan)
                        members = [run_member(context, plan, m, snapshot) for m in plan.members]
                        snapshot_obj = snapshot
                except Exception as exc:  # noqa: BLE001 - recorded; the sweep stops here
                    result["stopped_before"] = block
                    result["error"] = f"{type(exc).__name__}: {exc}"
                    result["spent_usd"] += unit.total_usd  # not measured: charge the estimate
                    print(f"Stopped at {block}: {result['error']}", file=out)
                    break
                audit = audit or snapshot_obj.portability_audit
                ingestion = next(c for c in block_cells if c.ingestion)
                planned = estimate.units[ingestion.cell_id]
                if is_namespace:
                    capture = _capture_price(system.adapter, prices)
                    if snapshot_obj.reused:
                        extraction = 0.0
                        extraction_measured = True
                    elif capture is not None:
                        extraction = snapshot_obj.submitted_content_tokens * capture[0]
                        extraction_measured = False
                    else:
                        extraction = planned.extraction_usd + planned.sentinel_usd
                        extraction_measured = False
                else:
                    ledgers.append(snapshot_obj.path / "llm-usage.jsonl")
                    servers = [server for member in members for server in member["servers"]]
                    ledgers += [Path(server["unit_dir"]) / "llm-usage.jsonl" for server in servers]
                    measured = [
                        snapshot_obj.ledger_usd,
                        *(server["ledger_usd"] for server in servers),
                    ]
                    extraction_measured = all(value is not None for value in measured)
                    extraction = (
                        sum(float(value) for value in measured)  # type: ignore[arg-type]
                        if extraction_measured
                        else planned.extraction_usd + planned.sentinel_usd
                    )
                agent_after = _guard_spent(runners)
                agent_spent = (
                    agent_after - agent_before
                    if agent_after is not None and agent_before is not None
                    else unit.agent_usd
                )
                result["extraction_spent"][block] = extraction
                result["spent_usd"] += extraction + agent_spent
                record["groups"].append(
                    {
                        "block": block,
                        "group_id": plan.group_id,
                        "group_sha256": plan.group_sha256,
                        "prefix_sha256": plan.prefix_sha256,
                        "history_sha256": plan.history_sha256,
                        "prefix_events": len(plan.prefix),
                        "prefix_units": plan.prefix_units,
                        "reads_per_ingestion": plan.reads_per_ingestion,
                        "snapshot": snapshot_obj.record(),
                        "members": members,
                        "extraction_usd": extraction,
                        "extraction_measured": extraction_measured,
                    }
                )
        finally:
            for budget in spec.budgets:
                state = states[budget]
                runtime = json.loads(json.dumps(state.manifest.get("adapter_runtime") or {}))
                if not is_namespace and isinstance(runtime.get("mindgraph"), dict):
                    runtime["mindgraph"]["base_url"] = "one server per snapshot and member"
                manifest = runners[budget].close_run(
                    state,
                    manifest_extra={
                        "portability_audit": audit,
                        "adapter_runtime": runtime,
                        "shared_ingestion": {
                            "sweep_id": spec.sweep_id,
                            "system": system.name,
                            "mode": "readonly-namespace" if is_namespace else "snapshot",
                            "order": "by history group, then member, then budget",
                            "groups": [row["group_id"] for row in record["groups"]],
                            "stopped_before": result["stopped_before"],
                        },
                    },
                )
                result["invalid"] += int(manifest.get("invalid_trials", 0))
    combined_ledger = (
        None
        if is_namespace
        else combine_ledgers(
            ledgers, results_root / "raw" / f"{spec.sweep_id}-{system.name}.llm-usage.jsonl"
        )
    )
    record["usage_ledger"] = str(combined_ledger) if combined_ledger else None
    return result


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


def _cap_share(
    spec: SweepSpec,
    unit_usd: float,
    total: float,
    headroom: Mapping[str, float],
    block_headroom: float,
) -> float | None:
    """A block's share of ``--max-sweep-usd``: the cap less all guard headroom, split by
    estimate, plus the block's own headroom. The shares sum to the cap.

    A block estimated at $0 (free model and adapters) runs without a runtime cap.
    """
    if spec.max_sweep_usd is None or unit_usd <= 0:
        return None
    return (spec.max_sweep_usd - sum(headroom.values())) * unit_usd / total + block_headroom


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
    launcher: Any | None = None,
    namespace_transport: Any | None = None,
) -> dict[str, Any]:
    """Run the sweep under its budget counter (``spec.budget_counter``); see ``_run_sweep``."""
    with using_counter(spec.budget_counter):
        return _run_sweep(
            spec,
            runner_factory=runner_factory,
            env=env,
            rates=rates,
            prices=prices,
            stdout=stdout,
            launcher=launcher,
            namespace_transport=namespace_transport,
        )


def _run_sweep(
    spec: SweepSpec,
    *,
    runner_factory: Callable[..., Any] = CognitiveV2Runner,
    env: Mapping[str, str] | None = None,
    rates: Mapping[str, Any] | None = None,
    prices: Mapping[str, Any] | None = None,
    stdout: TextIO | None = None,
    launcher: Any | None = None,
    namespace_transport: Any | None = None,
) -> dict[str, Any]:
    """Plan, estimate, guard, then run every block; writes ``raw/<sweep_id>.sweep.json``.

    Under shared ingestion, ``launcher`` starts the servers (default: a ``SubprocessServer``
    on ``server_command``).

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
    if spec.shared_ingestion:
        check_shared(spec, worlds)
    rates = load_rates() if rates is None else rates
    prices = load_prices() if prices is None else prices
    dense_embedding = _dense_embedding(spec.model, env)
    cells = plan_sweep(spec, worlds)
    estimate, detail = estimate_sweep(
        spec, worlds, cells, dense_embedding=dense_embedding, rates=rates, prices=prices
    )
    unshared: dict[str, float] = {}
    if spec.shared_ingestion and spec.systems:
        plain = replace(spec, shared_ingestion=False)
        plain_cells = [cell for cell in plan_sweep(plain, worlds) if cell.system is not None]
        plain_estimate, _ = estimate_sweep(
            plain, worlds, plain_cells, dense_embedding=dense_embedding, rates=rates, prices=prices
        )
        unshared = {
            system.name: sum(
                plain_estimate.units[cell.cell_id].total_usd
                for cell in plain_cells
                if cell.arm == system.name
            )
            for system in spec.systems
        }
    headroom = sweep_headroom(spec, worlds, cells)
    rendered = render_sweep_estimate(spec, estimate, detail, worlds, cells, unshared, headroom)
    print(rendered, file=out)
    check_sweep(spec, worlds, estimate, rates)
    by_block = block_estimate(estimate, cells)
    check_acknowledgement(
        by_block,
        spec.acknowledge_estimate,
        spec.max_sweep_usd,
        cap_flag="--max-sweep-usd",
        headroom_usd=sum(headroom.values()),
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
        "prompt_overhead_tokens": spec.prompt_overhead_tokens,
        "agent_trials": spec.agent_trials,
    }
    spent = 0.0
    extraction_spent: dict[str, float] = {}
    stopped_before: str | None = None
    bundles: dict[str, str] = {}
    system_runs: dict[str, dict[str, str]] = {system.name: {} for system in spec.systems}
    invalid = 0
    shared_records: dict[str, Any] = {}
    for block, block_cells in blocks.items():
        if block_cells[0].group is not None:
            system = block_cells[0].system
            assert system is not None
            if system.name in shared_records:
                continue
            if system.adapter in SNAPSHOT_ADAPTERS and launcher is None:
                from .campaign import SubprocessServer

                launcher = SubprocessServer(list(spec.server_command), dict(spec.server_env))
            outcome = _run_shared_system(
                spec,
                system,
                [cell for cell in cells if cell.group is not None and cell.arm == system.name],
                estimate,
                total=total,
                spent=spent,
                headroom=headroom,
                worlds=worlds,
                runner_factory=runner_factory,
                launcher=launcher if system.adapter in SNAPSHOT_ADAPTERS else None,
                rates=rates,
                prices=prices,
                results_root=results_root,
                out=out,
                namespace_transport=namespace_transport,
            )
            shared_records[system.name] = outcome["record"]
            system_runs[system.name] = outcome["runs"]
            extraction_spent.update(outcome["extraction_spent"])
            spent += outcome["spent_usd"]
            invalid += outcome["invalid"]
            if outcome["stopped_before"]:
                stopped_before = outcome["stopped_before"]
                break
            continue
        unit = _block_unit(estimate, block_cells)
        if must_stop_before(spent, unit, spec.max_sweep_usd):
            stopped_before = block
            print(
                f"Stopped before {block}: spent ${spent:.2f} + 1.25 x ${unit.total_usd:.2f} "
                f"would pass the cap ${spec.max_sweep_usd:.2f}.",
                file=out,
            )
            break
        block_headroom = _block_headroom(headroom, block, block_cells)
        first = block_cells[0]
        if first.system is not None:
            system = first.system
            # Extraction and agent limits from the share without headroom; then the agent
            # gets the run's headroom, so the run's exposure stays within its share.
            share = _cap_share(spec, unit.total_usd, total, headroom, 0.0)
            settings, agent_cap = _system_limits(system, unit, share, rates, prices)
            if (agent_cap is not None and agent_cap <= 0) or any(
                settings.get(key) == 0 for key in ("max_extraction_tokens", "max_ingest_tokens")
            ):
                stopped_before = block
                print(f"Stopped before {block}: its share of the cap leaves nothing.", file=out)
                break
            if agent_cap is not None:
                agent_cap += block_headroom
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
                **_trials(spec),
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
                    # The block's share includes its runs' headroom; run_standard_controls
                    # computes the same headroom and hands each run its own.
                    max_inference_cost_usd=_cap_share(
                        spec, unit.total_usd, total, headroom, block_headroom
                    ),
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
                **(
                    {"shared_ingestion": shared_records[system.name]}
                    if system.name in shared_records
                    else {}
                ),
            }
            for system in spec.systems
        },
        "shared_ingestion": spec.shared_ingestion,
        "bundles": bundles,
        "truncation_rule": truncation_rule(worlds, spec.budgets),
        "estimate": {
            **estimate.to_dict(),
            "required_cap": required_cap(by_block, headroom_usd=sum(headroom.values())),
            "headroom_usd": sum(headroom.values()),
            "headroom_by_run": headroom,
            "cells": detail,
            "prompt_overhead_tokens": spec.prompt_overhead_tokens,
            "answer_tokens": spec.answer_tokens,
            **({"unshared_system_usd": unshared} if unshared else {}),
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
        "agent_trials": spec.agent_trials,
        "budget_counter": spec.budget_counter,
    }
    path = sweep_path(results_root, spec.sweep_id)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(document, indent=2, sort_keys=True) + "\n")
    return document
