"""The measured headroom gate, and the release check that depends on it.

``headroom_gate`` scores evaluated or raw trials of four arms (stateless, keyword search on
``bm25-content``, dense search on ``dense-content``, transcript-full) on given worlds, groups
them by stratum (family, tier, recipe) and applies the rule in ``validation.headroom``: the
control is the better of keyword and dense search, and a stratum passes when one-sided 95%
world-bootstrap bounds clear the thresholds. It calls no model: ``answer_accuracy`` is
recomputed with the deterministic scorer, and ``answer_accuracy_judged`` is read from rows that
were already judged.

``release_headroom_check`` decides whether worlds may be released: every stratum they belong to
must have passed in a measured report. An offline proxy report is refused.
"""

from __future__ import annotations

import hashlib
import json
from collections import Counter, defaultdict
from collections.abc import Iterable
from pathlib import Path
from typing import Any

from ..evaluators import trial_io
from ..evaluators.outcome_v2 import (
    SCORING_VERSION,
    SCORING_VERSIONS,
    UNVERSIONED_SCORING_VERSION,
)
from ..reports.judged_columns import require_complete_judged
from ..reports.world_paired import world_bootstrap_ci
from ..scenarios.schema import Scenario
from ..scenarios.transforms import recipe_label, stratum_of, world_recipe
from .headroom import (
    BOOTSTRAP_RESAMPLES,
    BOOTSTRAP_SEED,
    CEILING_ARM,
    CONFIDENCE,
    CONTROL_ARMS,
    CONTROL_K,
    CONTROL_READ_BUDGET,
    GATE_ARMS,
    GATE_OBSERVATION_TURNS,
    GATE_OPERATING_MODE,
    GATING_ARMS,
    MAX_CONTROL,
    MIN_CEILING,
    MIN_WORLDS,
    WORLD_BUDGET_CHECKPOINTS,
    arm_of,
    thresholds,
)
from .headroom_proxy import PROXY_KIND

GATE_KIND = "headroom-gate"
SCHEMA_VERSION = 2
METRICS = ("answer_accuracy", "answer_accuracy_judged")
ARM_DESCRIPTIONS = {
    "stateless": "condition stateless (floor; reported, not gated)",
    **{
        arm: f"condition automatic-passive on adapter {adapter}"
        for arm, adapter in CONTROL_ARMS.items()
    },
    "transcript-full": "condition transcript-full (ceiling)",
}


def describe_inputs(paths: Iterable[Path | str]) -> list[dict[str, Any]]:
    """``{"path", "sha256", "rows"}`` for each JSONL file, so a report names its evidence."""
    return trial_io.describe_inputs(paths)


def load_scenarios(paths: Iterable[Path | str]) -> list[Scenario]:
    """Worlds from JSONL files or directories of them."""
    return trial_io.load_scenarios(paths)


def load_trials(paths: Iterable[Path | str]) -> list[dict[str, Any]]:
    """Raw or evaluated run rows. Manifests and ledger rows (no trial id) are skipped."""
    return trial_io.load_trials(paths)


def _score(trial: dict[str, Any], scenario: Scenario, metric: str, scoring_version: str) -> float:
    if metric == "answer_accuracy":
        result = trial_io.rescore(trial, scenario, scoring_version=scoring_version)
        return float(result["metrics"]["answer_accuracy"])
    evaluation = trial.get("evaluation") or {}
    value = (evaluation.get("metrics") or {}).get(metric)
    if value is None:
        raise ValueError(
            f"trial {trial.get('trial_id')!r} has no {metric}; judge the run first (no judge "
            "is called here)"
        )
    version = evaluation.get("scoring_version", UNVERSIONED_SCORING_VERSION)
    if version != scoring_version:
        raise ValueError(
            f"trial {trial.get('trial_id')!r} was judged under {version}, not {scoring_version}; "
            "one report cannot mix scoring versions"
        )
    return float(value)


