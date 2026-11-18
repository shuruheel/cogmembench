"""The measured headroom gate, and the release check that depends on it.

``headroom_gate`` scores evaluated or raw trials of three arms (stateless, the ``bm25-content``
control, transcript-full) on given worlds, groups them by stratum (family, tier, recipe) and
applies the thresholds in ``validation.headroom``. It calls no model: ``answer_accuracy`` is
recomputed with the deterministic scorer, and ``answer_accuracy_judged`` is read from rows that
were already judged.

``release_headroom_check`` decides whether worlds may be released: every stratum they belong to
must have passed in a measured report. An offline proxy report is refused.
"""

from __future__ import annotations

import hashlib
import json
from collections import defaultdict
from collections.abc import Iterable
from pathlib import Path
from typing import Any

from ..evaluators import outcome_v2
from ..evaluators.outcome_v2 import SCORING_VERSION, evaluate_outcome_v2
from ..scenarios.schema import Scenario, load_jsonl
from ..scenarios.transforms import recipe_label, stratum_of, world_recipe
from .headroom import (
    ARMS,
    CONTROL_ADAPTER,
    CONTROL_K,
    CONTROL_READ_BUDGET,
    GATE_OBSERVATION_TURNS,
    GATE_OPERATING_MODE,
    GATING_ARMS,
    MAX_CONTROL,
    MIN_CEILING,
    MIN_WORLDS,
    WORLD_BUDGET_CHECKPOINTS,
    arm_of,
    headroom_report,
    thresholds,
)
from .headroom_proxy import PROXY_KIND

GATE_KIND = "headroom-gate"
SCHEMA_VERSION = 1
METRICS = ("answer_accuracy", "answer_accuracy_judged")
ARM_DESCRIPTIONS = {
    "stateless": "condition stateless",
    "control": f"condition automatic-passive on adapter {CONTROL_ADAPTER}",
    "transcript-full": "condition transcript-full",
}


def _trial_io() -> Any:
    """``evaluators.trial_io`` once it exists; until then this module loads rows itself."""
    try:
        from ..evaluators import trial_io
    except ImportError:
        return None
    return trial_io


def _jsonl_files(paths: Iterable[Path | str]) -> list[Path]:
    files: list[Path] = []
    for raw in paths:
        path = Path(raw)
        if path.is_dir():
            found = sorted(path.rglob("*.jsonl"))
            if not found:
                raise ValueError(f"no JSONL files in {path}")
            files.extend(found)
        elif path.exists():
            files.append(path)
        else:
            raise ValueError(f"no such file: {path}")
    return files


def describe_inputs(paths: Iterable[Path | str]) -> list[dict[str, Any]]:
    """``{"path", "sha256", "rows"}`` for each JSONL file, so a report names its evidence."""
    io = _trial_io()
    if io is not None:
        return io.describe_inputs(paths)
    described = []
    for file in _jsonl_files(paths):
        data = file.read_bytes()
        rows = sum(1 for line in data.decode("utf-8").splitlines() if line.strip())
        described.append(
            {"path": str(file), "sha256": hashlib.sha256(data).hexdigest(), "rows": rows}
        )
    return described


def load_scenarios(paths: Iterable[Path | str]) -> list[Scenario]:
    """Worlds from JSONL files or directories of them."""
    io = _trial_io()
    if io is not None:
        return list(io.load_scenarios(paths))
    scenarios: list[Scenario] = []
    for file in _jsonl_files(paths):
        scenarios.extend(load_jsonl(file))
    return scenarios


def load_trials(paths: Iterable[Path | str]) -> list[dict[str, Any]]:
    """Raw or evaluated run rows. Manifests and ledger rows (no trial id) are skipped."""
    io = _trial_io()
    if io is not None:
        return list(io.load_trials(paths))
    trials: list[dict[str, Any]] = []
    for file in _jsonl_files(paths):
        for line in file.read_text(encoding="utf-8").splitlines():
            if not line.strip():
                continue
            row = json.loads(line)
            if isinstance(row, dict) and all(
                key in row for key in ("trial_id", "scenario_id", "condition")
            ):
                trials.append(row)
    return trials


