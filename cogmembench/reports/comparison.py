"""Comparison report: system arms next to the four standard controls, on the same worlds.

Every table includes ``stateless``, ``bm25-content``, ``dense-content`` and ``transcript-full``.
A report without all four is refused unless the caller allows it; a missing arm then shows as
``not run`` with a warning. A family mean is the mean over worlds of each world's mean over its
trials, so worlds weigh equally when repetitions differ. The ``all`` column is the mean over all
worlds, not the mean of the family means.

An arm whose embedder says it is not evidence (the hash embedder used for deterministic-v1 runs)
is labelled ``[hash embedder, not evidence]`` and named in the warnings.

The report also breaks scores down by each checkpoint's read budget (``by_budget``,
``by_family_budget``), using the natural-v1 per-checkpoint stated checks; nothing is rescored.
It carries capture latency and cost per world for each arm (``capture``, ``cost``, from
``reports.capture_cost``), where an unknown value is ``unknown``, never 0.
"""

from __future__ import annotations

import json
from collections import defaultdict
from dataclasses import dataclass
from pathlib import Path
from statistics import fmean
from typing import Any

from ..runners.controls import BUNDLE_KIND, CONTROL_ARMS, MATCHED_TRANSCRIPT_ARM
from .capture_cost import arm_capture, arm_cost, format_usd, load_prices

REPORT_KIND = "cogmembench-comparison"
REPORT_SCHEMA_VERSION = 1
NON_PERSISTENT = ("stateless", "transcript", "transcript-full")
CONTROL_SET = (*CONTROL_ARMS, MATCHED_TRANSCRIPT_ARM)
NOT_EVIDENCE = " [hash embedder, not evidence]"
UNRECORDED_BUDGET = "unrecorded"
BUDGET_NOTES = (
    (
        "- The full transcript ignores the read budget; it is grouped by the budget the "
        "checkpoint declares."
    ),
    (
        "- Bitemporal checkpoints are unweighted here. Its trial score counts repair twice, so "
        "these means differ from the by-family table."
    ),
)
CAPTURE_NOTES = (
    (
        "- Ready is the time from the ingest call to the first poll that saw the memory "
        "readable, observed by the client. Measured submissions were seen pending at least "
        "once; censored ones were already ready at the first poll, so their time is only an "
        "upper bound and is left out of p50 and p90."
    ),
    (
        "- `immediate`: the adapter ingests synchronously. `n/a`: the arm has no memory. "
        "`not recorded`: the rows predate capture timing."
    ),
    (
        "- Memory cost follows configs/capture_prices.json. `unknown` means no price is known; "
        "`>= $x` is a lower bound; `local` runs in process."
    ),
)
FAMILY_TITLES = {
    "bitemporal_belief_revision": "Bitemporal",
    "recursive_investigation": "Recursive",
    "decision_lineage": "Decision lineage",
}


class ComparisonError(ValueError):
    """The inputs cannot make a fair comparison table."""


@dataclass(frozen=True)
class ComparisonInput:
    rows: list[dict[str, Any]]
    source: str
    role: str  # "controls" or "system"


def _read_jsonl(path: Path) -> list[dict[str, Any]]:
    return [json.loads(line) for line in path.read_text().splitlines() if line.strip()]


def load_evaluated(paths: list[Path], role: str) -> list[ComparisonInput]:
    if role not in {"controls", "system"}:
        raise ValueError(f"unknown role: {role}")
    return [ComparisonInput(_read_jsonl(Path(path)), str(path), role) for path in paths]


def load_bundle(bundle_manifest: Path, results_root: Path | None = None) -> list[ComparisonInput]:
    """The evaluated rows of both runs in a standard-controls bundle, with role ``controls``."""
    bundle_manifest = Path(bundle_manifest)
    document = json.loads(bundle_manifest.read_text())
    if document.get("kind") != BUNDLE_KIND:
        raise ComparisonError(f"{bundle_manifest} is not a standard-controls bundle")
    root = Path(results_root) if results_root is not None else bundle_manifest.parent.parent
    return load_evaluated(
        [root / "evaluated" / f"{run_id}.jsonl" for run_id in document["runs"].values()],
        "controls",
    )


def _jsonl_files(path: Path) -> list[Path]:
    return sorted(path.glob("*.jsonl")) if path.is_dir() else [path]


