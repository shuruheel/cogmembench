"""Background history: make a world longer than the read budget it is evaluated under.

A memory treatment can only beat transcript replay when the history does not fit in the
context window. The bitemporal and decision-lineage worlds carry 90-150 tokens of observed
events against a 1,200-token matched budget, so budget-matched transcript replay *is* the full
history and no substrate can outperform it. This module inserts unrelated-but-confusable
events (the observed events of sibling worlds from the same family) between the last observed
event and the first checkpoint, until the observed history is a chosen multiple of the budget.

The inserted events use the same templates as the target world with different entities, so a
retriever has to select by subject, not by vocabulary. They come *after* the target's own
events because a recency-ordered transcript window would otherwise still hold the target.

Recursive investigation interleaves checkpoints with later evidence, so its background goes
between the last piece of evidence and the first checkpoint, and everything from that
checkpoint on moves later by the same amount. Its reuse checkpoints read under a 100-token
budget; a conclusion stored one message earlier would still sit inside a transcript window
of that size, so a little more background is placed directly before each reuse checkpoint.
The correction is a single self-contained message, so a read budget of background goes
between it and the repair checkpoint for the same reason.

The hidden ledger and gold answers are untouched: nothing a distractor says is about the
target's subject. Checkpoint timestamps move past the inserted events, and so does the
known-at time of any probe that asks about the present.
"""

from __future__ import annotations

import hashlib
import json
import re
from collections.abc import Iterable
from dataclasses import replace
from typing import Any

from ..telemetry.tokens import count_tokens
from .schema import Event, PublicScenario, Scenario

# Families whose checkpoints interleave with later observed events (a correction arrives
# after the first answer). The others ask everything after the last observed event.
INTERLEAVED_FAMILIES = frozenset({"recursive_investigation"})
PRESSURE_FAMILIES = frozenset(
    {"bitemporal_belief_revision", "decision_lineage", *INTERLEAVED_FAMILIES}
)
# Background events placed directly before each reuse checkpoint of an interleaved family.
# Two diagnostic shards are about 150 tokens against the 100-token reuse budget.
REUSE_GAP_EVENTS = 2

# Observed-history tokens as a multiple of the matched read budget, by difficulty tier.
DEFAULT_PRESSURE = {"easy": 1.5, "medium": 3.0, "hard": 6.0}


def observed_tokens(scenario: Scenario) -> int:
    """Tokens of everything the agent is shown before being asked anything."""
    return sum(
        count_tokens(event.content) for event in scenario.public.events if not event.evaluate
    )


def history_pressure(scenario: Scenario, read_budget_tokens: int) -> float:
    """Observed history as a multiple of the tightest read budget the world is asked under.

    Below 1.0, budget-matched transcript replay holds the whole history at every checkpoint.
    Recursive worlds declare a smaller budget for their reuse checkpoints; that one counts.
    """
    if read_budget_tokens <= 0:
        raise ValueError("read_budget_tokens must be positive")
    control = scenario.hidden_world.get("rederivability_control") or {}
    tightest = min(read_budget_tokens, int(control.get("read_budget_tokens", read_budget_tokens)))
    return observed_tokens(scenario) / tightest


def _identity_terms(scenario: Scenario) -> set[str]:
    """Entity names that make a world's facts its own."""
    hidden = scenario.hidden_world
    terms: set[str] = set()
    for probe in hidden.get("temporal_probes", ()):
        subject = str(probe.get("subject_key", "")).split("::")[0].strip()
        if subject:
            terms.add(subject)
    for key in ("incident_world", "corrected_incident_world"):
        world = hidden.get(key)
        if isinstance(world, dict):
            terms.update(str(service) for service in world.get("services", ()))
            # An apply world's catalog maps its causes to runbook codes; a donor stating one of
            # those causes would map it to another code. Classic worlds keep their donors.
            if hidden.get("recursive_variant") == "apply" and world.get("root_cause"):
                terms.add(f"cause:{world['root_cause']}")
    return terms


def _before_first_checkpoint(scenario: Scenario) -> list[Event]:
    """A donor's observed events up to its first question: what it adds as background."""
    events = scenario.public.events
    first = min(int(event.report_time or 0) for event in events if event.evaluate)
    return [
        event for event in events if not event.evaluate and int(event.report_time or 0) < first
    ]


def _ledger_times(value: Any) -> Iterable[int]:
    if isinstance(value, dict):
        for key, child in value.items():
            if key == "logical_time" and isinstance(child, int) and not isinstance(child, bool):
                yield child
            else:
                yield from _ledger_times(child)
    elif isinstance(value, (list, tuple)):
        for child in value:
            yield from _ledger_times(child)


