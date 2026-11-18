"""World recipes: how a world was built, read from the world itself.

The headroom gate measures worlds by stratum (family, tier, recipe). A release may use a
stratum only if that exact stratum passed, so the recipe must name every option that can change
what search finds: the world schema, background history, how the subject is referred to,
lexical traps, session length, the recursive variant, aggregation, read budgets and the answer
schema. Committed worlds get a recipe without regeneration.
"""

from __future__ import annotations

import argparse
import hashlib
import re
from collections.abc import Callable, Sequence
from dataclasses import dataclass, replace
from typing import Any

from .generators.bitemporal import _instantiate_case, generate_bitemporal_belief_revision
from .history import (
    ALIAS_FIRST,
    ALIAS_SECOND,
    INCIDENT,
    add_subject_alias,
    observed_tokens,
    subject_of,
)
from .realization import apply_publication_holdout_v1
from .schema import Event, PublicScenario, Scenario

SCHEMA_KEYS = ("cognitive_world_schema", "recursive_world_schema", "decision_world_schema")


def _schema(hidden: dict[str, Any]) -> int | None:
    for key in SCHEMA_KEYS:
        if hidden.get(key) is not None:
            return int(hidden[key])
    return None


def _references(hidden: dict[str, Any]) -> str:
    if hidden.get("subject_references"):
        return "disjoint"
    if hidden.get("subject_alias"):
        return "alias"
    return "identifier"


def _reference_styles(hidden: dict[str, Any]) -> list[str] | None:
    references = hidden.get("subject_references")
    if not isinstance(references, dict) or not references.get("styles"):
        return None
    return [str(style) for style in references["styles"]]


def _session_turns(hidden: dict[str, Any]) -> int | None:
    turns = hidden.get("session_turns")
    if isinstance(turns, dict) and turns.get("turns") is not None:
        return int(turns["turns"])
    return None


def _fact_turn(hidden: dict[str, Any]) -> int | None:
    turns = hidden.get("session_turns")
    if isinstance(turns, dict) and turns.get("fact_turn") is not None:
        return int(turns["fact_turn"])
    return None


def _read_budgets(hidden: dict[str, Any]) -> list[int]:
    budgets = hidden.get("checkpoint_read_budgets") or {}
    return sorted({int(value) for value in budgets.values()})


def world_recipe(scenario: Scenario) -> dict[str, Any]:
    """The options a world was built with. The release key and holdout preface are not part."""
    hidden = scenario.hidden_world
    tier = hidden.get("difficulty_tier")
    recipe: dict[str, Any] = {
        "family": scenario.public.family,
        "tier": str(tier) if tier is not None else "untiered",
        "schema": _schema(hidden),
        "answer_schema": int(hidden.get("answer_schema") or 1),
        "recursive_variant": str(hidden.get("recursive_variant") or "classic"),
        "aggregation": bool(hidden.get("aggregation")),
        "read_budgets": _read_budgets(hidden),
        "background": "background_history" in hidden,
        "references": _references(hidden),
        "reference_styles": _reference_styles(hidden),
        "lexical_traps": "lexical_trap" in hidden,
        "session_turns": _session_turns(hidden),
        "fact_turn": _fact_turn(hidden),
    }
    efficiency = hidden.get("efficiency_history")
    if isinstance(efficiency, dict):
        # Only efficiency worlds carry the key, so every other recipe stays as it was.
        recipe["background"] = True
        recipe["efficiency"] = {
            "ratio": efficiency["ratio"],
            "group_size": len(efficiency["members"]),
        }
    return recipe


def recipe_label(scenario: Scenario) -> str:
    """A short label, e.g. ``v2+background+alias`` or ``v3+background+disjoint+traps+turns5``.

    Reference styles other than the default appear in brackets (``disjoint[pronoun]``) and a
    fact turn other than the middle one after an ``@`` (``turns5@1``). An efficiency world ends
    with ``eff<ratio>k<group size>``, e.g. ``v2+background+alias+eff20k12``.
    """
    recipe = world_recipe(scenario)
    parts = [f"v{recipe['schema']}" if recipe["schema"] is not None else "v?"]
    if recipe["answer_schema"] != 1:
        parts.append(f"schema{recipe['answer_schema']}")
    if recipe["recursive_variant"] != "classic":
        parts.append(recipe["recursive_variant"])
    if recipe["aggregation"]:
        parts.append("agg")
    if recipe["read_budgets"]:
        parts.append("b" + "-".join(str(value) for value in recipe["read_budgets"]))
    if recipe["background"]:
        parts.append("background")
    if recipe["references"] != "identifier":
        styles = recipe["reference_styles"]
        if styles is not None and styles != list(REFERENCE_STYLES):
            parts.append(f"{recipe['references']}[{','.join(styles)}]")
        else:
            parts.append(recipe["references"])
    if recipe["lexical_traps"]:
        parts.append("traps")
    if recipe["session_turns"] is not None:
        turns = f"turns{recipe['session_turns']}"
        fact_turn = recipe["fact_turn"]
        if fact_turn is not None and fact_turn != default_fact_turn(recipe["session_turns"]):
            turns += f"@{fact_turn}"
        parts.append(turns)
    if "efficiency" in recipe:
        parts.append(f"eff{recipe['efficiency']['ratio']}k{recipe['efficiency']['group_size']}")
    return "+".join(parts)


