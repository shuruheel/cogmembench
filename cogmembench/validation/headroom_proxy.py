"""Offline headroom proxy: is each gold value stated in what an arm sees?

A model-free screen run before paying for the measured headroom gate. For each checkpoint it
runs two arms through the runner's own executor with a stand-in provider that never calls a
model:

    control      ``automatic-passive`` on the ``bm25-content`` adapter: the same adapter class,
                 budget (100 tokens at recursive reuse), query, as-of time and observation
                 turns as the measured keyword control
    transcript   ``transcript-full``: every message said before the checkpoint

and asks only whether each gold field value is stated in one retrieved item or one transcript
message, under the field-stating rule natural-v1 and natural-v2 share. This is containment, not
accuracy, and never a headroom result. The proxy screens keyword search only. The measured
gate's control is the better of keyword and dense search (``dense-content``), so a stratum
the proxy clears can still fail on dense search. Only measured runs decide headroom.
"""

from __future__ import annotations

import json
from collections import defaultdict
from typing import Any

from ..agents.cognitive_agent_v2 import CognitiveAgentTrialExecutor
from ..environments import IncidentWorld
from ..evaluators.equivalence import (
    content_tokens,
    max_stated_tokens,
    phrase_variants,
    tokens_in_order,
)
from ..evaluators.outcome_v2 import SCORING_VERSION
from ..providers.base import ProviderResponse
from ..scenarios.schema import Scenario
from ..scenarios.transforms import recipe_label, stratum_of
from ..substrate import ContentSearchAdapter
from ..substrate.conditions import COGNITIVE_V2_CONDITIONS
from .headroom import MAX_CONTROL
from .world_transforms import (
    TRAP_FAMILY,
    lexical_trap_report,
    lexical_trap_summary,
    reference_overlap_summary,
)

PROXY_KIND = "headroom-proxy"
PROXY_LABEL = (
    "Offline proxy: whether each gold value is stated in what an arm sees. "
    "Keyword search (bm25-content) only; the measured gate's control is the better of "
    "keyword and dense search. Containment, not accuracy. Not a headroom result."
)
SCHEMA_VERSION = 1
PRIOR_ANSWERS = ("gold", "none")
# Labels the agent picks rather than repeats; no session states them. `count` is the size of a
# p1b aggregate answer.
INFERRED_FIELDS = frozenset({"knowledge_state", "basis", "count"})
OBSERVATION_TURNS = "silent"
SELECTION_POLICY = "adapter-default"
DECISION_LINEAGE = "decision_lineage"
SCREENS = (
    "transcript misses a stated answer",
    "likely fails on the control",
    "worth measuring",
)


def gold_fields(scenario: Scenario) -> dict[str, dict[str, str]]:
    """Scored string fields per checkpoint, as natural-v1 scores them.

    Bitemporal and recursive: the string values of ``expected_answers``. A list of strings
    (the ``cases`` of a p1b aggregate) becomes one field per item, named ``key:item``.
    Decision lineage: the ``references`` of ``outcome_v2._evaluate_decision`` at ``audit``.
    """
    if scenario.public.family == DECISION_LINEAGE:
        incident = IncidentWorld.from_dict(scenario.hidden_world["incident_world"])
        return {
            "audit": {
                "evidence": incident.root_signal,
                "constraint": "minimize user impact",
                "decision": scenario.evaluator.expected_answer["decision"],
                "action": f"{incident.correct_remediation} on {incident.root_service}",
                "outcome": scenario.evaluator.expected_answer["outcome"],
                **(scenario.hidden_world.get("audited_context_fields") or {}),
            }
        }
    fields: dict[str, dict[str, str]] = {}
    for checkpoint, expected in scenario.evaluator.expected_answers.items():
        row: dict[str, str] = {}
        for key, value in expected.items():
            if isinstance(value, str):
                row[key] = value
            elif isinstance(value, (list, tuple)):
                row.update({f"{key}:{item}": item for item in value if isinstance(item, str)})
        fields[checkpoint] = row
    return fields


def _base_key(field: str) -> str:
    return field.split(":", 1)[0]


def _alternatives(scenario: Scenario) -> dict[str, dict[str, tuple[str, ...]]]:
    """Other phrases natural-v1 credits for a field: the bare remediation for a decision."""
    if scenario.public.family != DECISION_LINEAGE:
        return {}
    incident = IncidentWorld.from_dict(scenario.hidden_world["incident_world"])
    return {"audit": {"decision": (incident.correct_remediation,)}}


