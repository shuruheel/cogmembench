# External Adapter Kit

Updated: 2026-08-27

The adapter kit maps the canonical cognitive-v2 operation stream into records persisted inside
an external substrate. It is a walking-skeleton portability mechanism, not a claim that every
vendor natively implements the benchmark ontology.

## Evidence boundary

Every capability manifest declares one evidence mode:

- `native`: the substrate directly exposes the tested semantics.
- `mapped`: the adapter persists a reversible canonical representation inside the substrate.
- `sidecar`: required evidence exists only in harness memory or a separate harness database.

Sidecar evidence is inadmissible for substrate scoring. The mapped adapters reconstruct
snapshots and audit receipts exclusively from records read back from the external service. Local
caches are not part of the evaluation path.

Every run also declares `operating_mode`. `matched-budget` uses the protocol's fixed item and
read-context ceilings. `natural` uses adapter-specific settings frozen before execution and
reviewed through the vendor window; the chosen values are still explicit in the run manifest.
Natural and matched-budget rows are separate analysis cells and must never be silently pooled.

## Journal mapping

Agent-directed and oracle operations are stored as an immutable operation journal. Commit,
revision, relation, retrieval, and session-boundary records include the namespace and logical
clock. Snapshot and audit export replay records fetched from the service. Automatic observations
use the service's ordinary record path and retain the public event locator in remote metadata.

This gives all three systems a common, testable portability floor while keeping vendor-native
temporal extraction, graph relations, and lifecycle automation as separately reported features.

## Supported walking skeletons

### MindGraph

Both MindGraph cells use public `/node`, `/reality/capture`, `/nodes`, and `/nodes/delete`
endpoints. Reset is scoped by a trial-specific `agent_id`; neither adapter calls global `/clear`.
`mindgraph-v2` applies canonical lexical ranking over the agent-scoped remote record listing.
`mindgraph-native-v2` requires the distinct `/search/agent` contract and uses MindGraph's native
BM25/FTS ordering. Both remain mapped evidence because journal and temporal semantics are
reconstructed from the reversible canonical records.

### Mem0 OSS

Uses the official self-hosted REST surface: `POST/GET/DELETE /memories` and `POST /search`.
Canonical journal writes set `infer=false`; automatic observations set `infer=true`. The trial
namespace is the Mem0 `user_id`.

### Zep Cloud

Uses Graph API v2 standalone graphs, verbatim episodes, episode-scoped graph search, recent
episode listing, and processed-state polling. Each trial owns a dedicated graph that is deleted
and recreated on reset.

### Cognee

Uses Cognee REST API v1 datasets, multipart data ingestion, blocking cognify, raw dataset-data
reads, and `CHUNKS_LEXICAL` search. Each trial owns a dedicated dataset. Exact canonical records
are wrapped inside the ingested text so snapshots and audits can be reconstructed from Cognee,
without a harness sidecar.

## Natural-mode adapters

`mindgraph-natural` and `supermemory-natural` do not use the journal mapping. They send each
session of public events to the product's own ingestion and show the agent what the product's
own read path returns, so they support only automatic capture and report every canonical
capability as absent. Both date sessions the same way (logical time N is `base_date` + N days)
and both bound a read by the date of its as-of time. `supermemory-natural` is implemented from
the public Supermemory v5 documentation and has not been run against the live service; see
[RUNNING.md](RUNNING.md#run-supermemory-in-natural-mode) for how to run it and what the first
live check must establish.

## Required audit

`validate-adapter-v2 --portability-audit` reports each capability as `present_correct`,
`present_incorrect`, `capability_absent`, or `infrastructure_failure`. It verifies idempotency,
bounded retrieval, dual-axis reconstruction, audit filtering, explicit usage fidelity, scoped
reset, and namespace isolation.

Official API references used for this mapping:

- Mem0 OSS REST API: https://docs.mem0.ai/open-source/features/rest-api
- Zep graph add/search/episodes: https://help.getzep.com/sdk-reference/graph/add-data,
  https://help.getzep.com/sdk-reference/graph/search, and
  https://help.getzep.com/sdk-reference/graph/episode/get-graph-episodes
- Graphiti OSS/MCP reference: https://github.com/getzep/graphiti
- Supermemory API v5 (read 2026-11-11): https://supermemory.ai/docs/v5/api-reference/overview,
  https://supermemory.ai/docs/ingestion/add-memories, https://supermemory.ai/docs/recall/search,
  and https://supermemory.ai/docs/concepts/filtering
- Cognee REST API lifecycle: https://docs.cognee.ai/api-reference/introduction,
  https://docs.cognee.ai/cognee-cloud/functionality/dataset-management, and
  https://docs.cognee.ai/api-reference/search/search