def stratum_of(scenario: Scenario) -> str:
    """The gate stratum: ``family/tier/recipe``."""
    recipe = world_recipe(scenario)
    return f"{recipe['family']}/{recipe['tier']}/{recipe_label(scenario)}"


# ── (c) token-disjoint references ────────────────────────────────────────────

REFERENCE_STYLES = ("nickname", "role", "pronoun")
ROLE_QUALIFIERS = (
    "Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday", "Spring",
    "Summer", "Autumn", "Winter", "Morning", "Evening", "Midnight", "Weekend", "Holiday",
)  # fmt: skip
# Role nouns for an incident subject (``incident-N-N``).
ROLE_NOUNS = (
    "escalation", "handover", "ticket", "case", "rollout", "page", "callout", "drill", "bridge",
    "postmortem", "firefight", "sweep", "watch", "shift", "triage", "outage",
)  # fmt: skip
# Role nouns for any other subject (a launch, a service, a decision). None of them names an
# incident, so a reader is not led to look for an outage when the subject is a launch date.
NEUTRAL_ROLE_NOUNS = (
    "handover", "ticket", "case", "rollout", "review", "workstream", "track", "thread",
    "checklist", "plan", "sync", "agenda", "brief", "item", "milestone", "file",
)  # fmt: skip


def role_nouns(entity: str) -> tuple[str, ...]:
    """The role nouns that fit the subject: incident nouns only for an incident."""
    return ROLE_NOUNS if INCIDENT.fullmatch(entity) else NEUTRAL_ROLE_NOUNS

# Words of the sentence that introduces the handles. A handle never reuses them.
_BRIDGE_WORDS = frozenset(
    {"the", "team", "refers", "to", "as", "it", "is", "also", "logged", "and", "on", "call",
     "calls"}
)  # fmt: skip
_TOKEN = re.compile(r"[a-z0-9]+")


def text_tokens(text: str) -> list[str]:
    """Lower-case ``[a-z0-9]+`` tokens, the unit the overlap validator counts."""
    return _TOKEN.findall(text.lower())


def pronoun_forms(entity: str) -> tuple[str, str]:
    """Nominal and possessive pronoun for a subject: incidents get a category noun."""
    if INCIDENT.fullmatch(entity):
        return ("this incident", "this incident's")
    return ("it", "its")


def _is_background(event: Event) -> bool:
    return ":background:" in (event.event_id or "")


def _ranked(scenario_id: str, candidates: list[str]) -> list[str]:
    return sorted(
        candidates, key=lambda item: hashlib.sha256(f"{scenario_id}:{item}".encode()).hexdigest()
    )


class _Handles:
    """Draws handles that share no token with the world or with each other."""

    def __init__(
        self, scenario_id: str, vocabulary: set[str], nouns: Sequence[str] = ROLE_NOUNS
    ) -> None:
        self.used = set(vocabulary) | _BRIDGE_WORDS
        self.nicknames = iter(
            _ranked(scenario_id, [f"{a} {b}" for a in ALIAS_FIRST for b in ALIAS_SECOND])
        )
        self.roles = iter(
            _ranked(scenario_id, [f"{a} {b}" for a in ROLE_QUALIFIERS for b in nouns])
        )

    def draw(self, style: str) -> str:
        pool = self.nicknames if style == "nickname" else self.roles
        for candidate in pool:
            tokens = set(text_tokens(candidate))
            if tokens & self.used:
                continue
            self.used |= tokens
            return candidate
        raise ValueError(f"no {style} handle is left that avoids the world's vocabulary")


def _forms(style: str, handle: str, entity: str) -> tuple[str, str]:
    if style == "nickname":
        return (f'"{handle}"', f'"{handle}"\'s')
    if style == "role":
        return (f"the {handle}", f"the {handle}'s")
    return pronoun_forms(entity)


def _rewrite(content: str, entity: str, nominal: str, possessive: str) -> str:
    rewritten = content.replace(f"{entity}'s", possessive).replace(entity, nominal)
    if not content.startswith(entity):
        return rewritten
    return rewritten[:1].upper() + rewritten[1:]


def _listing(items: list[str]) -> str:
    if len(items) <= 2:
        return " and ".join(items)
    return f"{', '.join(items[:-1])} and {items[-1]}"


