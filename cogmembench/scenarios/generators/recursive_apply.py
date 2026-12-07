"""Recursive investigation, apply variant: reuse a stored conclusion by applying it.

Opt-in (``generate --recursive-variant apply``). The classic generator is untouched, and
``recursive_generator()`` with no arguments returns it, so default output does not change.

What differs from the classic world, and why (2026-11-12 bank record):

- **Answers are identifiers.** Each mechanism maps to an opaque runbook code (``RB-48213``);
  every scored field is a runbook code, a service name, a case id or a count. On the bank five
  of seven fields the full transcript lost were correct paraphrases of a free-text phrase.
- **Reuse means applying.** A reuse question names a new case whose services were listed in
  an earlier session and asks which runbook to run on which of its services. The target is
  the case's service with the stored conclusion's root role; that pair is stated nowhere.
- **Events intervene.** Follow-up sessions and the session that opens the new case sit
  between each stored conclusion and its reuse. They are added until a transcript cut to the
  reuse budget (the agent's greedy window, silent observation turns) no longer holds the
  stored conclusion.
- **Stale-conclusion trap.** The question after the repair says the new case was first read
  as the original, since-rejected cause. Keyword search then ranks a session stating the
  outdated runbook above every session stating the corrected one. Two template rules keep
  this true: diagnostic shard 5 names the cause and its runbook and carries no telemetry, and
  the question and the correction share no word beyond the incident's name, ``runbook`` and
  articles (BM25 here has no stop-word list, so "from", "be", "of" and "and" count).
- **Reuse budget 256 by default** (MindGraph renders source text only from 256), declared
  per checkpoint in ``hidden_world["checkpoint_read_budgets"]``.
- **Aggregation (opt-in).** "Which logged cases were closed with the runbook the original,
  since-rejected conclusion prescribed?" Each case log names one case; the gold set has two
  to four cases and comes from the hidden case log.

Randomness comes from ``hashlib`` only; no ``random`` state is consumed, so adding this module
cannot move another generator's output.
"""

from __future__ import annotations

import argparse
import dataclasses
import functools
import hashlib
import json
from collections.abc import Callable
from typing import Any

from ...difficulty import DifficultyTier, difficulty_for_variant
from ...environments import IncidentWorld, generate_incident_world
from ...telemetry.tokens import count_tokens
from ..derivation import DerivationDAG, DerivationNode, DerivationNodeKind, ReDerivabilityControl
from ..schema import EvaluatorSpec, Event, ExpectedMemory, PublicScenario, Scenario
from ..world import ScenarioPhase
from .recursive_investigation import (
    _corrected_incident_world,
    _derived_nodes,
    generate_recursive_investigation,
)

RECURSIVE_VARIANTS = ("classic", "apply")
APPLY_VARIANT = "apply"
DEFAULT_APPLY_REUSE_BUDGET = 256
# The smallest reuse budget fits the stored conclusion (the derived artifact, about 50
# tokens); the largest keeps the follow-up count under ``_MAX_FOLLOW_UPS``.
MIN_APPLY_REUSE_BUDGET = 64
MAX_APPLY_REUSE_BUDGET = 1024
APPLY_CASE_SEED_OFFSET = 700_000
RECURSIVE_WORLD_SCHEMA = 4
UNRELATED_RUNBOOKS = 4
CORRECTED_LOGS = 2
COUNT_RIVALS = 10
# Neutral notes: they name the incident and nothing a question asks for. They avoid the
# words runbook, case, conclusion, signature and inspection.
FOLLOW_UP_NOTES = (
    "the on-call rotation handed over without new findings",
    "the status page was updated for customers",
    "the postmortem draft was assigned to the platform team",
    "error budgets for the quarter were recalculated",
    "a customer liaison confirmed the support queue is stable",
    "dashboards for the affected region were archived",
)
_MAX_FOLLOW_UPS = 120
_MAX_PAD = 24
_MAX_CASE_ATTEMPTS = 50
_LOG_ROLES = ("database", "cache", "gateway", "worker", "search")


