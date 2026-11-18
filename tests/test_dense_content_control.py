from __future__ import annotations

import pytest

from cogmembench.memory import OpenAIEmbeddingProvider
from cogmembench.reports.capture_cost import load_prices, trial_memory_cost
from cogmembench.scenarios.schema import Event
from cogmembench.substrate import RetrievalBudget
from cogmembench.substrate.adapter import RetrievalRepresentation
from cogmembench.substrate.baselines import DeterministicHashEmbeddingProvider
from cogmembench.substrate.dense_content import (
    DENSE_CONTENT_MODEL,
    DENSE_MODEL_ENV,
    EMBED_BATCH,
    HASH_NOTE,
    DenseContentAdapter,
    build_dense_content_adapter,
)
from cogmembench.substrate.rendering import render_retrieved_artifact


class CountingProvider(DeterministicHashEmbeddingProvider):
    def __init__(self) -> None:
        super().__init__()
        self.batches: list[int] = []

    def embed(self, texts: list[str]) -> list[list[float]]:
        self.batches.append(len(texts))
        return super().embed(texts)


def _observe(adapter, session: str, time: int, content: str, event_id: str) -> None:
    adapter.observe(
        Event(session, 1, "user", content, event_time=time, report_time=time, event_id=event_id),
        time,
    )


def test_the_dense_control_indexes_and_shows_only_what_was_said() -> None:
    adapter = build_dense_content_adapter("deterministic-v1")
    adapter.reset("world")
    _observe(adapter, "s1", 3, "The pilot budget is 32k.", "world:event:decision")
    _observe(adapter, "s2", 4, "Lunch was moved to noon.", "world:background:7")

    manifest = adapter.capability_manifest()
    assert manifest.adapter_name == "dense-content"
    assert manifest.retrieval_representation is RetrievalRepresentation.CONTENT
    result = adapter.retrieve("pilot budget", RetrievalBudget(1, 1200), 5)
    shown = [
        render_retrieved_artifact(item.artifact, manifest.retrieval_representation)
        for item in result.items
    ]
    assert shown == ["The pilot budget is 32k."]


def test_the_dense_control_honours_what_was_known_and_ignores_valid_time() -> None:
    adapter = build_dense_content_adapter("deterministic-v1")
    adapter.reset("world")
    _observe(adapter, "s1", 10, "The rate limit is 180 a minute.", "e1")
    _observe(adapter, "s2", 20, "Correction: the rate limit is 310 a minute.", "e2")

    def texts(**read) -> list[str]:
        result = adapter.retrieve("rate limit", RetrievalBudget(8, 1200), 30, **read)
        return sorted(item.artifact.content for item in result.items)

    assert len(texts()) == 2
    assert texts(known_at=15) == ["The rate limit is 180 a minute."]
    assert texts(valid_at=5) == texts()


def test_embeddings_are_batched_at_the_next_read() -> None:
    provider = CountingProvider()
    adapter = DenseContentAdapter(provider)
    adapter.reset("world")
    for index in range(EMBED_BATCH + 2):
        _observe(adapter, f"s{index}", index + 1, f"note number {index}", f"e{index}")
    assert provider.batches == []

    adapter.retrieve("note", RetrievalBudget(8, 1200), 10_000)
    assert provider.batches[:2] == [EMBED_BATCH, 2]
    query_calls = len(provider.batches)
    adapter.retrieve("note", RetrievalBudget(8, 1200), 10_001)
    assert len(provider.batches) == query_calls + 1  # only the question is embedded again

    adapter.reset("world")
    assert adapter._pending["world"] == []


def test_the_hash_embedder_is_labelled_not_evidence() -> None:
    adapter = build_dense_content_adapter("deterministic-v1")
    adapter.reset("world")
    _observe(adapter, "s1", 1, "alpha", "e1")
    adapter.retrieve("alpha", RetrievalBudget(1, 1200), 2)

    assert HASH_NOTE in adapter.capability_manifest().notes
    usage = adapter.usage_report()
    assert usage.metadata["scientific_evidence"] is False
    assert usage.metadata["embedding"]["scientific_evidence"] is False


def test_a_real_model_run_needs_an_embedding_key_and_pins_the_model() -> None:
    with pytest.raises(RuntimeError, match="needs an embedding key"):
        build_dense_content_adapter("sonnet", env={})

    adapter = build_dense_content_adapter("sonnet", env={"OPENAI_API_KEY": "test-key"})
    assert isinstance(adapter.embedding_provider, OpenAIEmbeddingProvider)
    assert adapter.embedding_provider.model == DENSE_CONTENT_MODEL
    assert adapter.embedding_provider.calls == 0  # nothing is requested at construction
    manifest = adapter.capability_manifest()
    assert f"embedding_model={DENSE_CONTENT_MODEL}" in " ".join(manifest.notes)
    assert HASH_NOTE not in manifest.notes
    adapter.reset("world")
    assert adapter.usage_report().metadata["scientific_evidence"] is True

    override = build_dense_content_adapter(
        "sonnet",
        env={"COGMEMBENCH_EMBEDDING_API_KEY": "k", DENSE_MODEL_ENV: "text-embedding-3-large"},
    )
    assert override.embedding_provider.model == "text-embedding-3-large"
    # Only the pinned model has a known price; the override's cost is unknown, not $0.02/M.
    assert adapter.embedding_provider.telemetry()["estimated_embedding_cost_usd"] == 0.0
    assert override.embedding_provider.telemetry()["estimated_embedding_cost_usd"] is None
    override.reset("world")
    row = {
        "backend": "dense-content",
        "condition": "automatic-passive",
        "usage": {"metadata": override.usage_report().metadata},
    }
    assert trial_memory_cost(row, load_prices()).status == "unknown"
