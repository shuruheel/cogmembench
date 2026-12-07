from __future__ import annotations

import math
import statistics
from collections import defaultdict
from statistics import NormalDist
from typing import Any

from .judged_columns import require_complete_judged


def paired_world_differences(
    rows: list[dict[str, Any]],
    *,
    metric: str,
    treatment: str,
    baseline: str,
    tier_field: str = "difficulty_tier",
) -> dict[str, list[float]]:
    cells: dict[tuple[str, str, str, str], list[float]] = defaultdict(list)
    for row in rows:
        if not row.get("valid", True) or not row.get("scenario_id"):
            continue
        value = row.get("evaluation", {}).get("metrics", {}).get(metric)
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            continue
        key = (
            str(row.get(tier_field, "unspecified")),
            str(row["scenario_id"]),
            str(row.get("model", "unspecified")),
            str(row.get("repetition", "unspecified")),
        )
        cells[(str(row.get("condition")), *key)].append(float(value))
    treatment_keys = {key[1:] for key in cells if key[0] == treatment}
    baseline_keys = {key[1:] for key in cells if key[0] == baseline}
    result: dict[str, list[float]] = defaultdict(list)
    for tier, world, model, repetition in sorted(treatment_keys & baseline_keys):
        treatment_values = cells[(treatment, tier, world, model, repetition)]
        baseline_values = cells[(baseline, tier, world, model, repetition)]
        result[tier].append(
            statistics.mean(treatment_values) - statistics.mean(baseline_values)
        )
    return dict(result)


def required_paired_worlds(
    *,
    minimum_effect: float,
    paired_sd: float,
    alpha: float = 0.05,
    power: float = 0.8,
    comparisons: int = 1,
) -> int:
    """Normal-approximation sample size for a two-sided paired contrast."""
    if minimum_effect <= 0 or paired_sd < 0:
        raise ValueError("minimum_effect must be positive and paired_sd non-negative")
    if not 0 < alpha < 1 or not 0 < power < 1 or comparisons <= 0:
        raise ValueError("invalid alpha, power, or comparisons")
    if paired_sd == 0:
        return 2
    adjusted_alpha = alpha / comparisons
    z_alpha = NormalDist().inv_cdf(1 - adjusted_alpha / 2)
    z_power = NormalDist().inv_cdf(power)
    return max(2, math.ceil(((z_alpha + z_power) * paired_sd / minimum_effect) ** 2))


def build_power_analysis(
    rows: list[dict[str, Any]],
    *,
    metric: str,
    treatment: str,
    baseline: str,
    minimum_effect: float,
    alpha: float = 0.05,
    target_power: float = 0.8,
    comparisons: int = 1,
    tier_field: str = "difficulty_tier",
    assumed_sd: float | None = None,
    frozen_pilot: bool = False,
    minimum_pilot_pairs: int = 12,
    design_extractions: tuple[int, ...] | None = None,
    design_agent_trials: tuple[int, ...] = (1,),
    contrast: str = "one-extracted",
    extraction_variance: float | None = None,
    agent_variance: float | None = None,
) -> dict[str, Any]:
    require_complete_judged(rows, metric)
    differences = paired_world_differences(
        rows,
        metric=metric,
        treatment=treatment,
        baseline=baseline,
        tier_field=tier_field,
    )
    tiers = sorted(differences) or ["all"]
    estimates: dict[str, Any] = {}
    ready = frozen_pilot
    for tier in tiers:
        values = differences.get(tier, [])
        observed_sd = statistics.stdev(values) if len(values) > 1 else None
        sd = assumed_sd if assumed_sd is not None else observed_sd
        if len(values) < minimum_pilot_pairs:
            ready = False
        if sd is None:
            estimates[tier] = {
                "pilot_pairs": len(values),
                "observed_mean_difference": statistics.mean(values) if values else None,
                "observed_paired_sd": observed_sd,
                "planning_sd": None,
                "required_worlds": None,
                "status": "insufficient_variance_estimate",
            }
            ready = False
            continue
        estimates[tier] = {
            "pilot_pairs": len(values),
            "observed_mean_difference": statistics.mean(values) if values else None,
            "observed_paired_sd": observed_sd,
            "planning_sd": sd,
            "required_worlds": required_paired_worlds(
                minimum_effect=minimum_effect,
                paired_sd=sd,
                alpha=alpha,
                power=target_power,
                comparisons=comparisons,
            ),
            "status": (
                "frozen_pilot_estimate"
                if frozen_pilot and len(values) >= minimum_pilot_pairs
                else "provisional"
            ),
        }
    result = {
        "schema_version": 1,
        "method": "two-sided paired normal approximation at the scenario/world unit",
        "metric": metric,
        "contrast": {"treatment": treatment, "baseline": baseline},
        "tier_field": tier_field,
        "minimum_effect": minimum_effect,
        "alpha_familywise": alpha,
        "target_power": target_power,
        "multiplicity": {
            "method": "Bonferroni",
            "comparisons": comparisons,
            "per_comparison_alpha": alpha / comparisons,
        },
        "minimum_pilot_pairs_per_tier": minimum_pilot_pairs,
        "frozen_pilot": frozen_pilot,
        "publication_ready": ready and all(
            estimate["required_worlds"] is not None for estimate in estimates.values()
        ),
        "tiers": estimates,
        "interpretation": (
            "Publication sample-size input from a frozen pilot."
            if ready
            else "Provisional planning output; do not freeze publication sample sizes from it."
        ),
    }
    if design_extractions:
        result["design"] = _design_section(
            rows,
            metric=metric,
            treatment=treatment,
            baseline=baseline,
            design_extractions=tuple(design_extractions),
            design_agent_trials=tuple(design_agent_trials),
            contrast=contrast,
            minimum_effect=minimum_effect,
            alpha=alpha,
            target_power=target_power,
            comparisons=comparisons,
            extraction_variance=extraction_variance,
            agent_variance=agent_variance,
        )
    return result