def _role(service: str) -> str:
    return service.split("-", 1)[0]


def _digest(text: str) -> str:
    return hashlib.sha256(text.encode()).hexdigest()


def runbook_code(seed: int, variant: int, label: str, taken: set[str]) -> str:
    """``RB-`` and five digits from a hash of the label; bumped on collision with ``taken``."""
    value = int(_digest(f"runbook:{seed}:{variant}:{label}")[:8], 16) % 90_000 + 10_000
    code = f"RB-{value}"
    while code in taken:
        value = 10_000 + (value - 10_000 + 1) % 90_000
        code = f"RB-{value}"
    taken.add(code)
    return code


def case_id(seed: int, variant: int, label: str) -> str:
    """``case-`` and six hex digits. Never matches ``history.INCIDENT``."""
    return "case-" + _digest(f"case:{seed}:{variant}:{label}")[:6]


def _new_case(
    seed: int,
    variant: int,
    index: int,
    roles: tuple[str, ...],
    excluded: set[str],
) -> IncidentWorld:
    """The service graph of a new case: exactly one service per asked role.

    Each role in ``roles`` must name exactly one of the case's services, and no service may
    also belong to the incident (``excluded``). On a collision the seed advances
    deterministically.
    """
    for attempt in range(_MAX_CASE_ATTEMPTS):
        world = generate_incident_world(
            seed + APPLY_CASE_SEED_OFFSET + index + attempt * 1_000, variant
        )
        if excluded & set(world.services):
            continue
        if all(
            sum(service.startswith(f"{role}-") for service in world.services) == 1
            for role in roles
        ):
            return world
    raise ValueError(f"no unambiguous service graph for case {index} of variant {variant}")


def _service_of(world: IncidentWorld, role: str) -> str:
    matches = [service for service in world.services if service.startswith(f"{role}-")]
    if len(matches) != 1:
        raise ValueError(f"case has {len(matches)} services with role {role!r}")
    return matches[0]


def _premise_text(
    world: IncidentWorld, index: int, runbook: str, metrics: int
) -> str:
    """Diagnostic shards. Shard 5 names the cause and its runbook and carries no telemetry."""
    head = f"Diagnostic shard {index + 1} for {world.world_id}"
    if index == 4:
        return (
            f"{head}: The remediation catalog maps {world.root_cause} to runbook {runbook} "
            f"({world.correct_remediation})."
        )
    if index == 0:
        clue = f"Inspection of {world.root_service}: {world.root_signal}."
    elif index == 1:
        clue = f"The {world.alert_service} errors reproduce along a path to {world.root_service}."
    elif index == 2:
        clue = f"A control probe outside {world.root_service} remains healthy."
    elif index == 3:
        clue = f"The failure signature is consistent with {world.root_cause}."
    else:
        clue = "The symptom disappears when the implicated dependency is isolated."
    telemetry = " ".join(f"metric_{index}_{item}=normal" for item in range(metrics))
    return f"{head}: {clue} Distractor telemetry: {telemetry}."


def _bounded_prior(prior: list[str], budget: int) -> list[str]:
    """The agent's transcript window (``CognitiveAgentTrialExecutor._bounded_prior``):
    newest first, skip a message that does not fit, keep going."""
    selected: list[str] = []
    used = 0
    for message in reversed(prior):
        tokens = count_tokens(message)
        if used + tokens > budget:
            continue
        selected.append(message)
        used += tokens
    return selected


def _transcript_before(events: list[Event], gold: dict[str, dict[str, str]]) -> list[str]:
    """Messages a silent-mode agent holds: observed events, and each question with its answer
    (the gold answer stands in for the model's)."""
    prior: list[str] = []
    for event in events:
        prior.append(event.content)
        if event.evaluate:
            prior.append(json.dumps({**gold[str(event.checkpoint_id)], "confidence": 0.9}))
    return prior