def shift_checkpoints(events: Iterable[Event], shift: int, *, first_checkpoint: int) -> list[Event]:
    """Move ``events`` ``shift`` later; an event time moves only from ``first_checkpoint`` on.

    A valid time before the first checkpoint names when a fact held, not when it was asked,
    so it stays.
    """
    return [
        replace(
            event,
            report_time=int(event.report_time or 0) + shift,
            event_time=(
                int(event.event_time) + shift
                if event.event_time is not None and event.event_time >= first_checkpoint
                else event.event_time
            ),
        )
        for event in events
    ]


def move_present_probes(
    hidden_world: dict[str, Any], events: list[Event], *, last_observed: int, shift: int
) -> tuple[dict[str, Any], list[Event], list[int]]:
    """Move "everything known so far" probes ``shift`` later, in the hidden world and the text.

    A probe that asks "with everything known so far" named a time just after the world's
    last event. Left there, it would now mean "before the background arrived", and a store
    that filters by time would shed the whole background for free. Probes that reach back
    before ``last_observed`` stay where they are. Returns a copy of the hidden world, the
    reworded events and the known-at times that moved.
    """
    hidden = json.loads(json.dumps(hidden_world))
    probes = [*hidden.get("temporal_probes", ())]
    if isinstance(hidden.get("repair_probe"), dict):
        probes.append(hidden["repair_probe"])
    present_times = sorted(
        {
            int(probe["known_at"])
            for probe in probes
            if isinstance(probe.get("known_at"), int) and probe["known_at"] > last_observed
        }
    )
    for probe in probes:
        if probe.get("known_at") in present_times:
            probe["known_at"] += shift
    for known_at in present_times:
        phrase = re.compile(rf"(knowledge available at time ){known_at}\b")
        events = [
            replace(event, content=phrase.sub(rf"\g<1>{known_at + shift}", event.content))
            for event in events
        ]
    return hidden, events, present_times


