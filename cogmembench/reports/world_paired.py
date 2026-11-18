"""Paired comparison of two arms by world, with variance components (stdlib only).

The world is the unit of analysis. An arm's score on a world is the mean over its
extractions of the mean over agent trials, so each extraction weighs the same within a world
and each world weighs the same overall. Model (nested random effects, per arm):

    y_wea = mu + u_w + v_we + e_wea

with world variance sigma2_w, extraction variance sigma2_e and agent variance sigma2_a,
estimated by the method of moments. Unbalanced designs are handled with exact expected
mean-square coefficients rather than harmonic means.
"""

from __future__ import annotations

import itertools
import json
import math
import random
import statistics
from collections import defaultdict
from collections.abc import Iterable, Mapping
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

from ..evaluators import trial_io
from ..evaluators.outcome_v2 import SCORING_VERSION, SCORING_VERSIONS
from .judged_columns import require_complete_judged

DEFAULT_METRIC = "answer_accuracy"
JUDGED_METRICS = frozenset({"answer_accuracy_judged"})
TIE_TOLERANCE = 1e-12


@dataclass(frozen=True)
class Observation:
    family: str
    world: str
    arm: str
    extraction: str
    agent_trial: int
    value: float
    # The world's public hash when the row carried one. Two rows that share an id but not
    # a hash are different worlds (the bank and nickname worlds share ids); pairing refuses
    # them rather than merge them under one id.
    world_hash: str | None = None


def check_world_hashes(*arms: Iterable[Observation]) -> None:
    """Refuse observations where one world id carries two public hashes.

    Pairing keys worlds by id; every hashed observation of an id, in every arm given, must
    name the same world. Observations without a hash (older rows) are not checked.
    """
    seen: dict[str, str] = {}
    for arm in arms:
        for row in arm:
            if row.world_hash is None:
                continue
            previous = seen.setdefault(row.world, row.world_hash)
            if previous != row.world_hash:
                raise trial_io.HashMismatch(
                    f"world {row.world} appears with two public hashes "
                    f"({previous[:12]}, {row.world_hash[:12]}); these are different worlds "
                    "that share an id. Analyse each world set separately."
                )


@dataclass
class PairedWorlds:
    worlds: list[str]
    families: list[str]
    differences: list[float]
    treatment_means: list[float]
    baseline_means: list[float]
    treatment_extractions: list[int]
    baseline_extractions: list[int]
    pair_on: str
    warnings: list[str] = field(default_factory=list)


@dataclass
class Components:
    """Variance components of one arm. ``None`` means not identifiable from the data."""

    worlds: int
    observations: int
    agent: float | None
    extraction: float | None
    extraction_label: str
    world: float | None
    world_label: str
    mean_extractions: float
    mean_agent_trials: float
    reasons: dict[str, str] = field(default_factory=dict)
    truncated: list[str] = field(default_factory=list)
    borrowed: dict[str, float] = field(default_factory=dict)

    def as_dict(self) -> dict[str, Any]:
        return asdict(self)


# ── loading ──────────────────────────────────────────────────────────────────


def _metric_value(evaluation: Mapping[str, Any], metric: str) -> float | None:
    value = (evaluation or {}).get("metrics", {}).get(metric)
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    return float(value)


def _replicate_answers(row: Mapping[str, Any], k: int) -> dict[str, Any]:
    from ..runners.cognitive_v2 import replicate_trial

    return replicate_trial(dict(row), k)