def load_raw_and_score(raw: list[Path], worlds: Path, role: str) -> list[ComparisonInput]:
    """Raw trial rows scored with the deterministic natural-v1 evaluator, no judge.

    ``raw`` holds trial files or directories of them; ``worlds`` is a scenario ``.jsonl`` or a
    directory of them. A row is matched to its world by ``scenario_id``; a row whose
    ``scenario_public_hash`` differs from the world's is refused. Invalid rows keep an empty
    evaluation. This is how a committed bank without evaluated rows is compared.
    """
    from ..evaluators.outcome_v2 import evaluate_outcome_v2
    from ..scenarios.schema import load_jsonl

    if role not in {"controls", "system"}:
        raise ValueError(f"unknown role: {role}")
    scenarios = {
        scenario.public.scenario_id: scenario
        for path in _jsonl_files(Path(worlds))
        for scenario in load_jsonl(path)
    }
    inputs: list[ComparisonInput] = []
    for entry in raw:
        for path in _jsonl_files(Path(entry)):
            rows = []
            for trial in _read_jsonl(path):
                scenario = scenarios.get(str(trial.get("scenario_id")))
                if scenario is None:
                    raise ComparisonError(f"{path}: no world {trial.get('scenario_id')!r}")
                expected = trial.get("scenario_public_hash")
                if expected and expected != scenario.public_hash():
                    raise ComparisonError(
                        f"{path}: {trial.get('scenario_id')} does not match its world's hash"
                    )
                evaluation = (
                    evaluate_outcome_v2(trial, scenario)
                    if trial.get("valid")
                    else {"metrics": {}, "checks": {}}
                )
                rows.append({**trial, "evaluation": evaluation})
            inputs.append(ComparisonInput(rows, str(path), role))
    return inputs


def comparison_arm(row: dict[str, Any]) -> str:
    condition = row.get("condition")
    if condition in NON_PERSISTENT:
        return str(condition)
    backend = str(row.get("backend"))
    if condition == "automatic-passive":
        return backend
    return f"{backend}/{condition}"


def _world(row: dict[str, Any]) -> str:
    return str(row.get("scenario_public_hash") or row.get("scenario_id"))


def _embedding(row: dict[str, Any]) -> dict[str, Any]:
    metadata = ((row.get("usage") or {}).get("metadata")) or {}
    embedding = metadata.get("embedding")
    if isinstance(embedding, dict):
        return embedding
    return {}


def _not_evidence(row: dict[str, Any]) -> bool:
    metadata = ((row.get("usage") or {}).get("metadata")) or {}
    return (
        metadata.get("scientific_evidence") is False
        or _embedding(row).get("scientific_evidence") is False
    )


def _label(arm: str, embedding_model: str | None) -> str:
    if arm == "stateless":
        return "Stateless"
    if arm == "bm25-content":
        return "Keyword search over session text (bm25-content)"
    if arm == "dense-content":
        return f"Dense search over session text (dense-content, {embedding_model or 'unknown'})"
    if arm == "transcript-full":
        return "Full transcript"
    if arm == MATCHED_TRANSCRIPT_ARM:
        return "Transcript cut to the read budget"
    return arm


def _arm_order(arms: set[str]) -> list[str]:
    controls = [arm for arm in CONTROL_SET if arm in arms]
    return controls + sorted(arms - set(CONTROL_SET))


def _checkpoints(row: dict[str, Any]) -> list[str]:
    for key in ("retrievals", "answers"):
        value = row.get(key)
        if isinstance(value, dict) and value:
            return list(value)
    return []


def checkpoint_scores(
    row: dict[str, Any], metric: str = "answer_accuracy"
) -> dict[str, float] | None:
    """Per-checkpoint scores of an evaluated row, or ``None`` when it cannot be broken down.

    For ``answer_accuracy`` these are the natural-v1 stated checks already in the evaluation
    (bitemporal ``stated_checks``, recursive ``checks.stated``): the mean of each checkpoint's
    field booleans. A row with one checkpoint (decision lineage's ``audit``) takes the metric
    itself. Any other metric on a row with several checkpoints is not broken down: per-checkpoint
    judged scores, for one, are not recorded.
    """
    evaluation = row.get("evaluation") or {}
    if metric == "answer_accuracy":
        stated = evaluation.get("stated_checks")
        if not isinstance(stated, dict):
            stated = (evaluation.get("checks") or {}).get("stated")
        if isinstance(stated, dict) and stated:
            return {
                str(checkpoint): (
                    fmean(bool(value) for value in fields.values()) if fields else 0.0
                )
                for checkpoint, fields in stated.items()
            }
    checkpoints = _checkpoints(row)
    value = (evaluation.get("metrics") or {}).get(metric)
    if len(checkpoints) == 1 and value is not None:
        return {checkpoints[0]: float(value)}
    return None


