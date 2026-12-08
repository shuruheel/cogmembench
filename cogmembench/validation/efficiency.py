"""Checks for efficiency worlds (``scenarios/efficiency.py``).

Per world:

- ratio: the shared history holds at least ``ratio x ratio_budget`` observed tokens, and at
  least ``ratio x B`` at each checked budget B;
- window: at each swept budget, the recency window a transcript arm replays
  (``CognitiveAgentTrialExecutor._bounded_prior``) holds none of the member's own events, at
  any checkpoint. Later checkpoints also replay the earlier questions and answers, so the
  history gets only what they leave; the check tries answers of 0 to 1,024 tokens
  (``scenarios.efficiency.checkpoint_leaks``). The leftovers up to B that would reach the
  member under some answer length are reported as ``worst_case_leftovers``, not failed: a
  member event shorter than every filler event is reachable at exactly its own length.
  The gold fields the window states are reported, not failed: filler from the same templates
  states the same values for other subjects ("minimize user impact" is every decision
  world's constraint), so the window can state a value without saying it about the subject;
- oracle: the whole transcript states every scored field (the headroom proxy's transcript
  arm), and the cognitive-v2 gold ceiling, leakage and generator-validity checks pass. The
  template-share cap is a warning here: a group of a few worlds can hold one template by
  chance, and the check is about the shared history, not template diversity;
- group: every member opens with the same history (one ``history_sha256``), members share no
  name, and disjoint references still pass ``reference_overlap_report``.

``efficiency_report`` adds the headroom proxy per group at each budget, at the retrieval
depth the budget sweep uses (``k_for_budget``).
"""

from __future__ import annotations

import math
from collections import defaultdict
from collections.abc import Callable
from typing import Any

from ..agents.cognitive_agent_v2 import CognitiveAgentTrialExecutor
from ..scenarios.efficiency import checkpoint_leaks, history_sha256, name_tokens, window_leaks
from ..scenarios.history import _identity_terms, observed_tokens
from ..scenarios.schema import Scenario
from ..scenarios.transforms import recipe_label
from ..telemetry.tokens import count_words
from .cognitive_v2 import validate_cognitive_v2_scenarios
from .generator_validity import validate_generator_validity
from .headroom_proxy import (
    INFERRED_FIELDS,
    _alternatives,
    _base_key,
    checkpoint_containment,
    gold_fields,
    headroom_proxy_report,
    states_in_text,
)
from .world_transforms import reference_overlap_report

REPORT_KIND = "efficiency-check"
SCHEMA_VERSION = 1
BASE_RETRIEVAL_K = 8
BASE_RETRIEVAL_TOKENS = 300
K_POLICIES = ("fill", "fixed")
TEMPLATE_SHARE_WARNING = 0.4


def k_for_budget(budget: int, policy: str = "fill", base_k: int = BASE_RETRIEVAL_K) -> int:
    """Retrieval depth at ``budget``: ``ceil(base_k x budget / 300)`` under ``fill``, else
    ``base_k``. 8, 16, 32 and 64 at 300 to 2,400 tokens.

    Eight items of about 31 tokens fill about 250 tokens, so a fixed k would leave a larger
    budget unused. The budget sweep and ``check-efficiency`` both use this.
    """
    if policy == "fixed":
        return base_k
    if policy != "fill":
        raise ValueError(f"k policy must be one of {K_POLICIES}")
    return max(1, math.ceil(base_k * budget / BASE_RETRIEVAL_TOKENS))


def _record(world: Scenario) -> dict[str, Any]:
    record = world.hidden_world.get("efficiency_history")
    if not isinstance(record, dict):
        raise ValueError(f"{world.public.scenario_id} is not an efficiency world")  # noqa: TRY004
    return record


def _entity(world: Scenario) -> str:
    hidden = world.hidden_world
    for key in ("subject_references", "subject_alias"):
        if isinstance(hidden.get(key), dict):
            return str(hidden[key]["entity"])
    raise ValueError(f"{world.public.scenario_id} has no alias or disjoint references")