def observations_from_rows(
    rows: Iterable[Mapping[str, Any]],
    *,
    arm: str,
    metric: str = DEFAULT_METRIC,
    scoring_version: str = SCORING_VERSION,
    extraction: str | None = None,
    condition: str | None = None,
    scenarios: Mapping[str, Any] | None = None,
    judge: Any = None,
    missing: list[dict[str, Any]] | None = None,
) -> list[Observation]:
    """Observations for one arm from trial rows (raw or evaluated).

    The stored ``evaluation.metrics[metric]`` is used when present. Otherwise the row is
    rescored through ``trial_io.rescore`` against ``scenarios[scenario_id]``, and the row is
    matched to that world by ``trial_io.match_trials`` (a different public hash raises
    ``HashMismatch``). Agent replicates
    (``evaluation_replicates`` or ``answer_replicates``) become agent trials 1..A-1. Invalid
    rows are skipped and appended to ``missing`` when it is given.

    A stored evaluation is used only when its ``scoring_version`` is this one; otherwise the
    row is rescored, or refused when no scenario is given. A judged metric read from stored
    evaluations needs every valid row's judged score complete (``require_complete_judged``). A row without ``extraction_index``
    takes the key ``extraction`` (default ``x0``); two such rows for one world and condition
    would merge two extractions into one cell, so they are refused: pass each run separately
    with its own ``extraction`` key.
    """
    if scoring_version not in SCORING_VERSIONS:
        raise ValueError(f"unknown scoring version: {scoring_version}")
    rows = [row for row in rows if condition is None or row.get("condition") == condition]
    if judge is None:
        require_complete_judged(rows, metric)
    observations: list[Observation] = []
    unkeyed: set[tuple[str, Any, str]] = set()
    for row in rows:
        if not row.get("valid", True):
            if missing is not None:
                missing.append(
                    {
                        "arm": arm,
                        "world": row.get("scenario_id"),
                        "condition": row.get("condition"),
                        "error": row.get("error"),
                    }
                )
            continue
        world = str(row["scenario_id"])
        family = str(row.get("family", "unspecified"))
        if "extraction_index" in row:
            key = f"x{int(row['extraction_index'])}"
        elif extraction is not None:
            key = str(extraction)
        else:
            key = "x0"
        if "extraction_index" not in row:
            cell = (world, row.get("condition"), key)
            if cell in unkeyed:
                raise ValueError(
                    f"several rows for world {world} ({row.get('condition')}) carry no "
                    f"extraction_index and share the key {key!r}; they would be merged into "
                    "one extraction. Load each run separately with its own extraction key."
                )
            unkeyed.add(cell)
        stored_evaluation = row.get("evaluation") or {}
        stored = _metric_value(stored_evaluation, metric)
        stored_version = stored_evaluation.get("scoring_version")
        if stored is not None and stored_version != scoring_version:
            if scenarios is None or world not in scenarios:
                raise ValueError(
                    f"row for {world} was scored with {stored_version!r}, not "
                    f"{scoring_version!r}; give the scenarios to rescore it"
                )
            stored = None  # rescore below
        world_hash = row.get("scenario_public_hash")
        evaluations: list[Mapping[str, Any]]
        if stored is not None:
            if scenarios is not None and world in scenarios:
                try:
                    trial_io.match_trials([dict(row)], [scenarios[world]])
                except trial_io.HashMismatch as error:
                    raise trial_io.HashMismatch(
                        f"row for {world} was run on another version of the world: {error}"
                    ) from error
                world_hash = world_hash or scenarios[world].public_hash()
            evaluations = [row["evaluation"], *(row.get("evaluation_replicates") or [])]
        else:
            if metric in JUDGED_METRICS and judge is None:
                raise ValueError(
                    f"{metric} is not stored on the rows; give verdicts (a judge) to rescore"
                )
            if scenarios is None or world not in scenarios:
                raise ValueError(f"row for {world} has no stored {metric} and no scenario")
            try:
                ((trial, scenario),) = trial_io.match_trials([dict(row)], [scenarios[world]])
            except trial_io.HashMismatch as error:
                raise trial_io.HashMismatch(
                    f"row for {world} was run on another version of the world: {error}"
                ) from error
            world_hash = scenario.public_hash()
            evaluations = [
                trial_io.rescore(trial, scenario, judge=judge, scoring_version=scoring_version)
            ]
            replicates = row.get("answer_replicates") or {}
            count = min((len(values) for values in replicates.values()), default=0)
            for k in range(1, count + 1):
                evaluations.append(
                    trial_io.rescore(
                        _replicate_answers(trial, k),
                        scenario,
                        judge=judge,
                        scoring_version=scoring_version,
                    )
                )
        for index, evaluation in enumerate(evaluations):
            value = _metric_value(evaluation, metric)
            if value is None:
                if metric in JUDGED_METRICS:
                    raise ValueError(f"{metric} is missing on a row for {world}")
                continue
            observations.append(
                Observation(
                    family,
                    world,
                    arm,
                    key,
                    index,
                    value,
                    str(world_hash) if world_hash else None,
                )
            )
    check_world_hashes(observations)
    return observations