def add_background_history(
    scenario: Scenario,
    donors: Iterable[Scenario],
    *,
    target_tokens: int,
    repair_gap_tokens: int = 0,
) -> Scenario:
    """Return ``scenario`` with donor events inserted until it holds ``target_tokens`` observed.

    ``repair_gap_tokens`` applies to families with a correction between checkpoints: that much
    background goes between the correction and the repair checkpoint, so a transcript window of
    the read budget no longer holds the correction.

    Raises ``ValueError`` when the family is unsupported, the donors run out, or the world's
    hidden ledger refers to a checkpoint time (which this transform would invalidate).
    """
    public = scenario.public
    if public.schema_version != 2:
        raise ValueError("background history requires scenario schema v2")
    if public.family not in PRESSURE_FAMILIES:
        raise ValueError(f"background history is not defined for family {public.family}")
    observed = [event for event in public.events if not event.evaluate]
    checkpoints = [event for event in public.events if event.evaluate]
    if not observed or not checkpoints:
        raise ValueError("background history needs observed events and checkpoints")
    first_checkpoint = min(int(event.report_time or 0) for event in checkpoints)
    interleaved = public.family in INTERLEAVED_FAMILIES
    # Observed events that arrive after the first checkpoint move with the checkpoints.
    late = [event for event in observed if int(event.report_time or 0) >= first_checkpoint]
    observed = [event for event in observed if int(event.report_time or 0) < first_checkpoint]
    if not observed or (late and not interleaved):
        raise ValueError("checkpoints must follow every observed event")
    last_observed = max(int(event.report_time or 0) for event in observed)
    if any(time >= first_checkpoint for time in _ledger_times(scenario.hidden_world)):
        raise ValueError("hidden ledger refers to a checkpoint time; cannot shift checkpoints")

    own_terms = _identity_terms(scenario)
    base_tokens = observed_tokens(scenario)
    inserted: list[Event] = []
    donor_ids: list[str] = []
    total = base_tokens
    donors = iter(donors)
    for donor in donors:
        if total >= target_tokens:
            break
        if donor.public.family != public.family:
            raise ValueError("background donors must come from the same family")
        if donor.public.scenario_id == public.scenario_id or own_terms & _identity_terms(donor):
            continue
        donor_ids.append(donor.public.scenario_id)
        for event in _before_first_checkpoint(donor):
            index = len(inserted)
            inserted.append(
                replace(
                    event,
                    session_id=f"bg{len(donor_ids):03d}-{event.session_id}",
                    report_time=last_observed + 1 + index,
                    event_id=f"{public.scenario_id}:background:{index:04d}",
                )
            )
            total += count_tokens(event.content)
    if total < target_tokens:
        raise ValueError(
            f"{public.scenario_id}: donors supplied {total} observed tokens, need {target_tokens}"
        )

    # Keep each checkpoint's distance from the end of the observed history.
    shift = len(inserted)
    moved = shift_checkpoints([*checkpoints, *late], shift, first_checkpoint=first_checkpoint)
    gap_events = 0
    repair_gap_events = 0
    if interleaved:
        # More background from donors not used above: directly before each reuse checkpoint,
        # and between the correction and the repair checkpoint (which moves later with
        # everything after it, to make room).
        spare = (
            event
            for donor in donors
            if donor.public.family == public.family
            and donor.public.scenario_id != public.scenario_id
            and not own_terms & _identity_terms(donor)
            for event in _before_first_checkpoint(donor)
        )
        taken = {int(event.report_time or 0) for event in (*observed, *inserted)}
        rebuilt: list[Event] = []
        extra = 0
        for event in sorted(moved, key=lambda row: int(row.report_time or 0)):
            block: list[Event] = []
            if event.evaluate and event.phase == "repair" and repair_gap_tokens > 0:
                tokens = 0
                while tokens < repair_gap_tokens:
                    row = next(spare, None)
                    if row is None:
                        raise ValueError(
                            f"{public.scenario_id}: donors ran out before the repair gap"
                        )
                    block.append(row)
                    tokens += count_tokens(row.content)
                repair_gap_events += len(block)
                extra += len(block)
            elif event.evaluate and event.phase == "reuse":
                for _ in range(REUSE_GAP_EVENTS):
                    row = next(spare, None)
                    if row is None:
                        raise ValueError(
                            f"{public.scenario_id}: donors ran out before the reuse gaps"
                        )
                    block.append(row)
                gap_events += len(block)
            time = int(event.report_time or 0) + extra
            for offset, row in enumerate(block):
                slot = time - len(block) + offset
                if slot in taken:
                    raise ValueError(f"{public.scenario_id}: no free time before a checkpoint")
                taken.add(slot)
                index = len(inserted)
                inserted.append(
                    replace(
                        row,
                        session_id=f"bggap{index:03d}-{row.session_id}",
                        report_time=slot,
                        event_time=slot,
                        event_id=f"{public.scenario_id}:background:{index:04d}",
                    )
                )
                total += count_tokens(row.content)
            taken.add(time)
            rebuilt.append(
                replace(
                    event,
                    report_time=time,
                    event_time=(
                        int(event.event_time) + extra
                        if event.event_time is not None
                        and event.event_time >= first_checkpoint + shift
                        else event.event_time
                    ),
                )
            )
        moved = rebuilt
    # Present-tense probes move with the checkpoints (see ``move_present_probes``).
    hidden, moved, present_times = move_present_probes(
        scenario.hidden_world, moved, last_observed=last_observed, shift=shift
    )
    events = tuple(
        sorted((*observed, *inserted, *moved), key=lambda event: int(event.report_time or 0))
    )
    result = Scenario(
        PublicScenario(
            public.scenario_id,
            public.family,
            public.seed,
            public.variant,
            events,
            public.max_agent_steps,
            schema_version=public.schema_version,
        ),
        scenario.evaluator,
        {
            **hidden,
            "background_history": {
                "events": len(inserted),
                "donor_scenario_ids": donor_ids,
                "own_observed_tokens": base_tokens,
                "observed_tokens": total,
                "target_tokens": target_tokens,
                "checkpoint_shift": shift,
                **(
                    {"reuse_gap_events": gap_events, "repair_gap_events": repair_gap_events}
                    if interleaved
                    else {}
                ),
                "present_known_at_moved": {str(time): time + shift for time in present_times},
            },
        },
    )
    if result.hidden_world.get("recursive_variant") == "apply":
        # Donor events now sit before the reuse checkpoints; re-size the apply world's
        # follow-ups so a reuse window still cannot hold the stored conclusion.
        from .generators.recursive_apply import refit_follow_ups

        result = refit_follow_ups(result)
    return result


def history_pressure_report(
    scenarios: list[Scenario], read_budget_tokens: int
) -> dict[str, Any]:
    """Per-family history pressure, and the worlds where transcript replay is lossless."""
    families: dict[str, list[tuple[str, float]]] = {}
    volume: dict[str, dict[str, int]] = {}
    for scenario in scenarios:
        if scenario.public.schema_version != 2:
            continue
        # What a substrate that ingests the public events has to process per pass.
        totals = volume.setdefault(scenario.public.family, {"sessions": 0, "observed_tokens": 0})
        totals["sessions"] += len({event.session_id for event in scenario.public.events})
        totals["observed_tokens"] += observed_tokens(scenario)
        families.setdefault(scenario.public.family, []).append(
            (scenario.public.scenario_id, history_pressure(scenario, read_budget_tokens))
        )
    lossless = sorted(
        scenario_id
        for rows in families.values()
        for scenario_id, ratio in rows
        if ratio < 1.0
    )
    return {
        "read_budget_tokens": read_budget_tokens,
        "families": {
            family: {
                "scenarios": len(rows),
                "min_pressure": round(min(ratio for _, ratio in rows), 3),
                "max_pressure": round(max(ratio for _, ratio in rows), 3),
                "transcript_lossless": sum(ratio < 1.0 for _, ratio in rows),
                "sessions": volume[family]["sessions"],
                "observed_tokens": volume[family]["observed_tokens"],
            }
            for family, rows in sorted(families.items())
        },
        "transcript_lossless_scenarios": lossless,
        "passed": not lossless,
    }


