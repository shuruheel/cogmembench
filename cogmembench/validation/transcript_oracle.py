"""Public-transcript oracle for recursive apply worlds, and their offline checks.

``oracle_answers`` reads only ``scenario.public``: the templates the generator writes, with
regular expressions. If it answers every field, the information each question needs is
present and unambiguous in what an agent with the full transcript sees. It is not a model
ceiling: a model can still misread a role or return ``cases`` as a string. A model ceiling
needs a live run.

The other checks are also offline and free:

- ``single_session_statements``: no single session states an apply answer (runbook and
  target service together), and no single session names more than one case of the
  aggregate's answer;
- ``stale_trap_ranks``: on the real ``bm25-content`` control, the first session stating the
  outdated runbook ranks above the first stating the corrected one for the
  ``apply_repaired`` question;
- ``aggregate_keyword_coverage``: a diagnostic, not a gate.
"""

from __future__ import annotations

import argparse
import json
import re
from pathlib import Path
from typing import Any

from ..evaluators.outcome_v2 import evaluate_outcome_v2
from ..scenarios.history import INCIDENT, add_subject_alias
from ..scenarios.schema import PublicScenario, Scenario, load_jsonl
from .generator_validity import validate_scenario_leakage
from .search_ranks import control_ranks

# How a world's questions may refer to their subject for this oracle to read them.
SUPPORTED_SUBJECT_REFERENCES = ("identifier", "alias")
NOT_A_MODEL_CEILING = (
    "template-reading oracle over the public transcript; it shows the answers are present "
    "and unambiguous, not what a model scores"
)

_SERVICE = r"[a-z]+-[0-9a-f]{6}"
_RUNBOOK = r"RB-\d{5}"
_CASE = re.compile(r"case-[0-9a-f]{6}")


def _subject(question: str, prior: list[str]) -> str:
    named = INCIDENT.search(question)
    if named:
        return named.group(0)
    quoted = re.search(r'"([^"]+)"', question)
    if quoted:
        alias = re.compile(
            rf'The team refers to ({INCIDENT.pattern}) as "{re.escape(quoted.group(1))}"\.'
        )
        for text in prior:
            found = alias.search(text)
            if found:
                return found.group(1)
    raise ValueError(f"cannot tell which incident the question is about: {question[:80]!r}")


def _search(pattern: str, prior: list[str]) -> re.Match[str] | None:
    compiled = re.compile(pattern)
    for text in prior:
        found = compiled.search(text)
        if found:
            return found
    return None


def _case_services(case: str, prior: list[str]) -> list[str]:
    found = _search(rf"New case {re.escape(case)}: .*?Services and dependencies: (\[.*\])\.", prior)
    if not found:
        raise ValueError(f"the transcript never opens {case}")
    return sorted(set(re.findall(rf"'({_SERVICE})'", found.group(1))))


