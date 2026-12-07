"""What a run still needs judged, and its judged score from recorded verdicts alone.

Under natural-v1 the judge is asked only about a field the deterministic rule refused for its
wording. Which fields are asked does not depend on earlier verdicts, and the judged score only
rises when a verdict turns true. So a trial can be scored with every missing verdict refused
(a lower bound) and with every missing verdict accepted (an upper bound) without any model.
A trial with no missing verdict is complete and both bounds equal its judged score.

Nothing here imports a provider or calls a model.
"""

from __future__ import annotations

import json
from collections import Counter
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from ..scenarios.schema import Scenario
from . import trial_io
from .judged import JUDGE_MODEL, PROMPT_VERSION, verdict_key
from .outcome_v2 import SCORING_VERSION

# The family of a verdict row seen only in a verdict file, with no trial behind it.
FIELD_FAMILY = {
    "value": "bitemporal_belief_revision",
    "scope": "bitemporal_belief_revision",
    "knowledge_state": "bitemporal_belief_revision",
    "invalidated": "bitemporal_belief_revision",
    "preserved": "bitemporal_belief_revision",
    "root_service": "recursive_investigation",
    "root_cause": "recursive_investigation",
    "remediation": "recursive_investigation",
    "superseded_conclusion": "recursive_investigation",
    "basis": "recursive_investigation",
    "evidence": "decision_lineage",
    "constraint": "decision_lineage",
    "decision": "decision_lineage",
    "action": "decision_lineage",
    "outcome": "decision_lineage",
    "assumption": "decision_lineage",
    "risk": "decision_lineage",
}

NATURAL_FAMILIES = frozenset(
    {"bitemporal_belief_revision", "recursive_investigation", "decision_lineage"}
)


@dataclass(frozen=True)
class JudgeRequest:
    """One question for the judge: does ``actual`` state ``expected`` for ``field``?"""

    key: str
    field: str
    expected: str
    actual: str
    rivals: tuple[str, ...]
    model: str = JUDGE_MODEL

    def as_dict(self) -> dict[str, Any]:
        """The fields of a verdict row, without ``states``."""
        return {
            "key": self.key,
            "prompt_version": PROMPT_VERSION,
            "model": self.model,
            "field": self.field,
            "expected": self.expected,
            "actual": self.actual,
            "rivals": list(self.rivals),
        }


class RecordedVerdicts(dict):
    """``verdict key -> states`` with a count of the rows that were skipped and why."""

    def __init__(self) -> None:
        super().__init__()
        self.skipped: Counter = Counter()
        self.sources: dict[str, str] = {}
        self.rows: dict[str, dict[str, Any]] = {}


def _jsonl_files(paths: Iterable[Path | str]) -> list[Path]:
    files: list[Path] = []
    for value in paths:
        path = Path(value)
        if path.is_dir():
            files.extend(sorted(path.rglob("*.jsonl")))
        else:
            files.append(path)
    return files


def load_verdicts(
    paths: Iterable[Path | str], *, model: str = JUDGE_MODEL
) -> RecordedVerdicts:
    """Union of verdict JSONL files.

    Rows with another prompt version or judge model are skipped and counted under
    ``skipped``. The same key with two different verdicts raises ``ValueError`` naming both
    files: a published number must not depend on which file was read first.
    """
    verdicts = RecordedVerdicts()
    for path in _jsonl_files(paths):
        if not path.exists():
            raise FileNotFoundError(f"verdict file not found: {path}")
        for line in path.read_text(encoding="utf-8").splitlines():
            if not line.strip():
                continue
            row = json.loads(line)
            if row.get("prompt_version") != PROMPT_VERSION:
                verdicts.skipped["prompt_version"] += 1
                continue
            if row.get("model") != model:
                verdicts.skipped["model"] += 1
                continue
            key, states = str(row["key"]), bool(row["states"])
            if key in verdicts and verdicts[key] != states:
                raise ValueError(
                    f"conflicting verdicts for {key}: {verdicts.sources[key]} says "
                    f"{verdicts[key]}, {path} says {states}"
                )
            if key not in verdicts:
                verdicts[key] = states
                verdicts.sources[key] = str(path)
                verdicts.rows[key] = row
    return verdicts


class LedgerJudge:
    """Judge callable for ``evaluate_outcome_v2`` that answers from recorded verdicts.

    A missing verdict is answered with ``assume`` and recorded in ``missing``. It never calls
    a model, so a run that was never judged cannot be given a score by accident.
    """

    def __init__(
        self, verdicts: Mapping[str, bool], *, assume: bool = False, model: str = JUDGE_MODEL
    ):
        self.verdicts = verdicts
        self.assume = assume
        self.model = model
        self.requests: list[JudgeRequest] = []
        self.missing: list[JudgeRequest] = []

    def __call__(self, field: str, expected: str, actual: str, rivals: tuple[str, ...]) -> bool:
        rivals = tuple(rivals)
        request = JudgeRequest(
            verdict_key(self.model, field, expected, actual, rivals),
            field,
            expected,
            actual,
            rivals,
            self.model,
        )
        self.requests.append(request)
        if request.key in self.verdicts:
            return bool(self.verdicts[request.key])
        self.missing.append(request)
        return self.assume