# ── Design power by extractions and agent trials (world-clustered) ──────────────────────────

CONTRASTS = ("one-extracted", "both-extracted", "same-graph")


def design_variance(
    *,
    interaction: float,
    extraction: float,
    agent: float,
    extractions: int,
    agent_trials: int,
    contrast: str,
    control_agent: float | None = None,
) -> float:
    """Variance of one world's paired difference for a design with E extractions, A trials.

    - one-extracted (system vs a control with no extraction):
      tau2 + s2e/E + s2a/(E*A) + s2a_control/A
    - both-extracted (two builds, separate extractions): tau2 + 2*s2e/E + 2*s2a/(E*A)
    - same-graph (one saved graph read two ways): tau2 + 2*s2a/(E*A)
    """
    if contrast not in CONTRASTS:
        raise ValueError(f"unknown contrast {contrast!r}; choose from {', '.join(CONTRASTS)}")
    if extractions < 1 or agent_trials < 1:
        raise ValueError("extractions and agent_trials must be at least one")
    if min(interaction, extraction, agent) < 0:
        raise ValueError("variance components must be non-negative")
    e, a = extractions, agent_trials
    if contrast == "one-extracted":
        control = agent if control_agent is None else control_agent
        return interaction + extraction / e + agent / (e * a) + control / a
    if contrast == "both-extracted":
        return interaction + 2 * extraction / e + 2 * agent / (e * a)
    return interaction + 2 * agent / (e * a)


def _z(alpha: float, power: float, comparisons: int) -> tuple[float, float]:
    if not 0 < alpha < 1 or not 0 < power < 1 or comparisons <= 0:
        raise ValueError("invalid alpha, power, or comparisons")
    z_alpha = NormalDist().inv_cdf(1 - alpha / comparisons / 2)
    return z_alpha, NormalDist().inv_cdf(power)


def required_worlds_for_design(
    minimum_effect: float,
    variance: float,
    *,
    alpha: float = 0.05,
    power: float = 0.8,
    comparisons: int = 1,
) -> int:
    """Worlds for a two-sided paired test, with Guenther's small-sample term.

    ``n = ceil((z_{a/2} + z_b)^2 V / delta^2 + z_{a/2}^2 / 2)``, at least 2.
    """
    if minimum_effect <= 0 or variance < 0:
        raise ValueError("minimum_effect must be positive and variance non-negative")
    z_alpha, z_power = _z(alpha, power, comparisons)
    n = (z_alpha + z_power) ** 2 * variance / minimum_effect**2 + z_alpha**2 / 2
    return max(2, math.ceil(n - 1e-9))


def minimum_detectable_effect(
    n_worlds: int,
    variance: float,
    *,
    alpha: float = 0.05,
    power: float = 0.8,
    comparisons: int = 1,
) -> float | None:
    """Inverse of :func:`required_worlds_for_design`: ``(z_a/2 + z_b) sqrt(V / (n - z^2/2))``."""
    if variance < 0:
        raise ValueError("variance must be non-negative")
    z_alpha, z_power = _z(alpha, power, comparisons)
    effective = n_worlds - z_alpha**2 / 2
    if effective <= 0:
        return None
    return (z_alpha + z_power) * math.sqrt(variance / effective)


