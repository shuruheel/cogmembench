"""Leaderboard rows: schema, validation, row builder and renderer.

A row is ranked only when it carries everything needed to read it: the scoring version, a
complete judged score and the deterministic score, the standard controls run on the same worlds,
the world set, extractions per world, agent trials per extraction, a passed reader qualification
record, cost and capture latency. Open and held-out rows also need a passing headroom gate on
their own worlds. A row missing any of these is rejected and every reason is listed.
"""

from __future__ import annotations

import hashlib
import json
import math
import re
from collections import defaultdict
from collections.abc import Mapping, Sequence
from datetime import datetime
from statistics import mean
from typing import Any

from ..evaluators import trial_io
from ..evaluators.outcome_v2 import SCORING_VERSION, SCORING_VERSIONS
from ..runners.controls import CONTROL_ARMS
from ..scenarios.schema import Scenario
from ..scenarios.split import commitment_sha256, world_set_sha256
from ..scenarios.transforms import stratum_of
from ..validation.headroom import MIN_WORLDS
from ..validation.headroom_gate import GATE_KIND, release_headroom_check
from ..validation.reader_qualification import RECORD_VERSION

ROW_SCHEMA = "cogmembench-leaderboard-row-v1"
BOARD_SCHEMA = "cogmembench-leaderboard-v1"
# The standard controls (p5's ``runners.controls.CONTROL_ARMS``); every one is required.
REQUIRED_CONTROLS = CONTROL_ARMS
OPTIONAL_CONTROLS: tuple[str, ...] = ()
CONTROL_CONDITIONS = {"stateless": "stateless", "transcript-full": "transcript-full"}
CONTROL_ADAPTERS = ("bm25-content", "dense-content")
SPLITS = ("open", "held-out", "diagnostic")
COST_STATUSES = ("known", "lower_bound")
SYSTEM_CONDITION = "automatic-passive"
CONTROL_LABELS = {
    "stateless": "Stateless",
    "bm25-content": "Keyword search",
    "dense-content": "Dense search",
    "transcript-full": "Full transcript",
}
EXTRACTION_VARIANCE_LINE = (
    "One extraction per world: a change between runs mixes server changes with extraction "
    "variance, and one extraction per world cannot separate them."
)
DIAGNOSTIC_LINE = (
    "Diagnostic: the headroom gate is not met or was not checked on these worlds. "
    "These rows are not a ranking."
)
_HEX64 = re.compile(r"^[0-9a-f]{64}$")
# Checkpoints whose read budget comes from the world (rederivability control), not the run.
WORLD_BUDGET_CHECKPOINTS = frozenset({"reuse", "reuse_repaired"})


def known_scoring_versions() -> tuple[str, ...]:
    return tuple(SCORING_VERSIONS)


def min_headroom_worlds() -> int:
    """The headroom gate's ``MIN_WORLDS`` (``validation.headroom``)."""
    return int(MIN_WORLDS)


def settings_sha256(settings: Mapping[str, Any]) -> str:
    return hashlib.sha256(
        json.dumps(settings, sort_keys=True, separators=(",", ":")).encode()
    ).hexdigest()


# ---------------------------------------------------------------- validation


def _get(row: Mapping[str, Any], dotted: str) -> Any:
    value: Any = row
    for part in dotted.split("."):
        if not isinstance(value, Mapping) or part not in value:
            return None
        value = value[part]
    return value


def _is_hex64(value: Any) -> bool:
    return isinstance(value, str) and bool(_HEX64.match(value))


def _is_unit(value: Any) -> bool:
    return (
        isinstance(value, (int, float))
        and not isinstance(value, bool)
        and math.isfinite(value)
        and 0.0 <= value <= 1.0
    )


def _is_int(value: Any, minimum: int) -> bool:
    return isinstance(value, int) and not isinstance(value, bool) and value >= minimum


def _is_nonneg(value: Any) -> bool:
    return (
        isinstance(value, (int, float))
        and not isinstance(value, bool)
        and math.isfinite(value)
        and value >= 0
    )


def _nonempty_str(value: Any) -> bool:
    return isinstance(value, str) and bool(value.strip())


def _range(cell: Mapping[str, Any]) -> str:
    low, high = cell.get("low"), cell.get("high")
    if _is_unit(low) and _is_unit(high):
        return f"{low:.3f}–{high:.3f}"
    return "range unknown"


def _check_judged(cell: Any, where: str, reasons: list[str]) -> None:
    if not isinstance(cell, Mapping):
        reasons.append(f"missing {where}")
        return
    if cell.get("status") != "complete":
        reasons.append(
            f"{where} is incomplete ({_range(cell)}): rank needs a complete judged score"
        )
        return
    if not _is_unit(cell.get("mean")):
        reasons.append(f"missing {where}.mean" if cell.get("mean") is None
                       else f"{where}.mean is not in [0, 1]")