def _index(scenarios: Iterable[Scenario]) -> tuple[dict[str, Scenario], dict[str, list[str]]]:
    by_hash: dict[str, Scenario] = {}
    hashes_by_id: dict[str, list[str]] = defaultdict(list)
    for scenario in scenarios:
        digest = scenario.public_hash()
        if digest in by_hash:
            continue
        by_hash[digest] = scenario
        hashes_by_id[scenario.public.scenario_id].append(digest)
    return by_hash, hashes_by_id


def _match(
    trial: dict[str, Any], by_hash: dict[str, Scenario], hashes_by_id: dict[str, list[str]]
) -> Scenario | None:
    """The world a row was run on, by (id, public hash). ``None`` when the id is unknown."""
    scenario_id = trial["scenario_id"]
    digest = trial.get("scenario_public_hash")
    known = hashes_by_id.get(scenario_id, [])
    if not known:
        return None
    if digest is None:
        if len(known) == 1:
            return by_hash[known[0]]
        raise ValueError(
            f"trial {trial.get('trial_id')!r} has no public hash and id {scenario_id!r} names "
            f"{len(known)} worlds"
        )
    if digest not in known:
        raise ValueError(
            f"trial {trial.get('trial_id')!r} ran on world {scenario_id!r} with public hash "
            f"{digest[:12]}, which no given world has; a report must be about these exact worlds"
        )
    return by_hash[digest]


def _score(trial: dict[str, Any], scenario: Scenario, metric: str, scoring_version: str) -> float:
    if metric == "answer_accuracy":
        if scoring_version == SCORING_VERSION:
            result = evaluate_outcome_v2(trial, scenario)
        else:
            result = evaluate_outcome_v2(trial, scenario, scoring_version=scoring_version)
        return float(result["metrics"]["answer_accuracy"])
    evaluation = trial.get("evaluation") or {}
    value = (evaluation.get("metrics") or {}).get(metric)
    if value is None:
        raise ValueError(
            f"trial {trial.get('trial_id')!r} has no {metric}; judge the run first (no judge "
            "is called here)"
        )
    version = evaluation.get("scoring_version", SCORING_VERSION)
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
    if arm != "control":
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


def _mean(values: list[float]) -> float | None:
    return round(sum(values) / len(values), 4) if values else None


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
    versions = getattr(outcome_v2, "SCORING_VERSIONS", (SCORING_VERSION,))
    if scoring_version not in versions:
        raise ValueError(f"unknown scoring version {scoring_version!r}; expected one of {versions}")
    worlds = list(scenarios)
    by_hash, hashes_by_id = _index(worlds)

    trials, duplicates = _dedupe(list(trials))
    excluded: dict[str, Any] = {
        "invalid": defaultdict(int),
        "no_answers": defaultdict(int),
        "not_comparable": defaultdict(int),
        "duplicates": duplicates,
        "other_arms": 0,
        "unknown_scenarios": 0,
    }
    stratum_rows: list[dict[str, Any]] = []
    group_rows: list[dict[str, Any]] = []
    dense: dict[str, list[float]] = defaultdict(list)
    valid_arms: dict[str, set[str]] = defaultdict(set)
    settings: dict[str, dict[str, set[str]]] = defaultdict(lambda: defaultdict(set))
    for trial in trials:
        arm = arm_of(trial)
        if arm is None:
            excluded["other_arms"] += 1
            continue
        scenario = _match(trial, by_hash, hashes_by_id)
        if scenario is None:
            excluded["unknown_scenarios"] += 1
            continue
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
            continue
        stratum = stratum_of(scenario)
        score = _score(trial, scenario, metric, scoring_version)
        if arm not in ARMS:
            dense[stratum].append(score)
            continue
        if arm in GATING_ARMS:
            seen = settings[stratum]
            seen["models"].add(f"{trial.get('provider') or '?'}/{trial.get('model') or '?'}")
            seen["operating_modes"].add(str(trial.get("operating_mode") or "unrecorded"))
            seen["observation_turns"].add(
                str(trial.get("observation_turns") or GATE_OBSERVATION_TURNS)
            )
            if len(seen["models"]) > 1:
                raise ValueError(
                    f"stratum {stratum} mixes models {sorted(seen['models'])}; the control and "
                    "ceiling must run on one model"
                )
        world = scenario.public_hash()
        valid_arms[world].add(arm)
        stratum_rows.append(
            {"family": stratum, "arm": arm, "answer_accuracy": score, "world": world}
        )
        group = f"{scenario.public.family}/{recipe_label(scenario)}"
        group_rows.append({"family": group, "arm": arm, "answer_accuracy": score, "world": world})

    measured = headroom_report(stratum_rows)["families"]
    hashes_by_stratum: dict[str, list[str]] = defaultdict(list)
    recipes: dict[str, dict[str, Any]] = {}
    for digest, scenario in by_hash.items():
        stratum = stratum_of(scenario)
        hashes_by_stratum[stratum].append(digest)
        recipes[stratum] = {**world_recipe(scenario), "label": recipe_label(scenario)}

    strata: dict[str, Any] = {}
    for stratum in sorted(hashes_by_stratum):
        recipe = recipes[stratum]
        row = measured.get(stratum) or {
            "trials": {arm: 0 for arm in ARMS},
            "floor": None,
            "control": None,
            "ceiling": None,
            "headroom": None,
            "ceiling_ok": False,
            "control_ok": False,
            "passed": False,
        }
        complete = sorted(
            digest
            for digest in hashes_by_stratum[stratum]
            if {"control", "transcript-full"} <= valid_arms[digest]
        )
        given = len(hashes_by_stratum[stratum])
        coverage_ok = len(complete) >= MIN_WORLDS and len(complete) == given
        strata[stratum] = {
            "family": recipe["family"],
            "tier": recipe["tier"],
            "recipe": recipe["label"],
            "trials": row["trials"],
            "floor": row["floor"],
            "control": row["control"],
            "ceiling": row["ceiling"],
            "headroom": row["headroom"],
            "ceiling_ok": row["ceiling_ok"],
            "control_ok": row["control_ok"],
            "dense_control": _mean(dense.get(stratum, [])),
            "settings": {
                key: sorted(values) for key, values in sorted(settings[stratum].items())
            },
            "worlds": given,
            "measured_worlds": len(complete),
            "coverage_ok": coverage_ok,
            "scenario_public_hashes": complete,
            "passed": bool(row["passed"] and coverage_ok),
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
        "groups": headroom_report(group_rows)["families"],
        "passed": bool(strata) and all(row["passed"] for row in strata.values()),
    }