def observations_from_replay_file(
    path: str | Path,
    *,
    arm_label: str,
    replay_arm: str,
    metric: str = DEFAULT_METRIC,
    family: str | None = None,
    extraction: str = "x0",
    scenarios: Mapping[str, Any] | None = None,
    scoring_version: str = SCORING_VERSION,
) -> list[Observation]:
    """Observations from one RD1 replay JSON: one saved graph, trials as agent trials.

    The file holds ``world``, ``scoring_version`` and ``arms[replay_arm]["trials"]``, each
    trial with ``metrics[metric]``. The scores were computed when the replay ran, so the
    file's scoring version must be ``scoring_version``. With ``scenarios`` the file's
    ``scenario_public_hash`` is checked and the family is taken from the world.
    """
    document = json.loads(Path(path).read_text(encoding="utf-8"))
    version = document.get("scoring_version")
    if version != scoring_version:
        raise ValueError(f"{path}: replay scored with {version!r}, not {scoring_version!r}")
    world = str(document["world"])
    if scenarios is not None:
        if world not in scenarios:
            raise ValueError(f"{path}: no scenario for {world}")
        scenario = scenarios[world]
        if document.get("scenario_public_hash") != scenario.public_hash():
            raise ValueError(f"{path}: replay was run on another version of {world}")
        family = family or scenario.public.family
    arms = document.get("arms") or {}
    if replay_arm not in arms:
        raise ValueError(f"{path}: no replay arm {replay_arm!r} (has {', '.join(sorted(arms))})")
    observations = []
    for index, trial in enumerate(arms[replay_arm].get("trials") or []):
        value = _metric_value(trial, metric)
        if value is None and metric in trial:
            value = _metric_value({"metrics": {metric: trial[metric]}}, metric)
        if value is None:
            raise ValueError(f"{path}: trial {index} of {replay_arm} has no {metric}")
        observations.append(
            Observation(
                family or "unspecified",
                world,
                arm_label,
                extraction,
                index,
                value,
                document.get("scenario_public_hash"),
            )
        )
    return observations


# ── means and pairing ────────────────────────────────────────────────────────


def _cells(observations: Iterable[Observation]) -> dict[str, dict[str, list[float]]]:
    observations = list(observations)
    check_world_hashes(observations)
    cells: dict[str, dict[str, list[float]]] = defaultdict(lambda: defaultdict(list))
    for row in observations:
        cells[row.world][row.extraction].append(row.value)
    return cells


def _families(observations: Iterable[Observation]) -> dict[str, str]:
    families: dict[str, str] = {}
    for row in observations:
        previous = families.setdefault(row.world, row.family)
        if previous != row.family:
            raise ValueError(f"world {row.world} is labelled with two families")
    return families


def extraction_means(observations: Iterable[Observation]) -> dict[str, dict[str, float]]:
    """Per world, the mean over agent trials of each extraction."""
    return {
        world: {key: statistics.fmean(values) for key, values in sorted(by_key.items())}
        for world, by_key in _cells(observations).items()
    }


def world_means(observations: Iterable[Observation]) -> dict[str, tuple[str, float]]:
    """Per world: (family, mean over extractions of the mean over agent trials)."""
    observations = list(observations)
    families = _families(observations)
    return {
        world: (families[world], statistics.fmean(means.values()))
        for world, means in sorted(extraction_means(observations).items())
    }


def world_differences(
    treatment: Iterable[Observation],
    baseline: Iterable[Observation],
    *,
    pair_on: str = "world",
) -> PairedWorlds:
    """Treatment minus baseline, by world.

    ``pair_on="world"``: the two arms' extractions are independent (the default).
    ``pair_on="extraction"``: the same saved graph read two ways; the extraction keys of the
    two arms must be identical in every world.
    """
    if pair_on not in {"world", "extraction"}:
        raise ValueError("pair_on must be 'world' or 'extraction'")
    treatment, baseline = list(treatment), list(baseline)
    check_world_hashes(treatment, baseline)
    t_cells, b_cells = extraction_means(treatment), extraction_means(baseline)
    t_families, b_families = _families(treatment), _families(baseline)
    warnings = []
    only_t = sorted(set(t_cells) - set(b_cells))
    only_b = sorted(set(b_cells) - set(t_cells))
    if only_t:
        warnings.append(f"dropped worlds with no baseline rows: {', '.join(only_t)}")
    if only_b:
        warnings.append(f"dropped worlds with no treatment rows: {', '.join(only_b)}")
    paired = PairedWorlds([], [], [], [], [], [], [], pair_on, warnings)
    for world in sorted(set(t_cells) & set(b_cells)):
        if t_families[world] != b_families[world]:
            raise ValueError(f"world {world} has different families in the two arms")
        t_means, b_means = t_cells[world], b_cells[world]
        if pair_on == "extraction":
            if set(t_means) != set(b_means):
                raise ValueError(
                    f"pair_on='extraction' needs the same extractions in both arms; world "
                    f"{world} has {sorted(t_means)} and {sorted(b_means)}"
                )
            difference = statistics.fmean(t_means[key] - b_means[key] for key in t_means)
        else:
            difference = statistics.fmean(t_means.values()) - statistics.fmean(b_means.values())
        paired.worlds.append(world)
        paired.families.append(t_families[world])
        paired.differences.append(difference)
        paired.treatment_means.append(statistics.fmean(t_means.values()))
        paired.baseline_means.append(statistics.fmean(b_means.values()))
        paired.treatment_extractions.append(len(t_means))
        paired.baseline_extractions.append(len(b_means))
    return paired