def validate_row(
    row: Mapping[str, Any], *, commitments: Mapping[str, dict[str, Any]] | None = None
) -> list[str]:
    """Every reason the row cannot be ranked; an empty list means it can."""
    if not isinstance(row, Mapping):
        return [f"row is a {type(row).__name__}, not a JSON object"]
    reasons: list[str] = []
    if row.get("schema") != ROW_SCHEMA:
        reasons.append(f"schema is {row.get('schema')!r}, not {ROW_SCHEMA!r}")

    for field in ("name", "adapter", "version"):
        if not _nonempty_str(_get(row, f"system.{field}")):
            reasons.append(f"missing system.{field}")
    if not _is_hex64(_get(row, "system.settings_sha256")):
        reasons.append("missing system.settings_sha256 (64-hex of the adapter settings)")

    version = row.get("scoring_version")
    if version is None:
        seen = row.get("scoring_versions_seen")
        reasons.append(
            f"missing scoring_version (trials scored under {', '.join(map(str, seen))})"
            if isinstance(seen, list) and seen
            else "missing scoring_version"
        )
    elif version not in known_scoring_versions():
        reasons.append(f"scoring_version {version!r} is unknown")
    budget = row.get("read_budget_tokens")
    if not _is_int(budget, 1):
        reasons.append("missing read_budget_tokens (int > 0)")
    model = row.get("agent_model")
    if not _nonempty_str(model):
        reasons.append("missing agent_model (one tested model across the system trials)")
    _check_conditions(row.get("conditions"), "conditions", budget, None, reasons,
                      require_budget=True)
    _check_invalid(row.get("invalid_trials"), "invalid_trials", reasons)

    split = _get(row, "split.name")
    if split not in SPLITS:
        reasons.append(f"split.name {split!r} is not one of {', '.join(SPLITS)}")

    world_set = _get(row, "worlds.world_set_sha256")
    count = _get(row, "worlds.count")
    families = _get(row, "worlds.families")
    if not _is_int(count, 1):
        reasons.append("missing worlds.count (int > 0)")
    if not _is_hex64(world_set):
        reasons.append("missing worlds.world_set_sha256")
    if not isinstance(families, Mapping) or not families:
        reasons.append("missing worlds.families")
    elif not all(_is_int(n, 1) for n in families.values()):
        reasons.append("worlds.families values are not ints > 0")
    elif _is_int(count, 1) and sum(families.values()) != count:
        reasons.append("worlds.count is not the sum of worlds.families")

    if not _is_int(row.get("extractions_per_world"), 1):
        reasons.append("missing extractions_per_world (int >= 1)")
    if not _is_int(row.get("agent_trials"), 1):
        reasons.append("missing agent_trials (int >= 1)")

    judged = _get(row, "scores.judged")
    _check_judged(judged, "scores.judged", reasons)
    if isinstance(judged, Mapping) and judged.get("status") == "complete":
        for field in ("judge_model", "judge_prompt_version"):
            if not _nonempty_str(judged.get(field)):
                reasons.append(f"missing scores.judged.{field}")
    if not _is_unit(_get(row, "scores.deterministic.mean")):
        reasons.append("missing scores.deterministic.mean")
    if not isinstance(_get(row, "scores.deterministic.per_family"), Mapping):
        reasons.append("missing scores.deterministic.per_family")

    controls = row.get("controls") if isinstance(row.get("controls"), Mapping) else {}
    for arm in (*REQUIRED_CONTROLS, *(c for c in OPTIONAL_CONTROLS if c in controls)):
        cell = controls.get(arm)
        where = f"controls.{arm}"
        if not isinstance(cell, Mapping):
            reasons.append(f"missing {where} (standard control on the same worlds)")
            continue
        if not _is_unit(cell.get("deterministic")):
            reasons.append(f"missing {where}.deterministic")
        if cell.get("judged_status", "complete") != "complete":
            reasons.append(
                f"{where}.judged is incomplete ({_range(cell.get('judged_range') or {})})"
            )
        elif not _is_unit(cell.get("judged")):
            reasons.append(f"missing {where}.judged")
        if cell.get("world_set_sha256") != world_set:
            reasons.append(
                f"{where}.world_set_sha256 differs from worlds.world_set_sha256 "
                "(control run on other worlds)"
            )
        if not _is_int(cell.get("trials"), max(count if _is_int(count, 1) else 1, 1)):
            reasons.append(f"{where}.trials is below worlds.count")
        _check_conditions(cell.get("conditions"), f"{where}.conditions", budget,
                          model if _nonempty_str(model) else None, reasons)
        _check_invalid(cell.get("invalid_trials"), f"{where}.invalid_trials", reasons)

    if split in ("open", "held-out"):
        _check_headroom(row.get("headroom"), world_set, reasons)

    if split == "held-out":
        cited = _get(row, "split.commitment_sha256")
        if not _is_hex64(cited):
            reasons.append("missing split.commitment_sha256 (required for held-out)")
        elif commitments is None:
            reasons.append("held-out row cannot be checked: no commitment files given")
        elif cited not in commitments:
            reasons.append("split.commitment_sha256 does not match any commitment given")
        elif commitments[cited].get("held_out_public_set_sha256") != world_set:
            reasons.append(
                "worlds.world_set_sha256 is not the commitment's held_out_public_set_sha256"
            )

    record = row.get("reader_qualification")
    if not isinstance(record, Mapping) or not _nonempty_str(record.get("record_id")):
        reasons.append("missing reader_qualification.record_id")
    else:
        if record.get("passed") is not True:
            reasons.append("reader_qualification.passed is not true")
        if not _is_hex64(record.get("record_sha256")):
            reasons.append("missing reader_qualification.record_sha256")

    _check_cost(row.get("cost"), reasons)
    _check_latency(row.get("capture_latency"), reasons)

    runs = _get(row, "evidence.runs")
    if not isinstance(runs, list) or not runs or not all(_nonempty_str(r) for r in runs):
        reasons.append("missing evidence.runs")
    if not _nonempty_str(_get(row, "evidence.record")):
        reasons.append("missing evidence.record (path to a results record)")

    created = row.get("created_at")
    try:
        datetime.fromisoformat(str(created))
    except ValueError:
        reasons.append("missing created_at (ISO 8601)")
    return reasons


