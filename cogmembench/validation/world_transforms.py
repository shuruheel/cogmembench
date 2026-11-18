"""Validators for world transforms: what keyword search can match between sessions.

``reference_overlap_report`` checks the claim behind token-disjoint references: after the
bridge session, no two sessions about a subject share a token that identifies the subject, and
no question shares one with any session but the bridge. Shared tokens that are not identifiers
(a service named in both evidence and decision) are reported, not failed: they are the world's
content.

``lexical_trap_report`` checks the claim behind bitemporal lexical traps: for the "current"
question, keyword search ranks the superseded report above the correction.
"""

from __future__ import annotations

import re
from collections import defaultdict
from itertools import combinations
from statistics import mean, median
from typing import Any

from ..scenarios.history import subject_of
from ..scenarios.schema import Scenario
from ..scenarios.transforms import (
    TRAP_FAMILY,
    lexical_trap_pool_key,
    pronoun_forms,
    stratum_of,
    text_tokens,
    trap_attribute_terms,
)
from ..substrate.flat import bm25_scores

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
    """Shared-token overlap between the sessions of one world and its questions.

    ``passed`` covers only the tokens that name the subject (its identifier and handles). Other
    world-unique tokens that sessions still share are counted in ``pairs_sharing_world_unique``
    and listed in ``world_unique_shared_tokens``; they do not decide ``passed``.
    """
    public = scenario.public
    entity, handles, bridge_event = _names(scenario)
    own = _sessions(scenario, background=False)
    background_sessions = _sessions(scenario, background=True)
    common = _common_vocabulary(background_sessions, common_share)
    background_vocabulary = {
        token for text in background_sessions.values() for token in text_tokens(text)
    }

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
    # Tokens of this world that no background session has (service hash suffixes, ids). They
    # are not names of the subject, so the gate ignores them, but search can still use them to
    # link the subject's sessions. Reported, not gated.
    unique_counts: dict[str, int] = defaultdict(int)
    for pair in pairs:
        for token in set(pair["shared"]) - background_vocabulary - set(pair["identifier"]):
            unique_counts[token] += 1
    pairs_sharing_unique = sum(
        1
        for pair in pairs
        if set(pair["shared"]) - background_vocabulary - set(pair["identifier"])
    )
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
        "pairs_sharing_world_unique": pairs_sharing_unique,
        "world_unique_shared_tokens": sorted(
            unique_counts.items(), key=lambda item: (-item[1], item[0])
        )[:TOP_PAIRS],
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
            "pairs_sharing_world_unique": sum(
                report["pairs_sharing_world_unique"] for report in reports
            ),
            "passed": all(report["passed"] for report in reports),
        }
    return summary


# ── (d) lexical traps ────────────────────────────────────────────────────────

TRAP_CHECKPOINT = "current"
_KNOWN_AT = re.compile(r"knowledge available at time\s+(\d+)", re.IGNORECASE)


def _donor_texts(scenario: Scenario) -> dict[str, str]:
    """Background text grouped by donor world (session prefix ``bgNNN``)."""
    texts: dict[str, list[str]] = defaultdict(list)
    for event in scenario.public.events:
        if event.evaluate or not _background(event.event_id):
            continue
        texts[event.session_id.split("-", 1)[0]].append(event.content)
    return {donor: " ".join(parts) for donor, parts in texts.items()}


def keyword_ranks(scenario: Scenario, checkpoint_id: str) -> tuple[list[str], int | None]:
    """Event ids by BM25 score for a checkpoint's question, and the known-at time used.

    The scorer and as-of rule of the bm25-content control: Okapi BM25 over each observed
    event's text, over the events reported by the question's known-at time (the checkpoint's
    report time when the question names none), ties broken by id, zero scores left out.
    """
    question = next(
        (
            event
            for event in scenario.public.events
            if event.evaluate and event.checkpoint_id == checkpoint_id
        ),
        None,
    )
    if question is None:
        raise ValueError(f"{scenario.public.scenario_id} has no checkpoint {checkpoint_id!r}")
    found = _KNOWN_AT.search(question.content)
    known_at = int(found.group(1)) if found else int(question.report_time or 0)
    observed = [
        event
        for event in scenario.public.events
        if not event.evaluate and int(event.report_time or 0) <= known_at
    ]
    scores = bm25_scores(question.content, [event.content for event in observed])
    ranked = sorted(
        ((score, str(event.event_id)) for score, event in zip(scores, observed) if score > 0),
        key=lambda pair: (-pair[0], pair[1]),
    )
    return [event_id for _, event_id in ranked], known_at


def lexical_trap_report(scenario: Scenario, *, retrieval_k: int = 8) -> dict[str, Any]:
    """Where keyword search puts the superseded report and the correction (bitemporal worlds).

    ``passed`` means the superseded report ranks above the correction for the "current"
    question, the trap's claim. Report-only: generation does not fail on it. Worlds without a
    trap get the same numbers, which shows what the trap changes.
    """
    public = scenario.public
    if public.family != TRAP_FAMILY:
        raise ValueError("lexical trap reports exist only for bitemporal worlds")
    trap = scenario.hidden_world.get("lexical_trap") or {}
    old_id = str(trap.get("superseded_event_id") or f"{public.scenario_id}:event:old")
    correction_id = str(trap.get("correction_event_id") or f"{public.scenario_id}:event:correction")
    ranking, known_at = keyword_ranks(scenario, TRAP_CHECKPOINT)

    def rank(event_id: str) -> int | None:
        return ranking.index(event_id) + 1 if event_id in ranking else None

    old_rank, correction_rank = rank(old_id), rank(correction_id)
    terms = trap.get("attribute_terms")
    if terms is None:
        key = lexical_trap_pool_key(scenario)
        terms = trap_attribute_terms(key[1], key[2]) if isinstance(key, tuple) else []
    donors = _donor_texts(scenario)
    holding = sum(1 for text in donors.values() if set(terms) <= set(text_tokens(text)))
    return {
        "scenario_id": public.scenario_id,
        "trapped": bool(trap),
        "checkpoint": TRAP_CHECKPOINT,
        "known_at": known_at,
        "ranked_events": len(ranking),
        "retrieval_k": retrieval_k,
        "old_rank": old_rank,
        "correction_rank": correction_rank,
        "correction_outside_top_k": correction_rank is None or correction_rank > retrieval_k,
        "attribute_terms": list(terms),
        "background_donors": len(donors),
        "attribute_background_share": round(holding / len(donors), 4) if donors else None,
        "passed": old_rank is not None and (correction_rank is None or old_rank < correction_rank),
    }


def lexical_trap_summary(scenarios: list[Scenario], *, retrieval_k: int = 8) -> dict[str, Any]:
    """Per stratum of bitemporal worlds: how often the trap holds and where the correction ranks."""
    groups: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for scenario in scenarios:
        if scenario.public.family == TRAP_FAMILY:
            report = lexical_trap_report(scenario, retrieval_k=retrieval_k)
            groups[stratum_of(scenario)].append(report)
    summary = {}
    for stratum, reports in sorted(groups.items()):
        ranks = [
            report["correction_rank"] for report in reports if report["correction_rank"] is not None
        ]
        summary[stratum] = {
            "worlds": len(reports),
            "worlds_passed": sum(1 for report in reports if report["passed"]),
            "correction_outside_top_k": sum(
                1 for report in reports if report["correction_outside_top_k"]
            ),
            "correction_ranks": [report["correction_rank"] for report in reports],
            "old_ranks": [report["old_rank"] for report in reports],
            "median_correction_rank": median(ranks) if ranks else None,
        }
    return summary