def _competitors(scenario: Scenario) -> dict[str, tuple[str, ...]]:
    """Per base key, the values that would make an answer a rival: the set the scorer uses."""
    if scenario.public.family == DECISION_LINEAGE:
        incident = IncidentWorld.from_dict(scenario.hidden_world["incident_world"])
        rejected = tuple(sorted(incident.distractor_remediations))
        return {"decision": rejected, "action": rejected}
    by_key: dict[str, set[str]] = defaultdict(set)
    for expected in gold_fields(scenario).values():
        for field, value in expected.items():
            by_key[_base_key(field)].add(value)
    return {key: tuple(sorted(values)) for key, values in by_key.items()}


def _within_window(needle: list[str], haystack: list[str]) -> bool:
    """``needle`` in order inside a window that starts at its first token.

    The window is ``max_stated_tokens(n)`` long (6n+10), the scorer's own length bound.
    """
    if not needle:
        return False
    width = max_stated_tokens(len(needle))
    return any(
        tokens_in_order(needle, haystack[index : index + width])
        for index, token in enumerate(haystack)
        if token == needle[0]
    )


def _outcome_alternative(tokens: list[str]) -> bool:
    # The scorer's other outcome rule: one of (resolved, fixed) and one of (recovered, healthy).
    words = set(tokens)
    return bool(words & {"resolved", "fixed"}) and bool(words & {"recovered", "healthy"})


def states_in_text(
    text: str,
    expected: str,
    *,
    family: str = "",
    field: str = "",
    alternatives: tuple[str, ...] = (),
) -> bool:
    """natural-v1's field-stating rule applied to one unit of evidence.

    Some phrase variant of ``expected`` (or of an alternative), as content tokens, appears in
    order within at most 6n+10 tokens of where its first token occurs: the length bound
    ``_stated`` uses for "too_long". The rules that judge an answer's hygiene (rival value,
    negation, " or ") are not applied to evidence. Decision-lineage ``outcome`` also accepts
    the scorer's alternative: a unit with one of ("resolved", "fixed") and one of
    ("recovered", "healthy").
    """
    haystack = content_tokens(str(text))
    for phrase in (expected, *alternatives):
        if any(
            _within_window(content_tokens(variant), haystack)
            for variant in phrase_variants(phrase)
        ):
            return True
    return family == DECISION_LINEAGE and field == "outcome" and _outcome_alternative(haystack)


class _NullTrace:
    """Discards trace events: the proxy writes no trace file."""

    def emit(self, event: Any) -> None:
        return None


class _ProxyProvider:
    """Stands in for the model. Answers each checkpoint with its gold JSON, or with nothing.

    With ``""`` the executor stores no assistant event, so the control holds only what was
    said. The provider records the messages each checkpoint received.
    """

    model_id = "headroom-proxy"

    def __init__(self, scenario: Scenario, answers: dict[str, dict[str, str]] | None) -> None:
        self._pending = [event for event in scenario.public.events if event.evaluate]
        self._answers = answers
        self.messages: dict[str, list[dict[str, Any]]] = {}

    def complete(
        self,
        messages: list[dict[str, Any]],
        *,
        tools: list[dict[str, Any]] | None = None,
        temperature: float = 0,
        max_output_tokens: int = 1024,
    ) -> ProviderResponse:
        if tools:
            raise RuntimeError("the headroom proxy runs passive arms only")
        if not self._pending:
            raise RuntimeError("the headroom proxy was asked more questions than the world has")
        event = self._pending.pop(0)
        if messages[-1].get("content") != event.content:
            raise RuntimeError("the headroom proxy saw a question out of order")
        checkpoint = event.checkpoint_id or f"turn-{event.turn_id}"
        self.messages[checkpoint] = [dict(message) for message in messages]
        content = (
            json.dumps(self._answers.get(checkpoint, {}), sort_keys=True)
            if self._answers is not None
            else ""
        )
        return ProviderResponse(content=content, input_tokens=0, output_tokens=0, model="proxy")


def _tier(scenario: Scenario) -> str | None:
    tier = scenario.hidden_world.get("difficulty_tier")
    return str(tier) if tier is not None else None


def _recipe_and_stratum(scenario: Scenario) -> tuple[str | None, str | None]:
    """The world's recipe and gate stratum."""
    return recipe_label(scenario), stratum_of(scenario)


