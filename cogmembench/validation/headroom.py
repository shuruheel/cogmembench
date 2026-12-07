"""Whether a set of worlds leaves anything for a memory system to do.

A world tests memory only if two things hold. The answer is in what was said: an agent given
the whole transcript scores high (the ceiling). And finding it takes more than searching what
was said: search over the session text scores low (the control). The gap between the two is
the headroom, and a family without it measures retrieval, not memory.

Measured 2026-11-12 on the nine bank worlds: ceiling 0.95, keyword control 0.79, headroom
0.16. Two memory systems scored 0.52 and 0.72, both under the control. The earlier control,
the transcript cut to the read budget, scored 0.07 and hid this.

The gate reads scored trials of four arms on the same worlds:

    stateless          no memory at all (the floor; reported, not gated)
    keyword-control    the ``bm25-content`` adapter's automatic-passive arm
    dense-control      the ``dense-content`` adapter's automatic-passive arm
    transcript-full    the whole transcript (the ceiling)

Per stratum the control is whichever of keyword and dense search has the higher mean on the
stratum's worlds (owner ruling 2026-11-18). Both must run on every world of the stratum.

A stratum passes when one-sided 95% world-bootstrap bounds clear the thresholds: the lower
bound of the ceiling mean is at least ``MIN_CEILING`` and the upper bound of the chosen
control's mean is at most ``MAX_CONTROL`` (owner ruling 2026-11-18; it replaced a rule of at
least three worlds and point means).
"""

from __future__ import annotations

from collections import defaultdict
from typing import Any

# A family passes when the ceiling is at least this,
MIN_CEILING = 0.85
# the control is at most this,
MAX_CONTROL = 0.40
# and so the gap between them is at least this.
MIN_HEADROOM = MIN_CEILING - MAX_CONTROL

# The bounds the gate checks: one-sided, at this confidence, from a percentile bootstrap that
# resamples worlds (``reports.world_paired.world_bootstrap_ci``) with a fixed seed. A one-sided
# 95% bound is the matching end of a two-sided 90% interval.
CONFIDENCE = 0.95
BOOTSTRAP_RESAMPLES = 10_000
BOOTSTRAP_SEED = 1729
# A technical floor, not a sample-size rule: the bootstrap needs two worlds to resample. Few
# worlds give wide bounds, and wide bounds fail the gate on their own.
MIN_WORLDS = 2

# The arms of ``headroom_report``, a per-family summary of rows already labelled ``control``.
ARMS = ("stateless", "control", "transcript-full")
KEYWORD_ADAPTER = "bm25-content"
DENSE_ADAPTER = "dense-content"
# The gate's control arms and their adapters; the higher mean of the two is the control.
CONTROL_ARMS: dict[str, str] = {
    "keyword-control": KEYWORD_ADAPTER,
    "dense-control": DENSE_ADAPTER,
}
CEILING_ARM = "transcript-full"
GATE_ARMS = ("stateless", *CONTROL_ARMS, CEILING_ARM)
# The arms that decide the gate. The stateless floor is reported, not gated.
GATING_ARMS = (*CONTROL_ARMS, CEILING_ARM)
# How a trial row maps to an arm: (condition, adapter). ``None`` accepts any adapter.
ARM_CONDITIONS: dict[str, tuple[str, str | None]] = {
    "stateless": ("stateless", None),
    "keyword-control": ("automatic-passive", KEYWORD_ADAPTER),
    "dense-control": ("automatic-passive", DENSE_ADAPTER),
    "transcript-full": ("transcript-full", None),
}


# Settings every gating row of a stratum must share, so the arms are comparable. The control
# reads with the default budget and k; rows of another operating mode or observation-turn
# setting are excluded. Rows that do not record their operating mode (runs before it was put on
# each row) are kept and reported as "unrecorded".
GATE_OPERATING_MODE = "natural"
GATE_OBSERVATION_TURNS = "silent"
CONTROL_K = 8
CONTROL_READ_BUDGET = 1200
# Checkpoints whose read budget is set by the world, not the run.
WORLD_BUDGET_CHECKPOINTS = frozenset({"reuse", "reuse_repaired"})


def thresholds() -> dict[str, Any]:
    """The gate's rule, as a report records it. A report with another rule is refused."""
    return {
        "min_ceiling": MIN_CEILING,
        "max_control": MAX_CONTROL,
        "min_worlds": MIN_WORLDS,
        "control_arms": list(CONTROL_ARMS.values()),
        "control_rule": "higher mean",
        "bound": "one-sided world bootstrap",
        "confidence": CONFIDENCE,
        "bootstrap_resamples": BOOTSTRAP_RESAMPLES,
        "bootstrap_seed": BOOTSTRAP_SEED,
    }


def arm_of(trial: dict[str, Any]) -> str | None:
    """The arm a trial row belongs to, or ``None`` for any other condition or adapter.

    The adapter is read from the row's ``backend``, which the runner sets to the adapter name.
    """
    condition = trial.get("condition")
    backend = trial.get("backend")
    for arm, (arm_condition, adapter) in ARM_CONDITIONS.items():
        if condition == arm_condition and (adapter is None or backend == adapter):
            return arm
    return None


def headroom_report(
    trials: list[dict[str, Any]],
    *,
    min_ceiling: float = MIN_CEILING,
    max_control: float = MAX_CONTROL,
) -> dict[str, Any]:
    """Per-family floor, control, ceiling and headroom on point means, for one control arm.

    A summary, not the gate: ``headroom_gate`` picks the control per stratum and checks
    bootstrap bounds. ``trials`` are rows ``{"family", "arm", "answer_accuracy"}`` with ``arm``
    one of ``ARMS``.
    A row may carry ``world`` (e.g. the world's public hash). Each arm's score is then the mean
    over worlds of the mean within each world, so a world run more often does not weigh more.
    A row without ``world`` counts as a world of its own. A family with no control or no
    ceiling trial cannot pass: it has not been measured.
    """
    scores: dict[str, dict[str, dict[Any, list[float]]]] = defaultdict(
        lambda: defaultdict(lambda: defaultdict(list))
    )
    counts: dict[str, dict[str, int]] = defaultdict(lambda: defaultdict(int))
    for index, row in enumerate(trials):
        if row["arm"] not in ARMS:
            raise ValueError(f"unknown arm {row['arm']!r}; expected one of {ARMS}")
        world = row.get("world", ("row", index))
        scores[row["family"]][row["arm"]][world].append(float(row["answer_accuracy"]))
        counts[row["family"]][row["arm"]] += 1

    def mean(worlds: dict[Any, list[float]]) -> float | None:
        if not worlds:
            return None
        per_world = [sum(values) / len(values) for values in worlds.values()]
        return round(sum(per_world) / len(per_world), 4)

    families: dict[str, Any] = {}
    for family, arms in sorted(scores.items()):
        floor, control, ceiling = (mean(arms.get(arm, {})) for arm in ARMS)
        measured = control is not None and ceiling is not None
        families[family] = {
            "trials": {arm: counts[family].get(arm, 0) for arm in ARMS},
            "floor": floor,
            "control": control,
            "ceiling": ceiling,
            "headroom": round(ceiling - control, 4) if measured else None,
            "ceiling_ok": measured and ceiling >= min_ceiling,
            "control_ok": measured and control <= max_control,
            "passed": measured and ceiling >= min_ceiling and control <= max_control,
        }
    return {
        "thresholds": {"min_ceiling": min_ceiling, "max_control": max_control},
        "families": families,
        "passed": bool(families) and all(row["passed"] for row in families.values()),
    }