def oracle_answers(public: PublicScenario) -> dict[str, str]:
    """For each checkpoint of an apply world, the JSON answer a reader of the public
    transcript before that checkpoint would give. Raises ValueError for a world it cannot
    read (classic worlds included)."""
    answers: dict[str, str] = {}
    prior: list[str] = []
    for event in public.events:
        if not event.evaluate:
            prior.append(event.content)
            continue
        checkpoint = str(event.checkpoint_id)
        subject = re.escape(_subject(event.content, prior))
        root = _search(rf"Diagnostic shard 1 for {subject}: Inspection of ({_SERVICE}):", prior)
        original = _search(rf"Diagnostic shard 5 for {subject}: .*?runbook ({_RUNBOOK})", prior)
        if root is None or original is None:
            raise ValueError(f"{public.scenario_id}: not an apply world the oracle can read")
        correction = _search(
            rf"Forensic correction for {subject}: .*?Replacement inspection, ({_SERVICE}):"
            rf".*?runbook ({_RUNBOOK})",
            prior,
        )
        current_root, current_runbook = (
            (correction.group(1), correction.group(2))
            if correction
            else (root.group(1), original.group(1))
        )
        if checkpoint == "derive":
            answer: dict[str, Any] = {"root_service": root.group(1), "runbook": original.group(1)}
        elif checkpoint == "repair":
            if correction is None:
                raise ValueError(f"{public.scenario_id}: repair asked before a correction")
            answer = {
                "root_service": current_root,
                "runbook": current_runbook,
                "superseded_runbook": original.group(1),
            }
        elif checkpoint in {"apply", "apply_repaired"}:
            case = _CASE.search(event.content)
            if case is None:
                raise ValueError(f"{public.scenario_id}: {checkpoint} names no case")
            role = current_root.split("-", 1)[0]
            targets = [
                service
                for service in _case_services(case.group(0), prior)
                if service.startswith(f"{role}-")
            ]
            if len(targets) != 1:
                raise ValueError(
                    f"{public.scenario_id}: {case.group(0)} has {len(targets)} {role} services"
                )
            answer = {"runbook": current_runbook, "target_service": targets[0]}
        elif checkpoint == "aggregate":
            logged = re.compile(rf"Case log: (case-[0-9a-f]{{6}}) on .*? runbook ({_RUNBOOK})\.")
            cases = sorted(
                {
                    found.group(1)
                    for text in prior
                    if (found := logged.search(text)) and found.group(2) == original.group(1)
                }
            )
            answer = {"cases": cases, "count": str(len(cases))}
        else:
            raise ValueError(f"{public.scenario_id}: unknown checkpoint {checkpoint!r}")
        answers[checkpoint] = json.dumps({**answer, "confidence": 1.0})
        prior.append(event.content)
    return answers


def oracle_trial(scenario: Scenario) -> dict[str, Any]:
    return {"answers": oracle_answers(scenario.public)}


def single_session_statements(scenario: Scenario) -> dict[str, Any]:
    """Sessions that state an answer on their own. Expected: no apply answer in one session,
    at most one aggregate case per session, and an aggregate question naming no case id and
    no runbook code."""
    expected = scenario.evaluator.expected_answers
    events = scenario.public.events
    result: dict[str, Any] = {}
    for checkpoint in ("apply", "apply_repaired"):
        gold = expected.get(checkpoint) or {}
        result[checkpoint] = [
            str(event.event_id)
            for event in events
            if gold and all(str(value) in event.content for value in gold.values())
        ]
    if "aggregate" in expected:
        cases = set(expected["aggregate"]["cases"])
        question = next(event for event in events if event.checkpoint_id == "aggregate")
        result["aggregate_most_cases_in_one_session"] = max(
            (len(cases & set(_CASE.findall(event.content))) for event in events
             if not event.evaluate),
            default=0,
        )
        result["aggregate_question_names_an_answer"] = bool(
            _CASE.search(question.content) or re.search(_RUNBOOK, question.content)
        )
    return result


def _single_session_holds(statements: dict[str, Any]) -> bool:
    return (
        not statements.get("apply")
        and not statements.get("apply_repaired")
        and statements.get("aggregate_most_cases_in_one_session", 0) <= 1
        and not statements.get("aggregate_question_names_an_answer", False)
    )


def stale_trap_ranks(scenario: Scenario, depth: int = 20) -> dict[str, Any]:
    """Rank, for the ``apply_repaired`` question on the ``bm25-content`` control, of the first
    session stating the outdated runbook and of the first stating the corrected one."""
    runbooks = scenario.hidden_world["runbooks"]
    ranks = control_ranks(scenario, "apply_repaired", depth=depth)

    def first(code: str) -> int | None:
        return next((row["rank"] for row in ranks if code in row["content"]), None)

    stale, corrected = first(runbooks["original"]), first(runbooks["corrected"])
    return {
        "stale_rank": stale,
        "corrected_rank": corrected,
        "depth": depth,
        "stale_closer": stale is not None and (corrected is None or stale < corrected),
    }