def _extracted_arms(contrast: str) -> int:
    return {"one-extracted": 1, "both-extracted": 2, "same-graph": 0}[contrast]


def optimal_extractions(
    *,
    interaction: float,
    extraction: float,
    agent: float,
    agent_trials: int,
    cost_per_world_usd: float,
    cost_per_extraction_usd: float,
    contrast: str,
    control_agent: float | None = None,
) -> float | None:
    """E that minimises n(E) * (c_w + k E c_e), with k the number of extracted arms.

    Writing V(E) = T + k B / E, with B = s2e + s2a/A and T the part that does not shrink
    with E, the optimum is E* = sqrt(B c_w / (T c_e)). ``None`` when nothing is extracted or
    T is zero (then more extractions always pay).
    """
    k = _extracted_arms(contrast)
    if k == 0 or cost_per_extraction_usd <= 0:
        return None
    if contrast == "one-extracted":
        control = agent if control_agent is None else control_agent
        fixed = interaction + control / agent_trials
    else:
        fixed = interaction
    shrinking = extraction + agent / agent_trials
    if fixed <= 0:
        return None
    return math.sqrt(shrinking * cost_per_world_usd / (fixed * cost_per_extraction_usd))


def build_design_power(
    components: dict[str, float | None],
    *,
    effects: tuple[float, ...] | list[float],
    extractions: tuple[int, ...] | list[int],
    agent_trials: tuple[int, ...] | list[int],
    contrast: str,
    alpha: float = 0.05,
    power: float = 0.8,
    comparisons: int = 1,
    observed_worlds: int | None = None,
    costs: dict[str, float] | None = None,
) -> dict[str, Any]:
    """Required worlds and MDE for each (E, A), from variance components.

    ``components`` holds ``interaction`` (tau2), ``extraction`` (s2e), ``agent`` (s2a) and
    optionally ``control_agent``. ``costs`` may hold ``per_world_usd`` (agent and fixed
    cost per world) and ``per_extraction_usd``.
    """
    interaction = float(components.get("interaction") or 0.0)
    extraction = float(components.get("extraction") or 0.0)
    agent = float(components.get("agent") or 0.0)
    control_agent = components.get("control_agent")
    control_agent = agent if control_agent is None else float(control_agent)
    k = _extracted_arms(contrast)
    rows = []
    for e in extractions:
        for a in agent_trials:
            variance = design_variance(
                interaction=interaction,
                extraction=extraction,
                agent=agent,
                extractions=e,
                agent_trials=a,
                contrast=contrast,
                control_agent=control_agent,
            )
            required = {
                f"{effect:g}": required_worlds_for_design(
                    effect, variance, alpha=alpha, power=power, comparisons=comparisons
                )
                for effect in effects
            }
            row: dict[str, Any] = {
                "extractions": e,
                "agent_trials": a,
                "variance": variance,
                "required_worlds": required,
                "mde_at_observed": (
                    minimum_detectable_effect(
                        observed_worlds,
                        variance,
                        alpha=alpha,
                        power=power,
                        comparisons=comparisons,
                    )
                    if observed_worlds
                    else None
                ),
            }
            if costs:
                per_world = float(costs.get("per_world_usd", 0.0)) * a
                per_extraction = float(costs.get("per_extraction_usd", 0.0))
                row["cost_usd"] = {
                    key: n * (per_world + k * e * per_extraction) for key, n in required.items()
                }
                row["extractions_needed"] = {key: n * k * e for key, n in required.items()}
            rows.append(row)
    result: dict[str, Any] = {
        "method": "two-sided paired normal approximation with Guenther's small-sample term",
        "contrast": contrast,
        "components": {
            "interaction": interaction,
            "extraction": extraction,
            "agent": agent,
            "control_agent": control_agent,
        },
        "effects": list(effects),
        "alpha": alpha,
        "power": power,
        "comparisons": comparisons,
        "observed_worlds": observed_worlds,
        "rows": rows,
    }
    if costs:
        result["costs"] = dict(costs)
        result["optimal_extractions"] = {
            str(a): optimal_extractions(
                interaction=interaction,
                extraction=extraction,
                agent=agent,
                agent_trials=a,
                cost_per_world_usd=float(costs.get("per_world_usd", 0.0)),
                cost_per_extraction_usd=float(costs.get("per_extraction_usd", 0.0)),
                contrast=contrast,
                control_agent=control_agent,
            )
            for a in agent_trials
        }
    return result


