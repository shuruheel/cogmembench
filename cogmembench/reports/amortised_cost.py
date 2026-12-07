"""Cost per correct answer, amortised over the reads one ingestion of the history serves.

Per arm a, at read budget B, per family:

- ``E``: memory cost of one ingestion of the history. By default the per-world mean of
  ``capture_cost.trial_memory_cost`` (each trial ingested its history once); with a usage
  ledger (``campaign_cost.read_usage_ledger``), the ledger's dollars divided by the arm's trials
  in the report. A price that is not known stays ``unknown``; a lower bound stays one.
- ``r``: ``metrics.estimated_inference_cost_usd`` summed over valid trials, per scored
  checkpoint.
- ``acc``: the checkpoint mean of the metric. The judged metric gives ``judged_cell``'s range
  when a cell is incomplete, so every derived number is a range.
- ``cpc(N) = (E + N r) / (N acc)``; the full transcript has E = 0, so ``cpc_full = r_full /
  acc_full``.
- break-even ``N* = E / (acc r_full / acc_full - r)``: the number of reads per ingestion past
  which the arm's answers cost less than the full transcript's. ``never`` when the denominator
  is at most 0; ``always`` when E = 0 and the arm is already cheaper per correct answer.

Observed N is shown as run (checkpoints per trial: each trial ingests once) and if shared
(``efficiency_history.checkpoints_per_history``, K members x c checkpoints; the world's own
checkpoint count without that metadata). A row from the budget sweep's shared ingestion
(``shared_ingestion`` on the row) was run shared: as run, its N is the reads one extraction
of the group's history served at that budget, and a ledger's dollars are split over the
group snapshots, not the trials.
"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Callable, Iterable, Mapping
from decimal import ROUND_HALF_UP, Decimal
from pathlib import Path
from statistics import fmean
from typing import Any

from ..runners.campaign_cost import read_usage_ledger
from ..scenarios.schema import Scenario
from .capture_cost import arm_cost, format_usd
from .comparison import checkpoint_scores
from .judged_columns import JUDGED_METRIC, judged_cell

FREE_ARMS = ("stateless", "transcript-full")
# The row key ``runners.shared_ingestion`` writes on rows of a shared-ingestion sweep.
SHARED_ROW_KEY = "shared_ingestion"
FULL_ARM = "transcript-full"
NO_CORRECT = "no correct answers"
# E statuses from capture_cost.arm_cost that carry a number; the rest mean E is not known.
_ZERO_E = {"none", "local"}
_PRICED_E = {"known", "lower_bound"}
COLUMNS = (
    "Arm",
    "Accuracy",
    "E per history",
    "Read $ per checkpoint",
    "cpc, N = 1",
    "cpc as run",
    "cpc if shared",
    "cpc, N unbounded",
    "N* vs full transcript",
)

Range = tuple[float, float]


# ── inputs ──────────────────────────────────────────────────────────────────


def parse_usage_ledgers(specs: Iterable[str] | None) -> dict[str, dict[str, Any]]:
    """``ARM=PATH`` pairs read with ``read_usage_ledger``; a missing log is an error."""
    ledgers: dict[str, dict[str, Any]] = {}
    for spec in specs or []:
        arm, sep, path = spec.partition("=")
        if not sep or not arm or not path:
            raise ValueError(f"--usage-ledger {spec!r}: expected ARM=PATH")
        ledger = read_usage_ledger(Path(path))
        if ledger is None:
            raise ValueError(f"--usage-ledger {spec!r}: no usage log at {path}")
        ledgers[arm] = {**ledger, "path": path}
    return ledgers


def checkpoints_per_history(scenarios: Iterable[Scenario] | None) -> dict[str, int]:
    """World public hash to the checkpoints one shared history serves, where recorded."""
    shared: dict[str, int] = {}
    for scenario in scenarios or []:
        record = scenario.hidden_world.get("efficiency_history") or {}
        value = record.get("checkpoints_per_history")
        if isinstance(value, int) and value > 0:
            shared[scenario.public_hash()] = value
    return shared


def _world(row: Mapping[str, Any]) -> str:
    return str(row.get("scenario_public_hash") or row.get("scenario_id"))


def _checkpoint_count(row: Mapping[str, Any]) -> int:
    for key in ("retrievals", "answers"):
        value = row.get(key)
        if isinstance(value, dict) and value:
            return len(value)
    return 1


def _shared_mark(row: Mapping[str, Any]) -> Mapping[str, Any] | None:
    mark = row.get(SHARED_ROW_KEY)
    return mark if isinstance(mark, Mapping) else None


def _reads_as_run(row: Mapping[str, Any]) -> int:
    """Reads one ingestion served as run: the group's under shared ingestion, else the trial's."""
    mark = _shared_mark(row)
    value = mark.get("reads_per_ingestion") if mark is not None else None
    if isinstance(value, int) and not isinstance(value, bool) and value > 0:
        return value
    return _checkpoint_count(row)


def _row_budget(row: Mapping[str, Any]) -> str:
    budgets = {
        retrieval.get("budget_tokens")
        for retrieval in (row.get("retrievals") or {}).values()
        if isinstance(retrieval, dict) and isinstance(retrieval.get("budget_tokens"), int)
    }
    if not budgets:
        return "unrecorded"
    return str(budgets.pop()) if len(budgets) == 1 else "mixed"


def split_by_budget(
    rows_by_arm: Mapping[str, list[dict[str, Any]]], free_arms: tuple[str, ...] = FREE_ARMS
) -> tuple[dict[str, dict[str, list[dict[str, Any]]]], dict[str, list[dict[str, Any]]]]:
    """Budget-bound arms' rows by the read budget their checkpoints recorded; free arms apart."""
    by_budget: dict[str, dict[str, list[dict[str, Any]]]] = defaultdict(lambda: defaultdict(list))
    free: dict[str, list[dict[str, Any]]] = {}
    for arm, rows in rows_by_arm.items():
        if arm in free_arms:
            free[arm] = list(rows)
            continue
        for row in rows:
            by_budget[_row_budget(row)][arm].append(row)
    return {key: dict(arms) for key, arms in by_budget.items()}, free


