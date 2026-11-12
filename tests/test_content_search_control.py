from __future__ import annotations

from cogmembench.scenarios.schema import Event
from cogmembench.substrate import ContentSearchAdapter, RetrievalBudget
from cogmembench.substrate.adapter import RetrievalRepresentation
from cogmembench.substrate.rendering import render_retrieved_artifact


def _observe(adapter, session: str, time: int, content: str, event_id: str) -> None:
    adapter.observe(
        Event(session, 1, "user", content, event_time=time, report_time=time, event_id=event_id),
        time,
    )


def test_the_control_indexes_and_shows_only_what_was_said() -> None:
    adapter = ContentSearchAdapter()
    adapter.reset("world")
    _observe(adapter, "s1", 3, "The pilot budget is 32k.", "world:event:decision")
    _observe(adapter, "s2", 4, "Lunch was moved to noon.", "world:background:7")

    manifest = adapter.capability_manifest()
    assert manifest.adapter_name == "bm25-content"
    assert manifest.retrieval_representation is RetrievalRepresentation.CONTENT

    result = adapter.retrieve("pilot budget", RetrievalBudget(8, 1200), 5)
    shown = [render_retrieved_artifact(i.artifact, manifest.retrieval_representation) for i in result.items]
    assert shown == ["The pilot budget is 32k."]

    # An identifier or a role in the event id is not searchable: only the text is indexed.
    assert not adapter.retrieve("decision", RetrievalBudget(8, 1200), 6).items
    assert not adapter.retrieve("background", RetrievalBudget(8, 1200), 7).items


def test_the_control_honours_what_was_known_and_ignores_valid_time() -> None:
    adapter = ContentSearchAdapter()
    adapter.reset("world")
    _observe(adapter, "s1", 10, "The rate limit is 180 a minute.", "e1")
    _observe(adapter, "s2", 20, "Correction: the rate limit is 310 a minute.", "e2")

    def texts(**read) -> list[str]:
        return [item.artifact.content for item in adapter.retrieve("rate limit", RetrievalBudget(8, 1200), 30, **read).items]

    assert len(texts()) == 2
    assert texts(known_at=15) == ["The rate limit is 180 a minute."]
    # The valid time a question names reaches this control only through the question's words.
    assert texts(valid_at=5) == texts()