# ── inference ────────────────────────────────────────────────────────────────


def world_bootstrap_ci(
    differences: list[float],
    families: list[str] | None = None,
    *,
    iterations: int = 10_000,
    seed: int = 1729,
    level: float = 0.95,
    stratify: bool = True,
    rng: random.Random | None = None,
) -> tuple[float, float] | None:
    """Percentile interval for the mean world difference, resampling worlds.

    With ``stratify`` worlds are resampled within family, so every replicate keeps the
    observed family counts.
    """
    if not differences:
        return None
    if iterations <= 0 or not 0 < level < 1:
        raise ValueError("iterations must be positive and level in (0, 1)")
    families = families if families is not None else ["all"] * len(differences)
    if len(families) != len(differences):
        raise ValueError("families and differences must have the same length")
    strata: dict[str, list[float]] = defaultdict(list)
    for family, value in zip(families, differences):
        strata[family if stratify else "all"].append(value)
    groups = [strata[key] for key in sorted(strata)]
    total = len(differences)
    rng = rng or random.Random(seed)
    means = []
    for _ in range(iterations):
        acc = 0.0
        for group in groups:
            acc += sum(rng.choices(group, k=len(group)))
        means.append(acc / total)
    means.sort()
    tail = (1 - level) / 2
    low = means[max(0, math.floor(tail * iterations))]
    high = means[min(iterations - 1, math.ceil((1 - tail) * iterations) - 1)]
    return low, high


def sign_flip_test(
    differences: list[float],
    *,
    exact_max_n: int = 16,
    draws: int = 20_000,
    seed: int = 1729,
) -> dict[str, Any]:
    """Two-sided world-level sign-flip (randomization) test of a zero mean difference.

    Statistic ``|mean|``. Exact enumeration of all sign patterns up to ``exact_max_n``
    worlds; otherwise Monte Carlo with ``p = (1 + #{|mean*| >= |mean|}) / (1 + draws)``.
    """
    n = len(differences)
    if n == 0:
        return {"method": "none", "p_value": None, "draws": 0, "worlds": 0}
    observed = abs(statistics.fmean(differences))
    if n <= exact_max_n:
        hits = 0
        for signs in itertools.product((1, -1), repeat=n):
            value = abs(sum(sign * d for sign, d in zip(signs, differences)) / n)
            if value >= observed - TIE_TOLERANCE:
                hits += 1
        return {
            "method": "exact",
            "p_value": hits / 2**n,
            "draws": 2**n,
            "worlds": n,
        }
    rng = random.Random(seed)
    hits = 0
    for _ in range(draws):
        value = abs(sum(d if rng.random() < 0.5 else -d for d in differences) / n)
        if value >= observed - TIE_TOLERANCE:
            hits += 1
    return {
        "method": "monte_carlo",
        "p_value": (1 + hits) / (1 + draws),
        "draws": draws,
        "worlds": n,
    }


# ── variance components ──────────────────────────────────────────────────────


