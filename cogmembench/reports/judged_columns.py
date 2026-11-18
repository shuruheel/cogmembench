"""The judged answer-accuracy column every report shares.

A cell's judged score is shown only when every trial in it is complete. A cell with any
missing verdict shows the range from all missing verdicts refused to all accepted, marked
incomplete. A cell never judged says so. A judged number never falls back to the
deterministic one.
"""

from __future__ import annotations

from statistics import mean
from typing import Any, Literal

Status = Literal["complete", "incomplete", "not_judged"]

JUDGED_METRIC = "answer_accuracy_judged"


def _scored_rows(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Valid rows that carry an answer score, the ones a judge can score."""
    return [
        row
        for row in rows
        if row.get("valid", True)
        and isinstance(
            ((row.get("evaluation") or {}).get("metrics") or {}).get("answer_accuracy"),
            (int, float),
        )
    ]


def _block(row: dict[str, Any]) -> dict[str, Any] | None:
    """The row's judged block; a row scored directly by a judge counts as complete."""
    evaluation = row.get("evaluation") or {}
    block = evaluation.get("judged")
    if isinstance(block, dict):
        return block
    value = (evaluation.get("metrics") or {}).get(JUDGED_METRIC)
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return {
            "complete": True,
            "answer_accuracy_judged": float(value),
            "lower_bound": float(value),
            "upper_bound": float(value),
            "fields_unjudged": 0,
        }
    return None


def judged_cell(rows: list[dict[str, Any]]) -> dict[str, Any]:
    """Judged answer accuracy for the valid rows of one cell.

    ``mean`` is present only when every trial is complete. ``lower`` and ``upper`` are
    present only when some trial is incomplete: they are means of per-trial bounds, where a
    complete trial contributes its score to both. A cell with any row lacking
    ``evaluation["judged"]`` is ``not_judged``: its questions were never collected.
    """
    scored = _scored_rows(rows)
    deterministic = (
        mean(float(row["evaluation"]["metrics"]["answer_accuracy"]) for row in scored)
        if scored
        else None
    )
    blocks = [_block(row) for row in scored]
    if not scored or any(not isinstance(block, dict) for block in blocks):
        return {"status": "not_judged", "trials": len(scored), "deterministic": deterministic}
    incomplete = [block for block in blocks if not block.get("complete")]
    cell: dict[str, Any] = {
        "trials": len(scored),
        "incomplete_trials": len(incomplete),
        "unjudged_fields": sum(int(block.get("fields_unjudged") or 0) for block in blocks),
        "deterministic": deterministic,
    }
    if not incomplete:
        cell["status"] = "complete"
        cell["mean"] = mean(float(block["answer_accuracy_judged"]) for block in blocks)
        return cell
    cell["status"] = "incomplete"
    cell["lower"] = mean(float(block["lower_bound"]) for block in blocks)
    cell["upper"] = mean(float(block["upper_bound"]) for block in blocks)
    return cell


def format_judged(cell: dict[str, Any], digits: int = 3) -> str:
    """``0.800``, ``0.780–0.830, incomplete (3 fields)`` or ``not judged``."""
    status = cell.get("status")
    if status == "complete":
        return f"{cell['mean']:.{digits}f}"
    if status == "incomplete":
        fields = int(cell.get("unjudged_fields") or 0)
        noun = "field" if fields == 1 else "fields"
        return (
            f"{cell['lower']:.{digits}f}–{cell['upper']:.{digits}f}, "
            f"incomplete ({fields} {noun})"
        )
    return "not judged"


def require_complete_judged(rows: list[dict[str, Any]], metric: str) -> None:
    """Refuse an analysis of the judged metric over rows that are not all complete.

    Without this an analysis would drop the rows lacking the metric and report the judged
    subset as if it were the run.
    """
    if metric != JUDGED_METRIC:
        return
    scored = _scored_rows(rows)
    lacking = [row for row in scored if not (_block(row) or {}).get("complete")]
    if lacking:
        raise ValueError(
            f"{len(lacking)} of {len(scored)} valid trials have no complete judged score; "
            "run `cogmembench judge-cognitive-v2` until every verdict is recorded, or analyse "
            "answer_accuracy"
        )