def _own(world: Scenario, event_id: str | None) -> bool:
    return str(event_id).startswith(f"{world.public.scenario_id}:")


def _history(world: Scenario) -> list[Any]:
    first = min(int(event.report_time or 0) for event in world.public.events if event.evaluate)
    return [
        event
        for event in world.public.events
        if not event.evaluate and int(event.report_time or 0) < first
    ]


def window_reach(
    world: Scenario, budget: int, count: Callable[[str], int] = count_words
) -> tuple[list[dict[str, Any]], list[str], dict[int, str], list[dict[str, Any]]]:
    """The transcript window of ``budget`` tokens before the first checkpoint, the member's own
    events in it, the leftovers that reach one, and the later checkpoints that do.

    ``count`` sizes messages. The worlds are built and checked with the word counter; a sweep
    under another budget counter checks the window it will replay with that counter.
    """
    prior = [
        {"role": event.role, "content": event.content, "event_id": event.event_id}
        for event in _history(world)
    ]
    window = CognitiveAgentTrialExecutor._bounded_prior(prior, budget, count)
    own = [str(message["event_id"]) for message in window if _own(world, message["event_id"])]
    leaks = dict(window_leaks(_history(world), {world.public.scenario_id}, budget, count))
    questions = [
        count(event.content)
        for event in sorted(world.public.events, key=lambda e: int(e.report_time or 0))
        if event.evaluate
    ]
    later = checkpoint_leaks(leaks, [questions], [budget])
    return window, own, leaks, later


def window_report(world: Scenario, budget: int) -> dict[str, Any]:
    """What a transcript window of ``budget`` tokens replays before the first checkpoint, and
    whether any leftover up to ``budget`` (a later checkpoint) reaches the member's events.
    Counted in words, as the worlds are built, whatever the run's budget counter."""
    window, own, leaks, later = window_reach(world, budget)
    units = [str(message["content"]) for message in window]
    family = world.public.family
    alternatives = _alternatives(world)
    stated: dict[str, list[str]] = {}
    answered: list[str] = []
    for checkpoint, fields in gold_fields(world).items():
        scored = [field for field in fields if _base_key(field) not in INFERRED_FIELDS]
        found = [
            field
            for field in scored
            if any(
                states_in_text(
                    unit,
                    fields[field],
                    family=family,
                    field=field,
                    alternatives=alternatives.get(checkpoint, {}).get(field, ()),
                )
                for unit in units
            )
        ]
        stated[checkpoint] = found
        if scored and len(found) == len(scored):
            answered.append(checkpoint)
    return {
        "budget": budget,
        "window_messages": len(window),
        "own_events": own,
        "checkpoint_leaks": later,
        "worst_case_leftovers": sorted(leaks),
        "gold_fields_stated": stated,
        "checkpoints_answered": answered,
        "passed": not own and not later,
    }