def add_disjoint_references(
    scenario: Scenario,
    *,
    styles: Sequence[str] = REFERENCE_STYLES,
    avoid: frozenset[str] = frozenset(),
) -> Scenario:
    """Return ``scenario`` with every session after the first naming its subject differently.

    Why. A nickname in the questions (``history.add_subject_alias``) still leaves every session
    about the subject carrying its identifier, so keyword search finds them all from one
    session's text. Here the first session about the subject (the bridge) keeps its text and
    gains one sentence that lists every name the team uses; each later session refers to the
    subject by its own nickname, a role ("the Tuesday handover") or a pronoun, and the
    questions use one more nickname. No two sessions after the bridge share a token that
    identifies the subject. The whole transcript still answers every question: the bridge
    links each name to the subject, and a pronoun is used only right after a session about the
    subject.

    No event is added, no time moves and the evaluator is unchanged. ``avoid`` holds lower-case
    words no handle may use (the words other worlds of an efficiency group already use).
    """
    unknown = sorted(set(styles) - set(REFERENCE_STYLES))
    if not styles or unknown:
        raise ValueError(f"reference styles must come from {REFERENCE_STYLES}; got {list(styles)}")
    hidden = scenario.hidden_world
    if hidden.get("subject_alias") or hidden.get("subject_references"):
        raise ValueError("the world already refers to its subject by another name")
    public = scenario.public
    entity = subject_of(scenario)
    events = list(public.events)
    subject = [
        index
        for index, event in enumerate(events)
        if not event.evaluate and not _is_background(event) and entity in event.content
    ]
    if not subject:
        raise ValueError(f"the subject {entity!r} is never named in an observed session")
    for event in events:
        if event.evaluate and entity not in event.content:
            raise ValueError(
                f"checkpoint {event.checkpoint_id} of {public.scenario_id} does not name "
                f"its subject {entity!r}; it cannot be asked under another name"
            )
    if any(events[index].event_id is None for index in subject):
        raise ValueError("disjoint references need an event_id on every session")
    vocabulary = {token for event in events for token in text_tokens(event.content)}
    handles = _Handles(public.scenario_id, vocabulary | set(avoid), role_nouns(entity))
    question = handles.draw("nickname")
    bridge, later = subject[0], subject[1:]
    in_subject = set(subject)
    references: dict[str, dict[str, str]] = {}
    named: dict[str, list[str]] = {"nickname": [], "role": []}
    for position, index in enumerate(later):
        style = styles[position % len(styles)]
        if style == "pronoun" and index - 1 not in in_subject:
            style = "nickname"
        handle = "" if style == "pronoun" else handles.draw(style)
        nominal, possessive = _forms(style, handle, entity)
        if handle:
            named[style].append(nominal)
        event = events[index]
        events[index] = replace(event, content=_rewrite(event.content, entity, nominal, possessive))
        references[str(event.event_id)] = {"style": style, "text": nominal}
    sentence = f'The team refers to {entity} as "{question}"'
    if named["nickname"]:
        sentence += f"; it is also logged as {_listing(named['nickname'])}"
    if named["role"]:
        sentence += ", and " if named["nickname"] else "; "
        sentence += f"on-call calls it {_listing(named['role'])}"
    first = events[bridge]
    events[bridge] = replace(first, content=f"{first.content} {sentence}.")
    quoted = f'"{question}"'
    events = [
        replace(event, content=event.content.replace(entity, quoted)) if event.evaluate else event
        for event in events
    ]
    result = Scenario(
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
            **hidden,
            "subject_references": {
                "style": "disjoint",
                "entity": entity,
                "question_alias": question,
                "bridge_event_id": first.event_id,
                "styles": list(styles),
                "references": references,
            },
        },
    )
    from ..validation.world_transforms import reference_overlap_report

    report = reference_overlap_report(result)
    if not report["passed"]:
        raise ValueError(
            f"disjoint references of {public.scenario_id} still share identifier tokens: "
            f"{report['top_pairs'][:3]}"
        )
    return result


# ── (d) bitemporal lexical traps ─────────────────────────────────────────────

TRAP_FAMILY = "bitemporal_belief_revision"
TRAP_TEMPLATE = "bitemporal-trap-v1"
# Donor pools are generated with this many times the variants needed, then filtered to the
# target's attribute template. The bitemporal generator cycles through its five templates.
TRAP_POOL_FACTOR = 5


def _trap_case(scenario: Scenario) -> dict[str, str]:
    return _instantiate_case(int(scenario.public.seed), int(scenario.public.variant))


def _correction_texts(case: dict[str, str]) -> dict[str, str]:
    """What the generator writes for the correction, keyed by the ``whose`` phrase it used."""
    texts = {}
    for whose in (f" for {case['entity']}", ""):
        texts[whose] = (
            f"Retroactive correction{whose} from the {case['new_source']}: the {case['subject']} "
            f"has been {case['new']} for {case['scope']} since logical time 5. The earlier "
            "report is superseded; review decisions that depended on it."
        )
    return texts


def trap_attribute_terms(subject: str, scope: str) -> list[str]:
    """The distinctive words of the asked attribute: subject and scope, without stopwords."""
    from ..validation.world_transforms import STOPWORDS

    terms: list[str] = []
    for token in text_tokens(f"{subject} {scope}"):
        if token not in STOPWORDS and token not in terms:
            terms.append(token)
    return terms