def _design_section(
    rows: list[dict[str, Any]],
    *,
    metric: str,
    treatment: str,
    baseline: str,
    design_extractions: tuple[int, ...],
    design_agent_trials: tuple[int, ...],
    contrast: str,
    minimum_effect: float,
    alpha: float,
    target_power: float,
    comparisons: int,
    extraction_variance: float | None = None,
    agent_variance: float | None = None,
) -> dict[str, Any]:
    """Required worlds by extractions E and agent trials A, from world-clustered rows.

    A variance term the rows cannot identify (one extraction per world, one agent trial per
    extraction) is not set to zero: it is taken from ``extraction_variance`` or
    ``agent_variance`` when given, and otherwise the table is withheld for any E > 1 or A > 1
    that would need it, with a warning.
    """
    from .world_paired import (
        collapse_extractions,
        contrast_components,
        observations_from_rows,
        variance_components,
        world_differences,
    )

    # Like paired_world_differences: rows without a stored numeric metric are left out.
    scored = [
        row
        for row in rows
        if row.get("scenario_id")
        and not isinstance(row.get("evaluation", {}).get("metrics", {}).get(metric), bool)
        and isinstance(row.get("evaluation", {}).get("metrics", {}).get(metric), (int, float))
    ]
    try:
        treatment_obs = observations_from_rows(
            scored, arm=treatment, metric=metric, condition=treatment
        )
        baseline_obs = observations_from_rows(
            scored, arm=baseline, metric=metric, condition=baseline
        )
    except ValueError as error:
        return {"table": None, "warnings": [f"design section not computed: {error}"]}
    if contrast == "one-extracted":
        # The baseline does not extract: extraction keys a campaign stamped on it are agent
        # trials.
        baseline_obs = collapse_extractions(baseline_obs)
    treatment_components = variance_components(treatment_obs, agent_variance=agent_variance)
    baseline_components = variance_components(baseline_obs, agent_variance=agent_variance)
    paired = world_differences(treatment_obs, baseline_obs)
    contrast_result = contrast_components(
        treatment_obs,
        baseline_obs,
        paired,
        treatment_components=treatment_components,
        baseline_components=baseline_components,
        treatment_extraction_variance=extraction_variance,
        baseline_extraction_variance=(0.0 if contrast == "one-extracted" else extraction_variance),
    )
    warnings = list(paired.warnings)
    extraction = treatment_components.extraction
    if extraction is None or treatment_components.extraction_label != "extraction":
        extraction = extraction_variance
    agent = treatment_components.agent
    needs_extraction = contrast != "same-graph" and max(design_extractions) > 1
    needs_agent = max(design_agent_trials) > 1 or needs_extraction
    withheld = []
    if extraction is None and needs_extraction:
        withheld.append("extraction")
        warnings.append(
            "extraction variance is not identifiable (one extraction per world) and none was "
            "given; the table for E > 1 would be optimistic and is not shown"
        )
    if agent is None and needs_agent:
        withheld.append("agent")
        warnings.append(
            "agent variance is not identifiable (one agent trial per extraction) and none was "
            "given; the table for A > 1 or E > 1 would be optimistic and is not shown"
        )
    upper_bound = contrast_result.get("interaction_is_upper_bound")
    if upper_bound:
        warnings.append("the interaction is an upper bound (a noise term was left out)")
    section: dict[str, Any] = {
        "treatment_components": treatment_components.as_dict(),
        "baseline_components": baseline_components.as_dict(),
        "contrast_components": contrast_result,
        "interaction_is_upper_bound": upper_bound,
        "warnings": warnings,
    }
    if contrast_result.get("interaction") is None or withheld:
        section["table"] = None
        if withheld:
            section["withheld_for"] = withheld
        return section
    section["table"] = build_design_power(
        {
            "interaction": contrast_result["interaction"],
            "extraction": extraction or 0.0,
            "agent": agent or 0.0,
            "control_agent": (
                baseline_components.agent if baseline_components.agent is not None else agent
            ),
        },
        effects=(minimum_effect,),
        extractions=design_extractions,
        agent_trials=design_agent_trials,
        contrast=contrast,
        alpha=alpha,
        power=target_power,
        comparisons=comparisons,
        observed_worlds=len(paired.differences),
    )
    return section
    section["table"] = build_design_power(
        {
            "interaction": contrast_result["interaction"],
            "extraction": treatment_components.extraction or 0.0,
            "agent": treatment_components.agent or 0.0,
            "control_agent": baseline_components.agent,
        },
        effects=(minimum_effect,),
        extractions=design_extractions,
        agent_trials=design_agent_trials,
        contrast=contrast,
        alpha=alpha,
        power=target_power,
        comparisons=comparisons,
        observed_worlds=len(paired.differences),
    )
    return section
