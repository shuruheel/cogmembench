"""Offline keyword ranks on the real control path (``bm25-content``).

The one helper for "what would keyword search over the sessions put first for this
question". It runs ``ContentSearchAdapter``, the code the live control runs, in memory: no
model, no embedding, no network.
"""

from __future__ import annotations

import re
from typing import Any

from ..scenarios.schema import Scenario
from ..substrate import ContentSearchAdapter, RetrievalBudget

_KNOWN_AT = re.compile(r"knowledge available at time\s+(\d+)", re.IGNORECASE)


def control_ranks(
    scenario: Scenario,
    checkpoint_id: str,
    *,
    depth: int = 20,
    retrieval_k: int = 8,
) -> list[dict[str, Any]]:
    """The control's ranking for one checkpoint's question.

    Every public event before the checkpoint (observed events and earlier questions) is
    observed at its report time, as the agent's automatic capture does; the question is then
    asked at its own report time and known-at time. Returns the first ``max(depth,
    retrieval_k)`` matches as ``{rank, event_id, session_id, score, content}``, rank 1 first.
    The live read shows the first ``retrieval_k`` of them, within its token budget.
    """
    events = scenario.public.events
    try:
        question = next(
            event for event in events if event.evaluate and event.checkpoint_id == checkpoint_id
        )
    except StopIteration as exc:
        raise ValueError(
            f"{scenario.public.scenario_id} has no checkpoint {checkpoint_id!r}"
        ) from exc
    adapter = ContentSearchAdapter()
    adapter.reset(f"{scenario.public.scenario_id}:control-ranks")
    for event in events:
        if event is question:
            break
        adapter.observe(event, int(event.report_time or 0))
    known = _KNOWN_AT.search(question.content)
    limit = max(int(depth), int(retrieval_k))
    result = adapter.retrieve(
        question.content,
        RetrievalBudget(limit, max_context_tokens=None),
        int(question.report_time or 0),
        known_at=int(known.group(1)) if known else None,
    )
    return [
        {
            "rank": rank,
            "event_id": item.artifact.artifact_id,
            "session_id": item.artifact.session_id,
            "score": float(item.score),
            "content": item.artifact.content,
        }
        for rank, item in enumerate(result.items, start=1)
    ]