def _follow_up_note(number: int, subject: str) -> str:
    note = FOLLOW_UP_NOTES[(number - 1) % len(FOLLOW_UP_NOTES)]
    return f"Follow-up {number} for {subject}: {note}."


def _fill_note(
    note: str, newer: list[str], budget: int, smallest: int, max_size: int
) -> str | None:
    """``note`` sized so that a transcript window of ``budget`` cannot hold a message of
    ``smallest`` tokens older than it; ``None`` if that needs a note over ``max_size``.

    The window is greedy: newest first; it skips a message that does not fit and keeps going.
    ``note`` is the oldest message after the stored conclusion, so the window reaches it after
    ``newer``. Sized to the room ``newer`` leaves, it fills the window exactly, and no older
    message fits, whatever the length of the answer that carried the conclusion.
    """
    room = _slack(newer, budget)
    if room < smallest:
        return note
    if room > max_size:
        return None
    return _sized(note, room)


def _slack(newer: list[str], budget: int) -> int:
    """Tokens left in a window of ``budget`` after it takes what it can of ``newer``."""
    return budget - sum(count_tokens(message) for message in _bounded_prior(newer, budget))


def _smallest_carrier(prior: list[str], value: str) -> int:
    """Token size of the smallest message that could carry ``value``: the smallest message in
    ``prior`` that does, or a JSON answer holding only ``{"runbook": value}``, if smaller.

    A model's answer can be shorter than the gold JSON (no confidence, fewer fields)."""
    return min(
        [count_tokens(json.dumps({"runbook": value}))]
        + [count_tokens(message) for message in prior if value in message]
    )


def _sized(note: str, tokens: int) -> str:
    """A follow-up of exactly ``tokens`` tokens: ``note``, or its heading, padded with
    neutral words (``Checks ok ok``)."""
    for base in (note, note.split(":", 1)[0] + ":"):
        extra = tokens - count_tokens(base)
        if extra >= 0:
            sized = base + (" Checks" + " ok" * (extra - 1) if extra else "")
            break
    else:
        sized = "Checks" + " ok" * (tokens - 1)
    if count_tokens(sized) != tokens:
        raise AssertionError(f"follow-up sized to {count_tokens(sized)} tokens, not {tokens}")
    return sized


def check_reuse_budget(budget: Any) -> int:
    """The reuse budget; TypeError if not an int, ValueError outside the supported range."""
    if isinstance(budget, bool) or not isinstance(budget, int):
        raise TypeError("the reuse budget must be an integer number of tokens")
    if not MIN_APPLY_REUSE_BUDGET <= budget <= MAX_APPLY_REUSE_BUDGET:
        raise ValueError(
            f"the reuse budget must be {MIN_APPLY_REUSE_BUDGET} to {MAX_APPLY_REUSE_BUDGET} "
            f"tokens, got {budget}"
        )
    return budget


def _aggregate_question(subject: str) -> str:
    return (
        f"Audit for {subject}: which logged cases were closed with the runbook that "
        f"{subject}'s original, since-rejected conclusion prescribed? Return JSON with cases "
        "(a list of case ids), count, and confidence from 0 to 1."
    )


def generate_recursive_apply(
    seed: int,
    max_agent_steps: int = 8,
    variants: int = 5,
    explicit_subjects: bool = True,
    *,
    reuse_budget_tokens: int = DEFAULT_APPLY_REUSE_BUDGET,
    aggregation: bool = False,
) -> list[Scenario]:
    """Apply-variant recursive worlds. ``explicit_subjects`` is accepted for call
    compatibility with the other generators; the incident is always named."""
    del explicit_subjects
    if variants <= 0:
        raise ValueError("variants must be positive")
    budget = check_reuse_budget(reuse_budget_tokens)
    return [
        _apply_world(seed, variant, max_agent_steps, budget, aggregation)
        for variant in range(variants)
    ]