def variance_components(
    observations: Iterable[Observation],
    *,
    agent_variance: float | None = None,
) -> Components:
    """Method-of-moments world, extraction and agent variance for one arm.

    ``agent_variance`` is used only when no (world, extraction) cell has two agent trials;
    it is then recorded under ``borrowed``.
    """
    observations = list(observations)
    cells = _cells(observations)
    reasons: dict[str, str] = {}
    truncated: list[str] = []
    borrowed: dict[str, float] = {}

    # Agent: pooled within-cell variance.
    ss_a = df_a = 0.0
    for by_key in cells.values():
        for values in by_key.values():
            if len(values) > 1:
                mean = statistics.fmean(values)
                ss_a += sum((value - mean) ** 2 for value in values)
                df_a += len(values) - 1
    agent: float | None = ss_a / df_a if df_a else None
    if agent is None:
        if agent_variance is not None:
            agent = float(agent_variance)
            borrowed["agent"] = agent
        else:
            reasons["agent"] = "one agent trial per extraction"

    # Extraction: pooled within-world variance of extraction means.
    ss_e = df_e = coefficient = 0.0
    for by_key in cells.values():
        if len(by_key) < 2:
            continue
        means = [statistics.fmean(values) for values in by_key.values()]
        grand = statistics.fmean(means)
        count = len(means)
        ss_e += sum((value - grand) ** 2 for value in means)
        df_e += count - 1
        coefficient += (1 - 1 / count) * sum(1 / len(values) for values in by_key.values())
    extraction: float | None
    extraction_label = "extraction"
    if not df_e:
        extraction = None
        reasons["extraction"] = "one extraction per world"
    else:
        s_e = ss_e / df_e
        if agent is None:
            extraction = s_e
            extraction_label = "extraction_plus_agent"
        else:
            extraction = s_e - agent * coefficient / df_e
            if extraction < 0:
                truncated.append("extraction")
                extraction = 0.0

    # World: variance of world means less the expected noise of a world mean.
    means = [
        statistics.fmean(statistics.fmean(values) for values in by_key.values())
        for by_key in cells.values()
    ]
    world: float | None
    world_label = "world"
    if len(means) < 2:
        world = None
        reasons["world"] = "fewer than two worlds"
    else:
        s_w = statistics.variance(means)
        noise = []
        for by_key in cells.values():
            count = len(by_key)
            inverse_trials = sum(1 / len(values) for values in by_key.values())
            term = 0.0
            if extraction is not None and extraction_label == "extraction":
                term += extraction / count
                if agent is not None:
                    term += agent * inverse_trials / count**2
            elif extraction is not None:  # extraction_plus_agent: S_e already holds agent/A
                term += extraction / count
            else:
                world_label = (
                    "world_plus_extraction"
                    if agent is not None
                    else "world_plus_extraction_plus_agent"
                )
                if agent is not None:
                    term += agent * inverse_trials / count**2
            noise.append(term)
        world = s_w - statistics.fmean(noise)
        if world < 0:
            truncated.append("world")
            world = 0.0
    extraction_counts = [len(by_key) for by_key in cells.values()]
    trial_counts = [len(values) for by_key in cells.values() for values in by_key.values()]
    return Components(
        worlds=len(cells),
        observations=len(observations),
        agent=agent,
        extraction=extraction,
        extraction_label=extraction_label,
        world=world,
        world_label=world_label,
        mean_extractions=statistics.fmean(extraction_counts) if extraction_counts else 0.0,
        mean_agent_trials=statistics.fmean(trial_counts) if trial_counts else 0.0,
        reasons=reasons,
        truncated=truncated,
        borrowed=borrowed,
    )


def _arm_noise(
    components: Components,
    observations: list[Observation],
    worlds: list[str],
    *,
    include_extraction: bool,
    extraction_variance: float | None,
) -> tuple[float, bool]:
    """Mean over paired worlds of the variance of the arm's world mean, given the world.

    Returns (noise, exact). ``exact`` is False when a term was unidentifiable and left out.
    """
    cells = _cells(observations)
    sigma_e = components.extraction
    label = components.extraction_label
    if sigma_e is None and extraction_variance is not None:
        sigma_e, label = float(extraction_variance), "extraction"
    sigma_a = components.agent
    exact = True
    terms = []
    for world in worlds:
        by_key = cells[world]
        count = len(by_key)
        inverse_trials = sum(1 / len(values) for values in by_key.values())
        term = 0.0
        if include_extraction:
            if sigma_e is None:
                exact = False
            elif label == "extraction_plus_agent":
                term += sigma_e / count
                terms.append(term)
                continue
            else:
                term += sigma_e / count
        if sigma_a is None:
            exact = False
        else:
            term += sigma_a * inverse_trials / count**2
        terms.append(term)
    return (statistics.fmean(terms) if terms else 0.0), exact


