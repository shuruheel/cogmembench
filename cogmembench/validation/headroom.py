"""Whether a set of worlds leaves anything for a memory system to do.

A world tests memory only if two things hold. The answer is in what was said: an agent given
the whole transcript scores high (the ceiling). And finding it takes more than searching what
was said: keyword search over the session text scores low (the control). The gap between the
two is the headroom, and a family without it measures retrieval, not memory.

Measured 2026-11-12 on the nine bank worlds: ceiling 0.95, control 0.79, headroom 0.16. Two
memory systems scored 0.52 and 0.72, both under the control. The earlier control, the
transcript cut to the read budget, scored 0.07 and hid this.

The report is computed from scored trials of three arms on the same worlds:

    stateless          no memory at all (the floor)
    control            the ``bm25-content`` adapter's automatic-passive arm
    transcript-full    the whole transcript (the ceiling)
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

ARMS = ("stateless", "control", "transcript-full")


def headroom_report(
    trials: list[dict[str, Any]],
    *,
    min_ceiling: float = MIN_CEILING,
    max_control: float = MAX_CONTROL,
) -> dict[str, Any]:
    """Per-family floor, control, ceiling and headroom, and whether each family passes.

    ``trials`` are rows ``{"family", "arm", "answer_accuracy"}`` with ``arm`` one of ``ARMS``.
    A family with no control or no ceiling trial cannot pass: it has not been measured.
    """
    scores: dict[str, dict[str, list[float]]] = defaultdict(lambda: defaultdict(list))
    for row in trials:
        if row["arm"] not in ARMS:
            raise ValueError(f"unknown arm {row['arm']!r}; expected one of {ARMS}")
        scores[row["family"]][row["arm"]].append(float(row["answer_accuracy"]))

    def mean(values: list[float]) -> float | None:
        return round(sum(values) / len(values), 4) if values else None

    families: dict[str, Any] = {}
    for family, arms in sorted(scores.items()):
        floor, control, ceiling = (mean(arms.get(arm, [])) for arm in ARMS)
        measured = control is not None and ceiling is not None
        families[family] = {
            "trials": {arm: len(arms.get(arm, [])) for arm in ARMS},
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