def _has_answers(trial: dict[str, Any]) -> bool:
    answers = trial.get("answers")
    return isinstance(answers, dict) and any(value not in ("", None) for value in answers.values())


def _dedupe(trials: list[dict[str, Any]]) -> tuple[list[dict[str, Any]], int]:
    """Drop rows that repeat another row; an evaluated copy wins over its raw row.

    Two rows are the same when they are equal apart from ``evaluation`` (the same file given
    twice, or a raw file and its evaluated copy). The trial id cannot be the key: a rerun at the
    same seed keeps the trial id and the repetition, and is a real trial. Returns the rows and
    how many were dropped.
    """
    kept: dict[str, dict[str, Any]] = {}
    for trial in trials:
        body = {key: value for key, value in trial.items() if key != "evaluation"}
        key = hashlib.sha256(
            json.dumps(body, sort_keys=True, default=str).encode("utf-8")
        ).hexdigest()
        if key not in kept or ("evaluation" in trial and "evaluation" not in kept[key]):
            kept[key] = trial
    return list(kept.values()), len(trials) - len(kept)


def _mismatch(trial: dict[str, Any], arm: str) -> str | None:
    """Why a row is not comparable with the gate's arms, or ``None``."""
    mode = trial.get("operating_mode")
    if mode is not None and mode != GATE_OPERATING_MODE:
        return "operating_mode"
    if trial.get("observation_turns", GATE_OBSERVATION_TURNS) != GATE_OBSERVATION_TURNS:
        return "observation_turns"
    if arm not in CONTROL_ARMS:
        return None
    retrievals = trial.get("retrievals")
    if not isinstance(retrievals, dict):
        return None
    for checkpoint, retrieval in retrievals.items():
        if not isinstance(retrieval, dict):
            continue
        limit = (retrieval.get("selection") or {}).get("candidate_limit")
        if limit is not None and int(limit) != CONTROL_K:
            return "retrieval_k"
        budget = retrieval.get("budget_tokens")
        if (
            checkpoint not in WORLD_BUDGET_CHECKPOINTS
            and budget is not None
            and int(budget) != CONTROL_READ_BUDGET
        ):
            return "read_budget"
    return None


def _round(value: float | None) -> float | None:
    return None if value is None else round(value, 4)


def _arm_summary(per_world: dict[str, list[float]]) -> dict[str, Any]:
    """One arm on some worlds: the mean over worlds of each world's mean, and its bounds.

    ``lower95`` and ``upper95`` are one-sided 95% bounds from a percentile bootstrap that
    resamples worlds (``world_bootstrap_ci`` at two-sided level 0.90, fixed seed). Worlds are
    taken in hash order, so the same scores give the same bounds. ``None`` below two worlds.
    """
    worlds = sorted(per_world)
    means = [sum(per_world[world]) / len(per_world[world]) for world in worlds]
    lower = upper = None
    if len(means) >= MIN_WORLDS:
        interval = world_bootstrap_ci(
            means,
            iterations=BOOTSTRAP_RESAMPLES,
            seed=BOOTSTRAP_SEED,
            level=round(2 * CONFIDENCE - 1, 10),
        )
        assert interval is not None
        lower, upper = interval
    return {
        "mean": _round(sum(means) / len(means)) if means else None,
        "lower95": _round(lower),
        "upper95": _round(upper),
        "worlds": len(means),
        "trials": sum(len(values) for values in per_world.values()),
    }