def check_group(worlds: list[Scenario], *, budgets: list[int]) -> list[str]:
    """Structural failures of a set of efficiency worlds: ratio, window and group."""
    failures: list[str] = []
    groups: dict[str, list[Scenario]] = defaultdict(list)
    for world in worlds:
        record = _record(world)
        groups[str(record["group_id"])].append(world)
        name = world.public.scenario_id
        tokens = observed_tokens(world)
        if tokens < int(record["ratio"]) * int(record["ratio_budget"]):
            failures.append(f"{name}: ratio: {tokens} history tokens")
        failures += [
            f"{name}: ratio at {budget}: {tokens} history tokens, under {record['ratio']} x "
            f"{budget}"
            for budget in budgets
            if tokens < int(record["ratio"]) * budget
        ]
        if history_sha256(_history(world)) != record["history_sha256"]:
            failures.append(f"{name}: group: history does not match its hash")
        for budget in budgets:
            window = window_report(world, budget)
            if window["own_events"]:
                failures.append(f"{name}: window at {budget}: own {window['own_events'][:2]}")
            elif window["checkpoint_leaks"]:
                leak = window["checkpoint_leaks"][0]
                failures.append(
                    f"{name}: window at {budget}: checkpoint {leak['checkpoint'] + 1} with "
                    f"{leak['answer_tokens']}-token answers reaches {leak['event_id']}"
                )
        if (
            world.hidden_world.get("subject_references")
            and not reference_overlap_report(world)["passed"]
        ):
            failures.append(f"{name}: disjoint references share identifier tokens")
    for group, members in groups.items():
        if len({_record(world)["history_sha256"] for world in members}) != 1:
            failures.append(f"{group}: members do not share one history")
        seen: set[str] = set()
        for world in members:
            names = _identity_terms(world) | {_entity(world)}
            words = name_tokens(world)
            if names & seen or words & seen:
                failures.append(f"{group}: {world.public.scenario_id} shares a name")
            seen |= names | words
    return failures


def _generator_validity(worlds: list[Scenario]) -> dict[str, Any]:
    """Generator validity, with per-family minimums no larger than the worlds given.

    Template concentration is not failed (cap 1.0): ``efficiency_report`` warns when a
    family's largest template share passes ``TEMPLATE_SHARE_WARNING``.
    """
    smallest = min(
        sum(1 for world in worlds if world.public.family == family)
        for family in {world.public.family for world in worlds}
    )
    return validate_generator_validity(
        worlds,
        min_scenarios_per_family=min(5, smallest),
        min_templates_per_family=min(3, smallest),
        min_worlds_per_family=min(5, smallest),
        min_difficulty_tiers_per_family=min(3, smallest),
        max_template_share=1.0,
        require_all_core_families=False,
    )


def efficiency_report(
    worlds: list[Scenario],
    budgets: list[int],
    *,
    k_policy: str = "fill",
    base_k: int = BASE_RETRIEVAL_K,
) -> dict[str, Any]:
    """Every check per world, and the headroom proxy per group at each budget, at the
    retrieval depth ``run-budget-sweep`` uses with the same k policy (``k_for_budget``)."""
    if not worlds:
        raise ValueError("the efficiency check needs at least one world")
    budgets = sorted({int(budget) for budget in budgets})
    if not budgets or budgets[0] < 1:
        raise ValueError("budgets must be positive")
    rows = []
    for world in worlds:
        record = _record(world)
        transcript = checkpoint_containment(
            world, retrieval_k=BASE_RETRIEVAL_K, retrieval_tokens=budgets[0]
        )
        scored = [
            cell for row in transcript for cell in row["fields"].values() if not cell["inferred"]
        ]
        rows.append(
            {
                "scenario_id": world.public.scenario_id,
                "group_id": record["group_id"],
                "recipe": recipe_label(world),
                "history_tokens": observed_tokens(world),
                "ratio": round(observed_tokens(world) / int(record["ratio_budget"]), 2),
                "distance_tokens": record["distance_tokens"],
                "windows": [window_report(world, budget) for budget in budgets],
                "transcript_containment": (
                    round(sum(cell["transcript"] for cell in scored) / len(scored), 4)
                    if scored
                    else None
                ),
            }
        )
    structural = check_group(worlds, budgets=budgets)
    oracle = validate_cognitive_v2_scenarios(worlds)
    validity = _generator_validity(worlds)
    oracle_failures = [
        f"{row['scenario_id']}: oracle: transcript containment {row['transcript_containment']}"
        for row in rows
        if row["transcript_containment"] != 1.0
    ]
    groups: dict[str, list[Scenario]] = defaultdict(list)
    for world in worlds:
        groups[str(_record(world)["group_id"])].append(world)
    proxy: dict[str, dict[str, Any]] = {}
    for group, members in sorted(groups.items()):
        family = members[0].public.family
        record = _record(members[0])
        cells = {}
        for budget in budgets:
            k = k_for_budget(budget, k_policy, base_k)
            summary = headroom_proxy_report(members, retrieval_k=k, retrieval_tokens=budget)[
                "families"
            ][family]
            cells[str(budget)] = {
                "retrieval_k": k,
                "transcript_containment": summary["transcript_containment"],
                "control_containment": summary["control_containment"],
                "control_given_transcript": summary["control_given_transcript"],
                "screen": summary["screen"],
            }
        proxy[group] = {
            "family": family,
            "members": len(members),
            "history_tokens": record["history_tokens"],
            "checkpoints_per_history": record["checkpoints_per_history"],
            "budgets": cells,
        }
    failures = [
        *structural,
        *oracle_failures,
        *([] if oracle["passed"] else ["oracle: validate-cognitive-v2 failed"]),
        *([] if validity["passed"] else ["oracle: generator validity failed"]),
    ]
    return {
        "kind": REPORT_KIND,
        "schema_version": SCHEMA_VERSION,
        "budgets": budgets,
        "k_policy": k_policy,
        "retrieval_k": {str(budget): k_for_budget(budget, k_policy, base_k) for budget in budgets},
        "worlds": rows,
        "proxy": proxy,
        "gold_ceiling_passed": oracle["passed"],
        "generator_validity_passed": validity["passed"],
        "warnings": _warnings(rows, validity),
        "failures": failures,
        "passed": not failures,
    }