# ── one cell ────────────────────────────────────────────────────────────────


def _number(value: Any) -> float | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    return float(value)


def _accuracy(valid: list[dict[str, Any]], metric: str) -> tuple[Range | None, str]:
    """The cell's accuracy as a range (lo == hi for a point) and how it was read."""
    if metric == JUDGED_METRIC:
        cell = judged_cell(valid)
        if cell["status"] == "complete":
            return (cell["mean"], cell["mean"]), "complete"
        if cell["status"] == "incomplete":
            return (cell["lower"], cell["upper"]), "incomplete"
        return None, "not judged"
    scores: list[float] = []
    for row in valid:
        per_checkpoint = checkpoint_scores(row, metric)
        if per_checkpoint is not None:
            scores.extend(per_checkpoint.values())
            continue
        value = _number(((row.get("evaluation") or {}).get("metrics") or {}).get(metric))
        if value is not None:
            scores.extend([value] * _checkpoint_count(row))
    if not scores:
        return None, "not scored"
    mean = fmean(scores)
    return (mean, mean), "scored"


def arm_cell(
    rows: list[dict[str, Any]],
    *,
    prices: dict[str, Any],
    metric: str = "answer_accuracy",
    shared: Mapping[str, int] | None = None,
    ledger: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    """E, r, accuracy and observed N of one arm's trials in one (budget, family) cell."""
    valid = [row for row in rows if row.get("valid")]
    accuracy, accuracy_status = _accuracy(valid, metric)
    checkpoints = sum(_checkpoint_count(row) for row in valid)
    costs = [
        _number((row.get("metrics") or {}).get("estimated_inference_cost_usd")) for row in valid
    ]
    read_usd = (
        sum(cost for cost in costs if cost is not None) / checkpoints
        if valid and all(cost is not None for cost in costs)
        else None
    )
    if ledger is not None:
        ingestions = int(ledger.get("ingestions") or 0)
        e_usd = float(ledger["usd"]) / ingestions if ingestions else None
        e_status = "known" if e_usd is not None else "unknown"
        e_source = (
            f"server-ledger {ledger.get('path', '')}: ${float(ledger['usd']):.4f} "
            f"over {ingestions} ingestion(s)"
        )
    else:
        # The budget sweep names a system's arm after the system; its price rule is the adapter's.
        priced = [
            {**row, "backend": row.get("adapter_backend") or row.get("backend")} for row in valid
        ]
        cost = arm_cost(priced, prices, _world)
        e_status = cost["memory_cost_status"]
        e_source = cost["source"]
        if e_status in _ZERO_E:
            e_usd = 0.0
        elif e_status in _PRICED_E:
            e_usd = cost["memory_usd_per_world"]
        else:
            e_usd = None
    as_run = fmean(_reads_as_run(row) for row in valid) if valid else None
    shared = shared or {}
    if_shared = (
        fmean(shared.get(_world(row), _checkpoint_count(row)) for row in valid) if valid else None
    )
    return {
        "trials": len(valid),
        "checkpoints": checkpoints,
        "accuracy": None if accuracy is None else list(accuracy),
        "accuracy_status": accuracy_status,
        "e_usd": e_usd,
        "e_status": e_status,
        "e_source": e_source,
        "read_usd_per_checkpoint": read_usd,
        "n_as_run": as_run,
        "n_if_shared": if_shared,
        "shared_from_metadata": bool(valid) and all(_world(row) in shared for row in valid),
    }


# ── derived numbers ─────────────────────────────────────────────────────────


def _derived_status(e_status: str) -> str:
    return "lower_bound" if e_status == "lower_bound" else "known"


def cost_per_correct(cell: Mapping[str, Any], n: float | None) -> dict[str, Any]:
    """``(E + N r) / (N acc)`` as a range; ``n`` None is N unbounded, ``r / acc``."""
    accuracy = cell.get("accuracy")
    if accuracy is None:
        return {"usd": None, "status": cell.get("accuracy_status") or "not scored"}
    r = cell.get("read_usd_per_checkpoint")
    e = cell.get("e_usd")
    lo_acc, hi_acc = accuracy
    if hi_acc <= 0:
        return {"usd": None, "status": "no_correct"}
    if r is None:
        return {"usd": None, "status": "unknown"}
    if n is None:
        numerator, per = r, 1.0
        status = "known"
    else:
        if e is None:
            status = "non_scientific" if cell.get("e_status") == "non_scientific" else "unknown"
            return {"usd": None, "status": status}
        numerator, per = e + n * r, n
        status = _derived_status(str(cell.get("e_status")))
    low = numerator / (per * hi_acc)
    high = None if lo_acc <= 0 else numerator / (per * lo_acc)  # None: no upper bound
    return {"usd": [low, high], "status": status}


def break_even(cell: Mapping[str, Any], full: Mapping[str, Any] | None) -> dict[str, Any]:
    """``N* = E / (acc r_full / acc_full - r)`` as a range, or why there is none."""
    if full is None or full.get("accuracy") is None:
        return {"n": None, "status": "no_reference"}
    r_full = full.get("read_usd_per_checkpoint")
    lo_full, hi_full = full["accuracy"]
    accuracy = cell.get("accuracy")
    r = cell.get("read_usd_per_checkpoint")
    e = cell.get("e_usd")
    if accuracy is None:
        return {"n": None, "status": cell.get("accuracy_status") or "not scored"}
    if hi_full <= 0:
        return {"n": None, "status": "reference_has_no_correct"}
    if accuracy[1] <= 0:
        return {"n": None, "status": "never"}
    if r_full is None or r is None:
        return {"n": None, "status": "unknown"}
    if e is None:
        status = "non_scientific" if cell.get("e_status") == "non_scientific" else "unknown"
        return {"n": None, "status": status}
    lo_acc, hi_acc = accuracy
    # r_full / acc_full is smallest at the best full accuracy and largest at the worst.
    per_full_lo = r_full / hi_full
    if lo_full > 0:
        per_full_hi = r_full / lo_full
    else:  # no correct answer at the worst end: unbounded, unless the reads are free
        per_full_hi = float("inf") if r_full > 0 else 0.0
    best = hi_acc * per_full_hi - r  # the largest denominator
    worst = lo_acc * per_full_lo - r
    if best <= 0:
        return {"n": None, "status": "never"}
    if e == 0:  # nothing to amortise: cheaper from the first read, or only at one end
        if worst > 0:
            return {"n": [0.0, 0.0], "status": "always"}
        return {"n": [0.0, None], "status": "known"}
    low = 0.0 if best == float("inf") else e / best
    high = e / worst if worst > 0 else None  # None: never at the worst end of the range
    return {"n": [low, high], "status": _derived_status(str(cell.get("e_status")))}


def _complete(
    cell: dict[str, Any], full: Mapping[str, Any] | None, *, reference: bool = False
) -> dict[str, Any]:
    cell = dict(cell)
    cell["cpc_n1"] = cost_per_correct(cell, 1)
    cell["cpc_as_run"] = cost_per_correct(cell, cell["n_as_run"])
    cell["cpc_if_shared"] = cost_per_correct(cell, cell["n_if_shared"])
    cell["cpc_unbounded"] = cost_per_correct(cell, None)
    cell["break_even"] = {"n": None, "status": "reference"} if reference else break_even(cell, full)
    return cell


# ── the section ─────────────────────────────────────────────────────────────


def _by_family(
    rows: list[dict[str, Any]], family_of: Callable[[dict[str, Any]], str]
) -> dict[str, list[dict[str, Any]]]:
    out: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for row in rows:
        out[family_of(row)].append(row)
    return out


def build_amortised(
    rows_by_budget: Mapping[str, Mapping[str, list[dict[str, Any]]]],
    free_rows: Mapping[str, list[dict[str, Any]]],
    *,
    prices: dict[str, Any],
    metric: str = "answer_accuracy",
    family_of: Callable[[dict[str, Any]], str] | None = None,
    shared: Mapping[str, int] | None = None,
    ledgers: Mapping[str, Mapping[str, Any]] | None = None,
    full_arm: str = FULL_ARM,
) -> dict[str, Any]:
    """The amortised cost tables: budget-free arms once, budget-bound arms per budget, by family.

    A ledger's dollars are split over every trial of its arm in the section, all budgets
    together: each trial ingested its history once.
    """
    family_of = family_of or (lambda row: str(row.get("family")))
    trials: dict[str, int] = defaultdict(int)
    snapshots: dict[str, set[tuple[str, str]]] = defaultdict(set)
    seen: set[str] = set()
    for arms in (*rows_by_budget.values(), free_rows):
        for arm, rows in arms.items():
            seen.add(arm)
            for row in rows:
                mark = _shared_mark(row)
                snapshot_key = (
                    mark.get("snapshot_db_sha256") or mark.get("snapshot_namespace_tag")
                    if mark is not None
                    else None
                )
                if mark is not None and snapshot_key:
                    # One extraction of the group's history served all of these trials.
                    snapshots[arm].add((str(mark.get("group_id")), str(snapshot_key)))
                else:
                    trials[arm] += 1
    ledgers = {
        arm: {
            **ledger,
            "ingestions": trials.get(arm, 0) + len(snapshots.get(arm, ())),
            **({"shared_ingestions": len(snapshots[arm])} if snapshots.get(arm) else {}),
        }
        for arm, ledger in (ledgers or {}).items()
    }

    def cell(arm: str, rows: list[dict[str, Any]]) -> dict[str, Any]:
        return arm_cell(rows, prices=prices, metric=metric, shared=shared, ledger=ledgers.get(arm))

    reference: dict[str, dict[str, Any]] = {}
    for family, rows in _by_family(free_rows.get(full_arm, []), family_of).items():
        reference[family] = _complete(cell(full_arm, rows), None, reference=True)
    free: dict[str, dict[str, Any]] = defaultdict(dict)
    for arm, arm_rows in sorted(free_rows.items()):
        for family, rows in _by_family(arm_rows, family_of).items():
            free[family][arm] = (
                reference[family]
                if arm == full_arm
                else _complete(cell(arm, rows), reference.get(family))
            )
    by_budget: dict[str, dict[str, dict[str, Any]]] = {}
    for key, arms in rows_by_budget.items():
        families: dict[str, dict[str, Any]] = defaultdict(dict)
        for arm, arm_rows in arms.items():
            for family, rows in _by_family(arm_rows, family_of).items():
                families[family][arm] = _complete(cell(arm, rows), reference.get(family))
        by_budget[key] = dict(families)
    unused = sorted(set(ledgers) - seen)
    return {
        "metric": metric,
        "full_arm": full_arm,
        "free_arms": sorted(free_rows),
        "reference": reference,
        "free": dict(free),
        "by_budget": dict(sorted(by_budget.items(), key=lambda item: _budget_sort(item[0]))),
        "ledgers": ledgers,
        "warnings": [f"usage ledger for {arm}: no trials of that arm" for arm in unused],
    }


def _budget_sort(key: str) -> tuple[int, int]:
    return (0, int(key)) if key.isdigit() else (1, 0)


# ── markdown ────────────────────────────────────────────────────────────────


def _usd_range(value: Mapping[str, Any]) -> str:
    status = value["status"]
    usd = value.get("usd")
    if status == "no_correct":
        return NO_CORRECT
    if status in {"not judged", "not scored"}:
        return status
    if usd is None:
        return format_usd(None, status)
    low, high = usd
    if status == "lower_bound" or high is None:
        return format_usd(low, "lower_bound")
    if abs(high - low) < 5e-9:
        return format_usd(low, status)
    return f"{format_usd(low, status)}–{format_usd(high, status)}"


def _n(value: float) -> str:
    # Round half up from 12 significant digits, so a computed 62.85 (62.8499...) prints 62.9
    # whatever float noise the division left.
    rounded = Decimal(f"{value:.12g}").quantize(Decimal("0.1"), rounding=ROUND_HALF_UP)
    return f"{rounded:,.1f}"


def format_break_even(value: Mapping[str, Any]) -> str:
    status = value["status"]
    words = {
        "reference": "reference",
        "never": "never",
        "always": "always",
        "no_reference": "no full transcript",
        "reference_has_no_correct": "n/a (full transcript: no correct answers)",
        "non_scientific": "not evidence",
    }
    if status in words:
        return words[status]
    n = value.get("n")
    if n is None:
        return status if status in {"not judged", "not scored"} else "unknown"
    low, high = n
    if status == "lower_bound":
        return f">= {_n(low)}"
    if high is None:
        return f"{_n(low)}–never"
    return _n(low) if abs(high - low) < 5e-9 else f"{_n(low)}–{_n(high)}"


def _accuracy_text(cell: Mapping[str, Any]) -> str:
    accuracy = cell.get("accuracy")
    if accuracy is None:
        return str(cell.get("accuracy_status"))
    low, high = accuracy
    text = f"{low:.3f}" if abs(high - low) < 5e-9 else f"{low:.3f}–{high:.3f}"
    return text + (", incomplete" if cell.get("accuracy_status") == "incomplete" else "")


def _with_n(text: str, n: float | None) -> str:
    return text if n is None else f"{text} (N {n:g})"


def _e_text(cell: Mapping[str, Any]) -> str:
    if cell["e_status"] == "none":
        return "$0 (no memory)"
    if cell["e_status"] == "local":
        return "$0 (local)"
    return format_usd(cell["e_usd"], cell["e_status"])


def _row(label: str, cell: Mapping[str, Any]) -> list[str]:
    return [
        label,
        _accuracy_text(cell),
        _e_text(cell),
        "unknown"
        if cell["read_usd_per_checkpoint"] is None
        else format_usd(cell["read_usd_per_checkpoint"], "known"),
        _usd_range(cell["cpc_n1"]),
        _with_n(_usd_range(cell["cpc_as_run"]), cell["n_as_run"]),
        _with_n(_usd_range(cell["cpc_if_shared"]), cell["n_if_shared"]),
        _usd_range(cell["cpc_unbounded"]),
        format_break_even(cell["break_even"]),
    ]


def _table(body: list[list[str]]) -> list[str]:
    return [
        "| " + " | ".join(COLUMNS) + " |",
        "|" + "|".join("---" if i == 0 else "---:" for i in range(len(COLUMNS))) + "|",
        *("| " + " | ".join(row) + " |" for row in body),
    ]


def _budget_title(key: str) -> str:
    return f"{int(key):,} tokens" if key.isdigit() else f"budget {key}"


def render_amortised_markdown(
    section: Mapping[str, Any],
    labels: Mapping[str, str] | None = None,
    family_titles: Mapping[str, str] | None = None,
) -> list[str]:
    """The section's tables, one per family for the free arms and per (budget, family)."""
    labels = labels or {}
    titles = family_titles or {}
    lines = [
        "",
        "## Cost per correct answer, amortised",
        "",
        (
            "E is one ingestion of the history; r is agent dollars per scored checkpoint. "
            "cpc(N) = (E + N r) / (N acc). As run, each trial ingests once and answers its own "
            "checkpoints, unless the sweep shared ingestion: then one ingestion served the "
            "group's reads at each budget. If shared, one ingestion serves every member of the "
            "history group. "
            f"N* is the reads per ingestion past which the arm costs less per correct answer "
            f"than the full transcript (E = 0). Metric {section['metric']}."
        ),
    ]
    for arm, ledger in sorted((section.get("ledgers") or {}).items()):
        unit = (
            "ingestion(s); one per history group, shared by its trials"
            if ledger.get("shared_ingestions")
            else "trial(s)"
        )
        lines += [
            "",
            (
                f"E for {arm}: server ledger {ledger.get('path', '')}, "
                f"${float(ledger['usd']):.4f} over {ledger['ingestions']} {unit}."
            ),
        ]

    def family_name(family: str) -> str:
        return titles.get(family, family)

    for family, arms in sorted(section["free"].items()):
        lines += ["", f"### Budget-free arms, {family_name(family)}", ""]
        lines += _table([_row(labels.get(arm, arm), cell) for arm, cell in sorted(arms.items())])
    for key, families in section["by_budget"].items():
        for family, arms in sorted(families.items()):
            lines += ["", f"### {_budget_title(key)}, {family_name(family)}", ""]
            lines += _table(
                [_row(labels.get(arm, arm), cell) for arm, cell in sorted(arms.items())]
            )
    if section.get("warnings"):
        lines += ["", *(f"- {warning}" for warning in section["warnings"])]
    return lines