def _check_conditions(
    conditions: Any,
    where: str,
    budget: Any,
    model: str | None,
    reasons: list[str],
    *,
    require_budget: bool = False,
) -> None:
    """The arm ran with one agent model, no applied ablation and the declared read budget."""
    if not isinstance(conditions, Mapping):
        reasons.append(f"missing {where} (agent model, ablation and read budget of the trials)")
        return
    models = conditions.get("agent_model")
    if not isinstance(models, list) or len(models) != 1 or not _nonempty_str(models[0]):
        reasons.append(f"{where}.agent_model is {models!r}: the trials need one agent model")
    elif model is not None and models[0] != model:
        reasons.append(f"{where}.agent_model {models[0]!r} differs from agent_model {model!r}")
    ablation = conditions.get("ablation")
    if ablation != ["none"]:
        reasons.append(f"{where}.ablation is {ablation!r}: ranked trials run with no ablation")
    budgets = conditions.get("read_budget_tokens")
    if not isinstance(budgets, list):
        reasons.append(f"missing {where}.read_budget_tokens")
    elif require_budget and not budgets:
        reasons.append(f"{where}.read_budget_tokens is empty: the trials record no read budget")
    elif _is_int(budget, 1) and any(b != budget for b in budgets):
        reasons.append(
            f"{where}.read_budget_tokens {budgets} differs from read_budget_tokens {budget}"
        )


def _check_invalid(value: Any, where: str, reasons: list[str]) -> None:
    if not _is_int(value, 0):
        reasons.append(f"missing {where}")
    elif value:
        reasons.append(
            f"{where} is {value}: invalid trials are not dropped, so a ranked arm needs "
            "every trial valid"
        )


def _check_headroom(headroom: Any, world_set: Any, reasons: list[str]) -> None:
    if not isinstance(headroom, Mapping):
        reasons.append(
            "missing headroom (p1 headroom gate on this row's worlds); "
            "only a diagnostic row can be accepted without it"
        )
        return
    if headroom.get("kind") == "headroom-proxy":
        reasons.append("headroom is a proxy, not a measured gate")
        return
    if headroom.get("world_set_sha256") != world_set:
        reasons.append(
            "headroom.world_set_sha256 differs from worlds.world_set_sha256 (the gate must "
            "have measured this row's own worlds)"
        )
    if not _is_hex64(headroom.get("report_sha256")):
        reasons.append("headroom.report_sha256 missing (the gate report it was checked against)")
    strata = headroom.get("strata")
    if not isinstance(strata, list) or not strata:
        reasons.append("missing headroom.strata")
        return
    declared = headroom.get("min_worlds")
    if declared is not None and not _is_int(declared, 0):
        reasons.append("headroom.min_worlds is not an int")
        declared = 0
    floor = max(min_headroom_worlds(), int(declared or 0))
    for stratum in strata:
        label = stratum.get("stratum", "?") if isinstance(stratum, Mapping) else "?"
        if not isinstance(stratum, Mapping) or stratum.get("passed") is not True:
            reasons.append(f"headroom gate not met in stratum {label}")
        elif not _is_int(stratum.get("worlds"), floor):
            reasons.append(f"headroom stratum {label} has fewer than {floor} worlds")
        elif stratum.get("evidence") != "these worlds":
            # Plan 8.1: a row's headroom is measured on the row's own worlds, not inferred
            # from other worlds of the stratum.
            reasons.append(
                f"headroom stratum {label} was not measured on this row's worlds "
                f"(evidence: {stratum.get('evidence')!r})"
            )


