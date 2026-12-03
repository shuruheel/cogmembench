"""Cost estimate and guard for repeated-extraction campaigns.

Rates live in ``configs/campaign_rates.json``. They are forward estimates, measured from the
RD1 usage ledger (about one cent per extracted session; $5.07 to $5.19 spent on the nine-world
bank against $5.05 to $5.20 estimated). Spend after a unit is read from the server usage
ledger when the launcher wrote one.

The guard has three parts:

1. Before anything runs, the estimate is printed. A paid campaign needs an acknowledgement
   of at least the estimate (rounded up to the cent) and a cap of at least the estimate plus
   what was already spent. A free campaign (deterministic model, free adapter) needs neither.
2. Between units, the campaign stops when ``spent + safety x unit estimate`` would pass the
   cap.
3. Inside a unit, the remaining budget becomes the unit's extraction-token limit and agent
   cost limit (:func:`unit_limits`).

Fidelity says how far an estimate can be trusted: ``measured`` (from a usage ledger),
``lower_bound`` (list price of what is sent; operations not priced), ``free`` and
``unknown`` (no rate; refused unless the caller allows it).
"""

from __future__ import annotations

import json
import math
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from ..config import ROOT
from ..substrate.conditions import COGNITIVE_V2_CONDITIONS, CaptureMode, RetrievalPolicy

DEFAULT_RATES_PATH = ROOT / "configs" / "campaign_rates.json"
DEFAULT_SAFETY = 1.25
FIDELITY_ORDER = ("free", "measured", "lower_bound", "unknown")
REFUSED_EXIT_CODE = 2


class CampaignRefused(RuntimeError):
    """The campaign may not start. Nothing was run. The CLI exits 2."""

    exit_code = REFUSED_EXIT_CODE


def load_rates(path: Path | None = None) -> dict[str, Any]:
    rates = json.loads((path or DEFAULT_RATES_PATH).read_text(encoding="utf-8"))
    if rates.get("schema_version") != 1:
        raise ValueError(f"unsupported campaign rates schema: {rates.get('schema_version')!r}")
    return rates


def worst_fidelity(values: Iterable[str]) -> str:
    """The least trustworthy of ``values`` (``free`` when there are none)."""
    ranked = [FIDELITY_ORDER.index(value) for value in values]
    return FIDELITY_ORDER[max(ranked, default=0)]


def cents_up(usd: float) -> float:
    """``usd`` rounded up to the cent, ignoring float noise below a thousandth of a cent."""
    return math.ceil(round(usd * 100, 3)) / 100


# ── agent calls ───────────────────────────────────────────────────────────────


def _counts(world: Any) -> tuple[int, int]:
    """(scored checkpoints, events) of a Scenario or a campaign WorldRef."""
    public = getattr(world, "public", None)
    if public is not None:
        events = public.events
        return sum(1 for event in events if event.evaluate), len(events)
    events = getattr(world, "events", None)
    return int(world.checkpoints), int(events if events is not None else world.checkpoints)


def _calls_per_condition(
    world: Any, condition: str, *, agent_trials: int, observation_turns: str, active_calls: int
) -> int:
    checkpoints, events = _counts(world)
    if COGNITIVE_V2_CONDITIONS[condition].retrieval_policy is RetrievalPolicy.ACTIVE_PULL:
        scored = checkpoints * active_calls
    else:
        scored = checkpoints * agent_trials
    # "respond" calls the model on every event as well; the extra calls are unscored.
    unscored = events - checkpoints if observation_turns == "respond" else 0
    return scored + max(unscored, 0)


def estimate_agent_calls(
    scenarios: Iterable[Any],
    conditions: Iterable[str],
    model: str,
    rates: Mapping[str, Any],
    *,
    agent_trials: int = 1,
    observation_turns: str = "silent",
) -> dict[str, Any]:
    """Agent model calls and their cost: ``{usd, calls, fidelity}``.

    A model listed in ``free_models`` costs 0. A model without a rate is ``unknown`` with
    ``usd`` 0, so the caller must refuse or say so.
    """
    conditions = list(conditions)
    active_calls = int(rates.get("active_pull_calls_per_checkpoint", 3))
    per_call = ((rates.get("agent") or {}).get(model) or {}).get("usd_per_call")
    if model in set(rates.get("free_models") or ()):
        fidelity = "free"
    elif per_call:
        fidelity = "measured"
    else:
        fidelity = "unknown"
    calls = 0
    usd = 0.0
    for world in scenarios:
        for condition in conditions:
            n = _calls_per_condition(
                world,
                condition,
                agent_trials=agent_trials,
                observation_turns=observation_turns,
                active_calls=active_calls,
            )
            calls += n
            if fidelity == "measured":
                usd += n * float(per_call.get(condition, per_call["default"]))
    return {"usd": usd, "calls": calls, "fidelity": fidelity}