def _measure(
    hashes: Iterable[str],
    scores: dict[str, dict[str, list[float]]],
    off_settings: dict[str, dict[str, Counter[str]]] | None = None,
) -> dict[str, Any]:
    """The gate on one set of worlds. ``scores[arm][world]`` holds that arm's trial scores.

    The control is the control arm with the higher mean (on a tie, the higher upper bound,
    then keyword search). It is chosen only when every gating arm ran on every world, so both
    control arms are measured on the same worlds; otherwise the set is not measured.
    """
    given = sorted(set(hashes))

    def on(arm: str) -> dict[str, list[float]]:
        return {world: scores[arm][world] for world in given if scores.get(arm, {}).get(world)}

    arms = {arm: _arm_summary(on(arm)) for arm in GATE_ARMS}
    complete = [
        world for world in given if all(scores.get(arm, {}).get(world) for arm in GATING_ARMS)
    ]
    gaps = []
    for arm in GATING_ARMS:
        missing = len(given) - arms[arm]["worlds"]
        if missing:
            name = CONTROL_ARMS.get(arm, arm)
            absent = [world for world in given if not scores.get(arm, {}).get(world)]
            other: Counter[str] = Counter()
            for world in absent:
                other.update((off_settings or {}).get(arm, {}).get(world, Counter()))
            if other:
                # Rows exist but at other settings (for example a budget sweep's k): say so,
                # instead of "not run", so the reader knows what to re-run.
                reasons = ", ".join(f"{count} {key}" for key, count in sorted(other.items()))
                gaps.append(
                    f"{name} not run at the gate's settings (k {CONTROL_K}, "
                    f"{CONTROL_READ_BUDGET} tokens) on {missing} of {len(given)} worlds; "
                    f"{sum(other.values())} rows used other settings ({reasons})"
                )
            else:
                gaps.append(f"{name} not run on {missing} of {len(given)} worlds")
    if len(given) < MIN_WORLDS:
        gaps.append(f"{len(given)} world(s); the bootstrap needs at least {MIN_WORLDS}")
    coverage_ok = not gaps
    chosen = None
    if coverage_ok:
        chosen = max(CONTROL_ARMS, key=lambda arm: (arms[arm]["mean"], arms[arm]["upper95"]))
    ceiling = arms[CEILING_ARM]
    control = arms[chosen] if chosen else None
    ceiling_ok = bool(coverage_ok and ceiling["lower95"] >= MIN_CEILING)
    control_ok = bool(control and control["upper95"] <= MAX_CONTROL)
    passed = coverage_ok and ceiling_ok and control_ok
    if not coverage_ok:
        reason = "not measured: " + "; ".join(gaps)
    else:
        assert control is not None and chosen is not None
        ceiling_text = f"ceiling lower bound {ceiling['lower95']:.2f}"
        control_text = f"control ({CONTROL_ARMS[chosen]}) upper bound {control['upper95']:.2f}"
        if passed:
            reason = (
                f"passes: {ceiling_text} >= {MIN_CEILING:.2f}, "
                f"{control_text} <= {MAX_CONTROL:.2f}"
            )
        else:
            failed = []
            if not ceiling_ok:
                failed.append(f"{ceiling_text} < {MIN_CEILING:.2f}")
            if not control_ok:
                failed.append(f"{control_text} > {MAX_CONTROL:.2f}")
            reason = "fails: " + "; ".join(failed)
    return {
        "trials": {arm: arms[arm]["trials"] for arm in GATE_ARMS},
        "arms": arms,
        "floor": arms["stateless"]["mean"],
        "control_arm": CONTROL_ARMS[chosen] if chosen else None,
        "control": control["mean"] if control else None,
        "control_upper95": control["upper95"] if control else None,
        "ceiling": ceiling["mean"],
        "ceiling_lower95": ceiling["lower95"],
        "headroom": (
            round(ceiling["mean"] - control["mean"], 4) if control and coverage_ok else None
        ),
        "ceiling_ok": ceiling_ok,
        "control_ok": control_ok,
        "worlds": len(given),
        "measured_worlds": len(complete),
        "coverage_ok": coverage_ok,
        "scenario_public_hashes": complete,
        "passed": passed,
        "reason": reason,
    }