def _check_cost(cost: Any, reasons: list[str]) -> None:
    if not isinstance(cost, Mapping):
        reasons.append("missing cost")
        return
    if not _is_nonneg(cost.get("total_usd_per_world")):
        reasons.append("missing cost.total_usd_per_world (>= 0)")
    status = cost.get("status")
    if status == "unknown":
        reasons.append("cost.status 'unknown' cannot be ranked")
    elif status not in COST_STATUSES:
        reasons.append(f"cost.status {status!r} is not one of {', '.join(COST_STATUSES)}")
    for field in ("extraction_usd_per_world", "agent_usd_per_world"):
        value = cost.get(field)
        if value is not None and not _is_nonneg(value):
            reasons.append(f"cost.{field} is negative or not a number")
    if not _nonempty_str(cost.get("source")):
        reasons.append("missing cost.source")


def _check_latency(latency: Any, reasons: list[str]) -> None:
    if not isinstance(latency, Mapping):
        reasons.append("missing capture_latency")
        return
    if latency.get("synchronous") is True:
        if latency.get("p50_seconds") is not None or latency.get("p90_seconds") is not None:
            reasons.append("capture_latency is synchronous but carries percentiles")
        return
    p50, p90 = latency.get("p50_seconds"), latency.get("p90_seconds")
    if not _is_nonneg(p50):
        reasons.append("missing capture_latency.p50_seconds")
    if not _is_nonneg(p90):
        reasons.append("missing capture_latency.p90_seconds")
    if _is_nonneg(p50) and _is_nonneg(p90) and p90 < p50:
        reasons.append("capture_latency.p90_seconds < p50_seconds")
    if not _nonempty_str(latency.get("method")):
        reasons.append("missing capture_latency.method")
    for field in ("measured", "censored"):
        if not _is_int(latency.get(field), 0):
            reasons.append(f"missing capture_latency.{field}")


# ---------------------------------------------------------------- row builder


def control_arm(row: Mapping[str, Any]) -> str | None:
    condition = row.get("condition")
    if condition in CONTROL_CONDITIONS:
        return CONTROL_CONDITIONS[condition]
    if condition == SYSTEM_CONDITION and row.get("backend") in CONTROL_ADAPTERS:
        return str(row["backend"])
    return None


def _ablation_label(row: Mapping[str, Any]) -> str:
    if row.get("ablation_applied") is False:
        return "none"
    return str(row.get("ablation") or "none")


def _row_budgets(row: Mapping[str, Any]) -> set[int]:
    """Read budgets the trial recorded at its checkpoints (world-set budgets excluded)."""
    retrievals = row.get("retrievals")
    if not isinstance(retrievals, Mapping):
        return set()
    budgets: set[int] = set()
    for checkpoint, retrieval in retrievals.items():
        if checkpoint in WORLD_BUDGET_CHECKPOINTS or not isinstance(retrieval, Mapping):
            continue
        value = retrieval.get("budget_tokens")
        if _is_int(value, 1):
            budgets.add(value)
    return budgets


def arm_conditions(rows: Sequence[Mapping[str, Any]]) -> dict[str, list[Any]]:
    """The agent models, ablations and read budgets seen in one arm's trials."""
    budgets: set[int] = set()
    for row in rows:
        budgets |= _row_budgets(row)
    return {
        "agent_model": sorted({str(r["model"]) for r in rows if r.get("model")}),
        "ablation": sorted({_ablation_label(r) for r in rows}),
        "read_budget_tokens": sorted(budgets),
    }


