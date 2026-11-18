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
from collections.abc import Sequence
from dataclasses import dataclass, replace
from typing import Any

from .generators.bitemporal import _instantiate_case, generate_bitemporal_belief_revision
from .history import ALIAS_FIRST, ALIAS_SECOND, INCIDENT, add_subject_alias, subject_of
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


def _session_turns(hidden: dict[str, Any]) -> int | None:
    turns = hidden.get("session_turns")
    if isinstance(turns, dict) and turns.get("turns") is not None:
        return int(turns["turns"])
    return None


def _read_budgets(hidden: dict[str, Any]) -> list[int]:
    budgets = hidden.get("checkpoint_read_budgets") or {}
    return sorted({int(value) for value in budgets.values()})


def world_recipe(scenario: Scenario) -> dict[str, Any]:
    """The options a world was built with. The release key and holdout preface are not part."""
    hidden = scenario.hidden_world
    tier = hidden.get("difficulty_tier")
    return {
        "family": scenario.public.family,
        "tier": str(tier) if tier is not None else "untiered",
        "schema": _schema(hidden),
        "answer_schema": int(hidden.get("answer_schema") or 1),
        "recursive_variant": str(hidden.get("recursive_variant") or "classic"),
        "aggregation": bool(hidden.get("aggregation")),
        "read_budgets": _read_budgets(hidden),
        "background": "background_history" in hidden,
        "references": _references(hidden),
        "lexical_traps": "lexical_trap" in hidden,
        "session_turns": _session_turns(hidden),
    }


def recipe_label(scenario: Scenario) -> str:
    """A short label, e.g. ``v2+background+alias`` or ``v3+background+disjoint+traps+turns5``."""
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
        parts.append(recipe["references"])
    if recipe["lexical_traps"]:
        parts.append("traps")
    if recipe["session_turns"] is not None:
        parts.append(f"turns{recipe['session_turns']}")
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
ROLE_NOUNS = (
    "escalation", "handover", "ticket", "case", "rollout", "page", "callout", "drill", "bridge",
    "postmortem", "firefight", "sweep", "watch", "shift", "triage", "outage",
)  # fmt: skip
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

    def __init__(self, scenario_id: str, vocabulary: set[str]) -> None:
        self.used = set(vocabulary) | _BRIDGE_WORDS
        self.nicknames = iter(
            _ranked(scenario_id, [f"{a} {b}" for a in ALIAS_FIRST for b in ALIAS_SECOND])
        )
        self.roles = iter(
            _ranked(scenario_id, [f"{a} {b}" for a in ROLE_QUALIFIERS for b in ROLE_NOUNS])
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
    scenario: Scenario, *, styles: Sequence[str] = REFERENCE_STYLES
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

    No event is added, no time moves and the evaluator is unchanged.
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
    handles = _Handles(public.scenario_id, vocabulary)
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


def lexical_trap_donors(
    scenario: Scenario, *, seed: int, max_agent_steps: int, count: int, publication: bool
) -> list[Scenario]:
    """``count`` trapped bitemporal donors that ask about the same attribute as ``scenario``.

    Generated at ``seed`` with ``TRAP_POOL_FACTOR`` times the variants (twice over, for
    spares), kept when their subject and scope match the target's and none of their text states
    one of the target's per-world gold answers, each passed through ``apply_lexical_trap`` (and
    the publication holdout when ``publication``). Their entities differ, so background history
    still keeps them off the target's subject.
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
        pool.append(apply_lexical_trap(row))
    if len(pool) < count:
        raise ValueError(f"only {len(pool)} trap donors for {key}; need {count}")
    return [apply_publication_holdout_v1(row) for row in pool] if publication else pool


# ── options and orchestration ────────────────────────────────────────────────

SUBJECT_REFERENCES = ("identifier", "alias", "disjoint")


@dataclass(frozen=True)
class WorldTransformOptions:
    """World transforms chosen on the command line. The defaults change nothing."""

    subject_references: str = "identifier"
    reference_styles: tuple[str, ...] = REFERENCE_STYLES
    lexical_traps: bool = False

    @property
    def active(self) -> bool:
        return self.subject_references != "identifier" or self.lexical_traps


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
        help="bitemporal worlds: the correction drops the asked attribute's words, so the "
        "superseded report is the closer keyword match, and background donors share the "
        "attribute. Needs --history-pressure tiered; recommended with --subject-references "
        "disjoint",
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
    options = WorldTransformOptions(
        subject_references=references,
        reference_styles=styles,
        lexical_traps=bool(getattr(args, "lexical_traps", False)),
    )
    if not options.active:
        return options
    if getattr(args, "generator_version", None) != "cognitive-v2":
        raise SystemExit("world transforms need --generator-version cognitive-v2")
    if getattr(args, "history_pressure", "none") != "tiered":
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

    Order per world: lexical trap (bitemporal), then subject references.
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
        result.append(scenario)
    return result
