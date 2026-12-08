"""Budget sweep report: accuracy by read budget, built from one comparison report per budget.

For each budget B the sweep's bundle at B, the budget-free bundle (``stateless``,
``transcript-full``) and each named system's run at B go through ``build_comparison_report``
with ``budget_free_arms=("stateless", "transcript-full")`` and ``best_controls`` set to the
budget-bound controls, so the full transcript is never the best control. From those reports:

- accuracy by budget per arm (checkpoint means from ``by_budget``, with mean tokens read per
  checkpoint), by family (``by_family_budget``) and by stratum (``by_stratum``, world means);
- per arm, the smallest budget reaching 0.9 x the full-transcript ceiling;
- per system and budget, system minus the best budget-bound control, clustered by history
  group: world differences are averaged per group, then ``world_bootstrap_ci`` resamples groups
  within family and ``sign_flip_test`` flips group signs. Members of a group share one history,
  so they are not independent;
- for information, whether keyword search scores at most 0.40 at B. The gate stays at k 8 and
  1,200 tokens;
- cost per correct answer amortised over the reads one ingestion serves
  (``reports.amortised_cost``): budget-free arms once, the others per budget, by family.
"""

from __future__ import annotations

import json
from collections import defaultdict
from collections.abc import Mapping
from pathlib import Path
from statistics import fmean
from typing import Any

from ..evaluators import trial_io
from ..runners.budget_sweep import BUDGET_ARMS, FREE_ARMS, SWEEP_KIND, TRUNCATION_RULE
from ..runners.controls import bundle_path
from ..scenarios.schema import Scenario
from ..scenarios.transforms import stratum_of
from .amortised_cost import build_amortised, checkpoints_per_history, render_amortised_markdown
from .capture_cost import load_prices
from .comparison import (
    FAMILY_TITLES,
    ComparisonError,
    ComparisonInput,
    build_comparison_report,
    comparison_arm,
    load_bundle,
    load_evaluated,
    row_metric,
)
from ..telemetry.tokens import DEFAULT_COUNTER, counter_label
from .world_paired import sign_flip_test, world_bootstrap_ci

REPORT_KIND = "cogmembench-budget-sweep-report"
REPORT_SCHEMA_VERSION = 1
CEILING_FRACTION = 0.9
KEYWORD_SCREEN = 0.40
MIN_GROUPS = 3
LABELS = {
    "bm25-content": "Keyword search (bm25-content)",
    "dense-content": "Dense search (dense-content)",
    "transcript": "Transcript cut to the budget",
    "stateless": "Stateless (no memory)",
    "transcript-full": "Full transcript (ceiling, over budget)",
}


def load_sweep(path: Path) -> dict[str, Any]:
    document = json.loads(Path(path).read_text())
    if document.get("kind") != SWEEP_KIND:
        raise ComparisonError(f"{path} is not a budget sweep manifest")
    return document


def _system_inputs(
    root: Path, sweep: Mapping[str, Any], budget: int
) -> list[ComparisonInput]:
    """Each named system's rows at ``budget``, its arm named after the system.

    Two systems on one adapter (``chunk_limit`` 0 and 5) would otherwise share an arm, since
    the comparison names an arm by its backend. The adapter stays in ``adapter_backend``.
    """
    inputs = []
    for name, system in sorted((sweep.get("systems") or {}).items()):
        run = (system.get("runs") or {}).get(str(budget))
        if run is None:
            continue
        (item,) = load_evaluated([root / "evaluated" / f"{run}.jsonl"], "system")
        rows = [{**row, "backend": name, "adapter_backend": row.get("backend")} for row in item.rows]
        inputs.append(ComparisonInput(rows, item.source, "system"))
    return inputs


def _rows_by_arm(inputs: list[ComparisonInput]) -> dict[str, list[dict[str, Any]]]:
    rows: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for item in inputs:
        for row in item.rows:
            arm = comparison_arm(row)
            controls = arm in (*BUDGET_ARMS, *FREE_ARMS)
            if (item.role == "controls") == controls:
                rows[arm].append(row)
    return rows


def _combine(cells: Mapping[str, Mapping[str, Any]]) -> dict[str, Any] | None:
    """One cell from by_budget cells: the checkpoint-weighted mean."""
    counted = [(cell["mean"], cell["checkpoints"]) for cell in cells.values() if cell["checkpoints"]]
    total = sum(n for _, n in counted)
    if not total:
        return None
    return {"mean": sum(mean * n for mean, n in counted) / total, "checkpoints": total}