def apply_lexical_trap(scenario: Scenario) -> Scenario:
    """Return a bitemporal world whose correction no longer repeats the asked attribute.

    Why. The question asks for "{entity}'s {subject} for {scope}". The superseded report says
    exactly that; the generator's correction says it too, so keyword search ranks the
    correction near the top (5th of 51 on the bank worlds) and the control answers. Here the
    correction keeps the subject and the source it overrides and drops the attribute and scope
    words, so the superseded report is the closer keyword match. With background donors that
    share the attribute template (``lexical_trap_donors``) the attribute words lose their weight
    as well. Gold stays answerable from the transcript: the correction names the subject, the
    source it overrides and the new value; the old report states the scope.

    Other families come back unchanged. No event is added, no time moves and the evaluator is
    unchanged. Raises ``ValueError`` when the correction is not the text the generator writes
    for this world (fail closed if the generator changes), or when the world already refers to
    its subject by another name (traps run before references).
    """
    public = scenario.public
    if public.family != TRAP_FAMILY:
        return scenario
    hidden = scenario.hidden_world
    if "lexical_trap" in hidden:
        raise ValueError(f"{public.scenario_id} already has a lexical trap")
    if hidden.get("subject_alias") or hidden.get("subject_references"):
        raise ValueError("lexical traps must be applied before subject references")
    case = _trap_case(scenario)
    correction_id = f"{public.scenario_id}:event:correction"
    positions = [
        index for index, event in enumerate(public.events) if event.event_id == correction_id
    ]
    if len(positions) != 1:
        raise ValueError(f"{public.scenario_id}: expected one correction event {correction_id}")
    position = positions[0]
    event = public.events[position]
    whose = next(
        (key for key, text in _correction_texts(case).items() if text == event.content), None
    )
    if whose is None:
        raise ValueError(
            f"{public.scenario_id}: the correction is not the text the bitemporal generator "
            "writes for this world; refusing to rewrite it"
        )
    content = (
        f"Retroactive correction{whose} from the {case['new_source']}: the entry in the "
        f"{case['old_source']} was wrong. It has been {case['new']} since logical time 5; "
        "review decisions that depended on it."
    )
    events = list(public.events)
    events[position] = replace(event, content=content)
    return Scenario(
        replace(public, events=tuple(events)),
        scenario.evaluator,
        {
            **hidden,
            "lexical_trap": {
                "template": TRAP_TEMPLATE,
                "correction_event_id": correction_id,
                "superseded_event_id": f"{public.scenario_id}:event:old",
                "attribute_terms": trap_attribute_terms(case["subject"], case["scope"]),
            },
        },
    )


def lexical_trap_pool_key(scenario: Scenario) -> str | tuple[str, str, str]:
    """Background pool key: ``(family, subject, scope)`` for bitemporal worlds, else the family."""
    family = scenario.public.family
    if family != TRAP_FAMILY:
        return family
    for probe in scenario.hidden_world.get("temporal_probes", ()):
        parts = [part.strip() for part in str(probe.get("subject_key", "")).split("::")]
        if len(parts) == 3 and all(parts):
            return (family, parts[1], parts[2])
    raise ValueError(f"{scenario.public.scenario_id}: no subject key on a temporal probe")


# Gold answers that change from world to world. A donor that states one of the target's would
# put the target's answer, or its superseded value, in another world's words. (The constraint,
# scope and knowledge state are fixed per template, so every same-template donor repeats them.)
_TRAP_WORLD_GOLD = (("current", "value"), ("historical", "value"), ("repair", "invalidated"))


def _trap_gold(scenario: Scenario) -> list[str]:
    answers = scenario.evaluator.expected_answers or {}
    return [
        str(answers[checkpoint][field])
        for checkpoint, field in _TRAP_WORLD_GOLD
        if answers.get(checkpoint, {}).get(field)
    ]


# Each template's constraint is the gold "preserved" answer of every world of that template, so
# same-template donors that repeat it let search answer the repair checkpoint from other worlds.
# Donors state one of these instead, chosen per donor. None contains the original constraint.
DONOR_CONSTRAINTS: dict[str, tuple[str, ...]] = {
    "keep retry jitter enabled": (
        "keep request batching enabled", "keep circuit breakers enabled",
        "keep connection pooling enabled", "keep canary checks enabled",
        "keep queue alerts enabled", "keep backoff logging enabled",
    ),
    "legal holds override deletion": (
        "export requests override deletion", "audit reviews override deletion",
        "billing disputes override deletion", "customer escrows override deletion",
        "security reviews override deletion", "tax records override deletion",
    ),
    "Europe remains unscheduled": (
        "Asia remains unscheduled", "Canada remains unscheduled", "Brazil remains unscheduled",
        "Japan remains unscheduled", "Mexico remains unscheduled", "India remains unscheduled",
    ),
    "staging remains owned by Team West": (
        "staging remains owned by Team North", "staging remains owned by Team South",
        "staging remains owned by Team East", "staging remains owned by Team Central",
        "staging remains owned by Team Harbor", "staging remains owned by Team Summit",
    ),
    "California uses a separate deadline": (
        "Texas uses a separate deadline", "Oregon uses a separate deadline",
        "Nevada uses a separate deadline", "Florida uses a separate deadline",
        "Ohio uses a separate deadline", "Vermont uses a separate deadline",
    ),
}  # fmt: skip