def contrast_components(
    treatment: list[Observation],
    baseline: list[Observation],
    paired: PairedWorlds,
    *,
    treatment_components: Components | None = None,
    baseline_components: Components | None = None,
    treatment_extraction_variance: float | None = None,
    baseline_extraction_variance: float | None = None,
) -> dict[str, Any]:
    """World x arm interaction: tau2 = V_d - expected noise of the world differences.

    With ``pair_on="extraction"`` the extraction term is shared by the two arms and cancels.
    When a needed term cannot be identified (and none is borrowed), tau2 is an upper bound.
    """
    treatment_components = treatment_components or variance_components(treatment)
    baseline_components = baseline_components or variance_components(baseline)
    if len(paired.differences) < 2:
        return {
            "paired_worlds": len(paired.differences),
            "difference_variance": None,
            "interaction": None,
            "interaction_is_upper_bound": None,
            "reason": "fewer than two paired worlds",
        }
    v_d = statistics.variance(paired.differences)
    include_extraction = paired.pair_on == "world"
    t_noise, t_exact = _arm_noise(
        treatment_components,
        treatment,
        paired.worlds,
        include_extraction=include_extraction,
        extraction_variance=treatment_extraction_variance,
    )
    b_noise, b_exact = _arm_noise(
        baseline_components,
        baseline,
        paired.worlds,
        include_extraction=include_extraction,
        extraction_variance=baseline_extraction_variance,
    )
    raw = v_d - t_noise - b_noise
    return {
        "paired_worlds": len(paired.differences),
        "difference_variance": v_d,
        "noise": {"treatment": t_noise, "baseline": b_noise},
        "interaction": max(0.0, raw),
        "interaction_truncated": raw < 0,
        "interaction_is_upper_bound": not (t_exact and b_exact),
    }


# ── assembled analysis ───────────────────────────────────────────────────────


def _auto_contrast(
    pair_on: str,
    baseline_components: Components,
    baseline_extraction_variance: float | None,
    baseline_extracts: bool | None,
) -> tuple[str, str | None]:
    """(contrast, warning). same-graph when paired on extraction; one-extracted only when
    the baseline is known not to extract; otherwise both-extracted.

    A baseline with one extraction per world shows no extraction variance whether or not it
    extracts, so a missing variance is not evidence that it does not.
    """
    if pair_on == "extraction":
        return "same-graph", None
    if baseline_extracts is False:
        return "one-extracted", None
    if baseline_extracts or baseline_extraction_variance:
        return "both-extracted", None
    if baseline_components.extraction is not None:
        return "both-extracted", None
    return "both-extracted", (
        "could not tell whether the baseline extracts (one extraction per world); chose "
        "both-extracted. Say baseline_extracts, or give the contrast, for a control"
    )


def collapse_extractions(observations: list[Observation]) -> list[Observation]:
    """One extraction key per (world, arm): the keys of a non-extracting arm are agent trials.

    A control (stateless, transcript) rerun in every campaign unit carries that unit's
    ``extraction_index``, but its spread across units is agent noise only.
    """
    first_key: dict[tuple[str, str], str] = {}
    counts: dict[tuple[str, str], int] = {}
    collapsed = []
    for obs in observations:
        cell = (obs.world, obs.arm)
        key = first_key.setdefault(cell, obs.extraction)
        trial = counts.get(cell, 0)
        counts[cell] = trial + 1
        collapsed.append(
            Observation(
                obs.family, obs.world, obs.arm, key, trial, obs.value, obs.world_hash
            )
        )
    return collapsed


def _arm_label(observations: list[Observation], default: str) -> str:
    labels = sorted({row.arm for row in observations})
    return "+".join(labels) if labels else default