def _row_scores(
    row: Mapping[str, Any], scenario: Scenario | None, judge: Any, scoring_version: str
) -> tuple[float, float | None]:
    """(deterministic, judged or None) for one trial."""
    if scenario is not None:
        try:
            metrics = trial_io.rescore(
                dict(row), scenario, judge=judge, scoring_version=scoring_version
            )["metrics"]
        except LookupError:  # a cached-verdict judge without this verdict
            metrics = trial_io.rescore(dict(row), scenario, scoring_version=scoring_version)[
                "metrics"
            ]
    else:
        metrics = _get(row, "evaluation.metrics")
        if not isinstance(metrics, Mapping) or "answer_accuracy" not in metrics:
            raise ValueError(
                f"trial {row.get('trial_id')} has no evaluation and no matching world; "
                "pass the worlds to rescore it"
            )
    judged = metrics.get("answer_accuracy_judged")
    return float(metrics["answer_accuracy"]), (None if judged is None else float(judged))


def _arm_summary(
    rows: Sequence[Mapping[str, Any]],
    scenarios: Mapping[str, Scenario] | None,
    judge: Any,
    scoring_version: str = SCORING_VERSION,
) -> dict[str, Any]:
    by_world: dict[str, list[tuple[float, float | None]]] = defaultdict(list)
    family: dict[str, str] = {}
    extraction: dict[str, set[Any]] = defaultdict(set)
    trials: dict[tuple[str, Any], int] = defaultdict(int)
    for row in rows:
        public = row.get("scenario_public_hash")
        if not public:
            raise ValueError(f"trial {row.get('trial_id')} has no scenario_public_hash")
        scenario = None
        if scenarios is not None:
            scenario = scenarios.get(public)
            if scenario is None:
                raise ValueError(f"trial {row.get('trial_id')}: no world with public hash {public}")
        by_world[public].append(_row_scores(row, scenario, judge, scoring_version))
        family[public] = str(row.get("family") or (scenario.public.family if scenario else "?"))
        index = row.get("extraction_index")
        extraction[public].add(index)
        trials[(public, index)] += 1
    if not by_world:
        return {}
    det_world = {w: mean(d for d, _ in scores) for w, scores in by_world.items()}
    missing = sum(1 for scores in by_world.values() for _, j in scores if j is None)
    low_world = {w: mean(d if j is None else j for d, j in s) for w, s in by_world.items()}
    high_world = {w: mean(1.0 if j is None else j for _, j in s) for w, s in by_world.items()}
    # Plan 8.10: a family that mixes recipe strata (classic and apply recursive worlds) is
    # split into its strata, never averaged into one cell. Needs the worlds.
    cell_of = dict(family)
    if scenarios is not None:
        strata = {world: stratum_of(scenarios[world]) for world in by_world}
        mixed = {
            name
            for name in set(family.values())
            if len({strata[w] for w in by_world if family[w] == name}) > 1
        }
        cell_of = {w: (strata[w] if family[w] in mixed else family[w]) for w in by_world}
    per_family: dict[str, list[float]] = defaultdict(list)
    for world, value in det_world.items():
        per_family[cell_of[world]].append(value)
    families: dict[str, int] = defaultdict(int)
    for world in by_world:
        families[family[world]] += 1
    judged: dict[str, Any] = {
        "trials": sum(len(s) for s in by_world.values()),
        "unjudged_trials": missing,
    }
    if missing:
        judged.update(
            status="incomplete",
            mean=None,
            low=round(mean(low_world.values()), 4),
            high=round(mean(high_world.values()), 4),
        )
    else:
        judged.update(status="complete", mean=round(mean(low_world.values()), 4))
    return {
        "worlds": sorted(by_world),
        "families": dict(sorted(families.items())),
        "deterministic": round(mean(det_world.values()), 4),
        "per_family": {f: round(mean(v), 4) for f, v in sorted(per_family.items())},
        "judged": judged,
        "trials": judged["trials"],
        "extractions_per_world": min(len(v) for v in extraction.values()),
        "agent_trials": min(trials.values()),
    }


