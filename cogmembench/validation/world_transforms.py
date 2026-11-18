"""Validators for world transforms: what keyword search can match between sessions.

``reference_overlap_report`` checks the claim behind token-disjoint references: after the
bridge session, no two sessions about a subject share a token that identifies the subject, and
no question shares one with any session but the bridge. Shared tokens that are not identifiers
(a service named in both evidence and decision) are reported, not failed: they are the world's
content.
"""

from __future__ import annotations

from collections import defaultdict
from itertools import combinations
from statistics import mean
from typing import Any

from ..scenarios.history import subject_of
from ..scenarios.schema import Scenario
from ..scenarios.transforms import pronoun_forms, text_tokens

STOPWORDS = frozenset(
    (
        "a", "about", "after", "all", "also", "an", "and", "any", "are", "as", "at", "be", "been",
        "before", "but", "by", "did", "do", "does", "for", "from", "had", "has", "have", "he", "her",
        "his", "how", "i", "if", "in", "into", "is", "it", "its", "may", "more", "no", "not", "of",
        "on", "one", "only", "or", "other", "our", "over", "said", "she", "should", "so", "some",
        "such", "than", "that", "the", "their", "them", "then", "there", "these", "they", "this",
        "those", "to", "under", "up", "was", "we", "were", "what", "when", "where", "which", "while",
        "who", "will", "with", "would", "you", "your", "return", "json",
    )
)  # fmt: skip
TOP_PAIRS = 10


def _background(event_id: str | None) -> bool:
    return ":background:" in (event_id or "")


def _sessions(scenario: Scenario, *, background: bool) -> dict[str, str]:
    texts: dict[str, list[str]] = defaultdict(list)
    for event in scenario.public.events:
        if event.evaluate or _background(event.event_id) != background:
            continue
        texts[event.session_id].append(event.content)
    return {session: " ".join(parts) for session, parts in texts.items()}


def _common_vocabulary(background: dict[str, str], share: float) -> frozenset[str]:
    if not background:
        return frozenset()
    counts: dict[str, int] = defaultdict(int)
    for text in background.values():
        for token in set(text_tokens(text)):
            counts[token] += 1
    return frozenset(token for token, n in counts.items() if n >= share * len(background))


def _names(scenario: Scenario) -> tuple[str, list[str], str | None]:
    """Subject, the handles that name it, and the event that introduces them."""
    hidden = scenario.hidden_world
    references = hidden.get("subject_references")
    if references:
        handles = [str(references["question_alias"])] + [
            item["text"] for item in references["references"].values() if item["style"] != "pronoun"
        ]
        return str(references["entity"]), handles, references.get("bridge_event_id")
    alias = hidden.get("subject_alias")
    if alias:
        return str(alias["entity"]), [str(alias["alias"])], alias.get("introduced_in")
    return subject_of(scenario), [], None


def reference_overlap_report(scenario: Scenario, *, common_share: float = 0.10) -> dict[str, Any]:
    """Shared-token overlap between the sessions of one world and its questions."""
    public = scenario.public
    entity, handles, bridge_event = _names(scenario)
    own = _sessions(scenario, background=False)
    common = _common_vocabulary(_sessions(scenario, background=True), common_share)

    def distinctive(text: str) -> set[str]:
        return set(text_tokens(text)) - STOPWORDS - common

    # The pronoun forms name a category ("this incident"), not this subject.
    generic = {token for form in pronoun_forms(entity) for token in text_tokens(form)}
    identifier = set().union(*(distinctive(name) for name in [entity, *handles])) - generic
    bridge = None
    for event in public.events:
        if event.evaluate or _background(event.event_id):
            continue
        if (bridge_event is not None and event.event_id == bridge_event) or (
            bridge_event is None and entity in event.content
        ):
            bridge = event.session_id
            break
    tokens = {session: distinctive(text) for session, text in own.items()}
    others = [session for session in own if session != bridge]
    pairs = []
    for a, b in combinations(others, 2):
        shared = tokens[a] & tokens[b]
        pairs.append({"a": a, "b": b, "shared": sorted(shared), "identifier": shared & identifier})
    questions = {}
    for event in public.events:
        if not event.evaluate:
            continue
        asked = distinctive(event.content) & identifier
        questions[str(event.checkpoint_id)] = [
            session for session in own if tokens[session] & asked
        ]
    sharing = sum(1 for pair in pairs if pair["identifier"])
    sizes = [len(pair["shared"]) for pair in pairs]
    ranked = sorted(pairs, key=lambda pair: -len(pair["shared"]))[:TOP_PAIRS]
    return {
        "scenario_id": public.scenario_id,
        "family": public.family,
        "subject": entity,
        "bridge_session": bridge,
        "own_sessions": len(own),
        "background_sessions_common_share": common_share,
        "identifier_tokens": sorted(identifier),
        "pairs": len(pairs),
        "pairs_sharing_identifier": sharing,
        "mean_shared_tokens": round(mean(sizes), 4) if sizes else 0.0,
        "max_shared_tokens": max(sizes, default=0),
        "top_pairs": [
            {
                "a": pair["a"],
                "b": pair["b"],
                "shared": pair["shared"],
                "identifier": sorted(pair["identifier"]),
            }
            for pair in ranked
        ],
        "question_identifier_sessions": questions,
        "passed": sharing == 0 and all(set(found) <= {bridge} for found in questions.values()),
    }


def reference_overlap_summary(scenarios: list[Scenario]) -> dict[str, Any]:
    """Per family: how many worlds pass, and how much the sessions still share."""
    by_family: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for scenario in scenarios:
        by_family[scenario.public.family].append(reference_overlap_report(scenario))
    summary = {}
    for family, reports in sorted(by_family.items()):
        summary[family] = {
            "worlds": len(reports),
            "worlds_passed": sum(1 for report in reports if report["passed"]),
            "pairs": sum(report["pairs"] for report in reports),
            "pairs_sharing_identifier": sum(
                report["pairs_sharing_identifier"] for report in reports
            ),
            "mean_shared_tokens": round(
                mean(report["mean_shared_tokens"] for report in reports), 4
            ),
            "max_shared_tokens": max(report["max_shared_tokens"] for report in reports),
            "passed": all(report["passed"] for report in reports),
        }
    return summary