def checkpoint_budget(
    row: dict[str, Any], checkpoint: str, default: int | None = None
) -> int | None:
    """The read budget in tokens the trial recorded for a checkpoint, else ``default``."""
    retrieval = (row.get("retrievals") or {}).get(checkpoint)
    if isinstance(retrieval, dict) and isinstance(retrieval.get("budget_tokens"), int):
        return int(retrieval["budget_tokens"])
    return default


def _budget_key(budget: int | None) -> str:
    return UNRECORDED_BUDGET if budget is None else str(budget)


def _budget_cells(
    valid: list[dict[str, Any]], metric: str, family_of: dict[str, str]
) -> tuple[dict[str, Any], dict[str, Any], int]:
    overall: dict[str, list[float]] = defaultdict(list)
    by_family: dict[str, dict[str, list[float]]] = defaultdict(lambda: defaultdict(list))
    not_broken_down = 0
    for row in valid:
        scores = checkpoint_scores(row, metric)
        if scores is None:
            not_broken_down += 1
            continue
        family = family_of.get(_world(row), str(row.get("family")))
        for checkpoint, score in scores.items():
            key = _budget_key(checkpoint_budget(row, checkpoint))
            overall[key].append(score)
            by_family[family][key].append(score)

    def cells(values: dict[str, list[float]]) -> dict[str, Any]:
        return {
            key: {"mean": fmean(scores), "checkpoints": len(scores)}
            for key, scores in sorted(values.items(), key=lambda item: _budget_sort(item[0]))
        }

    return (
        cells(overall),
        {family: cells(values) for family, values in by_family.items()},
        not_broken_down,
    )


def _budget_sort(key: str) -> tuple[int, int]:
    return (1, 0) if key == UNRECORDED_BUDGET else (0, int(key))


def build_comparison_report(
    inputs: list[ComparisonInput],
    *,
    metric: str = "answer_accuracy",
    prices: dict[str, Any] | None = None,
    require_controls: bool = True,
    include_system_run_controls: bool = False,
) -> dict[str, Any]:
    """Arm means by family on the worlds every arm shares; refuses an unfair table."""
    prices = prices if prices is not None else load_prices()
    rows_by_arm: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for item in inputs:
        for row in item.rows:
            arm = comparison_arm(row)
            if item.role == "controls" and arm not in CONTROL_SET:
                continue
            if item.role == "system" and arm in CONTROL_SET and not include_system_run_controls:
                continue
            rows_by_arm[arm].append(row)

    versions = {
        row["evaluation"].get("scoring_version")
        for rows in rows_by_arm.values()
        for row in rows
        if row.get("valid") and row.get("evaluation", {}).get("scoring_version")
    }
    if len(versions) > 1:
        raise ComparisonError(f"rows mix scoring versions: {sorted(versions)}")

    family_of: dict[str, str] = {}
    worlds_by_arm: dict[str, set[str]] = {}
    for arm, rows in rows_by_arm.items():
        worlds_by_arm[arm] = set()
        for row in rows:
            family_of[_world(row)] = str(row.get("family"))
            worlds_by_arm[arm].add(_world(row))
    systems = [arm for arm in rows_by_arm if arm not in CONTROL_SET]
    required = (
        set().union(*(worlds_by_arm[arm] for arm in systems))
        if systems
        else set(family_of)
    )

    warnings: list[str] = []
    missing: list[dict[str, Any]] = []
    for arm in CONTROL_ARMS:
        uncovered = sorted(required - worlds_by_arm.get(arm, set()))
        if uncovered:
            missing.append({"arm": arm, "worlds": uncovered})
    if missing and require_controls:
        detail = "; ".join(f"{item['arm']} on {len(item['worlds'])} world(s)" for item in missing)
        raise ComparisonError(f"standard controls missing: {detail}")
    for item in missing:
        warnings.append(f"{item['arm']} not run on {len(item['worlds'])} world(s)")

    family_of = {world: family for world, family in family_of.items() if world in required}
    present = set(family_of.values())
    families = [name for name in FAMILY_TITLES if name in present]
    families += sorted(present - set(FAMILY_TITLES))
    arms_present = set(rows_by_arm) | set(CONTROL_ARMS)
    arm_docs: list[dict[str, Any]] = []
    by_family: dict[str, dict[str, Any]] = {}
    by_budget: dict[str, dict[str, Any]] = {}
    by_family_budget: dict[str, dict[str, Any]] = {}
    not_broken_down: dict[str, int] = {}
    capture: dict[str, dict[str, Any]] = {}
    cost: dict[str, dict[str, Any]] = {}
    invalid_trials: dict[str, int] = {}
    dense_model: str | None = None
    for arm in _arm_order(arms_present):
        rows = [row for row in rows_by_arm.get(arm, []) if _world(row) in required]
        valid = [row for row in rows if row.get("valid")]
        invalid_trials[arm] = sum(
            not row.get("valid") and not row.get("capability_absent") for row in rows
        )
        models = sorted(
            {
                str(_embedding(row)["embedding_model"])
                for row in valid
                if _embedding(row).get("embedding_model")
            }
        )
        embedding_model = ", ".join(models) or None
        if arm == "dense-content":
            dense_model = embedding_model
        scientific = not any(_not_evidence(row) for row in valid)
        notes = [] if scientific else ["hash embedder: CI only, not evidence"]
        if not scientific:
            warnings.append(f"{arm} uses the hash embedder: CI only, not evidence")
        arm_docs.append(
            {
                "arm": arm,
                "kind": "control" if arm in CONTROL_SET else "system",
                "label": _label(arm, embedding_model) + ("" if scientific else NOT_EVIDENCE),
                "scientific": scientific,
                "notes": notes,
            }
        )
        by_family[arm] = _family_cells(rows, valid, metric, families, family_of)
        by_budget[arm], by_family_budget[arm], not_broken_down[arm] = _budget_cells(
            valid, metric, family_of
        )
        capture[arm] = arm_capture(valid, _world)
        cost[arm] = arm_cost(valid, prices, _world)
        if capture[arm]["status"] == "partial":
            warnings.append(
                f"{arm}: capture timing recorded on {capture[arm]['trials_recorded']} of "
                f"{capture[arm]['trials_recorded'] + capture[arm]['trials_not_recorded']} trials"
            )

    return {
        "kind": REPORT_KIND,
        "schema_version": REPORT_SCHEMA_VERSION,
        "scoring_version": next(iter(versions), None),
        "metric": metric,
        "worlds": len(required),
        "families": families,
        "inputs": [
            {"source": item.source, "role": item.role, "rows": len(item.rows)} for item in inputs
        ],
        "controls": {
            "complete": not missing,
            "missing": missing,
            "scientific": all(doc["scientific"] for doc in arm_docs if doc["kind"] == "control"),
            "dense_embedding_model": dense_model,
        },
        "arms": arm_docs,
        "by_family": by_family,
        "by_budget": {**by_budget, "not_broken_down": not_broken_down},
        "by_family_budget": by_family_budget,
        "capture": capture,
        "cost": cost,
        "invalid_trials": invalid_trials,
        "warnings": warnings,
    }