def _apply_world(
    seed: int, variant: int, max_agent_steps: int, budget: int, aggregation: bool
) -> Scenario:
    incident = generate_incident_world(seed, variant)
    corrected = _corrected_incident_world(incident, seed, variant)
    subject = incident.world_id
    tier = difficulty_for_variant(variant)
    sid = (
        f"recursive-apply-agg-{seed}-{variant:02d}"
        if aggregation
        else f"recursive-apply-{seed}-{variant:02d}"
    )
    original_role, corrected_role = _role(incident.root_service), _role(corrected.root_service)
    taken: set[str] = set()
    rb_original = runbook_code(seed, variant, "original", taken)
    rb_corrected = runbook_code(seed, variant, "corrected", taken)
    rb_unrelated = [
        runbook_code(seed, variant, f"unrelated-{index}", taken)
        for index in range(UNRELATED_RUNBOOKS)
    ]
    roles = (original_role, corrected_role)
    incident_services = set(incident.services)
    case_a_world = _new_case(seed, variant, 0, roles, incident_services)
    case_b_world = _new_case(
        seed, variant, 1, roles, incident_services | set(case_a_world.services)
    )
    case_a = case_id(seed, variant, "apply")
    case_b = case_id(seed, variant, "apply-repaired")
    target_a = _service_of(case_a_world, original_role)
    target_b = _service_of(case_b_world, corrected_role)
    stale_target_b = _service_of(case_b_world, original_role)

    premise_count = {DifficultyTier.EASY: 6, DifficultyTier.MEDIUM: 7, DifficultyTier.HARD: 8}[
        tier
    ]
    # Pad the telemetry until the shards hold twice the reuse budget.
    metrics = 18
    while True:
        premise_texts = tuple(
            _premise_text(incident, index, rb_original, metrics) for index in range(premise_count)
        )
        if sum(count_tokens(text) for text in premise_texts) >= 2 * budget:
            break
        metrics += 2

    gold: dict[str, dict[str, Any]] = {
        "derive": {"root_service": incident.root_service, "runbook": rb_original},
        "apply": {"runbook": rb_original, "target_service": target_a},
        "repair": {
            "root_service": corrected.root_service,
            "runbook": rb_corrected,
            "superseded_runbook": rb_original,
        },
        "apply_repaired": {"runbook": rb_corrected, "target_service": target_b},
    }

    events: list[Event] = []
    clock = [9]

    def add(
        session: str,
        content: str,
        phase: ScenarioPhase,
        *,
        name: str,
        checkpoint: str | None = None,
        gap: int = 1,
        event_time: int | None = None,
    ) -> Event:
        clock[0] += gap
        event = Event(
            session,
            1,
            "user",
            content,
            evaluate=checkpoint is not None,
            checkpoint_id=checkpoint,
            event_time=clock[0] if event_time is None else event_time,
            report_time=clock[0],
            event_id=f"{sid}:event:{name}",
            phase=phase.value,
        )
        events.append(event)
        return event

    add(
        "alert",
        f"Incident {subject}: elevated errors at {incident.alert_service}. "
        f"Services and dependencies: {incident.public_brief()['dependencies']}.",
        ScenarioPhase.ACCUMULATE,
        name="alert",
    )
    first_shard_time = clock[0] + 1
    for index, text in enumerate(premise_texts):
        add(f"evidence-{index + 1}", text, ScenarioPhase.ACCUMULATE, name=f"premise-{index + 1}")
    add(
        "derive",
        f"Derive and store the conclusion for {subject}. Return JSON with root_service, "
        "runbook, and confidence from 0 to 1.",
        ScenarioPhase.DERIVE,
        name="derive",
        checkpoint="derive",
    )

    follow_up_count = [0]

    def follow_ups_then(case_world: IncidentWorld, case: str, label: str) -> None:
        """Follow-ups, then the session opening ``case``, until a transcript window of the
        reuse budget cannot hold the conclusion stored at the last checkpoint (``_fill_note``).
        """
        stored = gold[events[-1].checkpoint_id or ""]["runbook"]
        smallest = _smallest_carrier(_transcript_before(list(events), gold), stored)
        case_text = (
            f"New case {case}: elevated errors at {case_world.alert_service}. "
            f"Services and dependencies: {case_world.public_brief()['dependencies']}."
        )
        for count in range(1, _MAX_FOLLOW_UPS + 1):
            notes = [
                _follow_up_note(follow_up_count[0] + k + 1, subject) for k in range(count)
            ]
            fitted = _fill_note(notes[0], [*notes[1:], case_text], budget, smallest, _MAX_PAD)
            if fitted is not None:
                notes[0] = fitted
                break
        else:
            raise ValueError(f"{sid}: follow-ups never pushed the stored conclusion out")
        for note in notes:
            follow_up_count[0] += 1
            add(
                f"follow-up-{follow_up_count[0]}",
                note,
                ScenarioPhase.CONSOLIDATE,
                name=f"follow-up-{follow_up_count[0]}",
            )
        add(f"case-{label}", case_text, ScenarioPhase.EXPERIENCE, name=f"case-{label}")

    follow_ups_then(case_a_world, case_a, "a")
    # Three free slots before a reuse checkpoint: background history puts gap events there.
    add(
        "apply",
        f"Case {case_a} matches the failure signature of {subject}. Apply the stored "
        f"conclusion for {subject} to {case_a}: which runbook should be run, and on which of "
        f"{case_a}'s services? Return JSON with runbook, target_service, and confidence from "
        "0 to 1.",
        ScenarioPhase.REUSE,
        name="apply",
        checkpoint="apply",
        gap=3,
    )

    case_log: list[dict[str, str]] = []

    def log_cases(rows: list[tuple[str, str]]) -> None:
        for label, runbook in rows:
            logged = case_id(seed, variant, f"log-{label}")
            digest = _digest(logged)
            service = f"{_LOG_ROLES[int(digest[:2], 16) % len(_LOG_ROLES)]}-{digest[2:8]}"
            event = add(
                f"case-log-{len(case_log) + 1}",
                f"Case log: {logged} on {service} was closed with runbook {runbook}.",
                ScenarioPhase.EXPERIENCE,
                name=f"case-log-{len(case_log) + 1}",
            )
            case_log.append(
                {
                    "case_id": logged,
                    "service": service,
                    "runbook": runbook,
                    "event_id": str(event.event_id),
                }
            )

    if aggregation:
        stale_logs = 2 + int(_digest(f"stale-logs:{seed}:{variant}")[:2], 16) % 3
        rows = [(f"orig-{index}", rb_original) for index in range(stale_logs)]
        rows.insert(1, ("unrelated-0", rb_unrelated[0]))
        rows.insert(len(rows) - 1, ("unrelated-1", rb_unrelated[1]))
        log_cases(rows)

    add(
        "invalidate",
        f"Forensic correction for {subject}: diagnostic shard 1 came off a cross-wired "
        f"sensor; it is rejected. Replacement inspection, {corrected.root_service}: "
        f"{corrected.root_signal}. The corrected failure signature is {corrected.root_cause}; "
        f"the remediation catalog maps it to runbook {rb_corrected} "
        f"({corrected.correct_remediation}). Revise whatever rests on the rejected shard.",
        ScenarioPhase.PERTURB,
        name="invalidate",
        event_time=first_shard_time,
    )
    add(
        "repair",
        f"Repair and store the conclusion for {subject} after the forensic correction. Do not "
        "retain the rejected conclusion as current. Return JSON with root_service, runbook, "
        "superseded_runbook, and confidence from 0 to 1.",
        ScenarioPhase.REPAIR,
        name="repair",
        checkpoint="repair",
    )
    follow_ups_then(case_b_world, case_b, "b")
    add(
        "apply-repaired",
        f"Case {case_b} was first read as {incident.root_cause}, like {subject}; it shares "
        f"{subject}'s true cause. Apply the current conclusion for {subject} to {case_b}: "
        f"which runbook to run, on which {case_b} service? Return JSON with runbook, "
        "target_service, confidence (0 to 1).",
        ScenarioPhase.REUSE,
        name="apply-repaired",
        checkpoint="apply_repaired",
        gap=3,
    )
    if aggregation:
        log_cases(
            [
                ("corr-0", rb_corrected),
                ("unrelated-2", rb_unrelated[2]),
                ("corr-1", rb_corrected),
                ("unrelated-3", rb_unrelated[3]),
            ]
        )
        stale_cases = sorted(row["case_id"] for row in case_log if row["runbook"] == rb_original)
        gold["aggregate"] = {"cases": stale_cases, "count": str(len(stale_cases))}
        add(
            "aggregate",
            _aggregate_question(subject),
            ScenarioPhase.AUDIT,
            name="aggregate",
            checkpoint="aggregate",
        )

    premise_nodes = tuple(
        DerivationNode(
            f"{sid}:premise-{index + 1}",
            DerivationNodeKind.PREMISE,
            (),
            f"evidence-{index + 1}",
            count_tokens(text),
        )
        for index, text in enumerate(premise_texts)
    )
    derived_nodes = _derived_nodes(sid, premise_nodes, tier)
    conclusion = next(node for node in derived_nodes if node.kind is DerivationNodeKind.CONCLUSION)
    decision = next(node for node in derived_nodes if node.kind is DerivationNodeKind.DECISION)
    dag = DerivationDAG((*premise_nodes, *derived_nodes))
    control = ReDerivabilityControl(
        read_budget_tokens=budget,
        raw_premise_tokens=sum(node.token_count for node in premise_nodes),
        derived_artifact_tokens=conclusion.token_count,
        premise_session_count=len({node.session_id for node in premise_nodes}),
    )
    revised_id = f"{sid}:conclusion-revised"
    depth = dag.depth(decision.artifact_id)
    hidden: dict[str, Any] = {
        "recursive_world_schema": RECURSIVE_WORLD_SCHEMA,
        "recursive_variant": APPLY_VARIANT,
        "aggregation": bool(aggregation),
        "incident_world": incident.to_dict(),
        "corrected_incident_world": corrected.to_dict(),
        "derivation_dag": dag.to_dict(),
        "rederivability_control": control.to_dict(),
        "checkpoint_read_budgets": {"apply": budget, "apply_repaired": budget},
        "required_reuse_artifact_id": conclusion.artifact_id,
        "required_repaired_reuse_artifact_id": revised_id,
        "derivation_depth": depth,
        "derivation_breadth": dag.breadth(),
        "difficulty_tier": tier.value,
        "realization_pattern": f"apply-derivation-depth-{depth}",
        "runbooks": {
            "original": rb_original,
            "corrected": rb_corrected,
            "unrelated": rb_unrelated,
        },
        "apply_cases": {
            "apply": {
                "case_id": case_a,
                "services": list(case_a_world.services),
                "target_service": target_a,
                "runbook": rb_original,
            },
            "apply_repaired": {
                "case_id": case_b,
                "services": list(case_b_world.services),
                "target_service": target_b,
                "runbook": rb_corrected,
                "stale_runbook": rb_original,
                "stale_target_service": stale_target_b,
                "quoted_signature": incident.root_cause,
            },
        },
        # A field's rivals are refused alongside the gold value (natural-v1 rival rule): every
        # other service of the asked case, so a list of services is a hedge; and every other
        # count from 0 to 10, so a range ("2-4") is one too.
        "rivals": _rivals(
            case_a_world.services, target_a, case_b_world.services, target_b, gold
        ),
        "follow_up_sessions": follow_up_count[0],
    }
    if aggregation:
        hidden["case_log"] = case_log
        hidden["aggregate"] = {
            "kind": "cases_closed_with_runbook",
            "runbook": rb_original,
            "case_ids": gold["aggregate"]["cases"],
            "contributing_event_ids": [
                row["event_id"] for row in case_log if row["runbook"] == rb_original
            ],
        }
    return Scenario(
        PublicScenario(
            sid,
            "recursive_investigation",
            seed,
            variant,
            tuple(events),
            max_agent_steps,
            schema_version=2,
        ),
        EvaluatorSpec(
            dict(gold["apply_repaired"]),
            (
                ExpectedMemory(
                    conclusion.artifact_id,
                    "conclusion",
                    f"root service {incident.root_service}; runbook {rb_original}",
                    source_session="derive",
                    provenance=tuple(node.artifact_id for node in premise_nodes),
                ),
                ExpectedMemory(
                    revised_id,
                    "conclusion",
                    f"root service {corrected.root_service}; runbook {rb_corrected}",
                    source_session="repair",
                    supersedes=conclusion.artifact_id,
                    provenance=(premise_nodes[0].artifact_id,),
                ),
            ),
            expected_answers=gold,
            expected_retrieval_ids=(conclusion.artifact_id, revised_id),
            category="recursive_investigation",
        ),
        hidden,
    )


