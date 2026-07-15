from __future__ import annotations

import hashlib
import math
import random
import statistics
from collections import defaultdict
from typing import Any


def _summary(values: list[float]) -> dict[str, float | int | None]:
    if not values:
        return {"n": 0, "mean": None, "median": None, "stddev": None, "ci95_low": None, "ci95_high": None}
    seed = int(hashlib.sha256(repr(values).encode()).hexdigest()[:16], 16)
    rng = random.Random(seed)
    boot = []
    for _ in range(2000):
        boot.append(statistics.mean(rng.choice(values) for _ in values))
    boot.sort()
    return {
        "n": len(values),
        "mean": statistics.mean(values),
        "median": statistics.median(values),
        "stddev": statistics.stdev(values) if len(values) > 1 else 0.0,
        "ci95_low": boot[int(0.025 * (len(boot) - 1))],
        "ci95_high": boot[int(0.975 * (len(boot) - 1))],
    }


def aggregate_results(rows: list[dict[str, Any]], composite_weights: dict[str, float]) -> dict[str, Any]:
    by_condition: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for row in rows:
        by_condition[row["condition"]].append(row)
    metrics = sorted({key for row in rows for key, value in row.get("evaluation", {}).get("metrics", {}).items() if isinstance(value, (int, float)) and value is not None})
    efficiency = sorted(
        {key for row in rows for key, value in row.get("metrics", {}).items() if isinstance(value, (int, float)) and not isinstance(value, bool)}
        | ({"wall_seconds"} if any(isinstance(row.get("wall_seconds"), (int, float)) for row in rows) else set())
    )
    conditions: dict[str, Any] = {}
    for condition, condition_rows in sorted(by_condition.items()):
        metric_summary = {metric: _summary([float(row["evaluation"]["metrics"][metric]) for row in condition_rows if row["evaluation"]["metrics"].get(metric) is not None]) for metric in metrics}
        eff_summary = {
            metric: _summary(
                [
                    float(row.get("wall_seconds"))
                    if metric == "wall_seconds"
                    else float(row["metrics"][metric])
                    for row in condition_rows
                    if (
                        row.get("wall_seconds")
                        if metric == "wall_seconds"
                        else row["metrics"].get(metric)
                    )
                    is not None
                ]
            )
            for metric in efficiency
        }
        composites = []
        for row in condition_rows:
            m = row["evaluation"]["metrics"]
            score = 0.0
            for key, weight in composite_weights.items():
                value = 1 - m.get("memory_contamination", 0) if key == "inverse_memory_contamination" else m.get(key, 0)
                score += weight * float(value or 0)
            composites.append(score)
        conditions[condition] = {"n": len(condition_rows), "metrics": metric_summary, "efficiency": eff_summary, "composite": _summary(composites)}

    paired: dict[str, Any] = {}
    baseline = {row["scenario_id"]: row for row in by_condition.get("stateless", [])}
    for condition, condition_rows in by_condition.items():
        if condition == "stateless":
            continue
        diffs = []
        for row in condition_rows:
            other = baseline.get(row["scenario_id"])
            if other:
                diffs.append(float(row["evaluation"]["metrics"]["task_success"]) - float(other["evaluation"]["metrics"]["task_success"]))
        effect = None
        relative = None
        if diffs:
            sd = statistics.stdev(diffs) if len(diffs) > 1 else 0
            effect = statistics.mean(diffs) / sd if sd else (math.inf if statistics.mean(diffs) else 0.0)
            baseline_values = [
                float(baseline[row["scenario_id"]]["evaluation"]["metrics"]["task_success"])
                for row in condition_rows
                if row["scenario_id"] in baseline
            ]
            baseline_mean = statistics.mean(baseline_values) if baseline_values else 0
            relative = statistics.mean(diffs) / baseline_mean if baseline_mean else None
        paired[condition] = {
            "task_success_delta_vs_stateless": _summary(diffs),
            "task_success_relative_vs_stateless": relative,
            "paired_standardized_effect": effect,
        }
    failures = [{"scenario_id": row["scenario_id"], "condition": row["condition"], "score": row["evaluation"]["metrics"]["task_success"], "answer": row.get("answer", ""), "checks": row["evaluation"].get("checks", {})} for row in rows if row.get("evaluation", {}).get("metrics", {}).get("task_success", 0) < 1]
    return {"conditions": conditions, "paired": paired, "failures": failures, "metrics": metrics, "composite_weights": composite_weights}