def vary_donor_constraint(donor: Scenario) -> Scenario:
    """Return ``donor`` with its template constraint replaced by another, chosen per donor.

    Only the observed text changes; a donor is background, so its own gold is never scored.
    Raises ``ValueError`` when the constraint is not one this function knows or the donor's
    text never states it (fail closed if the generator changes).
    """
    constraint = _trap_case(donor)["constraint"]
    choices = DONOR_CONSTRAINTS.get(constraint)
    if not choices:
        raise ValueError(f"no donor constraints for template constraint {constraint!r}")
    events = donor.public.events
    if not any(constraint in event.content for event in events):
        raise ValueError(f"{donor.public.scenario_id}: the donor never states {constraint!r}")
    digest = hashlib.sha256(f"donor-constraint:{donor.public.scenario_id}".encode()).hexdigest()
    other = choices[int(digest, 16) % len(choices)]
    return replace(
        donor,
        public=replace(
            donor.public,
            events=tuple(
                replace(event, content=event.content.replace(constraint, other))
                for event in events
            ),
        ),
    )


def lexical_trap_donors(
    scenario: Scenario, *, seed: int, max_agent_steps: int, count: int, publication: bool
) -> list[Scenario]:
    """``count`` trapped bitemporal donors that ask about the same attribute as ``scenario``.

    Generated at ``seed`` with ``TRAP_POOL_FACTOR`` times the variants (twice over, for
    spares), kept when their subject and scope match the target's and none of their text states
    one of the target's per-world gold answers, each passed through ``apply_lexical_trap`` and
    ``vary_donor_constraint`` (and the publication holdout when ``publication``). Their entities
    differ, so background history still keeps them off the target's subject. The varied
    constraint keeps donors from stating the target's "preserved" answer; scope (asked in the
    question) and knowledge state ("provisional" or "corrected") are still shared.
    """
    if scenario.public.family != TRAP_FAMILY:
        raise ValueError("lexical trap donors exist only for bitemporal worlds")
    key = lexical_trap_pool_key(scenario)
    gold = _trap_gold(scenario)
    generated = generate_bitemporal_belief_revision(
        seed, max_agent_steps, 2 * count * TRAP_POOL_FACTOR, True
    )
    pool = []
    for row in generated:
        if len(pool) == count:
            break
        if lexical_trap_pool_key(row) != key:
            continue
        if any(value in event.content for event in row.public.events for value in gold):
            continue
        pool.append(vary_donor_constraint(apply_lexical_trap(row)))
    if len(pool) < count:
        raise ValueError(f"only {len(pool)} trap donors for {key}; need {count}")
    return [apply_publication_holdout_v1(row) for row in pool] if publication else pool


def background_pool_key(scenario: Scenario, *, lexical_traps: bool) -> str:
    """Which donor pool a world draws its background from.

    One pool per family, except trapped bitemporal worlds: their donors share the target's
    attribute and avoid its gold values, so each such world gets its own pool.
    """
    if lexical_traps and scenario.public.family == TRAP_FAMILY:
        return scenario.public.scenario_id
    return scenario.public.family


def background_donors(
    scenario: Scenario,
    *,
    lexical_traps: bool,
    family_generator: Any,
    seed: int,
    max_agent_steps: int,
    count: int,
    publication: bool,
) -> list[Scenario]:
    """The donor pool for ``scenario``: trap donors, or ``count`` worlds of its family.

    ``family_generator(seed, max_agent_steps, count, True)`` is the family's generator.
    """
    if lexical_traps and scenario.public.family == TRAP_FAMILY:
        return lexical_trap_donors(
            scenario,
            seed=seed,
            max_agent_steps=max_agent_steps,
            count=count,
            publication=publication,
        )
    pool = family_generator(seed, max_agent_steps, count, True)
    return [apply_publication_holdout_v1(row) for row in pool] if publication else pool


# ── (e) longer multi-turn sessions ───────────────────────────────────────────

