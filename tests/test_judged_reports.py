"""Reports put the judged score first, the deterministic one beside it, and never mix them."""

from __future__ import annotations

import pytest

from cogmembench.reports import build_steering_report, render_steering_markdown
from cogmembench.reports.hierarchical import build_hierarchical_analysis
from cogmembench.reports.judged_columns import format_judged, judged_cell
from cogmembench.reports.power import build_power_analysis

FAMILY = "recursive_investigation"


def _row(condition, answer, judged=None, *, scenario="w1", task=0.5, unjudged=0, bounds=None):
    evaluation = {"metrics": {"task_success": task, "answer_accuracy": answer}}
    if judged is not None or bounds is not None:
        complete = bounds is None
        evaluation["judged"] = {
            "complete": complete,
            "answer_accuracy_judged": judged if complete else None,
            "lower_bound": judged if complete else bounds[0],
            "upper_bound": judged if complete else bounds[1],
            "fields_unjudged": unjudged,
        }
        if complete:
            evaluation["metrics"]["answer_accuracy_judged"] = judged
    return {
        "family": FAMILY,
        "condition": condition,
        "scenario_id": scenario,
        "world_id": scenario,
        "trial_id": f"{scenario}-{condition}",
        "valid": True,
        "difficulty_tier": "easy",
        "evaluation": evaluation,
    }


def test_steering_puts_judged_first_and_deterministic_beside_it() -> None:
    rows = [_row("automatic-passive", 0.75, 0.8), _row("transcript", 0.5, 0.5)]
    report = build_steering_report(rows)
    family = report["families"][FAMILY]
    assert family["answer_accuracy_judged_by_condition"]["automatic-passive"]["mean"] == 0.8
    assert family["answer_accuracy_judged_automatic_minus_transcript"] == pytest.approx(0.3)
    markdown = render_steering_markdown(report)
    assert (
        "| Condition | Answer accuracy, judged | Answer accuracy, deterministic | Task success |"
        in markdown
    )
    assert "| automatic-passive | 0.800 | 0.750 | 0.500 |" in markdown
    assert "answer accuracy, judged: +0.300" in markdown


def test_an_incomplete_cell_shows_its_range_not_a_mean() -> None:
    rows = [
        _row("automatic-passive", 0.75, 0.8, scenario="w1"),
        _row("automatic-passive", 0.5, bounds=(0.6, 0.9), unjudged=3, scenario="w2"),
        _row("transcript", 0.5, 0.5),
    ]
    cell = judged_cell(rows[:2])
    assert cell["status"] == "incomplete" and "mean" not in cell
    assert cell["lower"] == pytest.approx(0.7) and cell["upper"] == pytest.approx(0.85)
    assert format_judged(cell) == "0.700–0.850, incomplete (3 fields)"
    report = build_steering_report(rows)
    family = report["families"][FAMILY]
    assert family["answer_accuracy_judged_automatic_minus_transcript"] is None
    markdown = render_steering_markdown(report)
    assert "| automatic-passive | 0.700–0.850, incomplete (3 fields) | 0.625 |" in markdown
    assert "Judged accuracy is incomplete for 1 trials: 3 fields have no verdict." in markdown
    # The gap falls back to the deterministic one and says so.
    assert "answer accuracy, deterministic: +0.125" in markdown


def test_an_unjudged_run_says_not_judged() -> None:
    rows = [_row("automatic-passive", 0.75), _row("transcript", 0.5)]
    cell = judged_cell(rows[:1])
    assert cell == {"status": "not_judged", "trials": 1, "deterministic": 0.75}
    assert format_judged(cell) == "not judged"
    markdown = render_steering_markdown(build_steering_report(rows))
    assert "| automatic-passive | not judged | 0.750 | 0.500 |" in markdown
    assert "answer accuracy, deterministic: +0.250" in markdown


def test_one_unjudged_row_makes_the_cell_not_judged() -> None:
    rows = [_row("automatic-passive", 0.75, 0.8), _row("automatic-passive", 0.5, scenario="w2")]
    assert judged_cell(rows)["status"] == "not_judged"


def test_existing_steering_keys_are_unchanged() -> None:
    rows = [
        _row("automatic-passive", 0.75, 0.8),
        _row("transcript", 0.5, 0.5, task=0.25),
        _row("oracle-passive", None, task=1.0),
    ]
    rows[2]["evaluation"]["metrics"].pop("answer_accuracy")
    family = build_steering_report(rows)["families"][FAMILY]
    assert family["answer_accuracy_by_condition"] == {"automatic-passive": 0.75, "transcript": 0.5}
    assert family["answer_accuracy_automatic_minus_transcript"] == 0.25
    assert family["task_success_by_condition"] == {
        "automatic-passive": 0.5,
        "oracle-passive": 1.0,
        "transcript": 0.25,
    }
    markdown = render_steering_markdown(build_steering_report(rows))
    assert "| oracle-passive | n/a | n/a | 1.000 |" in markdown


def test_judged_analysis_refuses_incomplete_rows() -> None:
    rows = [
        _row("automatic-passive", 0.75, 0.8, scenario="w1"),
        _row("transcript", 0.5, bounds=(0.4, 0.6), unjudged=1, scenario="w1"),
        _row("automatic-passive", 0.5, scenario="w2"),
        _row("transcript", 0.25, scenario="w2"),
    ]
    with pytest.raises(ValueError, match="judge-cognitive-v2"):
        build_hierarchical_analysis(rows, metric="answer_accuracy_judged", iterations=100)
    power = {"treatment": "automatic-passive", "baseline": "transcript", "minimum_effect": 0.1}
    with pytest.raises(ValueError, match="no complete judged score"):
        build_power_analysis(rows, metric="answer_accuracy_judged", **power)
    # Other metrics are unaffected by the guard.
    try:
        build_power_analysis(rows, metric="task_success", **power)
    except ValueError as exc:
        assert "judged" not in str(exc)