def _tokens_read(rows: list[dict[str, Any]]) -> float | None:
    """Mean tokens read per checkpoint: retrieved context plus replayed transcript."""
    tokens = checkpoints = 0
    for row in rows:
        if not row.get("valid"):
            continue
        metrics = row.get("metrics") or {}
        tokens += int(metrics.get("retrieved_context_tokens") or 0)
        tokens += int(metrics.get("historical_context_tokens") or 0)
        checkpoints += len(row.get("retrievals") or {}) or 1
    return tokens / checkpoints if checkpoints else None


def _words_read(rows: list[dict[str, Any]]) -> float | None:
    """Mean tokens read per checkpoint by the word counter, for a run under another budget
    counter (its rows carry the word counts); ``None`` for a run counted in words."""
    words = checkpoints = 0
    for row in rows:
        if not row.get("valid"):
            continue
        metrics = row.get("metrics") or {}
        if "retrieved_context_words" not in metrics:
            return None
        words += int(metrics.get("retrieved_context_words") or 0)
        words += int(metrics.get("historical_context_words") or 0)
        checkpoints += len(row.get("retrievals") or {}) or 1
    return words / checkpoints if checkpoints else None


def _world_means(rows: list[dict[str, Any]], metric: str) -> dict[str, float]:
    values: dict[str, list[float]] = defaultdict(list)
    for row in rows:
        value = row_metric(row, metric)
        if row.get("valid") and value is not None:
            values[str(row["scenario_public_hash"])].append(value)
    return {world: fmean(scores) for world, scores in values.items()}


def group_of(scenario: Scenario | None, world: str) -> str:
    """The world's history group, or the world itself when it has none."""
    if scenario is None:
        return world
    history = scenario.hidden_world.get("efficiency_history") or {}
    return str(history.get("group_id") or world)


def group_clustered(
    system: Mapping[str, float],
    control: Mapping[str, float],
    by_hash: Mapping[str, Scenario],
) -> dict[str, Any]:
    """System minus control, averaged per history group; groups resampled within family."""
    per_group: dict[str, list[float]] = defaultdict(list)
    family: dict[str, str] = {}
    for world in sorted(set(system) & set(control)):
        scenario = by_hash.get(world)
        group = group_of(scenario, world)
        per_group[group].append(system[world] - control[world])
        family[group] = scenario.public.family if scenario is not None else "all"
    groups = sorted(per_group)
    differences = [fmean(per_group[group]) for group in groups]
    if not differences:
        return {"groups": 0, "worlds": 0, "mean_difference": None, "ci95": None, "sign_flip_p": None}
    ci = world_bootstrap_ci(differences, [family[group] for group in groups])
    return {
        "groups": len(groups),
        "worlds": sum(len(per_group[group]) for group in groups),
        "mean_difference": fmean(differences),
        "ci95": list(ci) if ci else None,
        "sign_flip_p": sign_flip_test(differences)["p_value"],
    }