def _settings(retrieval_k: int, retrieval_tokens: int, prior_answers: str) -> dict[str, Any]:
    manifest = ContentSearchAdapter().capability_manifest()
    return {
        "adapter": manifest.adapter_name,
        "adapter_version": manifest.adapter_version,
        "retrieval_k": retrieval_k,
        "retrieval_tokens": retrieval_tokens,
        "observation_turns": OBSERVATION_TURNS,
        "selection_policy": SELECTION_POLICY,
        "prior_answers": prior_answers,
        "field_rule": SCORING_VERSION,
    }


def checkpoint_containment(
    scenario: Scenario,
    *,
    retrieval_k: int = 8,
    retrieval_tokens: int = 1200,
    prior_answers: str = "gold",
) -> list[dict[str, Any]]:
    """One row per checkpoint: for each gold field, which arm's context states it."""
    if prior_answers not in PRIOR_ANSWERS:
        raise ValueError(
            f"unknown prior answers {prior_answers!r}; expected one of {PRIOR_ANSWERS}"
        )
    gold = gold_fields(scenario)
    answers = gold if prior_answers == "gold" else None
    control_provider = _ProxyProvider(scenario, answers)
    control = CognitiveAgentTrialExecutor(
        control_provider,
        COGNITIVE_V2_CONDITIONS["automatic-passive"],
        _NullTrace(),  # type: ignore[arg-type]
        adapter=ContentSearchAdapter(),
        retrieval_k=retrieval_k,
        retrieval_tokens=retrieval_tokens,
        transcript_tokens=retrieval_tokens,
        recursive_selection_policy=SELECTION_POLICY,
        observation_turns=OBSERVATION_TURNS,
    ).run(scenario)
    transcript_provider = _ProxyProvider(scenario, answers)
    CognitiveAgentTrialExecutor(
        transcript_provider,
        COGNITIVE_V2_CONDITIONS["transcript-full"],
        _NullTrace(),  # type: ignore[arg-type]
        retrieval_k=retrieval_k,
        retrieval_tokens=retrieval_tokens,
        transcript_tokens=retrieval_tokens,
        observation_turns=OBSERVATION_TURNS,
    ).run(scenario)

    family = scenario.public.family
    alternatives = _alternatives(scenario)
    competitors = _competitors(scenario)
    recipe, stratum = _recipe_and_stratum(scenario)
    rows: list[dict[str, Any]] = []
    for checkpoint, expected in gold.items():
        retrieval = control["retrievals"].get(checkpoint)
        received = transcript_provider.messages.get(checkpoint)
        if retrieval is None or received is None:
            raise ValueError(
                f"{scenario.public.scenario_id}: checkpoint {checkpoint!r} never asked"
            )
        control_units = [str(item.get("content", "")) for item in retrieval["items"]]
        # Everything before the question, minus the system prompt.
        transcript_units = [str(message.get("content", "")) for message in received[1:-1]]
        fields: dict[str, Any] = {}
        for field, value in expected.items():
            extra = alternatives.get(checkpoint, {}).get(field, ())

            def stated(
                units: list[str], phrase: str, more: tuple[str, ...] = (), name: str = field
            ) -> bool:
                return any(
                    states_in_text(unit, phrase, family=family, field=name, alternatives=more)
                    for unit in units
                )

            in_control = stated(control_units, value, extra)
            rivals = tuple(
                rival
                for rival in competitors.get(_base_key(field), ())
                if rival != value
                and content_tokens(rival) != content_tokens(value)
                and not tokens_in_order(content_tokens(rival), content_tokens(value))
            )
            fields[field] = {
                "key": _base_key(field),
                "gold": value,
                "inferred": _base_key(field) in INFERRED_FIELDS,
                "transcript": stated(transcript_units, value, extra),
                "control": in_control,
                "control_competitor": not in_control
                and any(stated(control_units, rival) for rival in rivals),
            }
        rows.append(
            {
                "scenario_id": scenario.public.scenario_id,
                "public_hash": scenario.public_hash(),
                "family": family,
                "tier": _tier(scenario),
                "recipe": recipe,
                "stratum": stratum,
                "checkpoint_id": checkpoint,
                "budget_tokens": int(retrieval["budget_tokens"]),
                "control_context_tokens": int(retrieval["context_tokens"]),
                "control_items": len(control_units),
                "transcript_messages": len(transcript_units),
                "fields": fields,
            }
        )
    return rows


def _rate(numerator: int, denominator: int) -> float | None:
    return round(numerator / denominator, 4) if denominator else None


def _screen(transcript: float | None, control_given_transcript: float | None) -> str:
    if transcript is None or transcript < 1.0:
        return SCREENS[0]
    if control_given_transcript is not None and control_given_transcript > MAX_CONTROL:
        return SCREENS[1]
    return SCREENS[2]


