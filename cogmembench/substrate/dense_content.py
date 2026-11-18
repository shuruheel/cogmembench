"""The ``dense-content`` control: dense search over the text of what was said.

It is the dense twin of ``bm25-content``. Each observed event's own text is embedded; a read
ranks the events by cosine similarity to the question and shows the best matches as plain
text. No identifier, kind or time field is indexed or shown, ``valid_at`` is ignored, and
``known_at`` is honoured, exactly as in ``bm25-content``.

A real-model run embeds with OpenAI ``text-embedding-3-small`` (1536 dimensions, $0.02 per
million tokens; a nine-world bank costs under $0.01). The model can be overridden with
``COGMEMBENCH_DENSE_EMBEDDING_MODEL``; the model in use is written into the manifest notes and
the usage metadata. The deterministic feature-hashing embedder is used only when the tested
model is ``deterministic-v1``. It is for CI and is labelled as not evidence everywhere.

Embeddings are batched: an event is queued when it is stored and the queue is embedded, in
batches of ``EMBED_BATCH``, at the next read.
"""

from __future__ import annotations

import os
from collections.abc import Mapping
from dataclasses import replace

from ..memory import OpenAIEmbeddingProvider
from .adapter import (
    CapabilityManifest,
    RetrievalBudget,
    RetrievalRepresentation,
    RetrievalResult,
    UsageReport,
)
from .baselines import DeterministicHashEmbeddingProvider, EmbeddingProvider, VectorSubstrateAdapter
from .flat import FlatSubstrateAdapter
from .schema import CognitiveArtifact

DENSE_CONTENT_MODEL = "text-embedding-3-small"
DENSE_CONTENT_DIMENSIONS = 1536
# USD per million input tokens, for DENSE_CONTENT_MODEL only. Another model's price is unknown.
DENSE_CONTENT_PRICE_PER_MILLION = 0.02
DENSE_MODEL_ENV = "COGMEMBENCH_DENSE_EMBEDDING_MODEL"
EMBEDDING_KEY_ENVS = ("COGMEMBENCH_EMBEDDING_API_KEY", "OPENAI_API_KEY")
EMBEDDING_BASE_URL_ENV = "COGMEMBENCH_EMBEDDING_BASE_URL"
EMBED_BATCH = 128
HASH_NOTE = "deterministic feature hashing: CI only, not scientific evidence"


def is_scientific(telemetry: Mapping[str, object]) -> bool:
    """False only when the embedder says it is not evidence (the hash embedder)."""
    return telemetry.get("scientific_evidence") is not False


class DenseContentAdapter(VectorSubstrateAdapter):
    """Dense retrieval over the text of what was said, and nothing else.

    The dense twin of ``bm25-content``: cosine similarity between the question and each
    observed event's own text, the best matches shown as plain text. No identifier, kind or
    time field is indexed or shown; valid_at is ignored; known_at is honoured.
    """

    def __init__(self, embedding_provider: EmbeddingProvider) -> None:
        super().__init__(embedding_provider)
        self._pending: dict[str, list[str]] = {}

    def _retrieval_text(self, artifact: CognitiveArtifact) -> str:
        return artifact.content

    def reset(self, namespace: str) -> None:
        super().reset(namespace)
        self._pending[namespace] = []

    def commit(self, artifact: CognitiveArtifact, logical_time: int) -> CognitiveArtifact:
        # Store without embedding (the grandparent's commit), and queue the text for the
        # next read, so a session costs one batched request instead of one per event.
        stored = FlatSubstrateAdapter.commit(self, artifact, logical_time)
        pending = self._pending.setdefault(self._namespace or "", [])
        if stored.artifact_id not in self._namespace_vectors and stored.artifact_id not in pending:
            pending.append(stored.artifact_id)
        return stored

    def _embed_pending(self) -> None:
        pending = self._pending.get(self._namespace or "", [])
        artifacts = self._state.artifacts
        while pending:
            batch = pending[:EMBED_BATCH]
            vectors = self._embed([self._retrieval_text(artifacts[item]) for item in batch])
            for artifact_id, vector in zip(batch, vectors):
                self._namespace_vectors[artifact_id] = vector
            del pending[: len(batch)]

    def retrieve(
        self,
        query: str,
        budget: RetrievalBudget,
        logical_time: int,
        valid_at: int | None = None,
        known_at: int | None = None,
    ) -> RetrievalResult:
        self._embed_pending()
        return super().retrieve(query, budget, logical_time, None, known_at)

    def usage_report(self) -> UsageReport:
        report = super().usage_report()
        embedding = dict(report.metadata.get("embedding") or {})
        embedding.setdefault("scientific_evidence", is_scientific(embedding))
        return replace(
            report,
            metadata={
                **report.metadata,
                "embedding": embedding,
                "scientific_evidence": embedding["scientific_evidence"],
            },
        )

    def capability_manifest(self) -> CapabilityManifest:
        telemetry = self.embedding_provider.telemetry()
        provider = telemetry.get("embedding_provider", "openai")
        model = telemetry.get("embedding_model", "unknown")
        notes = [
            (
                "dense search (cosine similarity) over the text of each observed event; the "
                "matches are shown as plain text, without identifiers, kinds or time fields"
            ),
            f"embedding_provider={provider}; embedding_model={model}",
            "valid_at is ignored; a read sees what was reported by its as-of time",
        ]
        if not is_scientific(telemetry):
            notes.append(HASH_NOTE)
        return replace(
            super().capability_manifest(),
            adapter_name="dense-content",
            adapter_version="1.0.0",
            notes=tuple(notes),
            retrieval_representation=RetrievalRepresentation.CONTENT,
        )


def build_dense_content_adapter(
    model: str, env: Mapping[str, str] = os.environ
) -> DenseContentAdapter:
    """The control for a run of ``model``. Nothing is requested here.

    ``deterministic-v1`` gets the hash embedder. Any other model needs an embedding key, so a
    real-model run with no key fails before anything is ingested or the tested agent is paid.
    """
    if model == "deterministic-v1":
        return DenseContentAdapter(DeterministicHashEmbeddingProvider())
    key = next((env.get(name, "").strip() for name in EMBEDDING_KEY_ENVS if env.get(name)), "")
    if not key:
        raise RuntimeError(
            f"dense-content needs an embedding key ({' or '.join(EMBEDDING_KEY_ENVS)}) for a "
            "real-model run; the hash embedder is for deterministic-v1 only"
        )
    embedding_model = env.get(DENSE_MODEL_ENV, "").strip() or DENSE_CONTENT_MODEL
    return DenseContentAdapter(
        OpenAIEmbeddingProvider(
            key,
            model=embedding_model,
            base_url=env.get(EMBEDDING_BASE_URL_ENV, "").strip() or "https://api.openai.com/v1",
            # Only the pinned model has a known price; an override reports cost as unknown.
            cost_per_million_tokens=(
                DENSE_CONTENT_PRICE_PER_MILLION if embedding_model == DENSE_CONTENT_MODEL else None
            ),
        )
    )