def build_budget_sweep_report(
    sweep_manifest: Path | Mapping[str, Any],
    worlds: list[Scenario] | None = None,
    *,
    results_root: Path | None = None,
    metric: str = "answer_accuracy",
    prices: dict[str, Any] | None = None,
    allow_mismatched_conditions: bool = False,
    usage_ledgers: dict[str, dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """The sweep's tables. ``worlds`` default to the manifest's scenario file.

    ``usage_ledgers`` (arm to ``read_usage_ledger`` output) give an arm's E: the ledger's
    dollars over all its trials in the sweep, every budget together.
    """
    if isinstance(sweep_manifest, Mapping):
        sweep = dict(sweep_manifest)
        if results_root is None:
            raise ValueError("give results_root with a sweep manifest that is not a path")
    else:
        sweep = load_sweep(Path(sweep_manifest))
        results_root = results_root or Path(sweep_manifest).parent.parent
    root = Path(results_root)
    if worlds is None:
        worlds = trial_io.load_scenarios([Path(sweep["scenario_file"])])
    by_hash = trial_io.index_by_public_hash(worlds)
    bundles = sweep.get("bundles") or {}
    if "free" not in bundles:
        raise ComparisonError("the sweep did not run its budget-free arms (stateless, transcript-full)")
    free = load_bundle(bundle_path(root, bundles["free"]), root)
    systems = sorted(sweep.get("systems") or {})
    arms = [*BUDGET_ARMS, *systems, *FREE_ARMS]
    budgets = [int(budget) for budget in sweep["budgets"]]
    warnings: list[str] = []
    if not sweep.get("complete", True):
        warnings.append(f"the sweep stopped before {sweep.get('stopped_before')}; later cells are not run")

    reports: dict[str, dict[str, Any]] = {}
    accuracy: dict[str, dict[str, Any]] = {arm: {} for arm in arms}
    by_family: dict[str, dict[str, dict[str, Any]]] = defaultdict(lambda: defaultdict(dict))
    by_stratum: dict[str, dict[str, dict[str, Any]]] = defaultdict(lambda: defaultdict(dict))
    versus: dict[str, dict[str, Any]] = {system: {} for system in systems}
    keyword: dict[str, bool | None] = {}
    per_budget_warnings: dict[str, list[int]] = {}
    budget_rows: dict[str, dict[str, list[dict[str, Any]]]] = {}
    free_rows: dict[str, list[dict[str, Any]]] = {}
    for budget in budgets:
        key = str(budget)
        if key not in bundles:
            warnings.append(f"budget {budget} not run")
            continue
        inputs = [
            *load_bundle(bundle_path(root, bundles[key]), root),
            *free,
            *_system_inputs(root, sweep, budget),
        ]
        report = build_comparison_report(
            inputs,
            metric=metric,
            prices=prices,
            allow_mismatched_conditions=allow_mismatched_conditions,
            scenarios=worlds,
            budget_free_arms=FREE_ARMS,
            best_controls=BUDGET_ARMS,
        )
        reports[key] = report
        for warning in report["warnings"]:
            per_budget_warnings.setdefault(warning, []).append(budget)
        rows = _rows_by_arm(inputs)
        budget_rows[key] = {arm: rows[arm] for arm in arms if arm not in FREE_ARMS and rows.get(arm)}
        free_rows = free_rows or {arm: rows[arm] for arm in FREE_ARMS if rows.get(arm)}
        means = {arm: _world_means(rows.get(arm, []), metric) for arm in arms}
        for arm in arms:
            cell = _combine(report["by_budget"].get(arm, {}))
            accuracy[arm][key] = (
                {
                    **cell,
                    "tokens_read": _tokens_read(rows.get(arm, [])),
                    **(
                        {"tokens_read_words": words}
                        if (words := _words_read(rows.get(arm, []))) is not None
                        else {}
                    ),
                }
                if cell
                else None
            )
            for family, cells in (report["by_family_budget"].get(arm) or {}).items():
                by_family[family][arm][key] = _combine(cells)
            for stratum, cell in (report["by_stratum"].get(arm) or {}).items():
                if stratum != "all":
                    by_stratum[stratum][arm][key] = cell["mean"]
        for system in systems:
            chosen = (report["system_minus_best_control"].get(system) or {}).get("control")
            if chosen is None:
                versus[system][key] = None
                continue
            versus[system][key] = {
                "control": chosen,
                **group_clustered(means[system], means[chosen], by_hash),
            }
        bm25 = accuracy["bm25-content"][key]
        keyword[key] = None if bm25 is None else bm25["mean"] <= KEYWORD_SCREEN

    warnings += [
        f"at {', '.join(str(b) for b in at)}: {warning}"
        for warning, at in per_budget_warnings.items()
    ]
    groups_by_stratum: dict[str, set[str]] = defaultdict(set)
    for world, scenario in by_hash.items():
        groups_by_stratum[stratum_of(scenario)].add(group_of(scenario, world))
    for stratum, groups in sorted(groups_by_stratum.items()):
        if len(groups) < MIN_GROUPS:
            warnings.append(
                f"stratum {stratum} has {len(groups)} history group(s); intervals over fewer "
                f"than {MIN_GROUPS} groups are not reliable"
            )

    full = [cell["mean"] for cell in accuracy["transcript-full"].values() if cell]
    ceiling = full[0] if full else None
    smallest: dict[str, int | None] = {}
    for arm in (*BUDGET_ARMS, *systems):
        reached = [
            budget
            for budget in budgets
            if ceiling is not None
            and (cell := accuracy[arm].get(str(budget)))
            and cell["mean"] >= CEILING_FRACTION * ceiling - 1e-12
        ]
        smallest[arm] = min(reached) if reached else None

    return {
        "kind": REPORT_KIND,
        "schema_version": REPORT_SCHEMA_VERSION,
        "sweep_id": sweep["sweep_id"],
        "model": sweep.get("model"),
        "metric": metric,
        "budgets": budgets,
        "k_policy": sweep.get("k_policy"),
        "k_by_budget": sweep.get("k_by_budget"),
        # The budget counter, when it is not the word counter (as for agent trials below).
        **(
            {"budget_counter": counter}
            if (counter := str(sweep.get("budget_counter") or DEFAULT_COUNTER)) != DEFAULT_COUNTER
            else {}
        ),
        # Given only for a sweep with several agent trials, so one-trial reports are unchanged.
        **(
            {"agent_trials": trials}
            if (trials := int(sweep.get("agent_trials") or 1)) > 1
            else {}
        ),
        "truncation_rule": sweep.get("truncation_rule") or list(TRUNCATION_RULE),
        "worlds": len(worlds),
        "groups": len({group_of(s, w) for w, s in by_hash.items()}),
        "arms": [
            {
                "arm": arm,
                "kind": "system" if arm in systems else "free" if arm in FREE_ARMS else "budget",
                "label": LABELS.get(arm, arm),
            }
            for arm in arms
        ],
        "accuracy": accuracy,
        "by_family": {family: dict(cells) for family, cells in by_family.items()},
        "by_stratum": {stratum: dict(cells) for stratum, cells in by_stratum.items()},
        "ceiling": {
            "arm": "transcript-full",
            "mean": ceiling,
            "fraction": CEILING_FRACTION,
            "threshold": None if ceiling is None else CEILING_FRACTION * ceiling,
        },
        "smallest_budget_reaching_ceiling": smallest,
        "system_minus_best_budget_control": versus,
        "keyword_at_most_screen": {"screen": KEYWORD_SCREEN, "by_budget": keyword},
        "gate_note": (
            "The headroom gate stays at k 8 and 1,200 tokens; the keyword line here is "
            "information only."
        ),
        "amortised": build_amortised(
            budget_rows,
            free_rows,
            prices=prices if prices is not None else load_prices(),
            metric=metric,
            shared=checkpoints_per_history(worlds),
            ledgers=usage_ledgers,
        ),
        "per_budget": reports,
        "warnings": warnings,
    }


# ── markdown ────────────────────────────────────────────────────────────────


def _cell(cell: Mapping[str, Any] | None) -> str:
    if not cell:
        return "not run"
    tokens = cell.get("tokens_read")
    words = cell.get("tokens_read_words")
    read = "" if tokens is None else f"{tokens:,.0f} tok"
    if tokens is not None and words is not None:
        read += f"; {words:,.0f} in words"
    return f"{cell['mean']:.2f}" + (f" ({read})" if read else "")


def _table(header: list[str], body: list[list[str]]) -> list[str]:
    return [
        "| " + " | ".join(header) + " |",
        "|" + "|".join("---" if i == 0 else "---:" for i in range(len(header))) + "|",
        *("| " + " | ".join(row) + " |" for row in body),
    ]


def render_budget_sweep_markdown(report: Mapping[str, Any]) -> str:
    budgets = [str(budget) for budget in report["budgets"]]
    columns = [f"{int(budget):,}" for budget in budgets]
    k = report.get("k_by_budget") or {}
    lines = [
        f"# Budget sweep {report['sweep_id']}",
        "",
        f"Model {report['model']}, metric {report['metric']}, {report['worlds']} worlds in "
        f"{report['groups']} history groups. Read budgets {', '.join(columns)} tokens; "
        f"k policy {report['k_policy']} (k "
        + ", ".join(str(k.get(budget, "?")) for budget in budgets)
        + ")."
        + (
            f" {trials} agent trials per read: a world's score is the mean over them."
            if (trials := int(report.get("agent_trials") or 1)) > 1
            else ""
        )
        + (
            f" Read budgets and tokens read are counted in {counter_label(counter)}, every arm "
            "alike; world sizes and the tier's ratio rule stay in words."
            if (counter := report.get("budget_counter"))
            else ""
        ),
        "",
        "Truncation rule:",
        "",
        *(f"- {rule}" for rule in report["truncation_rule"]),
        "",
        "## Accuracy by read budget",
        "",
        (
            "Each cell is the mean over checkpoints, then mean tokens read per checkpoint. "
            "Stateless and the full transcript run once and repeat in every column."
        ),
        "",
    ]
    lines += _table(
        ["Arm", *columns],
        [
            [arm["label"], *(_cell(report["accuracy"][arm["arm"]].get(b)) for b in budgets)]
            for arm in report["arms"]
        ],
    )
    labels = {arm["arm"]: arm["label"] for arm in report["arms"]}
    for family in [f for f in FAMILY_TITLES if f in report["by_family"]] + sorted(
        set(report["by_family"]) - set(FAMILY_TITLES)
    ):
        cells = report["by_family"][family]
        lines += ["", f"### {FAMILY_TITLES.get(family, family)} by read budget", ""]
        lines += _table(
            ["Arm", *columns],
            [
                [labels[arm], *(_cell(cells.get(arm, {}).get(b)) for b in budgets)]
                for arm in labels
                if arm in cells
            ],
        )
    # A family that mixes recipes is already split into its strata above.
    if report["by_stratum"] and set(report["by_stratum"]) != set(report["by_family"]):
        lines += ["", "## By stratum (world means)"]
        for stratum, cells in sorted(report["by_stratum"].items()):
            lines += ["", f"### {stratum}", ""]
            lines += _table(
                ["Arm", *columns],
                [
                    [
                        labels[arm],
                        *(
                            "not run" if cells[arm].get(b) is None else f"{cells[arm][b]:.2f}"
                            for b in budgets
                        ),
                    ]
                    for arm in labels
                    if arm in cells
                ],
            )
    ceiling = report["ceiling"]
    lines += ["", "## Smallest budget reaching the ceiling", ""]
    if ceiling["mean"] is None:
        lines.append("The full transcript was not scored, so there is no ceiling.")
    else:
        lines.append(
            f"Ceiling: full transcript {ceiling['mean']:.2f}; threshold "
            f"{ceiling['fraction']:g} x ceiling = {ceiling['threshold']:.2f}."
        )
        lines.append("")
        lines += _table(
            ["Arm", "Smallest budget"],
            [
                [labels[arm], "not reached" if budget is None else f"{budget:,}"]
                for arm, budget in report["smallest_budget_reaching_ceiling"].items()
            ],
        )
    versus = report["system_minus_best_budget_control"]
    if versus:
        lines += [
            "",
            "## System minus the best budget-bound control",
            "",
            (
                "Differences are averaged per history group; the interval resamples groups "
                "within family and the p value flips group signs."
            ),
            "",
        ]
        body = []
        for system, by_budget in versus.items():
            for budget in budgets:
                cell = by_budget.get(budget)
                if not cell or cell.get("mean_difference") is None:
                    body.append([system, f"{int(budget):,}", "not run", "", "", "", ""])
                    continue
                ci = cell["ci95"]
                body.append(
                    [
                        system,
                        f"{int(budget):,}",
                        cell["control"],
                        str(cell["groups"]),
                        f"{cell['mean_difference']:+.3f}",
                        "" if ci is None else f"[{ci[0]:+.3f}, {ci[1]:+.3f}]",
                        f"{cell['sign_flip_p']:.3f}",
                    ]
                )
        lines += _table(
            ["System", "Budget", "Best control", "Groups", "Difference", "95% CI", "p"], body
        )
    screen = report["keyword_at_most_screen"]
    lines += ["", f"## Keyword search at or under {screen['screen']:.2f}", "", report["gate_note"], ""]
    lines += _table(
        ["Budget", "bm25-content <= screen"],
        [
            [
                f"{int(budget):,}",
                "not run" if value is None else ("yes" if value else "no"),
            ]
            for budget, value in screen["by_budget"].items()
        ],
    )
    if report.get("amortised"):
        lines += render_amortised_markdown(report["amortised"], labels, FAMILY_TITLES)
    if report["warnings"]:
        lines += ["", "## Warnings", "", *(f"- {warning}" for warning in report["warnings"])]
    return "\n".join(lines) + "\n"
