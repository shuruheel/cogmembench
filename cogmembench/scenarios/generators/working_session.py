"""Working-session worlds: one long session whose turns build on each other.

The other families ask each scored question in its own session, so nothing a system does
across the turns of a session can show. Here a history of single-event sessions lays down
records about a set of services, and then one session of ten turns works through them. The
turns are written the way a person talks while working:

- the first names its subject; later ones say "it", "then", "that dependency";
- the subject shifts to a neighbouring record and comes back;
- one turn in the middle corrects a recorded fact, and a later turn depends on it;
- one question needs two things the session has touched at once;
- one asks for something the record does not hold for this subject, while it does for others;
- one asks for a superseded value on purpose.

What the family is for: comparing ways of keeping an agent's context current over a session
(a search per turn, a search agent, a context carried from turn to turn). It is diagnostic.
It is generated only when named, and no default suite includes it.

The tested agent sees the session's own earlier turns and its own answers, as any agent in a
conversation does (``CognitiveAgentTrialExecutor`` carries them for this family). What it has
to get from memory is everything the history sessions said.
"""

from __future__ import annotations

import random
from typing import Any

from ..schema import EvaluatorSpec, Event, ExpectedMemory, PublicScenario, Scenario

FAMILY = "working_session"
SESSION_ID = "work"

_SERVICE_STEMS = (
    "ledger", "gateway", "search", "billing", "notify", "catalog", "ingest", "router",
    "session", "export", "audit", "pricing", "identity", "queue", "report", "media",
    "geo", "quota", "render", "archive",
)
_FIRST = (
    "Dana", "Priya", "Tomas", "Ines", "Kofi", "Mirela", "Jun", "Aroha", "Selim", "Noor",
    "Hugo", "Leila", "Oskar", "Yara", "Mateo", "Anouk", "Ravi", "Signe", "Emeka", "Lucia",
)
_LAST = (
    "Ortiz", "Nair", "Novak", "Duarte", "Mensah", "Popescu", "Tanaka", "Parata", "Kaya",
    "Haddad", "Lindqvist", "Farah", "Brandt", "Suleiman", "Reyes", "Visser", "Menon",
    "Holm", "Okafor", "Bianchi",
)
_CAUSES = (
    "certificate {tag} expired",
    "connection pool {tag} was exhausted",
    "replica {tag} fell behind the primary",
    "deploy {tag} shipped a bad migration",
    "rate limiter {tag} rejected healthy traffic",
    "disk volume {tag} filled up",
    "feature flag {tag} was enabled early",
    "DNS record {tag} pointed at a retired host",
)
_DECISIONS = (
    "rotate credential {tag}",
    "roll back to build {tag}",
    "fail over to replica {tag}",
    "raise limit {tag}",
    "drain node {tag}",
    "disable flag {tag}",
)
_CONSTRAINTS = (
    "keep the change reversible within five minutes",
    "touch one tier at a time",
    "stay within the regional error budget",
    "avoid the payment path",
    "make no schema change during the incident",
    "keep read traffic served throughout",
)
_OUTCOMES = (
    "errors cleared within {n} minutes",
    "latency returned to normal after {n} minutes",
    "the backlog drained in {n} minutes",
    "traffic recovered fully after {n} minutes",
)
_ACTIONS = (
    "add an expiry alert for {tag}",
    "write a runbook for {tag}",
    "add a canary stage for {tag}",
    "add a capacity dashboard for {tag}",
    "schedule a restore drill for {tag}",
    "add a pre-deploy check for {tag}",
)

# What each scored turn is, for breaking results down. The values are stable identifiers.
TURN_KINDS = {
    "t01": "anchor",
    "t02": "followup",
    "t03": "followup",
    "t04": "hop",
    "t05": "followup",
    "t06": "unanswerable",
    "t08": "return_after_correction",
    "t09": "two_cues",
    "t10": "history",
}