def headroom_gate(
    scenarios: Iterable[Scenario],
    trials: list[dict[str, Any]],
    *,
    metric: str = "answer_accuracy",
    scoring_version: str = SCORING_VERSION,
    inputs: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """The measured gate, per stratum and per family/recipe group. Calls no model."""
    if metric not in METRICS:
        raise ValueError(f"unknown metric {metric!r}; expected one of {METRICS}")
    if scoring_version not in SCORING_VERSIONS:
        raise ValueError(
            f"unknown scoring version {scoring_version!r}; expected one of {SCORING_VERSIONS}"
        )
    worlds = list(scenarios)
    by_hash = trial_io.index_by_public_hash(worlds)
    known_ids = {scenario.public.scenario_id for scenario in worlds}

    trials, duplicates = _dedupe(list(trials))
    excluded: dict[str, Any] = {
        "invalid": defaultdict(int),
        "no_answers": defaultdict(int),
        "not_comparable": defaultdict(int),
        "duplicates": duplicates,
        "other_arms": 0,
        "unknown_scenarios": 0,
    }
    scores: dict[str, dict[str, list[float]]] = defaultdict(lambda: defaultdict(list))
    settings: dict[str, dict[str, set[str]]] = defaultdict(lambda: defaultdict(set))
    candidates: list[dict[str, Any]] = []
    for trial in trials:
        if arm_of(trial) is None:
            excluded["other_arms"] += 1
        elif trial["scenario_id"] not in known_ids:
            excluded["unknown_scenarios"] += 1
        else:
            candidates.append(trial)
    # A known id with another public hash raises HashMismatch: a report is about these worlds.
    off_settings: dict[str, dict[str, Counter[str]]] = defaultdict(lambda: defaultdict(Counter))
    scorable: list[tuple[dict[str, Any], Scenario, str]] = []
    for trial, scenario in trial_io.match_trials(candidates, worlds):
        arm = arm_of(trial)
        assert arm is not None
        if not trial.get("valid"):
            excluded["invalid"][arm] += 1
            continue
        if metric == "answer_accuracy" and not _has_answers(trial):
            # A valid row with nothing to score would count as a 0.0 trial.
            excluded["no_answers"][arm] += 1
            continue
        reason = _mismatch(trial, arm)
        if reason is not None:
            excluded["not_comparable"][reason] += 1
            off_settings[arm][scenario.public_hash()][reason] += 1
            continue
        scorable.append((trial, scenario, arm))
    if metric != "answer_accuracy":
        require_complete_judged([trial for trial, _, _ in scorable], metric)
    for trial, scenario, arm in scorable:
        stratum = stratum_of(scenario)
        score = _score(trial, scenario, metric, scoring_version)
        if arm in GATING_ARMS:
            seen = settings[stratum]
            seen["models"].add(f"{trial.get('provider') or '?'}/{trial.get('model') or '?'}")
            seen["operating_modes"].add(str(trial.get("operating_mode") or "unrecorded"))
            seen["observation_turns"].add(
                str(trial.get("observation_turns") or GATE_OBSERVATION_TURNS)
            )
            if len(seen["models"]) > 1:
                raise ValueError(
                    f"stratum {stratum} mixes models {sorted(seen['models'])}; the controls "
                    "and the ceiling must run on one model"
                )
        scores[arm][scenario.public_hash()].append(score)

    hashes_by_stratum: dict[str, list[str]] = defaultdict(list)
    hashes_by_group: dict[str, list[str]] = defaultdict(list)
    recipes: dict[str, dict[str, Any]] = {}
    for digest, scenario in by_hash.items():
        stratum = stratum_of(scenario)
        hashes_by_stratum[stratum].append(digest)
        hashes_by_group[f"{scenario.public.family}/{recipe_label(scenario)}"].append(digest)
        recipes[stratum] = {**world_recipe(scenario), "label": recipe_label(scenario)}

    strata: dict[str, Any] = {}
    for stratum in sorted(hashes_by_stratum):
        recipe = recipes[stratum]
        strata[stratum] = {
            "family": recipe["family"],
            "tier": recipe["tier"],
            "recipe": recipe["label"],
            **_measure(hashes_by_stratum[stratum], scores, off_settings),
            "settings": {
                key: sorted(values) for key, values in sorted(settings[stratum].items())
            },
        }

    return {
        "kind": GATE_KIND,
        "schema_version": SCHEMA_VERSION,
        "scoring_version": scoring_version,
        "metric": metric,
        "thresholds": thresholds(),
        "arms": dict(ARM_DESCRIPTIONS),
        "inputs": inputs or {},
        "comparability": {
            "operating_mode": GATE_OPERATING_MODE,
            "observation_turns": GATE_OBSERVATION_TURNS,
            "control_k": CONTROL_K,
            "control_read_budget": CONTROL_READ_BUDGET,
        },
        "excluded": {
            **excluded,
            **{
                key: dict(sorted(excluded[key].items()))
                for key in ("invalid", "no_answers", "not_comparable")
            },
        },
        "strata": strata,
        "groups": {
            group: _measure(hashes, scores, off_settings) for group, hashes in sorted(hashes_by_group.items())
        },
        "passed": bool(strata) and all(row["passed"] for row in strata.values()),
    }


def gate_verdict(row: dict[str, Any]) -> str:
    """The evidence-record wording for one stratum: the verdict and the bound that decided."""
    return str(row["reason"])


def _cell(value: float | None) -> str:
    return "—" if value is None else f"{value:.2f}"


def render_headroom_gate_markdown(report: dict[str, Any]) -> str:
    if report.get("kind") != GATE_KIND:
        raise ValueError(f"not a headroom gate report: kind {report.get('kind')!r}")
    limits = report["thresholds"]
    lines = [
        "# Headroom gate — measured",
        "",
        (
            f"Metric `{report['metric']}`, scoring `{report['scoring_version']}`. The control "
            f"of a stratum is the better of keyword search ({limits['control_arms'][0]}) and "
            f"dense search ({limits['control_arms'][1]}), by mean on the stratum's worlds. A "
            f"stratum passes when the one-sided {limits['confidence']:.0%} lower bound of the "
            f"full transcript's mean is at least {limits['min_ceiling']:.2f} and the "
            f"one-sided {limits['confidence']:.0%} upper bound of the control's mean is at "
            f"most {limits['max_control']:.2f}. Bounds come from a world bootstrap "
            f"({limits['bootstrap_resamples']} resamples, seed {limits['bootstrap_seed']}). "
            f"Every gating arm must run on every world of the stratum, and the bootstrap "
            f"needs at least {limits['min_worlds']} worlds."
        ),
        "",
        "Arms:",
        "",
    ]
    lines += [f"- {arm}: {text}" for arm, text in report["arms"].items()]
    lines += [
        "",
        (
            "| Family | Tier | Recipe | Worlds | Stateless | Keyword | Dense | Control | "
            "Control upper | Full transcript | Ceiling lower | Headroom | Gate |"
        ),
        "|---|---|---|---:|---:|---:|---:|---|---:|---:|---:|---:|---|",
    ]
    for row in report["strata"].values():
        arms = row["arms"]
        lines.append(
            f"| {row['family']} | {row['tier']} | {row['recipe']} | "
            f"{row['measured_worlds']}/{row['worlds']} | {_cell(row['floor'])} | "
            f"{_cell(arms['keyword-control']['mean'])} | "
            f"{_cell(arms['dense-control']['mean'])} | {row['control_arm'] or '—'} | "
            f"{_cell(row['control_upper95'])} | {_cell(row['ceiling'])} | "
            f"{_cell(row['ceiling_lower95'])} | {_cell(row['headroom'])} | "
            f"{gate_verdict(row)} |"
        )
    lines += ["", "Settings of the gating rows (controls and full transcript):", ""]
    for key, row in report["strata"].items():
        settings = row.get("settings") or {}
        described = "; ".join(
            f"{name} {', '.join(values)}" for name, values in settings.items()
        )
        lines.append(f"- {key}: {described or 'no rows'}")
    comparability = report.get("comparability") or {}
    if comparability:
        lines += [
            "",
            (
                f"Rows count only in operating mode {comparability['operating_mode']} (or "
                f"unrecorded), observation turns {comparability['observation_turns']}, and for "
                f"the controls k {comparability['control_k']} and read budget "
                f"{comparability['control_read_budget']} tokens."
            ),
        ]
    excluded = report["excluded"]
    invalid = sum(excluded["invalid"].values())
    no_answers = sum((excluded.get("no_answers") or {}).values())
    not_comparable = excluded.get("not_comparable") or {}
    other_settings = ", ".join(f"{count} {key}" for key, count in not_comparable.items())
    lines += [
        "",
        (
            f"Excluded rows: {invalid} invalid, {no_answers} valid without answers, "
            f"{sum(not_comparable.values())} with other settings"
            f"{f' ({other_settings})' if other_settings else ''}, "
            f"{excluded.get('duplicates', 0)} duplicates, {excluded['other_arms']} from other "
            f"arms, {excluded['unknown_scenarios']} on other worlds."
        ),
        "",
        f"Result: {'every stratum passes' if report['passed'] else 'not every stratum passes'}.",
        "",
    ]
    return "\n".join(lines)


def report_sha256(report: dict[str, Any]) -> str:
    return hashlib.sha256(json.dumps(report, sort_keys=True).encode("utf-8")).hexdigest()


def release_headroom_check(
    scenarios: Iterable[Scenario], report: dict[str, Any]
) -> dict[str, Any]:
    """Whether every stratum of the release worlds passed in a measured gate report.

    Evidence is per stratum: a passing stratum makes all its worlds releasable, including worlds
    that were not measured. Each stratum records how many release worlds were measured and says
    so in ``evidence``. Strata built with lexical traps are refused: the transform is
    experimental (see docs/HEADROOM.md).
    """
    kind = report.get("kind")
    if kind == PROXY_KIND:
        raise ValueError(
            "a headroom proxy is not a headroom result; run `cogmembench headroom` on measured runs"
        )
    if kind != GATE_KIND:
        raise ValueError(f"not a headroom gate report: kind {kind!r}")
    current = thresholds()
    if report.get("thresholds") != current:
        raise ValueError(
            f"report thresholds {report.get('thresholds')} differ from the current {current}"
        )
    if report.get("scoring_version") != SCORING_VERSION:
        raise ValueError(
            f"report scoring version {report.get('scoring_version')!r} is not the current "
            f"default {SCORING_VERSION!r}"
        )
    release: dict[str, list[str]] = defaultdict(list)
    experimental_strata: set[str] = set()
    for scenario in scenarios:
        stratum = stratum_of(scenario)
        release[stratum].append(scenario.public_hash())
        if world_recipe(scenario)["lexical_traps"]:
            experimental_strata.add(stratum)
    measured = report.get("strata", {})
    strata: dict[str, Any] = {}
    for stratum, hashes in sorted(release.items()):
        row = measured.get(stratum)
        known = set(row.get("scenario_public_hashes", [])) if row else set()
        overlap = sum(1 for digest in hashes if digest in known)
        experimental = stratum in experimental_strata
        strata[stratum] = {
            "release_worlds": len(hashes),
            "measured": row is not None,
            "passed": bool(row and row.get("passed")) and not experimental,
            "release_worlds_measured": overlap,
            # The gate passes a stratum, not a world: release worlds need not be the measured ones.
            "evidence": (
                "these worlds"
                if overlap == len(hashes)
                else "some of these worlds"
                if overlap
                else "other worlds of the stratum"
            ),
        }
        if experimental:
            strata[stratum]["refused"] = (
                "lexical traps are experimental: same-template donors raise the control"
            )
    return {
        "report_sha256": report_sha256(report),
        "scoring_version": report["scoring_version"],
        "metric": report.get("metric"),
        "thresholds": current,
        "strata": strata,
        "releasable": bool(strata) and all(row["passed"] for row in strata.values()),
    }