def _family_cells(
    rows: list[dict[str, Any]],
    valid: list[dict[str, Any]],
    metric: str,
    families: list[str],
    family_of: dict[str, str],
) -> dict[str, Any]:
    per_world: dict[str, list[float]] = defaultdict(list)
    trials: dict[str, int] = defaultdict(int)
    for row in valid:
        value = row.get("evaluation", {}).get("metrics", {}).get(metric)
        if value is None:
            continue
        per_world[_world(row)].append(float(value))
        trials[_world(row)] += 1
    absent = {_world(row) for row in rows if row.get("capability_absent")}
    world_means = {world: fmean(values) for world, values in per_world.items()}

    def cell(worlds: list[str]) -> dict[str, Any]:
        scored = [world for world in worlds if world in world_means]
        if scored:
            return {
                "mean": fmean(world_means[world] for world in scored),
                "worlds": len(scored),
                "trials": sum(trials[world] for world in scored),
                "status": "ok",
            }
        status = "absent" if any(world in absent for world in worlds) else "not run"
        return {"mean": None, "worlds": 0, "trials": 0, "status": status}

    cells = {
        family: cell([world for world, name in family_of.items() if name == family])
        for family in families
    }
    cells["all"] = cell(list(family_of))
    return cells


def _fmt(cell: dict[str, Any]) -> str:
    return f"{cell['mean']:.2f}" if cell["status"] == "ok" else cell["status"]


def render_comparison_markdown(report: dict[str, Any]) -> str:
    families = report["families"]
    controls = report["controls"]
    lines = [
        "# Comparison",
        "",
        f"- Worlds: {report['worlds']}",
        f"- Metric: {report['metric']}",
        f"- Scoring version: {report['scoring_version'] or 'unknown'}",
        "- Standard controls: "
        + ("complete" if controls["complete"] else "incomplete")
        + ("" if controls["scientific"] else "; not evidence (hash embedder)"),
    ]
    lines += [f"- Warning: {warning}" for warning in report["warnings"]]
    header = ["Arm", *(FAMILY_TITLES.get(family, family) for family in families), "All", "Worlds"]
    lines += ["", "## By family", "", "| " + " | ".join(header) + " |"]
    lines.append("|" + "|".join("---" for _ in header) + "|")
    for arm in report["arms"]:
        cells = report["by_family"][arm["arm"]]
        values = [_fmt(cells[family]) for family in families]
        lines.append(
            "| "
            + " | ".join([arm["label"], *values, _fmt(cells["all"]), str(cells["all"]["worlds"])])
            + " |"
        )
    lines += _budget_markdown(report)
    lines += _capture_cost_markdown(report)
    return "\n".join(lines) + "\n"


