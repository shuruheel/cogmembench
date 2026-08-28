# CogMemBench schema-v1 compatibility methodology

This document preserves the methodology used for the earlier four-family cross-session benchmark
and its retained results. Schema v1 remains regression and integration coverage; it is not the
primary Cognitive Substrate 2.0 publication protocol. For the current methodology, see
[`METHODOLOGY.md`](METHODOLOGY.md).

## Unit of comparison

A trial is `(scenario_id, seed, model, condition)`. All conditions receive byte-identical user and
environment events. Hidden state, durable-memory annotations, and scoring rules are stored in
evaluator-only scenario fields and are never rendered into model prompts. Results are paired by
scenario and seed.

The required conditions were:

- `stateless`: current session only; state is discarded at each session boundary.
- `transcript`: prior public turns are replayed; replay tokens are counted exactly.
- `flat`: untyped text records retrieved by auditable BM25 top-k.
- `flat-hybrid`: the same flat corpus with BM25/vector reciprocal-rank fusion.
- `mindgraph-passive`: structured persistent memory with predetermined retrieval and no tools.
- `mindgraph-active-prefetch`: the same backend plus cognitive tools and predetermined retrieval.
- `mindgraph-active-pull`: the same tools and session ingestion without predetermined retrieval.
- `oracle-policy`: an optional scripted structured-backend upper bound.

## Backends and evidence labels

`reference` is a deterministic in-process structured graph used for CI, evaluator tests, and cheap
smoke runs. It is not MindGraph and its results are not product evidence. `mindgraph-local` and
`mindgraph-cloud` use the actual HTTP API and are reported separately. A run manifest records the
backend label and rejects mixed backends within a condition.

## Scenarios

The schema-v1 suite contains preference continuity, belief revision/contradiction, long-horizon
project continuation, and failure learning. A scenario contains public sessions, hidden world
state, durable and non-durable expected memories, expected revisions/task state, distractors, and
deterministic checks. Seeds control names, values, ordering, and distractors.

The historical scales were smoke, development, and a configured held-out publication shape. No
schema-v1 smoke or development artifact is promoted to Cognitive Substrate 2.0 evidence.

## Execution and evaluation

Each condition receives a fresh backend namespace. Session messages are delivered sequentially.
At a boundary, condition-specific persistence occurs. Before an evaluated turn, transcript, flat
retrieval, or structured retrieval is injected according to treatment. Active memory tools are
available only in active/oracle treatments. Provider failures are recorded per trial; completed
trials remain checkpointed and resume skips their stable trial IDs.

Deterministic checks cover normalized expected facts and constraints, stale-value absence,
state/status fields, required and forbidden action markers, typed nodes/edges, retrieval overlap,
and tool traces. Answer equivalence uses a small registered vocabulary rather than substring-only
semantic scoring. Task success never rewards MindGraph terminology.

Memory precision is useful durable writes divided by durable writes; memory recall is expected
durable items captured divided by expected items. Contamination includes duplicate, irrelevant,
malformed, or speculative committed records. Supersession, provenance, and retrieval precision and
recall are separate checks.

Reports expose every trial plus mean, median, sample standard deviation, bootstrap intervals, and
paired condition differences. Composite weights are explicit, while category scores remain
primary. The experiment estimates effects under the tested integration and tool policy; it does
not establish that graphs generally outperform retrieval or that sparse development results
transfer to other models.

## Recorded local/OpenRouter configuration

The first actual-backend run used `qwen/qwen3-32b`, temperature zero, DeepInfra-only routing,
provider fallbacks disabled, and reasoning disabled. No embedding credential was configured, so
MindGraph context retrieval used FTS fallback. Automatic wiki compilation was disabled because it
adds a separate synthesis treatment and an unmetered model call.

Later hybrid validation used `text-embedding-3-small` for both MindGraph and the flat-hybrid
ablation. Startup required explained queries containing both FTS and vector legs plus delayed
post-clear probes showing no nodes, text hits, vector hits, or embeddings. These configurations and
their limitations are retained in [`LIMITATIONS.md`](LIMITATIONS.md) and the run manifests.