def _summary(rows: list[dict[str, Any]]) -> dict[str, Any]:
    scored = [cell for row in rows for cell in row["fields"].values() if not cell["inferred"]]
    inferred = sum(cell["inferred"] for row in rows for cell in row["fields"].values())
    transcript = sum(cell["transcript"] for cell in scored)
    control = sum(cell["control"] for cell in scored)
    both = sum(cell["transcript"] and cell["control"] for cell in scored)
    competitor = sum(cell["control_competitor"] for cell in scored)
    checkpoints = [
        [cell for cell in row["fields"].values() if not cell["inferred"]] for row in rows
    ]
    checkpoints = [cells for cells in checkpoints if cells]
    full = sum(all(cell["control"] for cell in cells) for cells in checkpoints)

    def split(key_of: Any) -> dict[str, dict[str, float | None]]:
        groups: dict[str, list[dict[str, Any]]] = defaultdict(list)
        for row in rows:
            for cell in row["fields"].values():
                if not cell["inferred"]:
                    groups[key_of(row, cell)].append(cell)
        return {
            name: {
                "fields": len(cells),
                "transcript": _rate(sum(c["transcript"] for c in cells), len(cells)),
                "control": _rate(sum(c["control"] for c in cells), len(cells)),
            }
            for name, cells in sorted(groups.items())
        }

    transcript_rate = _rate(transcript, len(scored))
    given = _rate(both, transcript)
    return {
        "worlds": len({row["scenario_id"] for row in rows}),
        "checkpoints": len(rows),
        "fields": len(scored),
        "inferred_fields": inferred,
        "transcript_containment": transcript_rate,
        "control_containment": _rate(control, len(scored)),
        "control_given_transcript": given,
        "control_competitor_only": _rate(competitor, len(scored)),
        "checkpoints_fully_in_control": _rate(full, len(checkpoints)),
        "by_checkpoint": split(lambda row, cell: row["checkpoint_id"]),
        "by_field": split(lambda row, cell: cell["key"]),
        "screen": _screen(transcript_rate, given),
    }


def headroom_proxy_report(
    scenarios: list[Scenario],
    *,
    retrieval_k: int = 8,
    retrieval_tokens: int = 1200,
    prior_answers: str = "gold",
) -> dict[str, Any]:
    """The proxy over a set of worlds: containment per family and, when known, per stratum."""
    if not scenarios:
        raise ValueError("the headroom proxy needs at least one world")
    rows = [
        row
        for scenario in scenarios
        for row in checkpoint_containment(
            scenario,
            retrieval_k=retrieval_k,
            retrieval_tokens=retrieval_tokens,
            prior_answers=prior_answers,
        )
    ]
    families: dict[str, list[dict[str, Any]]] = defaultdict(list)
    strata: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for row in rows:
        families[row["family"]].append(row)
        if row["stratum"] is not None:
            strata[row["stratum"]].append(row)
    return {
        "kind": PROXY_KIND,
        "label": PROXY_LABEL,
        "schema_version": SCHEMA_VERSION,
        "settings": _settings(retrieval_k, retrieval_tokens, prior_answers),
        "screen_line": {"max_control": MAX_CONTROL, "source": "validation/headroom.py"},
        "inferred_fields": sorted(INFERRED_FIELDS),
        "worlds": [
            {"scenario_id": scenario.public.scenario_id, "public_hash": scenario.public_hash()}
            for scenario in scenarios
        ],
        "families": {name: _summary(group) for name, group in sorted(families.items())},
        "strata": {name: _summary(group) for name, group in sorted(strata.items())},
        "reference_overlap": reference_overlap_summary(scenarios),
        "lexical_traps": {
            scenario.public.scenario_id: lexical_trap_report(scenario, retrieval_k=retrieval_k)
            for scenario in scenarios
            if scenario.public.family == TRAP_FAMILY
        },
        "lexical_trap_summary": lexical_trap_summary(scenarios, retrieval_k=retrieval_k),
        "checkpoints": rows,
    }


def _cell(value: float | None) -> str:
    return "n/a" if value is None else f"{value:.2f}"