def aggregate_keyword_coverage(scenario: Scenario, k: int = 8) -> float | None:
    """Diagnostic only: share of the case logs the aggregate needs that are in the control's
    first ``k`` matches for the aggregate question. ``None`` without an aggregate."""
    aggregate = scenario.hidden_world.get("aggregate")
    if not aggregate:
        return None
    needed = set(aggregate["contributing_event_ids"])
    top = {row["event_id"] for row in control_ranks(scenario, "aggregate", depth=k, retrieval_k=k)[:k]}
    return len(needed & top) / len(needed) if needed else None


def validate_apply_world(scenario: Scenario) -> dict[str, Any]:
    """One row in ``validate_cognitive_v2_scenarios``'s shape for an apply world."""
    hidden = scenario.hidden_world
    if hidden.get("recursive_variant") != "apply":
        raise ValueError(f"{scenario.public.scenario_id} is not a recursive apply world")
    if "subject_references" in hidden:
        raise ValueError("disjoint subject references are not supported by the transcript oracle")
    evaluation = evaluate_outcome_v2(oracle_trial(scenario), scenario)
    stated = evaluation["checks"]["stated"]
    statements = single_session_statements(scenario)
    trap = stale_trap_ranks(scenario)
    leakage = validate_scenario_leakage(scenario)
    passed = (
        evaluation["metrics"]["answer_accuracy"] == 1.0
        and all(ok for fields in stated.values() for ok in fields.values())
        and _single_session_holds(statements)
        and trap["stale_closer"]
        and leakage["passed"]
    )
    return {
        "scenario_id": scenario.public.scenario_id,
        "family": scenario.public.family,
        "world_variant": "apply",
        "subject_alias": bool(hidden.get("subject_alias")),
        "oracle": NOT_A_MODEL_CEILING,
        "metrics": evaluation["metrics"],
        "stated_checks": stated,
        "single_session_statements": statements,
        "stale_trap": trap,
        "aggregate_keyword_coverage": aggregate_keyword_coverage(scenario),
        "leakage": leakage,
        "passed": passed,
    }


def transcript_oracle_report(
    scenarios: list[Scenario], *, with_alias: bool = False
) -> dict[str, Any]:
    """``validate_apply_world`` over each apply world, and over its nickname version when
    ``with_alias``. Worlds of other kinds are listed as skipped."""
    rows: list[dict[str, Any]] = []
    skipped: list[str] = []
    for scenario in scenarios:
        if scenario.hidden_world.get("recursive_variant") != "apply":
            skipped.append(scenario.public.scenario_id)
            continue
        rows.append(validate_apply_world(scenario))
        if with_alias:
            rows.append(validate_apply_world(add_subject_alias(scenario)))
    return {
        "kind": "transcript-oracle",
        "oracle": NOT_A_MODEL_CEILING,
        "with_alias": with_alias,
        "worlds": rows,
        "skipped": skipped,
        "passed": bool(rows) and all(row["passed"] for row in rows),
    }


def cmd_check_transcript_oracle(args: argparse.Namespace) -> int:
    result = transcript_oracle_report(
        load_jsonl(Path(args.scenarios)), with_alias=bool(args.with_alias)
    )
    if args.output:
        output = Path(args.output)
        output.parent.mkdir(parents=True, exist_ok=True)
        output.write_text(json.dumps(result, indent=2, sort_keys=True) + "\n")
    print(
        json.dumps(
            {
                "worlds": len(result["worlds"]),
                "skipped": len(result["skipped"]),
                "failed": [row["scenario_id"] for row in result["worlds"] if not row["passed"]],
                "passed": result["passed"],
                "oracle": result["oracle"],
            },
            indent=2,
            sort_keys=True,
        )
    )
    return 0 if result["passed"] else 1


def add_parser(sub: Any) -> None:
    """Register ``check-transcript-oracle``."""
    parser = sub.add_parser(
        "check-transcript-oracle",
        help="offline checks of recursive apply worlds: a template-reading oracle answers "
        "every field from the public transcript, no session states an answer alone, and the "
        "stale-conclusion trap holds on bm25-content",
    )
    parser.add_argument("--scenarios", required=True)
    parser.add_argument("--with-alias", action="store_true")
    parser.add_argument("--output")
    parser.set_defaults(func=cmd_check_transcript_oracle)