# ── units ─────────────────────────────────────────────────────────────────────


@dataclass(frozen=True)
class UnitEstimate:
    extraction_usd: float
    agent_usd: float
    sentinel_usd: float
    fidelity: str  # "measured" | "lower_bound" | "free" | "unknown"
    sessions: int = 0
    extraction_runs: int = 0
    agent_calls: int = 0

    @property
    def total_usd(self) -> float:
        return self.extraction_usd + self.agent_usd + self.sentinel_usd

    def to_dict(self) -> dict[str, Any]:
        return {
            "extraction_usd": self.extraction_usd,
            "agent_usd": self.agent_usd,
            "sentinel_usd": self.sentinel_usd,
            "total_usd": self.total_usd,
            "fidelity": self.fidelity,
            "sessions": self.sessions,
            "extraction_runs": self.extraction_runs,
            "agent_calls": self.agent_calls,
        }


def extraction_runs(spec: Any) -> int:
    """How many times one unit extracts its world.

    The runner resets the adapter once per persistent trial, so every automatic-capture
    condition re-extracts every session. Agent trials reuse the primary trial's context.
    """
    return sum(
        1
        for condition in spec.conditions
        if COGNITIVE_V2_CONDITIONS[condition].capture_mode is CaptureMode.AUTOMATIC
    )


def _extraction_rate(spec: Any, rates: Mapping[str, Any]) -> tuple[Mapping[str, Any], str]:
    if spec.adapter in set(rates.get("free_adapters") or ()):
        return {}, "free"
    rate = (rates.get("extraction") or {}).get(spec.adapter)
    if not rate:
        return {}, "unknown"
    return rate, str(rate.get("fidelity", "unknown"))


def extraction_fidelity(spec: Any, rates: Mapping[str, Any]) -> str:
    """The fidelity of ``spec.adapter``'s extraction rate: ``unknown`` when it has none."""
    return _extraction_rate(spec, rates)[1]


def estimate_unit(world: Any, spec: Any, rates: Mapping[str, Any]) -> UnitEstimate:
    """One world, one extraction: sessions x usd_per_session[family] per extraction run, one
    preflight sentinel, and the agent calls of every condition."""
    rate, extraction_fidelity = _extraction_rate(spec, rates)
    runs = extraction_runs(spec) if extraction_fidelity != "free" else 0
    sessions = int(world.sessions)
    extraction_usd = sentinel_usd = 0.0
    if rate and runs:
        per_session = rate.get("usd_per_session") or {}
        family_rate = per_session.get(world.family, per_session.get("default", 0.0))
        extraction_usd = sessions * runs * float(family_rate)
        sentinel_usd = float(rate.get("sentinel_usd", 0.0))
    agent = estimate_agent_calls(
        [world],
        spec.conditions,
        spec.model,
        rates,
        agent_trials=spec.agent_trials,
        observation_turns=getattr(spec, "observation_turns", "silent"),
    )
    fidelities = [agent["fidelity"]]
    if runs or extraction_fidelity == "unknown":
        fidelities.append(extraction_fidelity)
    return UnitEstimate(
        extraction_usd=extraction_usd,
        agent_usd=agent["usd"],
        sentinel_usd=sentinel_usd,
        fidelity=worst_fidelity(fidelities),
        sessions=sessions,
        extraction_runs=runs,
        agent_calls=agent["calls"],
    )


@dataclass(frozen=True)
class CampaignEstimate:
    units: Mapping[str, UnitEstimate]  # unit_id -> estimate, plan order
    worlds: int = 0
    extractions: int = 1
    agent_trials: int = 1
    by_family: Mapping[str, float] = field(default_factory=dict)

    @property
    def total_usd(self) -> float:
        return sum(unit.total_usd for unit in self.units.values())

    @property
    def fidelity(self) -> str:
        return worst_fidelity(unit.fidelity for unit in self.units.values())

    def to_dict(self) -> dict[str, Any]:
        return {
            "total_usd": self.total_usd,
            "fidelity": self.fidelity,
            "units": len(self.units),
            "worlds": self.worlds,
            "extractions": self.extractions,
            "agent_trials": self.agent_trials,
            "by_family": dict(self.by_family),
            "extraction_usd": sum(u.extraction_usd for u in self.units.values()),
            "sentinel_usd": sum(u.sentinel_usd for u in self.units.values()),
            "agent_usd": sum(u.agent_usd for u in self.units.values()),
        }