def _distinct(requests: Iterable[JudgeRequest]) -> list[JudgeRequest]:
    seen: dict[str, JudgeRequest] = {}
    for request in requests:
        seen.setdefault(request.key, request)
    return list(seen.values())


def _evaluate(
    trial: dict[str, Any], scenario: Scenario, judge: Any, scoring_version: str
) -> dict[str, Any]:
    # Any version in outcome_v2.SCORING_VERSIONS; an unknown one raises ValueError. Verdict keys
    # carry the prompt version and judge model, not the scoring version, so they carry over.
    return trial_io.rescore(trial, scenario, judge=judge, scoring_version=scoring_version)


@dataclass(frozen=True)
class JudgedScore:
    answer_accuracy: float
    answer_accuracy_judged: float | None
    complete: bool
    lower_bound: float
    upper_bound: float
    fields_needing_verdict: int
    fields_unjudged: int
    unjudged: tuple[JudgeRequest, ...]
    scoring_version: str = SCORING_VERSION
    judge_model: str = JUDGE_MODEL

    def block(self, *, reason: str | None = None) -> dict[str, Any]:
        """The ``evaluation["judged"]`` block of an evaluated row."""
        return {
            "scoring_version": self.scoring_version,
            "judge_model": self.judge_model,
            "prompt_version": PROMPT_VERSION,
            "complete": self.complete,
            "answer_accuracy_judged": self.answer_accuracy_judged,
            "lower_bound": self.lower_bound,
            "upper_bound": self.upper_bound,
            "fields_needing_verdict": self.fields_needing_verdict,
            "fields_unjudged": self.fields_unjudged,
            "unjudged_keys": [request.key for request in self.unjudged],
            "unjudged_reason": None if self.complete else (reason or "unjudged"),
        }


def judge_requests(
    trial: dict[str, Any],
    scenario: Scenario,
    *,
    scoring_version: str = SCORING_VERSION,
    model: str = JUDGE_MODEL,
) -> list[JudgeRequest]:
    """The distinct questions one trial puts to the judge, in the order it asks them."""
    judge = LedgerJudge({}, model=model)
    _evaluate(trial, scenario, judge, scoring_version)
    return _distinct(judge.requests)


def judged_score(
    trial: dict[str, Any],
    scenario: Scenario,
    verdicts: Mapping[str, bool],
    *,
    scoring_version: str = SCORING_VERSION,
    model: str = JUDGE_MODEL,
) -> JudgedScore:
    """Score with recorded verdicts; a missing one makes the trial incomplete, with bounds."""
    lower_judge = LedgerJudge(verdicts, assume=False, model=model)
    lower = _evaluate(trial, scenario, lower_judge, scoring_version)["metrics"]
    asked = _distinct(lower_judge.requests)
    missing = _distinct(lower_judge.missing)
    low = float(lower["answer_accuracy_judged"])
    high = low
    if missing:
        upper_judge = LedgerJudge(verdicts, assume=True, model=model)
        high = float(
            _evaluate(trial, scenario, upper_judge, scoring_version)["metrics"][
                "answer_accuracy_judged"
            ]
        )
    return JudgedScore(
        answer_accuracy=float(lower["answer_accuracy"]),
        answer_accuracy_judged=None if missing else low,
        complete=not missing,
        lower_bound=low,
        upper_bound=high,
        fields_needing_verdict=len(asked),
        fields_unjudged=len(missing),
        unjudged=tuple(missing),
        scoring_version=scoring_version,
        judge_model=model,
    )


def load_trials(
    paths: Iterable[Path | str], *, with_source: bool = False
) -> list[dict[str, Any]]:
    """Trial rows from JSONL files or directories (searched recursively, sorted).

    Reads through ``trial_io.load_trials``, which skips rows without ``trial_id``,
    ``scenario_id`` and ``condition`` (manifests, ledgers). With ``with_source`` each row is a
    copy carrying ``_source``, its file.
    """
    rows = []
    for path in _jsonl_files(paths):
        for row in trial_io.load_trials([path]):
            rows.append({**row, "_source": str(path)} if with_source else row)
    return rows


load_scenarios = trial_io.load_scenarios


def match_scenarios(
    trials: list[dict[str, Any]], scenarios: list[Scenario]
) -> list[tuple[dict[str, Any], Scenario]]:
    """Pair each valid trial with its world through ``trial_io.match_trials``.

    Worlds that share an id (the plain and nickname banks) are told apart by the public hash.
    A trial without a hash pairs by id only when that id is unique. Invalid trials are skipped.
    A trial left unmatched raises ``ValueError`` (``trial_io.HashMismatch`` for a known id
    with another hash).
    """
    valid = [trial for trial in trials if trial.get("valid", True)]
    try:
        return trial_io.match_trials(valid, scenarios)
    except ValueError as exc:
        raise type(exc)(f"trials match no world by id and public hash: {exc}") from exc
