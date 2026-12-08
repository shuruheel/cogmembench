"""Efficiency tier: K worlds that share one long history, so one ingestion serves many reads.

A history group is K member worlds of one family. Every member's world opens with the same
history H, byte for byte, and then asks that member's own checkpoints. H interleaves the
members' observed events with filler from other worlds of the family:
``[M1][F1][M2][F2]...[MK][FK][tail]``. Mj is member j's observed events moved later on the
clock (ids kept, sessions prefixed ``mNN-``); Fj and the tail are donor events, identity-
disjoint from every member, with ids ``{group_id}:background:NNNN``. The tail holds at least
``ratio_budget`` tokens, so no swept recency window reaches a member, and H holds at least
``ratio x ratio_budget`` observed tokens.

The evaluator does not change: each world keeps one subject, its own ledger and its own gold.
Its checkpoints move to after H, keeping their distance from its own last event, and a probe
that asks about the present moves with them (``history.move_present_probes``).

Refused: identifier references (keyword search finds every member's facts by name),
recursive investigation (interleaved checkpoints and a fixed 100-token reuse budget),
lexical traps and multi-turn sessions (not built here).
"""

from __future__ import annotations

import hashlib
import json
import math
from collections.abc import Callable, Iterable, Sequence
from dataclasses import replace
from typing import Any

from ..telemetry.tokens import count_words
from .generators.bitemporal import generate_bitemporal_belief_revision
from .generators.decision_lineage import generate_decision_lineage
from .history import (
    _before_first_checkpoint,
    _identity_terms,
    _ledger_times,
    add_subject_alias,
    move_present_probes,
    observed_tokens,
    shift_checkpoints,
    subject_of,
)
from .schema import Event, PublicScenario, Scenario
from .transforms import (
    REFERENCE_STYLES,
    add_disjoint_references,
    background_donors,
    shift_clock,
    text_tokens,
)

EFFICIENCY_GENERATORS: dict[str, Callable[..., list[Scenario]]] = {
    "decision_lineage": generate_decision_lineage,
    "bitemporal_belief_revision": generate_bitemporal_belief_revision,
}
REFUSED_FAMILIES = {
    "recursive_investigation": (
        "its checkpoints interleave with later evidence, and its reuse checkpoints read under "
        "a fixed 100-token budget that ignores the run budget"
    ),
}
REFUSED_REFERENCES = {
    "identifier": "every question names its subject, so keyword search scores 1.00 at every budget",
}
EFFICIENCY_REFERENCES = ("alias", "disjoint")
DEFAULT_RATIO = 20
DEFAULT_RATIO_BUDGET = 2400
DEFAULT_GROUP_SIZE = 12
MAX_GROUP_SIZE = 24  # one alias first word per member
# Read budgets the windows are checked at: ratio_budget divided by each, 300 to 2,400 tokens
# at the default ratio budget.
SWEEP_DIVISORS = (8, 4, 2, 1)
MEMBER_POOL_FACTOR = 3
# Filler events added past the target when a window still reaches a member (see compose).
MAX_TAIL_TOP_UP = 200
FILLER_SEED_OFFSET = 1_000_003  # the donor offset ``generate --history-pressure`` uses
MEMBER_SESSION = "m{index:02d}-{session}"
FILLER_SESSION = "bg{index:03d}-{session}"