def build_paired_analysis(
    treatment_obs: list[Observation],
    baseline_obs: list[Observation],
    *,
    pair_on: str = "world",
    by_family: bool = True,
    iterations: int = 10_000,
    seed: int = 1729,
    alpha: float = 0.05,
    power: float = 0.8,
    effects: tuple[float, ...] = (0.05, 0.10),
    extractions: tuple[int, ...] = (1, 2, 3, 5),
    agent_trials: tuple[int, ...] = (1, 3),
    costs: Mapping[str, float] | None = None,
    contrast: str = "auto",
    treatment_extraction_variance: float | None = None,
    baseline_extraction_variance: float | None = None,
    agent_variance: float | None = None,
    comparisons: int = 1,
    metric: str = DEFAULT_METRIC,
    missing: list[dict[str, Any]] | None = None,
    baseline_extracts: bool | None = None,
    scoring_version: str = SCORING_VERSION,
) -> dict[str, Any]:
    """Paired-by-world analysis of treatment minus baseline.

    ``baseline_extracts`` says whether the baseline arm runs an extraction (``False`` for a
    stateless or transcript control, or a store with no model in the write path). With
    ``False`` and pairing on worlds, the baseline's extraction keys are read as agent trials.
    ``scoring_version`` labels the result; it must be the version both arms' observations were
    read under, so one table never mixes versions.
    """
    if scoring_version not in SCORING_VERSIONS:
        raise ValueError(f"unknown scoring version: {scoring_version}")
    from .power import build_design_power

    arms = {row.arm for row in treatment_obs} | {row.arm for row in baseline_obs}
    treatment_label = _arm_label(treatment_obs, "treatment")
    baseline_label = _arm_label(baseline_obs, "baseline")
    if len(arms) < 2 and treatment_obs and baseline_obs:
        raise ValueError("treatment and baseline must be different arms")
    if baseline_extracts is False and pair_on == "world":
        baseline_obs = collapse_extractions(baseline_obs)
    paired = world_differences(treatment_obs, baseline_obs, pair_on=pair_on)
    t_comp = variance_components(treatment_obs, agent_variance=agent_variance)
    b_comp = variance_components(baseline_obs, agent_variance=agent_variance)
    contrast_warning = None
    if contrast == "auto":
        chosen, contrast_warning = _auto_contrast(
            pair_on, b_comp, baseline_extraction_variance, baseline_extracts
        )
    else:
        from .power import CONTRASTS

        if contrast not in CONTRASTS:
            raise ValueError(f"unknown contrast {contrast!r}")
        chosen = contrast
    if chosen == "one-extracted" and baseline_extracts:
        raise ValueError("contrast one-extracted needs a baseline that does not extract")
    if chosen == "both-extracted" and baseline_extracts is False:
        raise ValueError("contrast both-extracted needs a baseline that extracts")
    assumed_zero = False
    if (
        chosen == "one-extracted"
        and baseline_extraction_variance is None
        and b_comp.extraction is None
    ):
        # One-extracted means the baseline does not extract: its extraction term is zero.
        baseline_extraction_variance = 0.0
        assumed_zero = baseline_extracts is None
    contrast_result = contrast_components(
        treatment_obs,
        baseline_obs,
        paired,
        treatment_components=t_comp,
        baseline_components=b_comp,
        treatment_extraction_variance=treatment_extraction_variance,
        baseline_extraction_variance=baseline_extraction_variance,
    )
    warnings = list(paired.warnings)
    if contrast_warning:
        warnings.append(contrast_warning)
    if assumed_zero and contrast_result.get("interaction") is not None:
        # Unknown whether the baseline extracts: if it does, its extraction noise is in tau2.
        contrast_result["interaction_is_upper_bound"] = True
        warnings.append(
            "the baseline's extraction variance was taken as 0 (contrast one-extracted); if "
            "the baseline extracts, the interaction is an upper bound"
        )
    mean_difference = statistics.fmean(paired.differences) if paired.differences else None
    ci = world_bootstrap_ci(
        paired.differences, paired.families, iterations=iterations, seed=seed, level=1 - alpha
    )
    family_section: dict[str, Any] = {}
    if by_family:
        for family in sorted(set(paired.families)):
            values = [d for d, f in zip(paired.differences, paired.families) if f == family]
            family_ci = world_bootstrap_ci(
                values, iterations=iterations, seed=seed, level=1 - alpha, stratify=False
            )
            family_section[family] = {
                "worlds": len(values),
                "mean_difference": statistics.fmean(values),
                "bootstrap_ci": list(family_ci) if family_ci else None,
                "sign_flip_p": sign_flip_test(values, seed=seed)["p_value"],
            }
    design = None
    interaction = contrast_result.get("interaction")
    if interaction is not None:
        extraction_term = t_comp.extraction
        if extraction_term is None:
            extraction_term = treatment_extraction_variance
        if extraction_term is None and chosen != "same-graph":
            warnings.append(
                "extraction variance is not identifiable (one extraction per world) and none "
                "was given; the design table leaves it out and is optimistic"
            )
        if t_comp.agent is None:
            warnings.append(
                "agent variance is not identifiable (one agent trial per extraction) and none "
                "was given; the design table leaves it out"
            )
        if contrast_result.get("interaction_is_upper_bound"):
            warnings.append("the interaction is an upper bound (a noise term was left out)")
        design = build_design_power(
            {
                "interaction": interaction,
                "extraction": extraction_term or 0.0,
                "agent": t_comp.agent or 0.0,
                "control_agent": b_comp.agent if b_comp.agent is not None else t_comp.agent,
            },
            effects=effects,
            extractions=extractions,
            agent_trials=agent_trials,
            contrast=chosen,
            alpha=alpha,
            power=power,
            comparisons=comparisons,
            observed_worlds=len(paired.differences),
            costs=costs,
        )
    return {
        "schema_version": 1,
        "metric": metric,
        "scoring_version": scoring_version,
        "treatment": treatment_label,
        "baseline": baseline_label,
        "pair_on": pair_on,
        "contrast": chosen,
        "per_world": [
            {
                "world": world,
                "family": family,
                "treatment_mean": t_mean,
                "baseline_mean": b_mean,
                "difference": difference,
                "treatment_extractions": t_count,
                "baseline_extractions": b_count,
            }
            for world, family, t_mean, b_mean, difference, t_count, b_count in zip(
                paired.worlds,
                paired.families,
                paired.treatment_means,
                paired.baseline_means,
                paired.differences,
                paired.treatment_extractions,
                paired.baseline_extractions,
            )
        ],
        "mean_difference": mean_difference,
        "bootstrap": {
            "method": "world percentile bootstrap, stratified by family",
            "iterations": iterations,
            "seed": seed,
            "level": 1 - alpha,
            "ci": list(ci) if ci else None,
        },
        "sign_flip": sign_flip_test(paired.differences, seed=seed),
        "by_family": family_section,
        "components": {
            "treatment": t_comp.as_dict(),
            "baseline": b_comp.as_dict(),
            "contrast": contrast_result,
        },
        "design": design,
        "missing": list(missing or []),
        "warnings": warnings,
    }