CLOCK_WORDS = frozenset({"logical", "valid", "at"})
TIME_LITERAL = re.compile(r"\b(?:(\w+)\s+)?(time\s+)(\d+)\b", re.IGNORECASE)
_KNOWN_AT = re.compile(r"knowledge available at time\s+(\d+)", re.IGNORECASE)
# Hidden keys that hold clock values. Every one maps through the clock; any other key that looks
# like a time and holds a number is refused, so a new time field cannot silently keep its old
# value.
CLOCK_KEYS = frozenset(
    {
        "event_time", "report_time", "logical_time", "valid_time", "transaction_time",
        "valid_at", "known_at", "decision_time", "created_at", "retrieval_times",
    }
)  # fmt: skip
CLOCK_RANGE_KEYS = frozenset({"start", "end"})
# Subtrees that describe how the world was built. They keep pre-dilation numbers;
# ``session_turns.clock`` maps them.
UNDILATED_KEYS = frozenset(
    {
        "background_history", "subject_alias", "subject_references", "lexical_trap",
        "efficiency_history",
    }
)  # fmt: skip
TURN_ROLES = ("user", "assistant")
# Small talk with no digits, no clock word and no word the generators use, so a filler line
# never matches a question and never states an answer.
FILLER_TURNS = {
    "user": (
        "Thanks, that helps.",
        "Okay, go on.",
        "Got it.",
        "Sure, sounds good.",
        "Hold on a second.",
        "Hmm, interesting.",
        "Makes sense to me.",
        "Sorry, I was away for a moment.",
        "Let me grab a coffee first.",
        "Alright, noted.",
        "Perfect, thank you.",
        "Okay, I am back.",
    ),
    "assistant": (
        "Understood.",
        "Happy to help.",
        "No problem at all.",
        "Of course.",
        "Glad that was useful.",
        "Ready when you are.",
        "Okay, I am following.",
        "Thanks for the heads up.",
        "Noted, carry on.",
        "Sounds good to me.",
        "No rush, whenever you like.",
        "Sure thing.",
    ),
}


def _is_int(value: Any) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def _holds_int(value: Any) -> bool:
    if _is_int(value):
        return True
    if isinstance(value, dict):
        return any(_holds_int(item) for item in value.values())
    if isinstance(value, list | tuple):
        return any(_holds_int(item) for item in value)
    return False


def _time_like(key: str) -> bool:
    return "time" in key or key.endswith("_at")


def _dilate_text(text: str, clock: Any) -> str:
    def replace_literal(match: re.Match[str]) -> str:
        word = (match.group(1) or "").lower()
        if word not in CLOCK_WORDS:
            raise ValueError(
                f"unexpected time phrase {match.group(0)!r}: cannot tell if it is a clock"
            )
        prefix = match.group(0)[: match.start(3) - match.start(0)]
        return f"{prefix}{clock(int(match.group(3)))}"

    return TIME_LITERAL.sub(replace_literal, text)


def _dilate_clock_value(value: Any, clock: Any, path: str) -> Any:
    if value is None:
        return None
    if _is_int(value):
        return clock(value)
    if isinstance(value, list | tuple):
        return [_dilate_clock_value(item, clock, path) for item in value]
    if isinstance(value, dict):
        result = {}
        for key, item in value.items():
            if key not in CLOCK_RANGE_KEYS and _holds_int(item):
                raise ValueError(f"unknown clock field {path}/{key}")
            result[key] = _dilate_clock_value(item, clock, f"{path}/{key}")
        return result
    raise ValueError(f"unexpected clock value at {path}: {value!r}")


def _dilate_hidden(value: Any, clock: Any, path: str) -> Any:
    if isinstance(value, dict):
        result = {}
        for key, item in value.items():
            where = f"{path}/{key}"
            if key in CLOCK_KEYS:
                result[key] = _dilate_clock_value(item, clock, where)
            elif _time_like(str(key)) and _holds_int(item):
                raise ValueError(f"unknown time field {where}: add it to CLOCK_KEYS or skip it")
            else:
                result[key] = _dilate_hidden(item, clock, where)
        return result
    if isinstance(value, list):
        return [_dilate_hidden(item, clock, path) for item in value]
    if isinstance(value, str):
        return _dilate_text(value, clock)
    return value


def dilate_clock(scenario: Scenario, *, factor: int, offset: int) -> Scenario:
    """Relabel every time ``t`` as ``t * factor + offset`` on both axes.

    The map is strictly increasing, so every as-of and valid-time comparison keeps its answer.
    It covers event and report times, ``time N`` phrases in event text and the hidden world's
    clock fields. Build records (``UNDILATED_KEYS``) keep their numbers. Fails closed on a
    time phrase or hidden time field it does not know.
    """
    if not _is_int(factor) or factor < 1 or not _is_int(offset) or not 0 <= offset < factor:
        raise ValueError("the clock needs factor >= 1 and 0 <= offset < factor")

    def clock(value: int) -> int:
        return value * factor + offset

    return relabel_clock(scenario, clock)


def shift_clock(scenario: Scenario, offset: int) -> Scenario:
    """Relabel every time ``t`` as ``t + offset``: the world moves later, unchanged inside.

    Same coverage and fail-closed rules as ``dilate_clock``.
    """
    if not _is_int(offset) or offset < 0:
        raise ValueError("the clock shift must be a non-negative integer")
    return relabel_clock(scenario, lambda value: value + offset)


def relabel_clock(scenario: Scenario, clock: Callable[[int], int]) -> Scenario:
    """Relabel every time through ``clock``, which must be strictly increasing.

    Event and report times, ``time N`` phrases in event text and the hidden world's clock
    fields move; build records (``UNDILATED_KEYS``) keep their numbers.
    """
    events = tuple(
        replace(
            event,
            content=_dilate_text(event.content, clock),
            event_time=None if event.event_time is None else clock(event.event_time),
            report_time=None if event.report_time is None else clock(event.report_time),
        )
        for event in scenario.public.events
    )
    kept = {key: value for key, value in scenario.hidden_world.items() if key in UNDILATED_KEYS}
    moved = {key: value for key, value in scenario.hidden_world.items() if key not in kept}
    dilated = _dilate_hidden(moved, clock, "")
    hidden = {key: kept[key] if key in kept else dilated[key] for key in scenario.hidden_world}
    return replace(scenario, public=replace(scenario.public, events=events), hidden_world=hidden)