def estimate_campaign(
    units: Iterable[Any], spec: Any, rates: Mapping[str, Any]
) -> CampaignEstimate:
    """Estimates for ``units`` (planned UnitSpecs), keyed by unit id in plan order."""
    estimates: dict[str, UnitEstimate] = {}
    by_family: dict[str, float] = {}
    worlds: set[str] = set()
    for unit in units:
        estimate = estimate_unit(unit.world, spec, rates)
        estimates[unit.unit_id] = estimate
        worlds.add(unit.world.world_id)
        by_family[unit.world.family] = by_family.get(unit.world.family, 0.0) + estimate.total_usd
    return CampaignEstimate(
        units=estimates,
        worlds=len(worlds),
        extractions=spec.effective_extractions,
        agent_trials=spec.agent_trials,
        by_family=by_family,
    )


@dataclass(frozen=True)
class UnitLimits:
    max_extraction_tokens: int | None
    max_inference_cost_usd: float | None


def unit_limits(
    estimate: UnitEstimate,
    remaining_usd: float | None,
    rates: Mapping[str, Any],
    spec: Any,
) -> UnitLimits:
    """Per-unit hard limits from the unit estimate and what is left under the cap.

    - extraction tokens: ``min(sessions x runs x max_tokens_per_session,
      (remaining - agent - sentinel) / usd_per_token)``, and the spec's own limit;
    - agent cost: ``min(2 x agent estimate, remaining - extraction - sentinel)``, and the
      spec's own limit. A free agent gets no limit.

    A value of 0 or less means the unit cannot run inside the cap.
    """
    rate, _ = _extraction_rate(spec, rates)
    tokens: int | None = getattr(spec, "max_extraction_tokens", None)
    per_session = rate.get("max_tokens_per_session")
    if estimate.extraction_runs and per_session:
        planned = estimate.sessions * estimate.extraction_runs * int(per_session)
        tokens = planned if tokens is None else min(tokens, planned)
    usd_per_token = rate.get("usd_per_token")
    if estimate.extraction_runs and usd_per_token and remaining_usd is not None:
        affordable = (remaining_usd - estimate.agent_usd - estimate.sentinel_usd) / float(
            usd_per_token
        )
        affordable_tokens = max(math.floor(round(affordable, 6)), 0)  # float noise only
        tokens = affordable_tokens if tokens is None else min(tokens, affordable_tokens)
    cost: float | None = getattr(spec, "max_inference_cost_usd", None)
    if estimate.agent_usd > 0:
        limit = 2 * estimate.agent_usd
        if remaining_usd is not None:
            limit = min(limit, remaining_usd - estimate.extraction_usd - estimate.sentinel_usd)
        cost = limit if cost is None else min(cost, limit)
    return UnitLimits(max_extraction_tokens=tokens, max_inference_cost_usd=cost)


# ── spend ─────────────────────────────────────────────────────────────────────


def read_usage_ledger(path: Path) -> dict[str, Any] | None:
    """Sum of ``provider_cost_usd`` (or Bedrock token estimate) in a server usage log.

    Returns ``{usd, calls, source}`` or None when there is no log. Lines cut short by a
    crash are skipped.
    """
    from ..providers.bedrock import estimate_bedrock_cost, is_bedrock_model_id

    if not path.exists():
        return None
    usd = 0.0
    calls = 0
    for line in path.read_text(errors="replace").splitlines():
        try:
            rec = json.loads(line)
            if not isinstance(rec, dict):
                continue
            raw_cost = rec.get("provider_cost_usd")
            if raw_cost is not None:
                usd += float(raw_cost)
            elif rec.get("kind") != "embedding":
                model = str(rec.get("model") or "")
                pt = int(rec.get("prompt_tokens") or 0)
                ct = int(rec.get("completion_tokens") or 0)
                if (pt or ct) and (is_bedrock_model_id(model) or rec.get("provider") == "bedrock"):
                    est = estimate_bedrock_cost(
                        model,
                        pt,
                        ct,
                        cached_tokens=int(rec.get("cached_prompt_tokens") or 0),
                        cache_write_tokens=int(rec.get("cache_write_tokens") or 0),
                    )
                    if est is not None:
                        usd += est
        except (json.JSONDecodeError, AttributeError, TypeError, ValueError):
            continue
        calls += 1
    return {"usd": usd, "calls": calls, "source": "server-ledger"}


# ── guard ─────────────────────────────────────────────────────────────────────


def _usd(value: float, fidelity: str) -> str:
    text = f"${value:.2f}"
    return f"at least {text}" if fidelity == "lower_bound" else text