# The switch script: the session moves from one named service to another and back. It is
# for the question a session family cannot otherwise ask: what a read built from several
# turns does when the subject changes. Service B is never the first subject's dependency
# or sibling, so nothing links the two but the session.
SWITCH_TURN_KINDS = {
    "t01": "anchor",
    "t02": "followup",
    "t03": "switch",
    "t04": "after_switch",
    "t05": "after_switch",
    "t06": "return",
    "t07": "after_return",
    "t08": "switch",
    "t09": "after_switch",
}
SCRIPTS = ("session", "switch")
# Text a person pastes after a question. With ``long_turns`` it follows every turn that
# names a subject, so a query built from several turns meets its length cap.
_PASTE = (
    " For reference, the on-call notes from that shift: 09:12 pager acknowledged by the "
    "primary; 09:14 dashboards opened and the regional view checked; 09:21 status page "
    "drafted and held; 09:27 second responder joined the bridge; 09:35 customer liaison "
    "briefed; 09:48 timeline document started; 10:02 handover scheduled for the next shift; "
    "10:15 bridge closed and notes filed."
)


def _switch_script(
    rows: list[dict[str, Any]], long_turns: bool
) -> tuple[list[tuple[str | None, str, dict[str, str]]], dict[str, Any]]:
    """Turns and per-turn checks of the switch script. Subjects: rows 0, 5 and 6."""
    first, second, third = rows[0], rows[5], rows[6]
    a, b, c = first["name"], second["name"], third["name"]
    paste = _PASTE if long_turns else ""
    owner = {row["name"]: row["owners"][-1] for row in (first, second, third)}
    pool = {row["name"]: str(row["pools"][-1]) for row in (first, second, third)}
    turns: list[tuple[str | None, str, dict[str, str]]] = [
        (
            "t01",
            (f"We are picking up work on service {a}. Who owns it now, and what is its "
             f"current pool size? Return JSON with owner and pool_size.{paste}"),
            {"owner": owner[a], "pool_size": pool[a]},
        ),
        ("t02", "What caused its last incident? Return JSON with cause.",
         {"cause": first["cause"]}),
        (
            "t03",
            (f"Now service {b}. Who owns it now, and what is its current pool size? "
             f"Return JSON with owner and pool_size.{paste}"),
            {"owner": owner[b], "pool_size": pool[b]},
        ),
        ("t04", "And what caused its last incident? Return JSON with cause.",
         {"cause": second["cause"]}),
        (
            "t05",
            ("What did we decide then, and under which constraint? Return JSON with "
             "decision and constraint."),
            {"decision": second["decision"], "constraint": second["constraint"]},
        ),
        (
            "t06",
            (f"Back to service {a}. What follow-up action is open for it? "
             f"Return JSON with action.{paste}"),
            {"action": first["action"]},
        ),
        (
            "t07",
            ("What did we decide for its incident, and under which constraint? Return JSON "
             "with decision and constraint."),
            {"decision": first["decision"], "constraint": first["constraint"]},
        ),
        (
            "t08",
            (f"One more, service {c}. What caused its last incident? "
             f"Return JSON with cause.{paste}"),
            {"cause": third["cause"]},
        ),
        ("t09", "Who owns it now? Return JSON with owner.", {"owner": owner[c]}),
    ]
    evidence = {
        "t01": [owner[a], pool[a]],
        "t02": [first["cause"]],
        "t03": [owner[b], pool[b]],
        "t04": [second["cause"]],
        "t05": [second["decision"], second["constraint"]],
        "t06": [first["action"]],
        "t07": [first["decision"], first["constraint"]],
        "t08": [third["cause"]],
        "t09": [owner[c]],
    }
    # Per field, what an answer must not state: the value that was true before, and the
    # same field of a subject the session has left.
    competitors = {
        "t01": {"owner": [first["owners"][0]], "pool_size": [str(first["pools"][0])]},
        "t03": {
            "owner": [second["owners"][0], owner[a]],
            "pool_size": [str(second["pools"][0]), pool[a]],
        },
        "t04": {"cause": [first["cause"]]},
        "t05": {"decision": [first["decision"]]},
        "t06": {"action": [second["action"]]},
        "t07": {"decision": [second["decision"]]},
        "t08": {"cause": [first["cause"], second["cause"]]},
        "t09": {"owner": [third["owners"][0], owner[a], owner[b]]},
    }
    obsolete = {
        turn: sorted({value for values in fields.values() for value in values})
        for turn, fields in competitors.items()
    }
    return turns, {
        "kinds": dict(SWITCH_TURN_KINDS),
        "evidence": evidence,
        "obsolete": obsolete,
        "competitors": competitors,
        "subjects": [a, b, c],
    }