def _warnings(rows: list[dict[str, Any]], validity: dict[str, Any]) -> list[str]:
    """Worst-case window leftovers and template concentration: reported, not failed."""
    warnings = []
    reachable: dict[int, list[str]] = defaultdict(list)
    for row in rows:
        for window in row["windows"]:
            if window["worst_case_leftovers"]:
                reachable[window["budget"]].append(row["scenario_id"])
    for budget, names in sorted(reachable.items()):
        warnings.append(
            f"window at {budget}: in {len(names)} worlds (e.g. {names[0]}) some leftover up to "
            f"{budget} tokens reaches the member's events; no checked answer length leaves it"
        )
    warnings += [
        f"{family}: largest template share {row['largest_template_share']:.2f} is above "
        f"{TEMPLATE_SHARE_WARNING} ({row['scenario_count']} worlds)"
        for family, row in validity["families"].items()
        if row["largest_template_share"] > TEMPLATE_SHARE_WARNING
    ]
    return warnings


def _cell(value: Any) -> str:
    return "n/a" if value is None else f"{value:.2f}"


def render_efficiency_markdown(report: dict[str, Any]) -> str:
    """Per group: the proxy at each budget, then the failures."""
    lines = [
        "# Efficiency check",
        "",
        "Offline proxy (bm25-content search given the whole transcript), not a headroom result.",
        "",
    ]
    for group, row in report["proxy"].items():
        lines += [
            f"## {group}",
            "",
            (
                f"{row['family']}: {row['members']} members, {row['history_tokens']} history "
                f"tokens, {row['checkpoints_per_history']} checkpoints per history."
            ),
            "",
            "| Budget | k | Transcript | Search | Search given transcript | Screen |",
            "|---:|---:|---:|---:|---:|---|",
        ]
        for budget, cell in row["budgets"].items():
            lines.append(
                f"| {budget} | {cell['retrieval_k']} | {_cell(cell['transcript_containment'])} "
                f"| {_cell(cell['control_containment'])} "
                f"| {_cell(cell['control_given_transcript'])} | {cell['screen']} |"
            )
        lines.append("")
    lines += ["## Checks", "", f"Passed: {'yes' if report['passed'] else 'no'}.", ""]
    lines += [f"- {failure}" for failure in report["failures"][:50]]
    lines += [f"- warning: {warning}" for warning in report.get("warnings", [])]
    return "\n".join(lines).rstrip() + "\n"