def build_row(
    *,
    rows: Sequence[Mapping[str, Any]],
    scenarios: Sequence[Scenario] | None,
    system: Mapping[str, Any],
    split: Mapping[str, Any],
    read_budget_tokens: int,
    evidence: Mapping[str, Any],
    created_at: str,
    reader_qualification: Mapping[str, Any] | None = None,
    cost: Mapping[str, Any] | None = None,
    capture_latency: Mapping[str, Any] | None = None,
    headroom: Mapping[str, Any] | None = None,
    judge: Any = None,
    judge_model: str | None = None,
    judge_prompt_version: str | None = None,
    scoring_version: str = SCORING_VERSION,
) -> dict[str, Any]:
    """A leaderboard row from trial rows (raw with ``scenarios``, or evaluated).

    System rows are valid ``automatic-passive`` rows whose backend is ``system["adapter"]``;
    control rows are valid ``stateless`` and ``transcript-full`` rows and ``automatic-passive``
    rows of a control adapter. Invalid trials are counted per arm (``invalid_trials``), not
    scored. Each arm records its agent models, applied ablations and recorded read budgets
    (``conditions``). ``scoring_version`` is the one given when the rows are rescored here
    (``trial_io.rescore``), else the one version the rows were evaluated under. Fields that
    cannot be filled are left out, so ``validate_row`` names them. Worlds are matched by public
    hash (``trial_io.match_trials``: a known id with another hash raises ``HashMismatch``).
    ``headroom`` is either the row's own headroom field or a measured gate report from
    ``cogmembench headroom``, which is checked on the system's worlds through
    ``release_headroom_check`` and needs ``scenarios``.
    """
    if scoring_version not in SCORING_VERSIONS:
        raise ValueError(f"unknown scoring version {scoring_version!r}")
    by_hash = trial_io.index_by_public_hash(scenarios) if scenarios is not None else None
    adapter = system.get("adapter")

    def is_system(r: Mapping[str, Any]) -> bool:
        return r.get("condition") == SYSTEM_CONDITION and r.get("backend") == adapter

    all_arms: dict[str, list[Mapping[str, Any]]] = defaultdict(list)
    for r in rows:
        arm = control_arm(r)
        if arm is not None and arm != adapter:
            all_arms[arm].append(r)
    system_all = [r for r in rows if is_system(r)]
    # Invalid trials are counted, not scored; validate_row rejects an arm that has any.
    system_rows = [r for r in system_all if r.get("valid", True)]
    arms = {arm: [r for r in rs if r.get("valid", True)] for arm, rs in all_arms.items()}
    if scenarios is not None:
        scored = [*system_rows, *(r for rs in arms.values() for r in rs)]
        trial_io.match_trials([dict(r) for r in scored if r.get("scenario_id")], scenarios)
    summary = _arm_summary(system_rows, by_hash, judge, scoring_version)
    if by_hash is not None:
        versions = {scoring_version}
    else:
        versions = {
            str(_get(r, "evaluation.scoring_version") or "missing")
            for r in (*system_rows, *(r for rs in arms.values() for r in rs))
        }
    conditions = arm_conditions(system_rows)

    row: dict[str, Any] = {
        "schema": ROW_SCHEMA,
        "system": {
            key: system[key] for key in ("name", "adapter", "version") if system.get(key)
        },
        "read_budget_tokens": read_budget_tokens,
        "conditions": conditions,
        "invalid_trials": len(system_all) - len(system_rows),
        "split": dict(split),
        "evidence": {
            **evidence,
            "runs": list(evidence.get("runs") or [])
            or sorted({str(r["run_id"]) for r in system_rows if r.get("run_id")}),
        },
        "created_at": created_at,
    }
    if len(versions) == 1 and "missing" not in versions:
        row["scoring_version"] = next(iter(versions))
    else:
        row["scoring_versions_seen"] = sorted(versions)
    if len(conditions["agent_model"]) == 1:
        row["agent_model"] = conditions["agent_model"][0]
    if system.get("settings") is not None:
        row["system"]["settings_sha256"] = settings_sha256(system["settings"])
    elif system.get("settings_sha256"):
        row["system"]["settings_sha256"] = system["settings_sha256"]
    if summary:
        world_set = world_set_sha256(summary["worlds"])
        row["worlds"] = {
            "count": len(summary["worlds"]),
            "world_set_sha256": world_set,
            "families": summary["families"],
        }
        row["extractions_per_world"] = summary["extractions_per_world"]
        row["agent_trials"] = summary["agent_trials"]
        judged = dict(summary["judged"])
        if judged["status"] == "complete":
            judged["judge_model"] = judge_model
            judged["judge_prompt_version"] = judge_prompt_version
        row["scores"] = {
            "judged": judged,
            "deterministic": {"mean": summary["deterministic"],
                              "per_family": summary["per_family"]},
        }
    controls: dict[str, Any] = {}
    for arm, arm_rows in sorted(arms.items()):
        arm_summary = _arm_summary(arm_rows, by_hash, judge, scoring_version)
        if not arm_summary:
            controls[arm] = {
                "invalid_trials": len(all_arms[arm]),
                "conditions": arm_conditions(all_arms[arm]),
            }
            continue
        cell: dict[str, Any] = {
            "deterministic": arm_summary["deterministic"],
            "judged": arm_summary["judged"]["mean"],
            "judged_status": arm_summary["judged"]["status"],
            "world_set_sha256": world_set_sha256(arm_summary["worlds"]),
            "worlds": len(arm_summary["worlds"]),
            "trials": arm_summary["trials"],
            "invalid_trials": len(all_arms[arm]) - len(arm_rows),
            "conditions": arm_conditions(arm_rows),
        }
        if cell["judged_status"] != "complete":
            cell["judged_range"] = {
                "low": arm_summary["judged"]["low"],
                "high": arm_summary["judged"]["high"],
            }
        controls[arm] = cell
    row["controls"] = controls
    if headroom is not None:
        if headroom.get("kind") == "headroom-proxy":
            raise ValueError("a headroom proxy is not a headroom result; give a gate report")
        if not is_gate_report(headroom):
            raise ValueError(
                "headroom must be a `cogmembench headroom` gate report; a hand-written "
                "headroom field is not copied into a row"
            )
        if by_hash is None:
            raise ValueError(
                "a headroom gate report is checked on the row's worlds; pass the worlds "
                "(--scenarios)"
            )
        row["headroom"] = headroom_from_gate(
            headroom, [by_hash[h] for h in (summary or {}).get("worlds", [])]
        )
    if reader_qualification is not None:
        row["reader_qualification"] = dict(reader_qualification)
    if cost is not None:
        row["cost"] = dict(cost)
    if capture_latency is not None:
        row["capture_latency"] = dict(capture_latency)
    return row