def _tag(rng: random.Random) -> str:
    return f"{rng.choice('abcdefghkmnpqrstuvwxyz')}{rng.randrange(1000, 9999)}"


def _world(rng: random.Random, services: int) -> list[dict[str, Any]]:
    """The hidden state: one record per service. Index 0 is the session's subject."""
    stems = rng.sample(_SERVICE_STEMS, services)
    people = rng.sample([f"{first} {last}" for first in _FIRST for last in _LAST], 3 * services)
    pools = rng.sample(range(12, 400, 4), 3 * services)
    rows: list[dict[str, Any]] = []
    for index, stem in enumerate(stems):
        tag = _tag(rng)
        rows.append(
            {
                "name": f"{stem}-{rng.randrange(0x1000, 0xFFFF):04x}",
                "owners": [people[3 * index], people[3 * index + 1]],
                "pools": [pools[3 * index], pools[3 * index + 1]],
                "cause": rng.choice(_CAUSES).format(tag=tag),
                "decision": rng.choice(_DECISIONS).format(tag=_tag(rng)),
                "constraint": rng.choice(_CONSTRAINTS),
                # Odd minutes: pool sizes are multiples of four, so a pool size never
                # reads as a number of minutes.
                "outcome": rng.choice(_OUTCOMES).format(n=rng.randrange(5, 60, 2)),
                "action": rng.choice(_ACTIONS).format(tag=tag),
            }
        )
    subject, dependency, sibling = rows[0], rows[1], rows[2]
    # The subject depends on the dependency. The sibling is the one other service that both
    # depends on the dependency and has the dependency's owner. Two decoys each share one of
    # those two properties, so neither property alone picks the sibling.
    dependency["owners"] = [dependency["owners"][0]]
    dependency_owner = dependency["owners"][-1]
    sibling["owners"] = [sibling["owners"][0], dependency_owner]
    rows[3]["owners"] = [rows[3]["owners"][0], dependency_owner]
    subject["depends_on"] = dependency["name"]
    sibling["depends_on"] = dependency["name"]
    rows[4]["depends_on"] = dependency["name"]
    others = [row["name"] for row in rows]
    for index, row in enumerate(rows):
        if "depends_on" not in row:
            choices = [name for name in others if name not in {row["name"], dependency["name"]}]
            row["depends_on"] = rng.choice(choices) if index != 1 else rows[5]["name"]
    # The dependency's incident has no recorded outcome; every other service's has one.
    dependency["outcome"] = None
    return rows


def _history(rng: random.Random, rows: list[dict[str, Any]]) -> list[tuple[str, str]]:
    """History statements as (key, text), in an order that keeps each service's own order."""
    per_service: list[list[tuple[str, str]]] = []
    for row in rows:
        name = row["name"]
        facts = [
            ("owner0", f"Service {name} is owned by {row['owners'][0]}."),
            ("pool0", f"Service {name} runs with pool size {row['pools'][0]}."),
            ("depends", f"Service {name} depends on service {row['depends_on']}."),
            ("cause", f"Incident on service {name}: {row['cause']}."),
            (
                "decision",
                (f"Decision for the incident on service {name}: {row['decision']}, "
                f"under the constraint to {row['constraint']}."),
            ),
        ]
        if row["outcome"] is not None:
            facts.append(
                ("outcome", f"Outcome of the incident on service {name}: {row['outcome']}.")
            )
        facts.append(("action", f"Open follow-up action for service {name}: {row['action']}."))
        if len(row["owners"]) > 1:
            facts.append(
                ("owner1", f"Ownership change: service {name} is now owned by {row['owners'][1]}.")
            )
        facts.append(
            ("pool1", f"Config change: service {name} now runs with pool size {row['pools'][1]}.")
        )
        per_service.append([(f"{name}:{key}", text) for key, text in facts])
    merged: list[tuple[str, str]] = []
    while any(per_service):
        queue = rng.choice([facts for facts in per_service if facts])
        merged.append(queue.pop(0))
    return merged