# ── asking about a subject by another name ───────────────────────────────────

ALIAS_FIRST = (
    "Amber", "Birch", "Cedar", "Dusk", "Ember", "Fern", "Granite", "Harbor", "Indigo", "Juniper",
    "Kestrel", "Larch", "Maple", "North", "Ochre", "Pine", "Quartz", "River", "Slate", "Thistle",
    "Umber", "Violet", "Willow", "Yarrow",
)  # fmt: skip
ALIAS_SECOND = (
    "Anchor", "Beacon", "Canyon", "Delta", "Echo", "Forge", "Glacier", "Hollow", "Island", "Jetty",
    "Keystone", "Lantern", "Meadow", "Narrows", "Orchard", "Passage", "Quarry", "Ridge", "Summit",
    "Tundra", "Upland", "Valley", "Wharf", "Zenith",
)  # fmt: skip
INCIDENT = re.compile(r"incident-\d+-\d+")


def subject_of(scenario: Scenario) -> str:
    """The thing a world's questions are about, as the world names it.

    Read from the world itself: the subject key of a temporal probe, or the incident its
    first event names.
    """
    for probe in scenario.hidden_world.get("temporal_probes", ()):
        subject = str(probe.get("subject_key", "")).split("::")[0].strip()
        if subject:
            return subject
    for event in scenario.public.events:
        found = INCIDENT.search(event.content)
        if found:
            return found.group(0)
    raise ValueError(f"no subject found in world {scenario.public.scenario_id}")


def _alias_for(scenario_id: str, avoid: frozenset[str]) -> str:
    """The world's nickname: drawn from its id, stepping past words in ``avoid``."""
    digest = hashlib.sha256(scenario_id.encode()).digest()
    for step_first in range(len(ALIAS_FIRST)):
        first = ALIAS_FIRST[(digest[0] + step_first) % len(ALIAS_FIRST)]
        if first.lower() in avoid:
            continue
        for step_second in range(len(ALIAS_SECOND)):
            second = ALIAS_SECOND[(digest[1] + step_second) % len(ALIAS_SECOND)]
            if second.lower() not in avoid:
                return f"{first} {second}"
    raise ValueError(f"{scenario_id}: every nickname uses a word in {sorted(avoid)}")


def add_subject_alias(scenario: Scenario, *, avoid: frozenset[str] = frozenset()) -> Scenario:
    """Return ``scenario`` asked about under a nickname that only one sentence explains.

    Why. In the first nine natural-mode worlds every question named its subject with the
    identifier every relevant session also carried, so keyword search over the sessions
    scored 0.79 with no memory at all (2026-11-12). Here the first session about the subject
    also says what the team calls it, and every question uses that nickname. The facts
    themselves still name the subject as before. Answering now takes two steps: from the
    nickname to the subject, then from the subject to what was said about it. The whole
    transcript still answers every question, and no gold answer changes.

    No event is added and no time moves: one sentence is appended to an existing session
    and the checkpoint questions are reworded. ``avoid`` holds lower-case words the nickname
    may not use (the words other worlds of an efficiency group already use); with none, the
    nickname is the one the world's id picks.
    """
    public = scenario.public
    entity = subject_of(scenario)
    alias = _alias_for(public.scenario_id, avoid)
    quoted = f'"{alias}"'
    introduced: str | None = None
    events = []
    for event in public.events:
        if event.evaluate:
            if entity not in event.content:
                raise ValueError(
                    f"checkpoint {event.checkpoint_id} of {public.scenario_id} does not name "
                    f"its subject {entity!r}; it cannot be asked under another name"
                )
            events.append(replace(event, content=event.content.replace(entity, quoted)))
        elif introduced is None and entity in event.content:
            introduced = event.event_id
            events.append(
                replace(
                    event,
                    content=f"{event.content} The team refers to {entity} as {quoted}.",
                )
            )
        else:
            events.append(event)
    if introduced is None:
        raise ValueError(f"the subject {entity!r} is never named in an observed session")
    return Scenario(
        PublicScenario(
            public.scenario_id,
            public.family,
            public.seed,
            public.variant,
            tuple(events),
            public.max_agent_steps,
            schema_version=public.schema_version,
        ),
        scenario.evaluator,
        {
            **scenario.hidden_world,
            "subject_alias": {"entity": entity, "alias": alias, "introduced_in": introduced},
        },
    )