def render_estimate(
    estimate: CampaignEstimate,
    cap_usd: float | None,
    *,
    spent_usd: float = 0.0,
    resumed: bool = False,
) -> str:
    """The text printed before anything runs."""
    data = estimate.to_dict()
    scope = "remaining " if resumed else ""
    headline = (
        f"Estimated {_usd(data['total_usd'], estimate.fidelity)} for {data['units']} "
        f"{scope}units ({data['worlds']} worlds x {data['extractions']} extractions, "
        f"{data['agent_trials']} agent trials). Fidelity: {estimate.fidelity}."
    )
    parts = (
        f"  extraction ${data['extraction_usd']:.2f}, sentinels ${data['sentinel_usd']:.2f}, "
        f"agent ${data['agent_usd']:.2f}"
    )
    lines = [headline, parts]
    for family, usd in sorted(estimate.by_family.items()):
        lines.append(f"  {family}: ${usd:.2f}")
    if spent_usd:
        lines.append(f"Already spent in this campaign: ${spent_usd:.2f}.")
    lines.append(f"Cap {'none' if cap_usd is None else f'${cap_usd:.2f}'}.")
    if estimate.fidelity == "unknown":
        lines.append("Some costs have no rate in configs/campaign_rates.json; they count as $0.")
    return "\n".join(lines)


def check_acknowledgement(
    estimate: CampaignEstimate,
    acknowledged_usd: float | None,
    cap_usd: float | None,
    *,
    spent_usd: float = 0.0,
    allow_unknown: bool = False,
    rendered: str = "",
    safety: float = DEFAULT_SAFETY,
    cap_flag: str = "--max-campaign-usd",
    headroom_usd: float = 0.0,
) -> None:
    """Raise :class:`CampaignRefused` unless the campaign may start.

    ``cap_flag`` names the cap option in the messages (the budget sweep's is
    ``--max-sweep-usd``). ``headroom_usd`` is added to the required cap: the budget sweep's
    guard headroom, one conservative call per runner run.

    - A free campaign ($0, fidelity ``free``) needs nothing.
    - An ``unknown`` fidelity is refused unless ``allow_unknown``.
    - Otherwise the acknowledgement must be at least the estimate rounded up to the cent, and
      the cap must be given and be at least :func:`required_cap`: spend so far, plus the
      estimate, plus the margin the between-unit rule (:func:`must_stop_before`) keeps for the
      largest unit. A smaller cap would stop the campaign before its last unit even when every
      unit costs exactly its estimate.
    """
    total = estimate.total_usd
    prefix = f"{rendered}\n" if rendered else ""
    if total == 0 and estimate.fidelity == "free":
        return
    if estimate.fidelity == "unknown" and not allow_unknown:
        raise CampaignRefused(
            f"{prefix}Nothing was run. Some costs have no rate; add them to "
            "configs/campaign_rates.json, or allow unknown costs explicitly."
        )
    needed = cents_up(total)
    required = required_cap(
        estimate, spent_usd=spent_usd, safety=safety, headroom_usd=headroom_usd
    )
    if acknowledged_usd is None:
        raise CampaignRefused(
            f"{prefix}Nothing was run. Re-run with --acknowledge-estimate {needed:.2f} to start "
            f"(and a cap of at least {cap_flag} {required:.2f})."
        )
    if acknowledged_usd < needed:
        raise CampaignRefused(
            f"{prefix}Nothing was run. The acknowledgement ${acknowledged_usd:.2f} is below the "
            f"estimate ${needed:.2f}."
        )
    if cap_usd is None:
        raise CampaignRefused(
            f"{prefix}Nothing was run. A paid campaign needs a cap of at least ${required:.2f} "
            f"({cap_flag})."
        )
    if cap_usd < required:
        headroom = f" plus the ${headroom_usd:.2f} guard headroom" if headroom_usd else ""
        raise CampaignRefused(
            f"{prefix}Nothing was run. The cap ${cap_usd:.2f} is below the spend so far plus "
            f"the estimate plus the {safety:g}x margin on the largest unit{headroom} "
            f"(${required:.2f})."
        )


def required_cap(
    estimate: CampaignEstimate,
    *,
    spent_usd: float = 0.0,
    safety: float = DEFAULT_SAFETY,
    headroom_usd: float = 0.0,
) -> float:
    """The smallest cap with which every unit can run if each costs its estimate.

    The last unit runs only when ``spent + safety x its estimate <= cap``; with every unit at
    its estimate that is ``spent + total + (safety - 1) x last``. The largest unit stands in
    for the last one, since resumes can reorder what is left. ``headroom_usd`` (the budget
    sweep's guard headroom: one conservative call per runner run, so no run's guard refuses
    its last calls) is added on top. Rounded up to the cent.
    """
    largest = max((unit.total_usd for unit in estimate.units.values()), default=0.0)
    return cents_up(spent_usd + estimate.total_usd + (safety - 1) * largest + headroom_usd)


def must_stop_before(
    spent_usd: float, unit: UnitEstimate, cap_usd: float | None, safety: float = DEFAULT_SAFETY
) -> bool:
    """True when running the next unit could pass the cap."""
    if cap_usd is None:
        return False
    return spent_usd + safety * unit.total_usd > cap_usd