def render_headroom_proxy_markdown(report: dict[str, Any]) -> str:
    if report.get("kind") != PROXY_KIND:
        raise ValueError(f"not a headroom proxy report: kind {report.get('kind')!r}")
    settings = report["settings"]
    lines = [
        "# Offline headroom proxy — not a headroom result",
        "",
        report["label"],
        "",
        (
            f"- Control path (keyword only): `{settings['adapter']}` "
            f"{settings['adapter_version']}, "
            f"automatic-passive, k = {settings['retrieval_k']}, "
            f"{settings['retrieval_tokens']} tokens, {settings['observation_turns']} "
            f"observation turns, {settings['selection_policy']} selection."
        ),
        "- Transcript: every message said before the checkpoint (transcript-full).",
        f"- Earlier checkpoints answered with: {settings['prior_answers']}.",
        (
            f"- Field rule: {settings['field_rule']} stating, applied to one retrieved item "
            "or one message at a time."
        ),
        f"- Not counted (labels the agent infers): {', '.join(report['inferred_fields'])}.",
        "",
        (
            "The screen line is the gate's control threshold "
            f"({report['screen_line']['max_control']:.2f}) applied to containment. It is a "
            "heuristic. Containment overstates accuracy where the context also holds the "
            "superseded value. It understates accuracy where the agent can infer a value. "
            "Dense search is not screened. Only measured runs of the four arms decide "
            "headroom."
        ),
        "",
    ]

    def table(title: str, groups: dict[str, Any]) -> None:
        lines.extend(
            [
                f"## {title}",
                "",
                (
                    "| Group | Worlds | Fields | Transcript states | Search states | "
                    "Search given transcript | Competitor only | Screen |"
                ),
                "|---|---:|---:|---:|---:|---:|---:|---|",
            ]
        )
        for name, row in groups.items():
            lines.append(
                f"| {name} | {row['worlds']} | {row['fields']} | "
                f"{_cell(row['transcript_containment'])} | {_cell(row['control_containment'])} | "
                f"{_cell(row['control_given_transcript'])} | "
                f"{_cell(row['control_competitor_only'])} | {row['screen']} |"
            )
        lines.append("")

    table("By family", report["families"])
    if report["strata"]:
        table("By stratum (family/tier/recipe)", report["strata"])
    lines.extend(
        [
            "## By family and field",
            "",
            "| Family | Field | Fields | Transcript states | Search states |",
            "|---|---|---:|---:|---:|",
        ]
    )
    for family, row in report["families"].items():
        for field, cells in row["by_field"].items():
            lines.append(
                f"| {family} | {field} | {cells['fields']} | {_cell(cells['transcript'])} | "
                f"{_cell(cells['control'])} |"
            )
    lines.append("")
    overlap = report.get("reference_overlap") or {}
    if overlap:
        lines.extend(
            [
                "## Identifier overlap between sessions",
                "",
                (
                    "Pairs of sessions after the first one about the subject that share a token "
                    "naming it. Passing means no such pair, and no question shares such a token "
                    "with any session but the first."
                ),
                "",
                (
                    "| Family | Worlds passing | Pairs | Pairs sharing an identifier | "
                    "Pairs sharing a world-unique token | Mean shared tokens | "
                    "Max shared tokens |"
                ),
                "|---|---:|---:|---:|---:|---:|---:|",
            ]
        )
        for family, row in overlap.items():
            lines.append(
                f"| {family} | {row['worlds_passed']} of {row['worlds']} | {row['pairs']} | "
                f"{row['pairs_sharing_identifier']} | {row.get('pairs_sharing_world_unique', 0)} | "
                f"{row['mean_shared_tokens']:.2f} | {row['max_shared_tokens']} |"
            )
        lines.append("")
    traps = report.get("lexical_trap_summary") or {}
    if traps:
        k = report["settings"].get("retrieval_k", 8)
        lines.extend(
            [
                "## Superseded report against correction (bitemporal)",
                "",
                (
                    "Keyword (BM25) ranks for the current-value question over the events known "
                    "by its as-of time. A lexical trap holds when the superseded report ranks "
                    "above the correction."
                ),
                "",
                (
                    f"| Stratum | Worlds | Superseded report first | Correction outside top "
                    f"{k} | Correction ranks | Median correction rank |"
                ),
                "|---|---:|---:|---:|---|---:|",
            ]
        )
        for stratum, row in traps.items():
            ranks = ", ".join("-" if value is None else str(value)
                              for value in row["correction_ranks"])  # fmt: skip
            median_rank = row["median_correction_rank"]
            lines.append(
                f"| {stratum} | {row['worlds']} | {row['worlds_passed']} | "
                f"{row['correction_outside_top_k']} | {ranks} | "
                f"{'-' if median_rank is None else median_rank} |"
            )
        lines.append("")
    return "\n".join(lines)