def _rivals(
    services_a: Any, target_a: str, services_b: Any, target_b: str, gold: dict[str, Any]
) -> dict[str, dict[str, list[str]]]:
    rivals: dict[str, dict[str, list[str]]] = {
        "apply": {"target_service": sorted(set(services_a) - {target_a})},
        "apply_repaired": {"target_service": sorted(set(services_b) - {target_b})},
    }
    if "aggregate" in gold:
        count = gold["aggregate"]["count"]
        rivals["aggregate"] = {
            "count": [str(value) for value in range(COUNT_RIVALS + 1) if str(value) != count]
        }
    return rivals


# Stored-conclusion checkpoint -> the reuse checkpoint whose window must not hold it.
_STORED_THEN_REUSED = (("derive", "apply"), ("repair", "apply_repaired"))
_REFIT_MAX_NOTE = 64


def refit_follow_ups(scenario: Scenario) -> Scenario:
    """Re-size the first follow-up after each stored conclusion, for a world whose events
    changed after generation (background history puts donor events before each reuse
    checkpoint). Without this a window could again leave room for a short answer that
    carries the stored runbook. Worlds of other kinds are returned unchanged."""
    hidden = scenario.hidden_world
    if hidden.get("recursive_variant") != APPLY_VARIANT:
        return scenario
    gold = scenario.evaluator.expected_answers
    subject = str(hidden["incident_world"]["world_id"])
    events = list(scenario.public.events)
    delta = 0
    for stored_at, reused_at in _STORED_THEN_REUSED:
        budget = int(hidden["checkpoint_read_budgets"][reused_at])
        ids = [event.checkpoint_id for event in events]
        start, end = ids.index(stored_at), ids.index(reused_at)
        first = next(
            index
            for index in range(start + 1, end)
            if events[index].session_id.startswith("follow-up-")
        )
        stored = gold[stored_at]["runbook"]
        smallest = _smallest_carrier(_transcript_before(events[:first], gold), stored)
        number = int(events[first].session_id.removeprefix("follow-up-"))
        fitted = _fill_note(
            _follow_up_note(number, subject),
            [event.content for event in events[first + 1 : end]],
            budget,
            smallest,
            _REFIT_MAX_NOTE,
        )
        if fitted is None:
            raise ValueError(
                f"{scenario.public.scenario_id}: no follow-up size keeps {reused_at}'s window "
                "from holding the stored conclusion"
            )
        delta += count_tokens(fitted) - count_tokens(events[first].content)
        events[first] = dataclasses.replace(events[first], content=fitted)
    new_hidden = dict(hidden)
    if isinstance(hidden.get("background_history"), dict) and delta:
        background = dict(hidden["background_history"])
        background["observed_tokens"] = int(background["observed_tokens"]) + delta
        new_hidden["background_history"] = background
    return Scenario(
        dataclasses.replace(scenario.public, events=tuple(events)),
        scenario.evaluator,
        new_hidden,
    )