def gate_verdict(row: dict[str, Any]) -> str:
    """The evidence-record wording for one stratum."""
    if not row["coverage_ok"]:
        return f"not measured ({row['measured_worlds']} of {max(row['worlds'], MIN_WORLDS)} worlds)"
    if row["passed"]:
        return "passes"
    if not row["ceiling_ok"] and not row["control_ok"]:
        return "fails on both"
    if not row["control_ok"]:
        return f"fails on the control ({MAX_CONTROL:.2f} allowed)"
    return f"fails on the ceiling ({MIN_CEILING:.2f} needed)"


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
            f"Metric `{report['metric']}`, scoring `{report['scoring_version']}`. A stratum "
            f"passes when the full transcript scores at least {limits['min_ceiling']:.2f}, "
            f"keyword search scores at most {limits['max_control']:.2f}, and every world of "
            f"the stratum was measured, at least {limits['min_worlds']}."
        ),
        "",
        "Arms:",
        "",
    ]
    lines += [f"- {arm}: {text}" for arm, text in report["arms"].items()]
    lines += [
        "",
        (
            "| Family | Tier | Recipe | Worlds | Stateless | Keyword search | Full transcript "
            "| Headroom | Gate |"
        ),
        "|---|---|---|---:|---:|---:|---:|---:|---|",
    ]
    for row in report["strata"].values():
        lines.append(
            f"| {row['family']} | {row['tier']} | {row['recipe']} | "
            f"{row['measured_worlds']}/{row['worlds']} | {_cell(row['floor'])} | "
            f"{_cell(row['control'])} | {_cell(row['ceiling'])} | {_cell(row['headroom'])} | "
            f"{gate_verdict(row)} |"
        )
    dense = {key: row["dense_control"] for key, row in report["strata"].items()}
    if any(value is not None for value in dense.values()):
        lines += ["", "Dense search (shown, does not decide the gate):", ""]
        lines += [f"- {key}: {_cell(value)}" for key, value in dense.items() if value is not None]
    lines += ["", "Settings of the gating rows (control and full transcript):", ""]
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
                f"the control k {comparability['control_k']} and read budget "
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
