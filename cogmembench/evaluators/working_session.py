"""Scoring for working-session worlds (``scenarios/generators/working_session.py``).

Every scored turn of the session expects a small JSON answer. Answers are scored per turn
and reported by the kind of turn, because the kinds fail for different reasons: a follow-up
fails when the system loses the subject, the two-cue turn when it cannot combine what the
session has touched, the unanswerable turn when it answers from another subject's record.

Beside accuracy the result carries what a session costs and how its context behaved:

- ``model_calls_per_turn`` and ``read_tokens_per_turn`` (retrieved evidence, plus replayed
  history in a transcript cell); ``None`` when a trial does not record them;
- ``stale_value_use_rate``: turns whose answer states a value that was true once, or that
  belongs to another subject, among the turns that have such values;
- ``evidence_in_context_rate``: the share of a turn's needed values present in the evidence
  the agent was given. A diagnostic, not a score: a value can be present and unused;
- ``anticipation_rate``: the same share measured on the context a system held before it saw
  the turn's text, for the second turn onward (``retrievals[turn]["anticipated_context"]``).
  The tested agent records, in every cell with a memory, the context the session's previous
  scored turn was given; ``None`` when a trial records none.
"""

from __future__ import annotations

import json
import re
from typing import Any

from ..scenarios.schema import Scenario
from .equivalence import parse_json_object, stated_field_accuracy, structured_field_accuracy

_KIND_METRICS = {
    "anchor": "anchor_accuracy",
    "followup": "followup_accuracy",
    "hop": "hop_accuracy",
    "unanswerable": "unanswerable_accuracy",
    "return_after_correction": "return_after_correction_accuracy",
    "two_cues": "two_cue_accuracy",
    "history": "history_accuracy",
    # The switch script.
    "switch": "switch_accuracy",
    "after_switch": "after_switch_accuracy",
    "return": "return_accuracy",
    "after_return": "after_return_accuracy",
}
# Turns that name a subject other than the one the session was on, and the turns that
# follow one without naming it.
_SUBJECT_CHANGE_KINDS = ("switch", "return")
_AFTER_CHANGE_KINDS = ("after_switch", "after_return")


def _mean(values: list[float]) -> float | None:
    return sum(values) / len(values) if values else None


def _states(text: str, value: str) -> bool:
    """Whether ``text`` contains ``value`` as whole words (so 48 is not found in 148)."""
    pattern = r"(?<![\w-])" + re.escape(value.lower()) + r"(?![\w-])"
    return re.search(pattern, text.lower()) is not None


def _answer_text(answer: str) -> str:
    parsed = parse_json_object(answer)
    return json.dumps(parsed, sort_keys=True) if parsed else str(answer or "")


def evaluate_working_session(
    trial: dict[str, Any], scenario: Scenario, judge: Any = None
) -> dict[str, Any]:
    answers = trial.get("answers", {}) or {}
    retrievals = trial.get("retrievals", {}) or {}
    hidden = scenario.hidden_world
    kinds: dict[str, str] = hidden.get("turn_kinds", {})
    evidence: dict[str, list[str]] = hidden.get("turn_evidence", {})
    obsolete: dict[str, list[str]] = hidden.get("turn_obsolete", {})
    competitors: dict[str, dict[str, list[str]]] = hidden.get("turn_competitors", {})
    expected_answers = scenario.evaluator.expected_answers

    def accuracy(judge_: Any) -> tuple[dict[str, float], dict[str, Any]]:
        scores: dict[str, float] = {}
        checks: dict[str, Any] = {}
        for turn, expected in expected_answers.items():
            rivals = {
                key: tuple(values) for key, values in (competitors.get(turn) or {}).items()
            }
            scores[turn], checks[turn] = stated_field_accuracy(
                answers.get(turn, ""), expected, rivals, judge_
            )
        return scores, checks

    stated, stated_checks = accuracy(None)
    strict: dict[str, float] = {}
    checks: dict[str, Any] = {}
    for turn, expected in expected_answers.items():
        strict[turn], checks[turn] = structured_field_accuracy(answers.get(turn, ""), expected)

    turns: dict[str, dict[str, Any]] = {}
    stale_flags: list[float] = []
    evidence_shares: list[float] = []
    anticipation_shares: list[float] = []
    model_calls: list[float] = []
    read_tokens: list[float] = []
    ordered = list(expected_answers)
    for index, turn in enumerate(ordered):
        retrieval = retrievals.get(turn) if isinstance(retrievals.get(turn), dict) else {}
        answer_text = _answer_text(answers.get(turn, ""))
        row: dict[str, Any] = {"kind": kinds.get(turn), "accuracy": stated[turn]}
        wrong_values = obsolete.get(turn) or []
        if wrong_values:
            used = [value for value in wrong_values if _states(answer_text, str(value))]
            row["stale_values_used"] = used
            stale_flags.append(float(bool(used)))
        needed = evidence.get(turn) or []
        if needed:
            # A transcript cell's evidence is the history it replayed.
            context = "\n".join(
                (str(retrieval.get("context", "")), str(retrieval.get("historical_context", "")))
            )
            share = sum(_states(context, str(value)) for value in needed) / len(needed)
            row["evidence_in_context"] = share
            evidence_shares.append(share)
            anticipated = retrieval.get("anticipated_context")
            if index > 0 and isinstance(anticipated, str):
                ahead = sum(_states(anticipated, str(value)) for value in needed) / len(needed)
                row["anticipated"] = ahead
                anticipation_shares.append(ahead)
        if isinstance(retrieval.get("model_calls"), int):
            model_calls.append(float(retrieval["model_calls"]))
        if isinstance(retrieval.get("context_tokens"), int):
            read_tokens.append(
                float(retrieval["context_tokens"])
                + float(retrieval.get("historical_context_tokens") or 0)
            )
        turns[turn] = row

    by_kind: dict[str, list[float]] = {}
    for turn, kind in kinds.items():
        if turn in stated:
            by_kind.setdefault(kind, []).append(stated[turn])
    kind_metrics = {
        metric: _mean(by_kind.get(kind, [])) for kind, metric in _KIND_METRICS.items()
    }
    kind_metrics["subject_change_accuracy"] = _mean(
        [score for kind in _SUBJECT_CHANGE_KINDS for score in by_kind.get(kind, [])]
    )
    kind_metrics["after_change_accuracy"] = _mean(
        [score for kind in _AFTER_CHANGE_KINDS for score in by_kind.get(kind, [])]
    )
    answer_accuracy = _mean(list(stated.values())) or 0.0
    metrics: dict[str, Any] = {
        "answer_accuracy": answer_accuracy,
        "answer_accuracy_strict": _mean(list(strict.values())) or 0.0,
        "task_success": _mean(list(strict.values())) or 0.0,
        "session_turns_scored": len(ordered),
        **kind_metrics,
        "stale_value_use_rate": _mean(stale_flags),
        "evidence_in_context_rate": _mean(evidence_shares),
        "anticipation_rate": _mean(anticipation_shares),
        "model_calls_per_turn": _mean(model_calls),
        "read_tokens_per_turn": _mean(read_tokens),
    }
    if judge is not None:
        judged, _ = accuracy(judge)
        metrics["answer_accuracy_judged"] = _mean(list(judged.values())) or 0.0
    return {
        "track": "outcome",
        "metrics": metrics,
        "checks": checks,
        "stated_checks": stated_checks,
        "turns": turns,
    }