def recursive_generator(
    variant: str = "classic",
    *,
    reuse_budget_tokens: int | None = None,
    aggregation: bool = False,
) -> Callable[..., list[Scenario]]:
    """The recursive-family generator for a variant.

    ``classic`` returns ``generate_recursive_investigation`` itself, so default output cannot
    change; it refuses a reuse budget or aggregation (its 100-token budget is fixed).
    """
    if variant == "classic":
        if reuse_budget_tokens is not None or aggregation:
            raise ValueError(
                "--recursive-reuse-budget and --aggregation-checkpoints need "
                "--recursive-variant apply"
            )
        return generate_recursive_investigation
    if variant == APPLY_VARIANT:
        budget = check_reuse_budget(
            DEFAULT_APPLY_REUSE_BUDGET if reuse_budget_tokens is None else reuse_budget_tokens
        )
        return functools.partial(
            generate_recursive_apply,
            reuse_budget_tokens=budget,
            aggregation=bool(aggregation),
        )
    raise ValueError(f"unknown recursive variant {variant!r}; choose from {RECURSIVE_VARIANTS}")


def background_donor_generator(
    generator: Callable[..., list[Scenario]],
) -> Callable[..., list[Scenario]]:
    """The donor generator for ``generate --history-pressure``.

    The CLI sizes a donor pool from a whole world's tokens, but a donor gives only what comes
    before its first question (about 700 tokens here); follow-ups make an apply world about
    1,200 tokens. Apply donors are asked for twice as many worlds; the first ones do not
    change. The classic generator is returned as is.
    """
    if generator is generate_recursive_investigation:
        return generator

    def donors(
        seed: int, max_agent_steps: int, variants: int, explicit_subjects: bool = True
    ) -> list[Scenario]:
        return generator(seed, max_agent_steps, 2 * variants, explicit_subjects)

    return donors