def is_gate_report(headroom: Mapping[str, Any]) -> bool:
    """A whole ``cogmembench headroom`` report (strata keyed by name), not a row's field."""
    return headroom.get("kind") == GATE_KIND and isinstance(headroom.get("strata"), Mapping)


def headroom_from_gate(
    report: Mapping[str, Any], scenarios: Sequence[Scenario]
) -> dict[str, Any]:
    """The row's ``headroom`` field from a measured gate report, on the row's worlds.

    The verdict is p1's ``release_headroom_check``: a stratum passes when the gate passed it
    on measured runs; a proxy report is refused there. Plan 8.1 asks for more than the release
    check: the gate must have run on the row's own worlds. Each stratum's ``worlds`` is the
    number of the row's worlds the gate measured (so ``validate_row``'s ``MIN_WORLDS`` floor
    counts measured worlds), its ``evidence`` must be ``"these worlds"``, and
    ``world_set_sha256`` is the hash of the row's worlds the report measured, which equals the
    row's world set only when every world was measured.
    """
    if not scenarios:
        return {"kind": GATE_KIND, "strata": []}
    check = release_headroom_check(scenarios, dict(report))
    measured = {
        digest
        for cell in (report.get("strata") or {}).values()
        for digest in cell.get("scenario_public_hashes", [])
    }
    return {
        "kind": GATE_KIND,
        "report_sha256": check["report_sha256"],
        "scoring_version": check["scoring_version"],
        "metric": check["metric"],
        "passed": check["releasable"],
        "min_worlds": MIN_WORLDS,
        "world_set_sha256": world_set_sha256(
            s.public_hash() for s in scenarios if s.public_hash() in measured
        ),
        "strata": [
            {
                "stratum": name,
                "worlds": cell["release_worlds_measured"],
                "release_worlds": cell["release_worlds"],
                "passed": cell["passed"],
                "evidence": cell["evidence"],
                **({"refused": cell["refused"]} if "refused" in cell else {}),
            }
            for name, cell in sorted(check["strata"].items())
        ],
    }


def reader_qualification_from_record(record: Mapping[str, Any], raw: bytes,
                                     fallback_id: str) -> dict[str, Any]:
    """The row's reference to a p2 reader-qualification record (``reader-qualification-v1``)."""
    return {
        "record_id": str(record.get("record_id") or record.get("id") or fallback_id),
        "record_version": record.get("record_version"),
        "passed": record.get("passed") is True
        and record.get("record_version") == RECORD_VERSION,
        "record_sha256": hashlib.sha256(raw).hexdigest(),
    }


# ---------------------------------------------------------------- board