def _fmt(value: Any, digits: int = 3) -> str:
    if value is None:
        return "n/a"
    if isinstance(value, float):
        return f"{value:.{digits}f}"
    return str(value)


def render_paired_markdown(analysis: Mapping[str, Any]) -> str:
    ci = analysis["bootstrap"]["ci"]
    level = round(100 * analysis["bootstrap"]["level"])
    lines = [
        f"## {analysis['treatment']} minus {analysis['baseline']}, by world",
        "",
        (
            f"Metric `{analysis['metric']}` ({analysis['scoring_version']}). Paired on "
            f"{analysis['pair_on']}. {len(analysis['per_world'])} worlds."
        ),
        "",
        "| Mean difference | " + f"{level}% world bootstrap CI | Sign-flip p | Test |",
        "|---:|---:|---:|---|",
        f"| {_fmt(analysis['mean_difference'])} | "
        + (f"[{_fmt(ci[0])}, {_fmt(ci[1])}]" if ci else "n/a")
        + f" | {_fmt(analysis['sign_flip']['p_value'])} | {analysis['sign_flip']['method']} |",
        "",
        "| World | Family | Treatment | Baseline | Difference | Extractions (t/b) |",
        "|---|---|---:|---:|---:|---:|",
    ]
    for row in analysis["per_world"]:
        lines.append(
            f"| {row['world']} | {row['family']} | {_fmt(row['treatment_mean'])} | "
            f"{_fmt(row['baseline_mean'])} | {_fmt(row['difference'])} | "
            f"{row['treatment_extractions']}/{row['baseline_extractions']} |"
        )
    lines += [
        "",
        "| Arm | Worlds | World var | Extraction var | Agent var |",
        "|---|---:|---:|---:|---:|",
    ]
    for side in ("treatment", "baseline"):
        comp = analysis["components"][side]
        lines.append(
            f"| {analysis[side]} | {comp['worlds']} | {_fmt(comp['world'], 4)} "
            f"({comp['world_label']}) | {_fmt(comp['extraction'], 4)} "
            f"({comp['extraction_label']}) | {_fmt(comp['agent'], 4)} |"
        )
    contrast = analysis["components"]["contrast"]
    lines += [
        "",
        f"Variance of world differences: {_fmt(contrast.get('difference_variance'), 4)}. "
        f"World x arm interaction: {_fmt(contrast.get('interaction'), 4)}"
        + (" (upper bound)" if contrast.get("interaction_is_upper_bound") else "")
        + ".",
    ]
    design = analysis.get("design")
    if design:
        lines += ["", render_design_markdown(design)]
    for warning in analysis.get("warnings", []):
        lines.append(f"\nWarning: {warning}")
    return "\n".join(lines) + "\n"


def render_design_markdown(design: Mapping[str, Any]) -> str:
    effects = design["effects"]
    header = (
        "| E | A | V per world | "
        + " | ".join(f"n for {effect:g}" for effect in effects)
        + f" | MDE at n={design.get('observed_worlds') or 'n/a'} |"
    )
    lines = [
        (
            f"Design ({design['contrast']}, alpha {design['alpha']:g} two-sided, power "
            f"{design['power']:g}):"
        ),
        "",
        header,
        "|" + "---:|" * (3 + len(effects) + 1),
    ]
    for row in design["rows"]:
        lines.append(
            f"| {row['extractions']} | {row['agent_trials']} | {row['variance']:.4f} | "
            + " | ".join(str(row["required_worlds"][f"{effect:g}"]) for effect in effects)
            + f" | {_fmt(row['mde_at_observed'])} |"
        )
    return "\n".join(lines)