def _table(header: list[str], body: list[list[str]]) -> list[str]:
    lines = ["| " + " | ".join(header) + " |", "|" + "|".join("---" for _ in header) + "|"]
    return lines + ["| " + " | ".join(row) + " |" for row in body]


def _budget_cell(cells: dict[str, Any], key: str) -> str:
    cell = cells.get(key)
    if not cell:
        return "-"
    return f"{cell['mean']:.2f} ({cell['checkpoints']})"


def _budget_columns(cells_by_arm: list[dict[str, Any]]) -> list[str]:
    keys = {key for cells in cells_by_arm for key in cells}
    return sorted(keys, key=_budget_sort)


def _budget_title(key: str) -> str:
    return "Budget unrecorded" if key == UNRECORDED_BUDGET else f"{key} tokens"


def _not_broken_down_note(report: dict[str, Any]) -> list[str]:
    skipped = {
        arm: count for arm, count in report["by_budget"]["not_broken_down"].items() if count
    }
    if not skipped:
        return []
    detail = ", ".join(f"{arm} {count}" for arm, count in skipped.items())
    return [
        f"- Trials not broken down (per-checkpoint {report['metric']} not recorded): {detail}."
    ]


def _budget_markdown(report: dict[str, Any]) -> list[str]:
    arms = report["arms"]
    by_budget = report["by_budget"]
    columns = _budget_columns([by_budget[arm["arm"]] for arm in arms])
    lines = ["", "## By read budget", ""]
    if not columns:
        return lines + ["No row could be broken down by checkpoint.", *_not_broken_down_note(report)]
    lines.append(
        "Each cell is the mean score over checkpoints read at that budget, then the number of "
        "checkpoints."
    )
    lines.append("")
    lines += _table(
        ["Arm", *(_budget_title(key) for key in columns)],
        [[arm["label"], *(_budget_cell(by_budget[arm["arm"]], key) for key in columns)]
         for arm in arms],
    )
    for family in report["families"]:
        family_cells = [report["by_family_budget"][arm["arm"]].get(family, {}) for arm in arms]
        family_columns = _budget_columns(family_cells)
        if len(family_columns) < 2:
            continue
        lines += ["", f"### {FAMILY_TITLES.get(family, family)} by read budget", ""]
        lines += _table(
            ["Arm", *(_budget_title(key) for key in family_columns)],
            [[arm["label"], *(_budget_cell(cells, key) for key in family_columns)]
             for arm, cells in zip(arms, family_cells)],
        )
    lines += ["", *BUDGET_NOTES]
    return lines + _not_broken_down_note(report)


def _seconds(value: float | None) -> str:
    return "unknown" if value is None else f"{value:.1f}"


def _capture_cells(capture: dict[str, Any]) -> list[str]:
    status = capture["status"]
    if status in {"n/a", "immediate", "not run", "not recorded"}:
        return [status] * 4
    p50 = capture["ready_p50_s"]
    if p50 is None and capture["censored"]:
        ready_p50 = f"<= {capture['ready_p50_upper_bound_s']:.1f}"
    else:
        ready_p50 = _seconds(p50)
    return [
        ready_p50,
        _seconds(capture["ready_p90_s"]),
        f"{capture['measured']} / {capture['censored']}",
        _seconds(capture["read_wait_s_per_world"]),
    ]


def _capture_cost_markdown(report: dict[str, Any]) -> list[str]:
    header = [
        "Arm",
        "Ready p50 (s)",
        "Ready p90 (s)",
        "Measured / censored",
        "Read wait per world (s)",
        "Memory $ per world",
        "Agent $ per world",
    ]
    body = []
    for arm in report["arms"]:
        name = arm["arm"]
        cost = report["cost"][name]
        body.append(
            [
                arm["label"],
                *_capture_cells(report["capture"][name]),
                format_usd(cost["memory_usd_per_world"], cost["memory_cost_status"]),
                format_usd(cost["agent_usd_per_world"], cost["agent_cost_status"]),
            ]
        )
    return [
        "",
        "## Capture and cost",
        "",
        *_table(header, body),
        "",
        *CAPTURE_NOTES,
    ]