class _Timeline:
    """The events of one world, each stamped with the next logical time."""

    def __init__(self) -> None:
        self.events: list[Event] = []

    def add(
        self,
        session_id: str,
        turn_id: int,
        content: str,
        event_id: str,
        phase: str,
        checkpoint: str | None = None,
    ) -> None:
        clock = len(self.events)
        self.events.append(
            Event(
                session_id,
                turn_id,
                "user",
                content,
                evaluate=checkpoint is not None,
                checkpoint_id=checkpoint,
                event_time=clock,
                report_time=clock,
                event_id=event_id,
                phase=phase,
            )
        )


def generate_working_session(
    seed: int,
    max_agent_steps: int = 8,
    variants: int = 5,
    services: int = 8,
    turn_read_budget: int = 400,
    script: str = "session",
    long_turns: bool = False,
) -> list[Scenario]:
    """``variants`` working-session worlds. ``services`` sets how much history competes.

    ``script`` chooses the session's turns over the same history: ``session`` (ten turns on
    one subject and its neighbours) or ``switch`` (the session moves between three named
    services). A world's history depends on the seed, the variant and ``services`` only, so
    both scripts can be asked of one ingested graph. ``long_turns`` (switch only) appends
    pasted text to every turn that names a subject.
    """
    if variants <= 0:
        raise ValueError("variants must be positive")
    if not 6 <= services <= len(_SERVICE_STEMS):
        raise ValueError(f"services must be between 6 and {len(_SERVICE_STEMS)}")
    if turn_read_budget <= 0:
        raise ValueError("turn_read_budget must be positive")
    if script not in SCRIPTS:
        raise ValueError(f"script must be one of {SCRIPTS}, got {script!r}")
    if script == "switch" and services < 7:
        raise ValueError("the switch script needs at least 7 services")
    if long_turns and script != "switch":
        raise ValueError("long_turns applies to the switch script only")
    scenarios = []
    for variant in range(variants):
        rng = random.Random(f"working-session:{seed}:{variant}")
        rows = _world(rng, services)
        subject, dependency, sibling = rows[0], rows[1], rows[2]
        scenario_id = (
            f"working-session-{seed}-{variant:02d}"
            if script == "session"
            else f"working-session-switch{'-long' if long_turns else ''}-{seed}-{variant:02d}"
        )
        new_owner = next(
            name
            for name in (f"{first} {last}" for first in _FIRST for last in _LAST)
            if all(name not in row["owners"] for row in rows)
        )
        timeline = _Timeline()
        add = timeline.add

        history = _history(rng, rows)
        for index, (key, text) in enumerate(history):
            add(f"h{index:03d}", 0, text, f"h{index:03d}:{key}", "accumulate")

        name, dep = subject["name"], dependency["name"]
        current_owner = subject["owners"][-1]
        dependency_owner = dependency["owners"][-1]
        turns: list[tuple[str | None, str, dict[str, str]]] = [
            (
                "t01",
                (f"We are picking up work on service {name}. Who owns it now, and what is its "
                "current pool size? Return JSON with owner and pool_size."),
                {"owner": current_owner, "pool_size": str(subject["pools"][-1])},
            ),
            (
                "t02",
                "What caused its last incident? Return JSON with cause.",
                {"cause": subject["cause"]},
            ),
            (
                "t03",
                ("What did we decide then, and under which constraint? Return JSON with "
                "decision and constraint."),
                {"decision": subject["decision"], "constraint": subject["constraint"]},
            ),
            (
                "t04",
                ("Which service does it depend on, and who owns that one? Return JSON with "
                "dependency and dependency_owner."),
                {"dependency": dep, "dependency_owner": dependency_owner},
            ),
            (
                "t05",
                ("What is that dependency's current pool size? Return JSON with "
                "dependency_pool_size."),
                {"dependency_pool_size": str(dependency["pools"][-1])},
            ),
            (
                "t06",
                ("What was the outcome of that dependency's last incident? Return JSON with "
                "dependency_outcome. Use \"unknown\" if the record does not say."),
                {"dependency_outcome": "unknown"},
            ),
            (
                None,
                f"Correction, for the record: service {name} is now owned by {new_owner}.",
                {},
            ),
            (
                "t08",
                ("Back to the first service. Who, as its owner, should receive its open "
                "follow-up action, and what is the action? Return JSON with action_owner "
                "and action."),
                {"action_owner": new_owner, "action": subject["action"]},
            ),
            (
                "t09",
                ("Which other service is owned by the dependency's owner and also depends on "
                "that dependency? Return JSON with sibling_service."),
                {"sibling_service": sibling["name"]},
            ),
            (
                "t10",
                ("What was the first service's pool size before the current value? Return "
                "JSON with previous_pool_size."),
                {"previous_pool_size": str(subject["pools"][0])},
            ),
        ]
        switch = None
        if script == "switch":
            turns, switch = _switch_script(rows, long_turns)
        expected_answers: dict[str, dict[str, str]] = {}
        for turn_id, (checkpoint, text, expected) in enumerate(turns):
            if checkpoint is None:
                add(SESSION_ID, turn_id, text, f"work:{turn_id:02d}:correction", "perturb")
            else:
                add(SESSION_ID, turn_id, text, f"work:{turn_id:02d}:{checkpoint}", "reuse",
                    checkpoint)
                expected_answers[checkpoint] = expected

        # Strings that have to be in front of the agent for a turn to be answerable from
        # memory. The in-session correction is not memory: the agent has it in the session.
        turn_evidence = {
            "t01": [current_owner, str(subject["pools"][-1])],
            "t02": [subject["cause"]],
            "t03": [subject["decision"], subject["constraint"]],
            "t04": [dep, dependency_owner],
            "t05": [str(dependency["pools"][-1])],
            "t06": [],
            "t08": [subject["action"]],
            "t09": [sibling["name"]],
            "t10": [str(subject["pools"][0])],
        }
        # Values that were true once and are wrong for the turn that asks.
        turn_obsolete = {
            "t01": [subject["owners"][0], str(subject["pools"][0])],
            "t05": [str(dependency["pools"][0])],
            "t06": sorted({row["outcome"] for row in rows if row["outcome"] is not None}),
            "t08": [subject["owners"][0], current_owner],
            "t09": [rows[3]["name"], rows[4]["name"]],
            "t10": [str(subject["pools"][-1])],
        }
        # For each field, the values an answer must not state beside the right one: an
        # answer that names the sibling and a decoy has not answered.
        turn_competitors = {
            "t01": {"owner": [subject["owners"][0]], "pool_size": [str(subject["pools"][0])]},
            "t05": {"dependency_pool_size": [str(dependency["pools"][0])]},
            "t06": {
                "dependency_outcome": sorted({row["outcome"] for row in rows if row["outcome"]})
            },
            "t08": {"action_owner": [subject["owners"][0], current_owner]},
            "t09": {"sibling_service": [rows[3]["name"], rows[4]["name"], name, dep]},
            "t10": {"previous_pool_size": [str(subject["pools"][-1])]},
        }
        turn_kinds = dict(TURN_KINDS)
        if switch is not None:
            turn_kinds = switch["kinds"]
            turn_evidence = switch["evidence"]
            turn_obsolete = switch["obsolete"]
            turn_competitors = switch["competitors"]
        last_turn = list(expected_answers)[-1]
        durable = tuple(
            ExpectedMemory(memory_id=f"{scenario_id}:{key}", primitive="observation", text=text)
            for key, text in history
        )
        scenarios.append(
            Scenario(
                public=PublicScenario(
                    scenario_id=scenario_id,
                    family=FAMILY,
                    seed=seed,
                    variant=variant,
                    events=tuple(timeline.events),
                    max_agent_steps=max_agent_steps,
                    schema_version=2,
                ),
                evaluator=EvaluatorSpec(
                    expected_answer=expected_answers[last_turn],
                    durable=durable,
                    expected_answers=expected_answers,
                    # Per-turn lists live in ``hidden_world``: a value that is stale for
                    # one turn is the right answer to another.
                    obsolete_values=(),
                    category="working_session",
                ),
                hidden_world={
                    "cognitive_world_schema": "working-session-v1",
                    "services": services,
                    "subject": name,
                    "dependency": dep,
                    "sibling": sibling["name"],
                    "script": script,
                    "long_turns": long_turns,
                    **({"subjects": switch["subjects"]} if switch is not None else {}),
                    "turn_kinds": turn_kinds,
                    "turn_evidence": turn_evidence,
                    "turn_obsolete": turn_obsolete,
                    "turn_competitors": turn_competitors,
                    "checkpoint_read_budgets": {
                        checkpoint: turn_read_budget for checkpoint in expected_answers
                    },
                    "session_id": SESSION_ID,
                },
            )
        )
    return scenarios