def build_leaderboard(
    rows: Sequence[tuple[str, Mapping[str, Any]]],
    *,
    generated_at: str,
    commitments: Mapping[str, dict[str, Any]] | None = None,
) -> dict[str, Any]:
    # One ranked table per split, scoring version, budget, world set and judge: rows measured
    # on different worlds (bank vs nickname worlds share ids) or judged by different judges
    # are not comparable, so they are never sorted together.
    tables: dict[tuple[str, str, int, str, str, str], list[dict[str, Any]]] = defaultdict(list)
    rejected = []
    for source, row in rows:
        try:
            reasons = validate_row(row, commitments=commitments)
        except Exception as error:  # noqa: BLE001 - one malformed row must not stop the board
            reasons = [f"row could not be validated: {type(error).__name__}: {error}"]
        if reasons:
            rejected.append(
                {"source": source, "system": _get(row, "system.name"), "reasons": reasons}
            )
            continue
        judged = row["scores"]["judged"]
        key = (
            row["split"]["name"],
            row["scoring_version"],
            int(row["read_budget_tokens"]),
            str(row["worlds"]["world_set_sha256"]),
            str(judged.get("judge_model") or ""),
            str(judged.get("judge_prompt_version") or ""),
        )
        tables[key].append({"source": source, **row})
    order = {name: index for index, name in enumerate(SPLITS)}
    return {
        "schema": BOARD_SCHEMA,
        "generated_at": generated_at,
        "tables": [
            {
                "split": split,
                "scoring_version": version,
                "read_budget_tokens": budget,
                "world_set_sha256": world_set,
                "judge_model": judge_model or None,
                "judge_prompt_version": judge_prompt or None,
                "rows": sorted(
                    entries,
                    key=lambda r: (-r["scores"]["judged"]["mean"], r["system"]["name"]),
                ),
            }
            for (split, version, budget, world_set, judge_model, judge_prompt), entries in sorted(
                tables.items(), key=lambda item: (order[item[0][0]], *item[0][1:])
            )
        ],
        "rejected": rejected,
    }


def _fmt(value: Any) -> str:
    return "—" if value is None else f"{value:.2f}"


def _cost(cost: Mapping[str, Any]) -> str:
    text = f"${cost['total_usd_per_world']:.2f}"
    return f"≥ {text}" if cost["status"] == "lower_bound" else text


def _latency(latency: Mapping[str, Any]) -> str:
    if latency.get("synchronous") is True:
        return "synchronous"
    return f"{latency['p50_seconds']:.1f} / {latency['p90_seconds']:.1f}"


def render_leaderboard_markdown(board: Mapping[str, Any]) -> str:
    lines = ["# CogMemBench leaderboard", "", f"Generated {board['generated_at']}.", ""]
    if not board["tables"]:
        lines += ["No row passed validation.", ""]
    for table in board["tables"]:
        lines += [
            (
                f"## {table['split']} · {table['scoring_version']} · "
                f"read budget {table['read_budget_tokens']} tokens"
            ),
            "",
            (
                f"World set `{str(table.get('world_set_sha256') or '?')[:12]}`; judge "
                f"{table.get('judge_model') or 'none'} "
                f"(prompt {table.get('judge_prompt_version') or 'none'})."
            ),
            "",
        ]
        if table["split"] == "diagnostic":
            lines += [DIAGNOSTIC_LINE, ""]
        lines += [
            "| System | Worlds | Extractions × trials | Judged | Deterministic | "
            + " | ".join(CONTROL_LABELS[c] for c in REQUIRED_CONTROLS)
            + " | Full minus keyword | Cost per world | Capture p50 / p90 (s) | Reader record |",
            "|---|---:|---:|---:|---:|" + "---:|" * len(REQUIRED_CONTROLS) + "---:|---:|---|---|",
        ]
        for row in table["rows"]:
            controls = row["controls"]
            gap = controls["transcript-full"]["judged"] - controls["bm25-content"]["judged"]
            lines.append(
                "| "
                + " | ".join(
                    [
                        f"{row['system']['name']} ({row['system']['version']})",
                        str(row["worlds"]["count"]),
                        f"{row['extractions_per_world']} × {row['agent_trials']}",
                        _fmt(row["scores"]["judged"]["mean"]),
                        _fmt(row["scores"]["deterministic"]["mean"]),
                        *(_fmt(controls[c]["judged"]) for c in REQUIRED_CONTROLS),
                        _fmt(gap),
                        _cost(row["cost"]),
                        _latency(row["capture_latency"]),
                        row["reader_qualification"]["record_id"],
                    ]
                )
                + " |"
            )
        lines += [
            "",
            (
                "Judged means; control columns are judged means on the same worlds. "
                "Deterministic means are a lower bound on the judged ones."
            ),
        ]
        if any(row["extractions_per_world"] == 1 for row in table["rows"]):
            lines += ["", EXTRACTION_VARIANCE_LINE]
        lines.append("")
    if board["rejected"]:
        lines += ["## Rejected rows", ""]
        for item in board["rejected"]:
            lines.append(f"- `{item['source']}` ({item['system'] or 'no system name'}):")
            lines += [f"  - {reason}" for reason in item["reasons"]]
        lines.append("")
    return "\n".join(lines)


__all__ = [
    "BOARD_SCHEMA",
    "OPTIONAL_CONTROLS",
    "REQUIRED_CONTROLS",
    "ROW_SCHEMA",
    "build_leaderboard",
    "build_row",
    "commitment_sha256",
    "headroom_from_gate",
    "is_gate_report",
    "known_scoring_versions",
    "reader_qualification_from_record",
    "render_leaderboard_markdown",
    "validate_row",
]