def sweep_budgets(ratio_budget: int) -> list[int]:
    """The read budgets a group is checked at: 300, 600, 1,200 and 2,400 for 2,400."""
    return sorted({max(1, ratio_budget // divisor) for divisor in SWEEP_DIVISORS})


def identity_of(scenario: Scenario) -> set[str]:
    """The names that make a world's facts its own: its subject and its entities."""
    return _identity_terms(scenario) | {subject_of(scenario)}


def identity_tokens(scenario: Scenario) -> set[str]:
    return {token for term in identity_of(scenario) for token in text_tokens(term)}


def name_tokens(scenario: Scenario) -> set[str]:
    """Tokens of the nickname and handles a world's questions and sessions use."""
    hidden = scenario.hidden_world
    names: list[str] = []
    references = hidden.get("subject_references")
    if isinstance(references, dict):
        names.append(str(references["question_alias"]))
        names.extend(
            str(item["text"])
            for item in references["references"].values()
            if item["style"] != "pronoun"
        )
    alias = hidden.get("subject_alias")
    if isinstance(alias, dict):
        names.append(str(alias["alias"]))
    return {token for name in names for token in text_tokens(name)} - {"the"}


def history_sha256(events: Iterable[Event]) -> str:
    payload = json.dumps([event.to_dict(2) for event in events], sort_keys=True)
    return hashlib.sha256(payload.encode()).hexdigest()


def _check_member(member: Scenario) -> tuple[int, int]:
    """First checkpoint and last observed time; raises when the world cannot join a group."""
    public = member.public
    if public.schema_version != 2:
        raise ValueError(f"{public.scenario_id}: efficiency groups need scenario schema v2")
    if public.family not in EFFICIENCY_GENERATORS:
        reason = REFUSED_FAMILIES.get(public.family, "no efficiency layout is defined for it")
        raise ValueError(f"family {public.family} is refused: {reason}")
    hidden = member.hidden_world
    for key in ("background_history", "lexical_trap", "session_turns", "efficiency_history"):
        if key in hidden:
            raise ValueError(f"{public.scenario_id}: a member cannot carry {key}")
    if not (hidden.get("subject_alias") or hidden.get("subject_references")):
        raise ValueError(
            f"{public.scenario_id}: identifier references are refused: "
            f"{REFUSED_REFERENCES['identifier']}"
        )
    observed = [event for event in public.events if not event.evaluate]
    checkpoints = [event for event in public.events if event.evaluate]
    if not observed or not checkpoints:
        raise ValueError(f"{public.scenario_id}: needs observed events and checkpoints")
    first_checkpoint = min(int(event.report_time or 0) for event in checkpoints)
    last_observed = max(int(event.report_time or 0) for event in observed)
    if last_observed >= first_checkpoint:
        raise ValueError(f"{public.scenario_id}: checkpoints must follow every observed event")
    if any(time >= first_checkpoint for time in _ledger_times(hidden)):
        raise ValueError(f"{public.scenario_id}: hidden ledger refers to a checkpoint time")
    if any(event.event_id is None for event in public.events):
        raise ValueError(f"{public.scenario_id}: every event needs an event_id")
    return first_checkpoint, last_observed


def _check_disjoint(members: Sequence[Scenario]) -> None:
    seen_identity: set[str] = set()
    seen_names: set[str] = set()
    for member in members:
        identity, names = identity_of(member), name_tokens(member)
        if identity & seen_identity or names & seen_names:
            raise ValueError(
                f"{member.public.scenario_id} shares a name with another member: "
                f"{sorted((identity & seen_identity) | (names & seen_names))}"
            )
        seen_identity |= identity
        seen_names |= names


def compose_history_group(
    members: Sequence[Scenario],
    fillers: Iterable[Scenario],
    *,
    ratio: int,
    ratio_budget: int,
    group_id: str,
) -> list[Scenario]:
    """One world per member, all opening with the same history H.

    ``members`` already carry their alias or disjoint references. ``fillers`` are donor worlds
    of the same family; those that share a name with a member are skipped. Raises
    ``ValueError`` when a member cannot join, the fillers run out, or a check fails
    (``validation.efficiency.check_group``).
    """
    if not members:
        raise ValueError("an efficiency group needs at least one member")
    if len(members) > MAX_GROUP_SIZE:
        raise ValueError(f"an efficiency group holds at most {MAX_GROUP_SIZE} members")
    if not isinstance(ratio, int) or ratio < 1 or not isinstance(ratio_budget, int):
        raise ValueError("ratio must be an integer >= 1")
    if ratio_budget < 1:
        raise ValueError("ratio_budget must be a positive integer")
    family = members[0].public.family
    if any(member.public.family != family for member in members):
        raise ValueError("every member of a group must come from one family")
    if len({member.public.scenario_id for member in members}) != len(members):
        raise ValueError("members must be distinct worlds")
    times = [_check_member(member) for member in members]
    _check_disjoint(members)

    member_ids = {member.public.scenario_id for member in members}
    group_identity = set().union(*(identity_of(member) for member in members))
    group_names = set().union(*(name_tokens(member) for member in members))
    filler_events = _filler_events(fillers, family, member_ids, group_identity, group_names)
    member_tokens = sum(observed_tokens(member) for member in members)
    target = ratio * ratio_budget
    gap = math.ceil(max(0, target - member_tokens - ratio_budget) / len(members))

    history: list[Event] = []
    shifted: list[Scenario] = []
    bases: list[int] = []
    block_starts: list[int] = []
    tokens = 0
    cursor = 0  # last report time used in H
    filler_index = 0

    def add_filler(at_least: int) -> None:
        nonlocal tokens, cursor, filler_index
        added = 0
        while added < at_least:
            try:
                session, event = next(filler_events)
            except StopIteration:
                raise ValueError(
                    f"{group_id}: fillers ran out at {tokens} of {target} history tokens"
                ) from None
            cursor += 1
            history.append(
                replace(
                    event,
                    session_id=session,
                    report_time=cursor,
                    event_id=f"{group_id}:background:{filler_index:04d}",
                )
            )
            filler_index += 1
            size = count_words(event.content)
            added += size
            tokens += size

    for index, member in enumerate(members):
        base = cursor + 1
        moved = shift_clock(member, base)
        bases.append(base)
        shifted.append(moved)
        block_starts.append(tokens)
        for event in moved.public.events:
            if event.evaluate:
                continue
            history.append(
                replace(
                    event,
                    session_id=MEMBER_SESSION.format(index=index, session=event.session_id),
                )
            )
            tokens += count_words(event.content)
        cursor = base + times[index][1]
        add_filler(gap)
    add_filler(ratio_budget)
    add_filler(target - tokens)
    # A transcript window keeps scanning back for messages that fit its leftover tokens, so a
    # short member event far back can still slip in. More tail changes the leftover; add
    # filler one event at a time until no swept window holds a member's event, at any
    # checkpoint (earlier questions and answers in the prior; see checkpoint_leaks).
    questions = [
        [
            count_words(event.content)
            for event in sorted(member.public.events, key=lambda e: int(e.report_time or 0))
            if event.evaluate
        ]
        for member in members
    ]
    for _ in range(MAX_TAIL_TOP_UP):
        if not _window_leaks(history, member_ids, sweep_budgets(ratio_budget), questions):
            break
        try:
            add_filler(1)
        except ValueError:
            break  # check_group below names the leaking window
    end = cursor
    digest = history_sha256(history)
    checkpoints_per_history = sum(
        1 for member in members for event in member.public.events if event.evaluate
    )

    worlds = []
    for index, member in enumerate(shifted):
        first_checkpoint, last_observed = (time + bases[index] for time in times[index])
        shift = end - last_observed
        checkpoints = [
            replace(
                event,
                session_id=MEMBER_SESSION.format(index=index, session=event.session_id),
            )
            for event in member.public.events
            if event.evaluate
        ]
        moved = shift_checkpoints(checkpoints, shift, first_checkpoint=first_checkpoint)
        hidden, moved, present_times = move_present_probes(
            member.hidden_world, moved, last_observed=last_observed, shift=shift
        )
        own_last = max(
            position
            for position, event in enumerate(history)
            if str(event.event_id).startswith(f"{member.public.scenario_id}:")
        )
        public = member.public
        worlds.append(
            Scenario(
                PublicScenario(
                    public.scenario_id,
                    public.family,
                    public.seed,
                    public.variant,
                    (*history, *sorted(moved, key=lambda event: int(event.report_time or 0))),
                    public.max_agent_steps,
                    schema_version=public.schema_version,
                ),
                member.evaluator,
                {
                    **hidden,
                    "efficiency_history": {
                        "group_id": group_id,
                        "members": [row.public.scenario_id for row in members],
                        "member_index": index,
                        "history_sha256": digest,
                        "history_tokens": tokens,
                        "history_events": len(history),
                        "ratio": ratio,
                        "ratio_budget": ratio_budget,
                        "checkpoints_per_history": checkpoints_per_history,
                        "distance_tokens": sum(
                            count_words(event.content) for event in history[own_last + 1 :]
                        ),
                        "block_starts": block_starts,
                        "clock_shift": bases[index],
                        "checkpoint_shift": shift,
                        "present_known_at_moved": {
                            str(time): time + shift for time in present_times
                        },
                    },
                },
            )
        )
    from ..validation.efficiency import check_group

    failures = check_group(worlds, budgets=sweep_budgets(ratio_budget))
    if failures:
        raise ValueError(f"{group_id}: {failures[:3]}")
    return worlds


# Answer lengths, in tokens, the window check puts after each earlier checkpoint question: every
# length up to 1,024, the priced models' max_output_tokens in configs/models.yaml.
CHECKED_ANSWER_TOKENS = range(1025)


def _window_leaks(
    history: list[Event],
    member_ids: set[str],
    budgets: list[int],
    questions: list[list[int]] | None = None,
) -> bool:
    """Whether a transcript window at any budget, at any checkpoint, replays a member's event."""
    leaks = dict(window_leaks(history, member_ids, max(budgets)))
    return bool(checkpoint_leaks(leaks, questions or [[]], budgets))


def checkpoint_leaks(
    leaks: dict[int, str],
    questions: list[list[int]],
    budgets: list[int],
    answer_tokens: Iterable[int] = CHECKED_ANSWER_TOKENS,
) -> list[dict[str, Any]]:
    """Checkpoints whose transcript window reaches a member event, from ``window_leaks``.

    ``questions`` holds each world's checkpoint question sizes in order. Before checkpoint i
    the prior is the history, then questions 1..i-1 each followed by an answer; every answer
    length in ``answer_tokens`` is tried. The window takes what fits of those messages first
    (the same rule), and the history gets what is left: a leak when ``leaks`` has that leftover.
    """
    found = []
    for world, sizes in enumerate(questions):
        for budget in budgets:
            for answer in answer_tokens:
                for index in range(len(sizes) or 1):
                    left = budget
                    for size in reversed([t for q in sizes[:index] for t in (q, answer)]):
                        if size <= left:
                            left -= size
                    if left in leaks:
                        found.append(
                            {
                                "world": world,
                                "checkpoint": index,
                                "budget": budget,
                                "answer_tokens": answer,
                                "leftover": left,
                                "event_id": leaks[left],
                            }
                        )
    return found


def window_leaks(
    history: list[Event],
    member_ids: set[str],
    max_budget: int,
    count: Callable[[str], int] = count_words,
) -> list[tuple[int, str]]:
    """(leftover, event id) for each leftover 1..``max_budget`` whose window holds a member event.

    The transcript window (``CognitiveAgentTrialExecutor._bounded_prior``) scans messages newest
    first and takes each one that still fits. At the first checkpoint the history gets the whole
    budget B. At a later one the earlier questions and answers come first and take part of B,
    so the history gets any leftover from 0 to B, depending on the answers. This scans the
    history once per leftover, with the same rule, and stops a scan once the leftover is smaller
    than every member event still ahead. ``count`` sizes the messages: the word counter for the
    worlds' own check, the run's budget counter for a sweep under another one.
    """
    prefixes = tuple(f"{scenario_id}:" for scenario_id in member_ids)
    sizes = [count(event.content) for event in history]
    member = [str(event.event_id).startswith(prefixes) for event in history]
    smallest_ahead: list[float] = []
    smallest = math.inf
    for size, own in zip(sizes, member, strict=True):
        if own:
            smallest = min(smallest, size)
        smallest_ahead.append(smallest)
    leaks: list[tuple[int, str]] = []
    for leftover in range(1, max_budget + 1):
        left = leftover
        for index in range(len(history) - 1, -1, -1):
            if left < smallest_ahead[index]:
                break
            if sizes[index] > left:
                continue
            if member[index]:
                leaks.append((leftover, str(history[index].event_id)))
                break
            left -= sizes[index]
    return leaks


def _filler_events(
    fillers: Iterable[Scenario],
    family: str,
    member_ids: set[str],
    group_identity: set[str],
    group_names: set[str],
) -> Any:
    """Donor events in order, each with its session prefixed by the donor's number."""
    used = 0
    for donor in fillers:
        if donor.public.family != family:
            raise ValueError("fillers must come from the members' family")
        if donor.public.scenario_id in member_ids:
            continue
        if identity_of(donor) & group_identity or identity_tokens(donor) & group_names:
            continue
        used += 1
        for event in _before_first_checkpoint(donor):
            yield FILLER_SESSION.format(index=used, session=event.session_id), event


def _apply_references(
    world: Scenario, references: str, styles: Sequence[str], avoid: frozenset[str]
) -> Scenario:
    if references == "alias":
        return add_subject_alias(world, avoid=avoid)
    return add_disjoint_references(world, styles=styles, avoid=avoid)


def check_options(
    family: str, *, references: str, group_size: int, ratio: int, ratio_budget: int
) -> None:
    """Raise ``ValueError`` for an option the efficiency tier refuses."""
    if family in REFUSED_FAMILIES:
        raise ValueError(f"family {family} is refused: {REFUSED_FAMILIES[family]}")
    if family not in EFFICIENCY_GENERATORS:
        raise ValueError(f"unknown family {family}; choose from {sorted(EFFICIENCY_GENERATORS)}")
    if references in REFUSED_REFERENCES:
        raise ValueError(f"{references} references are refused: {REFUSED_REFERENCES[references]}")
    if references not in EFFICIENCY_REFERENCES:
        raise ValueError(f"subject references must be one of {EFFICIENCY_REFERENCES}")
    if not 1 <= group_size <= MAX_GROUP_SIZE:
        raise ValueError(f"group size must be between 1 and {MAX_GROUP_SIZE}")
    if ratio < 1 or ratio_budget < 1:
        raise ValueError("ratio and ratio budget must be positive")


def efficiency_groups(
    family: str,
    *,
    seed: int,
    groups: int,
    group_size: int = DEFAULT_GROUP_SIZE,
    references: str = "alias",
    styles: Sequence[str] = REFERENCE_STYLES,
    ratio: int = DEFAULT_RATIO,
    ratio_budget: int = DEFAULT_RATIO_BUDGET,
    max_agent_steps: int = 8,
) -> list[Scenario]:
    """``groups`` history groups of ``group_size`` worlds of ``family``, in group order.

    Members come from ``3 x group_size`` generated worlds per group; a candidate whose names
    meet the group's is skipped, and its nickname and handles avoid the group's words.
    Fillers are worlds of the same family from ``seed + 1,000,003``.
    """
    check_options(
        family, references=references, group_size=group_size, ratio=ratio, ratio_budget=ratio_budget
    )
    if groups < 1:
        raise ValueError("groups must be at least 1")
    generator = EFFICIENCY_GENERATORS[family]
    per_group = MEMBER_POOL_FACTOR * group_size
    candidates = generator(seed, max_agent_steps, per_group * groups, True)
    smallest = min(observed_tokens(world) for world in candidates)
    donors = background_donors(
        candidates[0],
        lexical_traps=False,
        family_generator=generator,
        seed=seed + FILLER_SEED_OFFSET,
        max_agent_steps=max_agent_steps,
        count=2 * math.ceil(ratio * ratio_budget / smallest) + 8,
        publication=False,
    )
    worlds: list[Scenario] = []
    for group in range(groups):
        members: list[Scenario] = []
        identity: set[str] = set()
        words: set[str] = set()
        last_error = ""
        for candidate in candidates[group * per_group : (group + 1) * per_group]:
            if len(members) == group_size:
                break
            if identity_of(candidate) & identity or identity_tokens(candidate) & words:
                continue
            try:
                member = _apply_references(
                    candidate, references, styles, frozenset(words | _all_tokens(identity))
                )
            except ValueError as error:  # no handle left that avoids the group's words
                last_error = str(error)
                continue
            members.append(member)
            identity |= identity_of(member)
            words |= name_tokens(member)
        if len(members) < group_size:
            raise ValueError(
                f"group {group}: only {len(members)} of {group_size} members fit "
                f"({references} references; {last_error or 'names clash'})"
            )
        start = (group * len(donors)) // groups
        worlds.extend(
            compose_history_group(
                members,
                donors[start:] + donors[:start],
                ratio=ratio,
                ratio_budget=ratio_budget,
                group_id=f"efficiency-{family}-{seed}-g{group:02d}",
            )
        )
    return worlds


def _all_tokens(terms: Iterable[str]) -> set[str]:
    return {token for term in terms for token in text_tokens(term)}