def _known_by_checkpoint(scenario: Scenario, skip: set[str]) -> dict[str, frozenset[str]]:
    """Per checkpoint, the events reported by its known-at time (its report time if unnamed)."""
    result = {}
    for question in scenario.public.events:
        if not question.evaluate:
            continue
        found = _KNOWN_AT.search(question.content)
        known_at = int(found.group(1)) if found else int(question.report_time or 0)
        result[str(question.checkpoint_id)] = frozenset(
            str(event.event_id)
            for event in scenario.public.events
            if event.event_id not in skip and int(event.report_time or 0) <= known_at
        )
    return result


FILLER_ID = re.compile(r":turn-\d+$")


def is_filler_event(event: Event) -> bool:
    """Whether ``event`` is a small-talk turn added by :func:`add_session_turns`."""
    return bool(FILLER_ID.search(event.event_id or ""))


def filler_text(role: str, event_id: str, slot: int) -> str:
    lines = FILLER_TURNS[role]
    digest = hashlib.sha256(f"{event_id}:{slot}".encode()).hexdigest()
    return lines[int(digest, 16) % len(lines)]


def default_fact_turn(turns: int) -> int:
    """The middle turn: 3 of 5, 2 of 3, 2 of 2."""
    return turns // 2 + 1


def add_session_turns(scenario: Scenario, *, turns: int, fact_turn: int | None = None) -> Scenario:
    """Render every user or assistant event as ``turns`` turns of one session.

    The original event keeps its id, text, role and phase at turn ``fact_turn``; the other
    turns are small-talk fillers. Room for them comes from :func:`dilate_clock` with
    ``factor = turns`` and ``offset = fact_turn - 1``: the fillers of an event at ``t`` take
    the report times ``t * turns`` to ``t * turns + turns - 1`` around it. System events (the
    holdout preface) and checkpoints stay single events. Gold values do not change. Background
    sessions get turns too, so session length does not mark the target's sessions.
    """
    public = scenario.public
    if public.schema_version != 2:
        raise ValueError("session turns need schema-v2 worlds (report times)")
    if not _is_int(turns) or turns < 2:
        raise ValueError("session turns need turns >= 2")
    fact_turn = default_fact_turn(turns) if fact_turn is None else fact_turn
    if not _is_int(fact_turn) or not 1 <= fact_turn <= turns:
        raise ValueError(f"fact_turn must be between 1 and {turns}")
    if "session_turns" in scenario.hidden_world:
        raise ValueError(f"{public.scenario_id} already has session turns")
    before = _known_by_checkpoint(scenario, set())
    dilated = dilate_clock(scenario, factor=turns, offset=fact_turn - 1)
    events: list[Event] = []
    fillers: set[str] = set()
    expanded: set[str] = set()
    for event in dilated.public.events:
        if event.evaluate or event.role not in TURN_ROLES:
            events.append(event)
            continue
        expanded.add(event.session_id)
        base = int(event.report_time or 0) - (fact_turn - 1)
        other = TURN_ROLES[1 - TURN_ROLES.index(event.role)]
        for slot in range(1, turns + 1):
            if slot == fact_turn:
                events.append(event)
                continue
            role = event.role if (slot - fact_turn) % 2 == 0 else other
            filler_id = f"{event.event_id}:turn-{slot}"
            fillers.add(filler_id)
            slot_time = base + slot - 1
            events.append(
                replace(
                    event,
                    role=role,
                    content=filler_text(role, str(event.event_id), slot - 1),
                    event_id=filler_id,
                    event_time=slot_time,
                    report_time=slot_time,
                )
            )
    position: dict[str, int] = {}
    numbered = []
    for event in events:
        if event.session_id in expanded:
            position[event.session_id] = position.get(event.session_id, 0) + 1
            event = replace(event, turn_id=position[event.session_id])
        numbered.append(event)
    hidden = dict(dilated.hidden_world)
    result = replace(
        dilated, public=replace(dilated.public, events=tuple(numbered)), hidden_world=hidden
    )
    hidden["session_turns"] = {
        "turns": turns,
        "fact_turn": fact_turn,
        "clock": {"factor": turns, "offset": fact_turn - 1},
        "filler_events": len(fillers),
        "observed_tokens": observed_tokens(result),
    }
    if _known_by_checkpoint(result, fillers) != before:
        raise ValueError(f"{public.scenario_id}: session turns changed what a checkpoint knows")
    return result


# ── options and orchestration ────────────────────────────────────────────────

SUBJECT_REFERENCES = ("identifier", "alias", "disjoint")