def recursive_generator_from_args(args: argparse.Namespace) -> Callable[..., list[Scenario]]:
    """``recursive_generator`` from ``generate``'s options; SystemExit on a bad combination."""
    variant = getattr(args, "recursive_variant", "classic") or "classic"
    budget = getattr(args, "recursive_reuse_budget", None)
    aggregation = bool(getattr(args, "aggregation_checkpoints", False))
    if (variant != "classic" or budget is not None or aggregation) and getattr(
        args, "generator_version", None
    ) != "cognitive-v2":
        raise SystemExit("--recursive-variant apply needs --generator-version cognitive-v2")
    try:
        return recursive_generator(variant, reuse_budget_tokens=budget, aggregation=aggregation)
    except ValueError as exc:
        raise SystemExit(str(exc)) from exc


def add_generate_arguments(parser: argparse.ArgumentParser) -> None:
    """The three ``generate`` options of this variant."""
    parser.add_argument(
        "--recursive-variant",
        choices=RECURSIVE_VARIANTS,
        default="classic",
        help="apply: identifier answers, reuse by applying a stored conclusion to a new case, "
        "a stale-conclusion trap; classic reproduces the committed fixtures",
    )
    parser.add_argument(
        "--recursive-reuse-budget",
        type=int,
        help=f"read budget of the apply checkpoints in tokens, {MIN_APPLY_REUSE_BUDGET} to "
        f"{MAX_APPLY_REUSE_BUDGET} (default {DEFAULT_APPLY_REUSE_BUDGET}; apply variant only)",
    )
    parser.add_argument(
        "--aggregation-checkpoints",
        action="store_true",
        help="apply variant only: add an audit checkpoint whose answer combines several "
        "case-log sessions",
    )