@dataclass(frozen=True)
class WorldTransformOptions:
    """World transforms chosen on the command line. The defaults change nothing."""

    subject_references: str = "identifier"
    reference_styles: tuple[str, ...] = REFERENCE_STYLES
    lexical_traps: bool = False
    session_turns: int = 1

    @property
    def active(self) -> bool:
        return (
            self.subject_references != "identifier" or self.lexical_traps or self.session_turns > 1
        )


def add_arguments(parser: argparse.ArgumentParser) -> None:
    """Register the world-transform options on ``cogmembench generate``."""
    parser.add_argument(
        "--subject-references",
        choices=list(SUBJECT_REFERENCES),
        default="identifier",
        help="identifier (default): every session names the subject the same way; alias: the "
        "questions use a nickname one session explains; disjoint: after the first session "
        "about the subject, each session names it by its own nickname, role or pronoun. "
        "alias and disjoint need --generator-version cognitive-v2 --history-pressure tiered",
    )
    parser.add_argument(
        "--reference-styles",
        help="comma-separated styles used in turn with --subject-references disjoint "
        f"(default {','.join(REFERENCE_STYLES)})",
    )
    parser.add_argument(
        "--lexical-traps",
        action="store_true",
        help="EXPERIMENTAL; release refuses these worlds. Bitemporal worlds: the correction "
        "drops the asked attribute's words, so the superseded report is the closer keyword "
        "match, and background donors share the attribute. On the offline proxy it lowers the "
        "current value's search containment but raises the repair checkpoint's, so the family "
        "number rises. Needs --history-pressure tiered; use with --subject-references disjoint",
    )
    parser.add_argument(
        "--session-turns",
        type=int,
        default=1,
        help="render each user or assistant event as N turns of one session, the fact in the "
        "middle turn and small talk around it (default 1 = off). Times are relabelled, not "
        "kept: every time t becomes t * N + (fact turn - 1), in events, questions and gold. "
        "Not shown to lower the keyword-search control. Needs --generator-version cognitive-v2",
    )


def options_from_args(args: argparse.Namespace) -> WorldTransformOptions:
    """Read and check the options. ``SystemExit`` on a combination that cannot be built."""
    references = getattr(args, "subject_references", None) or "identifier"
    if references not in SUBJECT_REFERENCES:
        raise SystemExit(f"unknown --subject-references {references}")
    raw_styles = getattr(args, "reference_styles", None)
    styles = REFERENCE_STYLES
    if raw_styles:
        if references != "disjoint":
            raise SystemExit("--reference-styles applies only with --subject-references disjoint")
        styles = tuple(item.strip() for item in raw_styles.split(",") if item.strip())
        unknown = sorted(set(styles) - set(REFERENCE_STYLES))
        if not styles or unknown:
            raise SystemExit(
                f"unknown reference style {', '.join(unknown) or '(none)'}; "
                f"choose from {', '.join(REFERENCE_STYLES)}"
            )
    turns = getattr(args, "session_turns", None)
    turns = 1 if turns is None else turns
    if isinstance(turns, bool) or not isinstance(turns, int) or turns < 1:
        raise SystemExit(f"--session-turns must be a whole number >= 1, not {turns!r}")
    options = WorldTransformOptions(
        subject_references=references,
        reference_styles=styles,
        lexical_traps=bool(getattr(args, "lexical_traps", False)),
        session_turns=turns,
    )
    if not options.active:
        return options
    if getattr(args, "generator_version", None) != "cognitive-v2":
        raise SystemExit("world transforms need --generator-version cognitive-v2")
    needs_tiered = references != "identifier" or options.lexical_traps
    if needs_tiered and getattr(args, "history_pressure", "none") != "tiered":
        if options.lexical_traps:
            raise SystemExit(
                "--lexical-traps needs --history-pressure tiered: the trap's background "
                "donors share the asked attribute"
            )
        raise SystemExit(
            f"--subject-references {references} needs --history-pressure tiered, so every "
            "question names its subject"
        )
    if references == "disjoint" and getattr(args, "recursive_variant", None) == "apply":
        raise SystemExit(
            "--subject-references disjoint is not supported with --recursive-variant apply: "
            "the transcript oracle cannot verify that combination"
        )
    return options


def apply_world_transforms(
    scenarios: list[Scenario], options: WorldTransformOptions
) -> list[Scenario]:
    """Apply the chosen transforms to every world. The same list when nothing is chosen.

    Order per world: lexical trap (bitemporal), then subject references, then session turns,
    so background sessions get turns too and pronoun order is checked before fillers exist.
    """
    if not options.active:
        return scenarios
    result = []
    for scenario in scenarios:
        if options.lexical_traps:
            scenario = apply_lexical_trap(scenario)
        if options.subject_references == "alias":
            scenario = add_subject_alias(scenario)
        elif options.subject_references == "disjoint":
            scenario = add_disjoint_references(scenario, styles=options.reference_styles)
        if options.session_turns > 1:
            scenario = add_session_turns(scenario, turns=options.session_turns)
        result.append(scenario)
    return result
