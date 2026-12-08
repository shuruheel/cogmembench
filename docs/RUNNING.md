# Running CogMemBench

This guide contains the operational detail intentionally kept out of the community-facing
README. It covers credential-free validation, cognitive-v2 experiments, ablations, adapters,
provider-backed models, and release preparation.

Deterministic reference results validate benchmark machinery only. Never present or pool them as
evidence about a real model or memory substrate.

## Install

```bash
python -m venv .venv
. .venv/bin/activate
pip install -e ".[dev]"
cogmembench inspect
```

## Generate and validate cognitive-v2 worlds

```bash
cogmembench generate --scale development --seed 42 \
  --generator-version cognitive-v2 \
  --output scenarios/fixtures/cognitive-v2-42.jsonl

cogmembench validate-cognitive-v2 \
  --scenarios scenarios/fixtures/cognitive-v2-42.jsonl \
  --output results/aggregated/cognitive-v2-42-validation.json

cogmembench validate-generators-v2 \
  --scenarios scenarios/fixtures/cognitive-v2-42.jsonl \
  --output results/aggregated/cognitive-v2-42-generator-validity.json

cogmembench validate-evaluators-v2 \
  --output results/aggregated/cognitive-v2-evaluator-adversarial.json

cogmembench validate-counterfactuals-v2 \
  --scenarios scenarios/fixtures/cognitive-v2-42.jsonl \
  --output results/aggregated/cognitive-v2-42-counterfactuals.json
```

`validate-generators-v2` hashes lifecycle, ledger, and DAG shapes independently from wording;
enforces causal-world uniqueness and template-concentration thresholds; and scans public events
for evaluator IDs or direct checkpoint answers. `validate-evaluators-v2` exercises matched
positive and negative cases for hedging, paraphrase, granularity equivalence, stale beliefs,
unsupported reuse, alternative valid remediation wording, and post-hoc evidence. These are
mechanical controls; independent human agreement remains required for Gate 3.

### History pressure

A memory treatment can only beat transcript replay when the history does not fit in the read
budget. The bitemporal and decision-lineage worlds hold 90–150 tokens of observed events against
a 1,200-token matched budget, so budget-matched `transcript` is the full history for them and no
substrate can outperform it. `validate-cognitive-v2` reports this per family under
`history_pressure` (observed tokens divided by the tightest read budget) and fails on it with
`--require-history-pressure`.

Generate worlds that pass with `--history-pressure tiered`:

```bash
cogmembench generate --scale development --seed 42 \
  --generator-version cognitive-v2 --history-pressure tiered \
  --output scenarios/fixtures/cognitive-v2-pressure-42.jsonl

cogmembench validate-cognitive-v2 --require-history-pressure \
  --scenarios scenarios/fixtures/cognitive-v2-pressure-42.jsonl
```

This inserts the observed events of sibling worlds from the same family (same templates,
different entities) between the last observed event and the first checkpoint, until the history
is 1.5× (easy), 3× (medium) or 6× (hard) the matched budget, and makes every event and question
name its subject. Gold answers and ledgers are unchanged. The default (`none`) reproduces the
committed fixtures byte for byte. Use pressured worlds for any comparison between a substrate and
the transcript controls.

Recursive worlds ask their first question before the correction arrives, so their background
goes between the last diagnostic shard and the derive checkpoint, and every later event moves
by the same amount. Two more background events sit directly before each reuse checkpoint:
those read under a 100-token budget, and without them the conclusion stored one message
earlier is still the last thing in a transcript window. A read budget of background also sits
between the forensic correction and the repair checkpoint: the correction is one
self-contained message, and in the 2026-11-11 pressured canary the budget-matched transcript
answered repair from it. The reuse questions state the two values `basis` is scored against.
Unpressured, a recursive world holds
about 630 observed tokens, so the transcript controls hold all of it at the 1,200-token derive
and repair checkpoints (in the 2026-11-10 canary both transcript arms answered 0.94 of it).

`--subject-references alias|disjoint` (with `--history-pressure tiered`) changes how sessions and
questions name the subject; `disjoint` gives each session after the first its own nickname, role
or pronoun. `--reference-styles` narrows the styles. The default `identifier` changes nothing.
`--lexical-traps` (also with `--history-pressure tiered`) rewrites each bitemporal correction so
the superseded report is the closer keyword match, and draws background from same-attribute
worlds. It is experimental: on the offline proxy it raises the control's number, and release
refuses trapped worlds. `--session-turns N` (default 1 = off) renders each
user or assistant event as N turns of one session with the fact in the middle. Times are
relabelled as `t * N + (fact turn - 1)`, not kept. See `docs/HEADROOM.md`.

### Efficiency tier

`generate-efficiency` builds history groups: K worlds of one family that share one history,
byte for byte, so one ingestion serves K x c checkpoints (c = 1 for decision lineage, 3 for
bitemporal). Each world keeps its own subject, ledger and gold. The defaults give 3 groups of
12 per family and a 48,000-token history (ratio 20 x ratio budget 2,400). A world is about
650 KB of JSON; the 72 default worlds are 49 MB. Generate them; do not commit them.

```bash
cogmembench generate-efficiency --family decision_lineage,bitemporal_belief_revision \
  --groups 3 --group-size 12 --ratio 20 --ratio-budget 2400 \
  --subject-references alias --seed 20261112 --output W.jsonl
cogmembench check-efficiency --scenarios W.jsonl --budgets 300,600,1200,2400 \
  [--k-policy fill|fixed --retrieval-k 8] --output PREFIX
```

`check-efficiency` is offline and exits 1 unless the ratio, window, oracle and group checks
pass. The window check covers every checkpoint, with answers of 0 to 1,024 tokens after each
earlier question. Template concentration is a warning here, not a failure. The proxy reads at
the k `run-budget-sweep` uses; pass the sweep's `--k-policy` and `--retrieval-k`. Refused: `--subject-references identifier`, `recursive_investigation`,
`--lexical-traps` and `--session-turns` above 1. See `docs/HEADROOM.md`.

Available profiles are `smoke` (1 variant per family), `development` (5), `lite` (20),
`calibration` (40), and `publication` (150). A calibration suite therefore contains 120 worlds:

```bash
cogmembench generate --scale calibration --seed 42 \
  --generator-version cognitive-v2 \
  --output scenarios/fixtures/cognitive-v2-calibration-42.jsonl
```

## Run and report a treatment matrix

```bash
cogmembench run-cognitive-v2 \
  --scenarios scenarios/fixtures/cognitive-v2-42.jsonl \
  --model deterministic-v1 \
  --conditions stateless,transcript,transcript-full,automatic-passive,agent-directed-active,oracle-passive \
  --adapter reference --run-id cognitive-v2-reference

cogmembench report-cognitive-v2 --run-id cognitive-v2-reference
```

The runner uses balanced condition order, a fresh namespace per trial, logical scenario time,
bounded retrieval, observable tool traces, and separate raw and evaluated artifacts. `transcript`
uses the retrieval treatments' read-token ceiling; `transcript-full` replays the complete earlier
stream. `--retrieval-k`, `--retrieval-tokens`, the scaffold version, and the prompt hash are
recorded in the manifest.

The default reasoning scaffold is `canonical-v1`. The protocol's sensitivity subsample uses
`--scaffold minimal-v1` and is analyzed separately rather than pooled.

Registered recursive residual experiments use `--recursive-lifecycle-policy` with one of
`baseline`, `typed-conclusion-capture`, `typed-repair-no-supersession`, or
`revision-aware-supersession`. These policies are experimental capture/lifecycle treatments, not
ordinary benchmark defaults; the default remains `baseline`. `--scaffold schema-explicit-v1`
contains the exact frozen S1 sentence and likewise must not be pooled with canonical runs. The
seed-20260828 sequence has already executed and stopped, so use its
[result report](../results/aggregated/recursive-frozen-sequence-20260828.md) rather than rerunning it
unchanged.

The passing replacement C1b additionally uses
`--recursive-selection-policy conclusion-aware-v1`. The default is `adapter-default`; the
experimental policy is scoped to the initial recursive `reuse` checkpoint and must not be pooled
with default runs. Its exact candidate ordering, deduplication, and stop/go boundary are frozen in
[`recursive-selection-v2-20260828.json`](../configs/preregistrations/recursive-selection-v2-20260828.json).

Replacement C2c uses `--recursive-selection-policy revision-evidence-aware-v1`. It applies the same
Conclusion-first/deduplication/exact-100-token rule at initial and repaired reuse, and permits up to
32 public candidates only at the symmetric 1,200-token repair checkpoint. Its frozen V4 contract
and terminal result are in
[`recursive-revision-v4-20260828.json`](../configs/preregistrations/recursive-revision-v4-20260828.json)
and the [C2c report](../results/aggregated/recursive-revision-v4-20260831.md). The six registered
cells are complete; do not rerun them unchanged. R1 was deliberately not run because candidate
absence did not occur.

To compare an iteration against an earlier steering report:

```bash
cogmembench report-cognitive-v2 \
  --run-id cognitive-v2-current --previous-run-id cognitive-v2-previous
```

### Observation turns and the cross-treatment metric

`run-cognitive-v2` calls the model only at checkpoints, and on every event in the
`agent-directed-active` treatment, where the turn is the agent's only chance to write memory
(`--observation-turns silent`, the default). Runs before 2026-11 called the model on every event
and stored its filler replies as memory; `--observation-turns respond` reproduces that. On the
development profile the silent default removes about 70% of model calls. The mode is recorded in
the manifest and in each row.

Compare treatments on `answer_accuracy`. It scores only what the agent answered, so stateless,
transcript and substrate treatments share one scale. `task_success` is not comparable across
treatments in the recursive family: it requires the stored conclusion inside a retrieved
context, which a transcript treatment never has, capping it at 1/3 there. Oracle rows carry no
`answer_accuracy` because no model answers in them.

## Analyze ablations, cost, power, and failures

Run full and ablated cells against the same public scenario file:

```bash
cogmembench run-cognitive-v2 \
  --scenarios scenarios/fixtures/cognitive-v2-calibration-42.jsonl \
  --conditions stateless,automatic-passive \
  --adapter reference --run-id cognitive-v2-full

cogmembench run-cognitive-v2 \
  --scenarios scenarios/fixtures/cognitive-v2-calibration-42.jsonl \
  --conditions stateless,automatic-passive \
  --adapter reference --ablation no-temporal-metadata \
  --run-id cognitive-v2-no-temporal

cogmembench analyze-cognitive-v2 \
  --evaluated results/evaluated/cognitive-v2-full.jsonl,results/evaluated/cognitive-v2-no-temporal.jsonl \
  --output results/aggregated/cognitive-v2-ablation-analysis.json

cogmembench failures-cognitive-v2 \
  --evaluated results/evaluated/cognitive-v2-full.jsonl

cogmembench cost-cognitive-v2 \
  --evaluated results/evaluated/cognitive-v2-full.jsonl --profile iteration

cogmembench power-cognitive-v2 \
  --evaluated results/evaluated/cognitive-v2-full.jsonl \
  --treatment automatic-passive --baseline transcript \
  --minimum-effect 0.10 --assumed-sd 0.30
```

Other supported removals are `no-provenance-links`, `no-evidence-claim-distinction`,
`no-stored-intermediate-conclusions`, `no-dependency-tracking`, `no-supersession`,
`no-active-retrieval`, `no-lesson-consolidation`, and `no-audit-receipt`.

Analysis treats worlds as the primary unit, pairs rows by scenario/model/repetition, rejects
mismatched public hashes, and performs a nested template/world/observation bootstrap. It emits
accuracy-by-depth and revision-by-depth curves, matched treatment and ablation deltas,
missingness, calibration, and the frozen mixed-effects target specification.

## Run local baseline adapters

First validate their contract and portability behavior:

```bash
cogmembench validate-adapter-v2 --adapter reference
cogmembench validate-adapter-v2 --adapter flat --portability-audit
cogmembench validate-adapter-v2 --adapter summary --portability-audit
cogmembench validate-adapter-v2 --adapter vector --portability-audit
cogmembench validate-adapter-v2 --adapter hybrid --portability-audit
```

Then run a matched matrix:

```bash
for adapter in flat summary vector hybrid; do
  cogmembench run-cognitive-v2 \
    --scenarios scenarios/fixtures/cognitive-v2-42.jsonl \
    --conditions automatic-passive --adapter "$adapter" \
    --run-id "cognitive-v2-${adapter}"
done
```

BM25, vector, and hybrid index the same canonical rendering; summary compresses the same
temporally visible fields. With `deterministic-v1`, vector and hybrid use credential-free feature
hashing to test the harness. Provider embeddings require `COGMEMBENCH_EMBEDDING_API_KEY` or
`OPENAI_API_KEY`; optional settings are `COGMEMBENCH_EMBEDDING_BASE_URL` and
`COGMEMBENCH_EMBEDDING_MODEL`.

## Validate and run external adapters

Every non-reference treatment run performs a mandatory portability preflight before scheduling
trials. Run it directly when diagnosing an integration:

```bash
# MindGraph public HTTP API
MINDGRAPH_BASE_URL=http://127.0.0.1:18790 \
  cogmembench validate-adapter-v2 --adapter mindgraph-v2 --portability-audit

MINDGRAPH_BASE_URL=http://127.0.0.1:18790 \
  cogmembench validate-adapter-v2 --adapter mindgraph-native-v2 --portability-audit

# Self-hosted Mem0 OSS REST server
MEM0_BASE_URL=http://127.0.0.1:8000 MEM0_API_KEY=... \
  cogmembench validate-adapter-v2 --adapter mem0-oss --portability-audit

# Zep Cloud Graph API
ZEP_API_KEY=... \
  cogmembench validate-adapter-v2 --adapter zep-cloud --portability-audit

# Cognee REST API v1
COGNEE_BASE_URL=http://127.0.0.1:8000 COGNEE_API_KEY=... \
  cogmembench validate-adapter-v2 --adapter cognee --portability-audit
```

The same adapter names are accepted by `run-cognitive-v2`. Use
`--operating-mode matched-budget` for fixed comparison budgets. Use
`--operating-mode natural` only with separately frozen, vendor-reviewed `--retrieval-k` and
`--retrieval-tokens` settings. Never pool natural and matched-budget results.

See [EXTERNAL_ADAPTER_KIT.md](EXTERNAL_ADAPTER_KIT.md) for mapping and evidence semantics.

## Use provider-backed reasoning models

Real-model runs use an OpenAI-compatible provider. With OpenRouter, set the credential and pass an
exact configured model identifier:

```bash
export OPENROUTER_API_KEY=...
cogmembench run-cognitive-v2 \
  --scenarios scenarios/fixtures/cognitive-v2-42.jsonl \
  --model open-model --adapter reference --run-id provider-smoke \
  --max-inference-cost-usd 0.25
```

Model aliases and provider routing are configured in `configs/models.yaml`. Publication runs
require provider-native snapshot pinning wherever available; unpinned router aliases are
iteration evidence only. A real-model run should set `--max-inference-cost-usd`; the runner pins
the configured provider with fallbacks disabled, records provider-reported request costs, and
refuses the next request when its conservative catalog-price bound would cross the run cap.
That bound is 2 x ((UTF-8 bytes of the request + 4,096) x input price + 1,024 output tokens x
output price), many times a typical call's cost, so a cap equal to the run's expected spend
refuses the run's last calls. Give a run room for one such call above what it should spend.
Development catalogs can be versioned separately and selected with, for example,
`--model-config models-calibration-20260827.yaml`; the manifest records the selected path and hash
without changing historical protocol-locked `configs/models.yaml`.

## Run a local MindGraph integration

MindGraph must be started independently. The exact server command depends on the sibling
MindGraph checkout and is not part of this standalone repository. The benchmark-facing contract
requires a reachable public HTTP server:

```bash
MINDGRAPH_BASE_URL=http://127.0.0.1:18790 \
  cogmembench validate-adapter-v2 --adapter mindgraph-v2 --portability-audit

MINDGRAPH_BASE_URL=http://127.0.0.1:18790 \
MINDGRAPH_SERVER_VERSION=1.12.0 \
MINDGRAPH_SERVER_SOURCE_SHA=<40-character-git-sha> \
MINDGRAPH_SERVER_BINARY_SHA256=<sha256-of-server-binary> \
MINDGRAPH_WIKI_AUTOCOMPILE=off \
MINDGRAPH_BIBLIO_ENRICHMENT=off \
  cogmembench run-cognitive-v2 \
  --scenarios scenarios/fixtures/cognitive-v2-42.jsonl \
  --model deterministic-v1 --adapter mindgraph-v2 --run-id mindgraph-smoke
```

The adapter resets only nodes owned by the trial's derived namespace. Automatic wiki compilation
must be disabled for matched runs because it is outside the treatment, adds unmetered model calls,
and may outlive graph reset. External internal-model and embedding usage remains an explicit lower
bound unless the service exposes complete accounting.

The current `mindgraph-v2` mapped adapter uses the agent-scoped `/nodes` listing and canonical
lexical ranking because the public `/search` API cannot filter by agent. It validates remote
mapped persistence and isolation, not native MindGraph search quality. A native-search experiment
uses `mindgraph-native-v2`, requires the distinct `/search/agent` server contract, and remains a
mapped evidence cell because only retrieval is native. Older servers fail with 404 rather than
silently executing an unscoped search.

## Run MindGraph in natural mode

`mindgraph-v2` and `mindgraph-native-v2` store the benchmark's canonical records as plain nodes
and read them back by keyword search. `mindgraph-natural` instead gives MindGraph what a deployed
agent would: each session of public events goes to `POST /ingest/session`, where the server
chunks it, extracts typed nodes and deduplicates; each checkpoint reads the server's own text
rendering from `POST /retrieve/context`. This is the configuration that exercises extraction.

It needs a server that can extract (an LLM provider and an embedding provider configured in the
server's environment) and that holds nothing else, because isolation between trials is a
whole-graph `POST /clear`:

```bash
# A throwaway server on its own data directory and port.
MINDGRAPH_DB_PATH=/tmp/cogmembench-natural-db MINDGRAPH_PORT=18797 \
MINDGRAPH_WIKI_AUTOCOMPILE=off MINDGRAPH_BIBLIO_ENRICHMENT=off \
  ../mindgraph-rs/target/release/mindgraph-server &

MINDGRAPH_BASE_URL=http://127.0.0.1:18797 COGMEMBENCH_MINDGRAPH_DEDICATED=1 \
  cogmembench run-cognitive-v2 \
  --scenarios scenarios/fixtures/cognitive-v2-pressure-42.jsonl \
  --model strong-model --adapter mindgraph-natural --operating-mode natural \
  --conditions stateless,transcript,transcript-full,automatic-passive \
  --max-inference-cost-usd 5 --run-id natural-42
```

The adapter refuses to start without `COGMEMBENCH_MINDGRAPH_DEDICATED=1` and refuses any
address that is not loopback. Never point it at a server whose graph you want to keep.

What to know before running it:

- **It costs extraction spend on the server, outside `--max-inference-cost-usd`.** That cap
  covers only the tested agent. `validate-cognitive-v2` reports `sessions` and `observed_tokens`
  per family under `history_pressure`; one pass ingests each world once (in `automatic-passive`).
  The run also ingests one sentinel event for the portability preflight.
- **Only `automatic-passive` is supported.** Nothing canonical is written, so
  `agent-directed-active` and `oracle-passive` are recorded with `capability_absent: true`, not
  as failures or zeros, and the steering report lists them separately. Snapshot-based policy
  metrics are `null`.
- **Time.** Logical time N is ingested as the date `base_date` + N days, and extraction is told
  so. A checkpoint that names "knowledge available at time K" reads with `as_of` set to K's date.
- **Small budgets.** The server will not render text under 256 tokens. For the recursive reuse
  checkpoints (100 tokens) the adapter keeps only the top-ranked graph item lines, without the
  legend, headers or transcript windows.
- **Settings** are a JSON object in `COGMEMBENCH_MINDGRAPH_NATURAL`, recorded in each row's
  usage metadata. `{"layers": ["reality", "intent", "action", "memory"]}` skips Epistemic
  extraction: the write-side layer ablation. Other keys: `node_limit` (40),
  `graph_expansion_limit` (9), `chunk_limit` (5), `article_limit` (0), `session_window` (4),
  `evidence_max_tokens` (1200), `base_date`, `recall_extra`. Set `max_extraction_tokens` on
  every live run: once extraction has used that many prompt-plus-completion tokens, no further
  session is submitted and the remaining trials fail fast.
- Compare on `answer_accuracy`. The recursive trace-verified metrics look for the gold strings
  verbatim in the retrieved context and will under-credit extracted, paraphrased nodes.

The adapter is tested against a fake server and its `/clear` and `/retrieve/context` requests
were checked against a real one. No live extraction run has been made with it.

`--save-graphs` keeps each world's database after the run so it can be replayed without
extraction; see [SAVED_GRAPHS.md](SAVED_GRAPHS.md).

## Run Supermemory in natural mode

`supermemory-natural` runs Supermemory (supermemory.ai) through the same contract as
`mindgraph-natural`. Each session of public events is sent as one dated conversation document
to `POST /ns/{namespace}/document`. Each checkpoint reads the profile
(`POST /ns/{namespace}/profile`) and the search (`POST /ns/{namespace}/search`) and shows the
agent both, in the order the API returned them, inside the read budget. Nothing is re-ranked
and no benchmark record is written.

**Status: implemented from the public API documentation as read on 2026-11-11, checked
against it again on 2026-11-12, and tested against a fake transport only. No live call has
been made.** The documentation pages each
call is based on are listed at the top of `cogmembench/substrate/supermemory_natural.py`. The
adapter uses API v5, where the v3/v4 "container tag" is called a namespace and is part of the
URL path.

```bash
export SUPERMEMORY_API_KEY=...   # an organization owner or admin key, see below

# Ingests one sentinel event. Checks ingestion, the as-of bound and reset before any run.
cogmembench validate-adapter-v2 --adapter supermemory-natural --portability-audit

cogmembench run-cognitive-v2 \
  --scenarios scenarios/fixtures/cognitive-v2-pressure-42.jsonl \
  --model strong-model --adapter supermemory-natural --operating-mode natural \
  --conditions stateless,transcript,transcript-full,automatic-passive \
  --max-inference-cost-usd 5 --run-id supermemory-natural-42
```

What to know before running it:

- **Key.** `SUPERMEMORY_API_KEY` is required and is sent only as a bearer header; it is not
  written to a manifest, a usage report or a result row. `reset` deletes the trial's namespace
  with `DELETE /ns/{namespace}`, which the documentation restricts to an organization owner or
  admin, so a namespace-scoped key is not enough. `SUPERMEMORY_BASE_URL` defaults to
  `https://api.supermemory.ai`; any other address must be https or loopback.
- **It costs ingestion spend at Supermemory, outside `--max-inference-cost-usd`.** The list
  prices in the billing documentation on 2026-11-11 were 0.005 USD per 1,000 ingested text
  tokens, 0.005 USD per 1,000 searches and 0.10 USD per 1,000 operations; the Free plan
  includes 5 USD of credits a month. `validate-cognitive-v2` reports `observed_tokens` per
  family; one pass ingests each world once. Set `max_ingest_tokens` on every live run: once
  that many tokens of session text have been submitted (benchmark counter, not Supermemory's),
  no further session is submitted and the remaining trials fail fast. An exhausted balance
  answers HTTP 402 and fails the trial.
- **Isolation.** Each benchmark namespace maps to the Supermemory namespace
  `<namespace_prefix>-<hash>`. `reset` deletes it, then confirms that it lists no document and
  that a search returns nothing. No organization-wide call is made. The last trial's content
  stays in its namespace after the run; delete the `sessions-*` namespaces afterwards.
- **Only `automatic-passive` is supported.** `agent-directed-active` and `oracle-passive` are
  recorded with `capability_absent: true`, as for `mindgraph-natural`.
- **Time.** Logical time N is the date `base_date` + N days. The date is sent as the document
  `date` and as the numeric metadata field `session_timestamp`. A read sends the metadata
  filter `session_timestamp lte <as-of date>`, where the as-of date is the checkpoint's
  "knowledge available at time K" when it names one and the read's own time otherwise. The
  adapter then checks every returned result again and drops one whose own or source-document
  date is later, or that carries no date at all. The usage metadata counts both kinds of drop
  (`results_dropped_after_as_of`, `results_dropped_undated`); a non-zero count means the
  service's filter did not cover something and is worth reading before the scores. The search
  API has no valid-time parameter, so `valid_at` reaches Supermemory only through the wording
  of the question.
- **Processing.** Ingestion is asynchronous. Before a read, and before the usage report, the
  adapter polls `GET /ns/{namespace}/document/{id}` until `system.status` and
  `system.dreamingStatus` are both `done`, and raises after `processing_timeout_seconds`.
  `dreaming` defaults to `dynamic`, the product default, under which memories can take minutes
  to form. `{"dreaming": "instant"}` forms memories for each document on its own, finishes
  sooner and bills one extra operation per document. The Supermemory documentation says to use `dynamic` in real
  applications for quality and cost, and `instant` for quickstarts, tests and any flow that
  reads right after an add. The choice should be frozen before a comparison run.
- **Settings** are a JSON object in `COGMEMBENCH_SUPERMEMORY_NATURAL`, recorded in each row's
  usage metadata: `recall` (`profile+search`), `profile_budget_share` (0.5),
  `search_mode` (`hybrid`), `search_limit` (10), `dreaming` (`dynamic`),
  `evidence_max_tokens` (1200), `max_ingest_tokens`, `processing_timeout_seconds` (900),
  `reset_timeout_seconds` (120), `poll_seconds` (5), `base_date`, `namespace_prefix`
  (`sessions`, neutral on purpose: the service sees it) and `search_extra`, which is forwarded to the search verbatim (for example
  `{"rerank": "order"}`) and cannot replace the query, the filter or the limit.
- **Recall is profile plus search** (owner, 2026-11-12), the path the documentation gives for
  an agent: the profile is put in the context and a search supplies what is relevant to the
  question. The layout is the documentation's "full context pattern": `User Background:`
  (static entries), `Current Context:` (dynamic entries), `Relevant Memories:` (search
  results). `{"recall": "search"}` reads the search alone.
  - Budget: the documentation gives no rule. The profile is admitted first, up to
    `profile_budget_share` (0.5) of the read budget; then the search results, skipping one
    the profile already shows; then whatever profile entries the rest of the budget holds. An
    entry is never cut.
  - Looking back in time: a profile entry has no date field, so the as-of bound cannot be
    checked on it. When a session later than the as-of date has been ingested, static entries
    are left out and a dynamic entry is kept only if the date it starts with is inside the
    bound; the usage metadata counts them (`profile_entries_dropped_as_later`). When nothing
    later has been ingested the profile is shown whole.
  - Custom buckets are not read.
- Usage is a lower bound: Supermemory reports no extraction or embedding tokens, so only the
  adapter's write and read counts are known.

## Run Mem0 and Zep in natural mode

`mem0-natural` (Mem0 Platform, API v3) and `zep-natural` (Zep Cloud, API v4) run through the
same capture-only contract as `supermemory-natural`. Each session part of public events is
sent through the service's own write path. Each checkpoint reads through its own read path.
Nothing is re-ranked and no benchmark record is written. Only `automatic-passive` is
supported; `agent-directed-active` and `oracle-passive` are recorded with
`capability_absent: true`.

**Status: implemented from the public API documentation as read on 2026-11-17 and tested
against fake transports only. No live call has been made.** The documentation pages each call
is based on are listed at the top of `cogmembench/substrate/mem0_natural.py` and
`cogmembench/substrate/zep_natural.py`.

```bash
export MEM0_API_KEY=...   # or ZEP_API_KEY for zep-natural

# Ingests one sentinel event on the live service; refused without --live.
cogmembench validate-adapter-v2 --adapter mem0-natural --portability-audit --live

cogmembench run-cognitive-v2 \
  --scenarios scenarios/fixtures/cognitive-v2-pressure-42.jsonl \
  --model strong-model --adapter mem0-natural --operating-mode natural \
  --conditions stateless,transcript,transcript-full,automatic-passive \
  --max-inference-cost-usd 5 --run-id mem0-natural-42
```

| | `mem0-natural` | `zep-natural` |
|---|---|---|
| Key, base URL | `MEM0_API_KEY`, `MEM0_PLATFORM_BASE_URL` (default `https://api.mem0.ai`; `MEM0_BASE_URL` stays the OSS server) | `ZEP_API_KEY`, `ZEP_API_URL` (default `https://api.getzep.com`) |
| Settings | JSON in `COGMEMBENCH_MEM0_NATURAL` | JSON in `COGMEMBENCH_ZEP_NATURAL` |
| Isolation | One Mem0 user `sessions-<hash>` per namespace. `reset` deletes its memories, waits for the delete event, then checks the list count and a search are empty | One Zep user `sessions-<hash>` per namespace. `reset` deletes the user, waits for the delete task, creates it again and checks edge and episode search are empty |
| Write | `POST /v3/memories/add/` per session part, with `observation_date`, `timestamp` (backdates `created_at`) and the session date in metadata | One thread per session part; `POST /api/v4/threads/{uuid}/messages` in batches of 30, `reference_time` = session date |
| Polling | `GET /v1/event/{id}/` until `SUCCEEDED`; `FAILED` fails the trial | `GET /api/v4/tasks/{uuid}` until `succeeded`; `partial` is counted (`tasks_partial`); `failed` fails the trial |
| Read | `POST /v3/memories/search/`, `top_k` 10, service defaults otherwise; each memory shown as `[date] memory` | `POST /api/v4/graphs/{uuid}/context` with the question as `query`; the block is split into lines |
| As-of | Search filter `created_at lte <as-of date>` and `reference_date`; the client also drops a result dated later, updated by a later session, or undated | A `created_at` fence at the server start of the first later-dated session; the client drops what was created after it and summaries linked to a later session, then re-renders the block |
| Valid time | Not sent: the search has no valid-time parameter | Sent as `valid_at` / `invalid_at` date filters (`send_valid_time`) |

Both ingest at the service's expense, outside `--max-inference-cost-usd`; their cost per world
shows `unknown`. Set `max_ingest_tokens` on every live run. The last trial's user stays on the
service after the run; delete the `sessions-*` users afterwards. Usage is a lower bound and
counts every dropped result by reason (`results_dropped`); a non-zero count is worth reading
before the scores.

## Score natural-mode answers

The scoring rules are written down in [SCORING.md](SCORING.md). The default is `natural-v3`
(from 2026-12-07); `natural-v1` and `natural-v2` are frozen and stay selectable with
`--scoring-version`. Every result carries `scoring_version`. A row that records none is natural-v1.

```bash
python -m cogmembench.evaluators.freeze --scoring-version natural-v1   # 54 committed scores, no model calls
python -m cogmembench.evaluators.judged validate --pairs tests/fixtures/judge_pairs.jsonl   # paid
```

`tests/test_scoring_freeze.py` (natural-v1) and `tests/test_scoring_freeze_v2.py` (natural-v2)
fail if a rule change moves a committed score. Change a rule
only by the steps in SCORING.md, "Changing a rule".

Judge a run's wording misses under a cap (SCORING.md, "Judge budget"):

```bash
# Free: which pairs are pending, the estimate, and judged ranges. No model call.
python -m cogmembench.cli judge-cognitive-v2 --run-id <run> --budget-usd 0
# Paid, needs OPENROUTER_API_KEY: judge until $0.25 is spent.
python -m cogmembench.cli judge-cognitive-v2 --run-id <run> --budget-usd 0.25
# Or judge right after a run.
python -m cogmembench.cli run-cognitive-v2 ... --judge-budget-usd 0.25
# Trials and worlds instead of a run: writes only --output.
python -m cogmembench.cli judge-cognitive-v2 --trials results/raw/natural-bank-20261112 \
  --scenarios scenarios/diagnostic/natural-bank-20261112 --budget-usd 0 \
  --output /tmp/judged.json
```

The judge step's run configuration is these options; the runner has no judge setting. Every
judge step reuses the committed verdicts in `results/judged`, so the 59 recorded pairs of the
bank cost nothing. `--verdicts` (or `--judge-verdicts` on a run) adds more files.
`--no-recorded-verdicts` turns the reuse off. With a budget above 0 it is refused unless new
verdicts go outside `results/judged` (`--cache` or `--results-root`): a second verdict for a
committed pair could contradict it.

With `--run-id` the evaluated rows, steering report and manifest are rewritten. New verdicts
go to `results/judged/verdicts-<run>.jsonl` and the ledger to
`results/judged/<run>-ledger.json`. The command exits 1 when anything is left unjudged.

## Prepare a publication candidate

Publication candidates are canaried, checked against named development references, and audited
before an immutable freeze:

```bash
cogmembench prepare-cognitive-v2-release \
  --scenarios scenarios/held_out/newly-generated.jsonl --split publication \
  --reference development=scenarios/fixtures/cognitive-v2-calibration-42.jsonl \
  --headroom-report results/aggregated/headroom-<date>.json \
  --output scenarios/held_out/publication-v2.jsonl

cogmembench freeze-cognitive-v2-protocol \
  --spec configs/cognitive_v2_freeze.example.json \
  --output configs/protocols/cognitive-v2-publication.json
```

Do not create the real publication freeze until the pilot, independent human agreement, vendor
review, and cost/power gates pass. The checked-in example is scaffolding and must not be frozen
unchanged. See [REPRODUCIBILITY_V2.md](REPRODUCIBILITY_V2.md) for annotation and publication-bundle
requirements.

## Compatibility suite

The earlier schema-v1 integration suite remains available:

```bash
cogmembench generate --scale smoke --seed 42
cogmembench run --scale smoke --model deterministic-v1 --backend reference
cogmembench evaluate --run-id latest
cogmembench report --run-id latest
cogmembench export-trajectories --run-id latest
```

Its stateless, transcript, flat BM25, MindGraph passive, and MindGraph active-prefetch conditions
are compatibility coverage, not primary cognitive-v2 evidence.

## Repeat extractions and compare by world

One extraction per world cannot tell a server change from extraction noise. On the bank
worlds the extraction SD is 0.12 and the agent SD 0.04. `run-campaign` repeats extraction
under a cost guard; `analyze-paired-worlds` compares two arms by world.

```bash
cogmembench run-campaign --campaign-id mg-e3 --arm mindgraph \
  --scenarios scenarios/diagnostic/natural-bank-20261112 --adapter mindgraph-natural \
  --conditions transcript,automatic-passive --extractions 3 \
  --server-command "mindgraph-server" --max-campaign-usd CAP --acknowledge-estimate ESTIMATE
cogmembench analyze-paired-worlds --campaign results/campaigns/mg-e3 \
  --treatment mindgraph@automatic-passive --baseline mindgraph@transcript
```

Run without `--acknowledge-estimate` first: the campaign prints its estimate and the cap it
needs, and runs nothing. See [REPETITIONS.md](REPETITIONS.md) for the model, the cost guard
and the bank figures.

## Artifacts

Runs write checkpointed JSONL to `results/raw`, evaluated rows to `results/evaluated`, traces to
`results/traces`, aggregate JSON and Markdown to `results/aggregated`, and compatibility-suite
trajectories to `results/trajectories`. Manifests record scenario and schedule hashes, prompt and
configuration hashes, repository state, conditions, capabilities, budgets, model identity, and
observable usage.

Saved MindGraph graphs are not under `results/`. `run-cognitive-v2 --save-graphs` keeps each
`mindgraph-natural` world's database under `$COGMEMBENCH_ARTIFACTS_DIR` (default
`~/.local/share/cogmembench`), and `replay-graph` reads one again without extraction. See
[SAVED_GRAPHS.md](SAVED_GRAPHS.md).

Held-out worlds and their seeds are also kept under the artifacts root, never in the repository;
only a hash commitment is committed. See [HELD_OUT.md](HELD_OUT.md). Leaderboard rows and their
required fields are in [LEADERBOARD.md](LEADERBOARD.md).

## Ask decision lineage under answer schema 2

`--answer-schema 2` on `generate` drops `later_evidence_excluded` from the decision-lineage
audit question and states a read cutoff at the outcome report. The default, 1, writes the same
bytes as before. Committed worlds can be rewritten without regenerating:

```bash
cogmembench generate --generator-version cognitive-v2 --family decision_lineage \
  --history-pressure tiered --seed 20261112 --answer-schema 2 --output worlds-v2.jsonl
python -m cogmembench.scenarios.answer_schema --input A.jsonl --output B.jsonl --version 2
```

A second reader profile, `strong-reader` (`openai/gpt-5.5`, reasoning effort `medium`, OpenAI
standard tier only, no fallback), is in `configs/models-readers.yaml`; select it with
`--model-config models-readers.yaml`. See
`docs/READER_QUALIFICATION.md` for both.

## Recursive apply variant

Opt-in recursive worlds whose answers are identifiers, with a stale-conclusion trap and an
optional aggregation checkpoint. Default generation is unchanged. Scoring is in
[SCORING.md](SCORING.md) under "Additions"; limits are in [LIMITATIONS.md](LIMITATIONS.md).

```bash
cogmembench generate --scale development --seed 20261112 \
  --generator-version cognitive-v2 --family recursive_investigation \
  --recursive-variant apply --aggregation-checkpoints --history-pressure tiered \
  --output scenarios/fixtures/recursive-apply-20261112.jsonl

cogmembench check-transcript-oracle --with-alias \
  --scenarios scenarios/fixtures/recursive-apply-20261112.jsonl

cogmembench validate-cognitive-v2 --require-history-pressure \
  --scenarios scenarios/fixtures/recursive-apply-20261112.jsonl
```

`--recursive-reuse-budget` sets the read budget of the two apply checkpoints: 64 to 1,024
tokens, 256 by default. On seed 20261112 the development scale gives 5 worlds; the oracle
check passes on all 10 (each world and its nickname version), and validation reports
`answer_accuracy` 1.0 for each. The oracle reads templates; it is not a model ceiling.

## Standard controls and the comparison table

Every comparison needs four control arms on the same worlds: `stateless`, `bm25-content`
(keyword search over the text of what was said), `dense-content` (dense search over the same
text) and `transcript-full`. One command runs all four in natural mode:

```bash
python -m cogmembench.cli run-controls-v2 --scenarios scenarios/suite.jsonl \
  --model deterministic-v1 --bundle-id 20261117-controls
```

It makes two runner runs, `<bundle>-bm25-content` (stateless, transcript-full, keyword search)
and `<bundle>-dense-content`, and writes `results/raw/<bundle>.controls.json`.
`--include-matched-transcript` adds the transcript cut to the read budget; it is not a standard
control.

`dense-content` embeds with `text-embedding-3-small` (1536 dimensions, $0.02 per million
tokens). `COGMEMBENCH_DENSE_EMBEDDING_MODEL` overrides it; the model in use is written to the
manifest notes, every row's usage metadata and the report label. With an override the memory
cost shows `unknown`, since only the default model's price is known. A real-model run needs
`COGMEMBENCH_EMBEDDING_API_KEY` or `OPENAI_API_KEY` and fails before any run without one. With
`deterministic-v1` the arm uses the hash embedder. Rows, the bundle and the report mark it
`scientific_evidence: false`, and the report labels it "[hash embedder, not evidence]".

With a model other than `deterministic-v1`, `run-controls-v2` first prints an estimate: agent
calls from the campaign rates (`configs/campaign_rates.json`, through `estimate_agent_calls`)
plus the embedding tokens of every event at the pinned price, then a `Guard headroom` line. The
headroom is one conservative call per runner run, priced as the runtime guard prices it, at the
run's largest request: about 4 bytes per token of 500 prompt tokens plus min(B, H) read tokens
(H, the longest history, for `transcript-full`), plus 4,096, at the model's catalog prices, x 2.
It is not expected spend. Without it, a run whose share of the cap is its estimate has its last
calls refused (`inference_cost_limit_exceeded`): one bound is about $0.02 to $0.04 for a
budget-bound read with `strong-model` and about $0.31 for `transcript-full` on 48,000-token
histories, against about $0.002 a call. It exits 2 without running unless
`--max-inference-cost-usd` is at least the estimate plus the headroom; when the model or
embedding has no price, a cap is still required and must cover the priced part (an unpriced
model has no headroom). The cap is the bundle's total exposure, not a per-run cap: the
estimated embedding spend is reserved (the runtime guard wraps only the agent), each run gets
its own headroom, and the rest is split between the two runs in proportion to their estimated
agent spend. Unpriced spend is not bounded by the estimate, so read the run's recorded cost. The
bundle records the estimate and the headroom (`headroom_usd`, `headroom_usd_by_adapter`). `--scoring-version`, `--reader-qualification` and
`--reader-qualification-record` work as on `run-cognitive-v2`.

```bash
python -m cogmembench.cli compare-v2 --bundle results/raw/20261117-controls.controls.json \
  --system results/evaluated/<system-run>.jsonl --output-markdown comparison.md
```

`compare-v2` refuses a table where a control arm is missing on a world a system arm covers.
`--allow-missing-controls` prints `not run` and a warning instead. It also refuses arms that
differ in tested model, operating mode, observation turns, scaffold or the read budget of any
checkpoint. `--allow-mismatched-conditions` compares them anyway and prints each difference as
a warning. A family mean is the mean over worlds of each world's mean over its valid trials,
and the `All` column is the mean over the worlds the arm scored. Invalid trials are counted in
the report header. When a system arm scored fewer worlds than the table covers, the report warns
and adds a table with every arm's mean on that system's scored worlds.

Give `--worlds` (the scenario file or directory the rows ran on) to match every row by id and
public hash and to get three more sections. "By stratum" splits each arm by family, tier and
recipe; a family that mixes recipes (classic and apply recursive worlds) is also split in the
family table, never averaged. "Headroom gate" measures `headroom_gate` on the comparison's own
control rows (control: the better of `bm25-content` and `dense-content`; one-sided 95% bounds)
and warns on each stratum that does not pass, naming the control used; `--headroom-report` checks a `cogmembench
headroom` report on these worlds instead, and refuses a proxy. "System minus the best control"
gives, per system arm, the difference from the control with the highest mean on the shared
worlds, a 95% world bootstrap interval (worlds resampled within family) and a sign-flip p.
Without `--worlds`, rows that carry no public hash are refused and the report warns that strata
and headroom were not checked.

The report also has a table by read budget (see SCORING.md, "Views by read budget") and a
capture and cost table. To compare committed raw rows that were never evaluated, pass them with
the worlds they ran on; they are scored here without a judge, under `--scoring-version`
(natural-v3 by default). Rows are matched to worlds by id and public hash, so a row from another
world with the same id is refused:

```bash
python -m cogmembench.cli compare-v2 \
  --raw-controls results/raw/natural-bank-20261112 \
  --raw-controls results/raw/natural-bank-20261112-comparison/bm25content-recursive-20261112-00.jsonl \
  --raw-system results/raw/natural-bank-20261112-comparison/supermemory-recursive-20261112-00.jsonl \
  --worlds scenarios/diagnostic/natural-bank-20261112 --allow-missing-controls
```

Capture latency is the time from an ingest call to the first poll that saw the memory readable.
The four natural adapters record it in `usage.metadata.capture_timing`. A
synchronous adapter shows `immediate`, an arm without memory `n/a`, and older rows
`not recorded`. Memory cost per world follows `configs/capture_prices.json` (`--prices` reads
another file). An adapter without a known price shows `unknown`, never 0; Supermemory's is a
lower bound, printed `>= $x`. Agent cost per world is the trial's
`metrics.estimated_inference_cost_usd`: token counts priced at the list prices in
`configs/models.yaml`, not billed spend. An arm whose adapter lacks the capability shows `absent`.

## Budget sweep

`run-budget-sweep` runs the controls at several read budgets on the same worlds, usually the
efficiency tier (see "Efficiency tier"):

```bash
cogmembench run-budget-sweep --scenarios W.jsonl --model deterministic-v1 --sweep-id S \
  --budgets 300,600,1200,2400 [--k-policy fill|fixed] \
  [--system NAME=ADAPTER[:SETTINGS_JSON] --allow-reingestion [--usage-log SERVER_LOG]] \
  [--max-sweep-usd CAP --acknowledge-estimate EST --context-window-tokens N] \
  [--allow-plain-worlds] [--agent-trials N] [--budget-counter words|o200k]
cogmembench compare-v2 --sweep results/raw/S.sweep.json [--plot curve.svg] \
  [--output-markdown sweep.md --output-json sweep.json]
```

Plan:

- Per budget B, bundle `S-b<B>` (`run-controls-v2` with `--retrieval-tokens B`):
  `bm25-content`, `dense-content` and `transcript`, the transcript cut to B.
- Once, bundle `S-free`: `stateless` and `transcript-full`. They ignore B.
- Each `--system` at each budget, as run `S-b<B>-<NAME>`. Settings go to the adapter's settings
  variable, so `mg-c0=mindgraph-natural:{"chunk_limit":0}` and
  `mg-c5=mindgraph-natural:{"chunk_limit":5}` are two arms.
- k under `fill` (default) is 8 x B / 300: 8, 16, 32, 64. `fixed` keeps 8. `--retrieval-k`
  sets k at 300 tokens.

Truncation rule, also printed in the report header:

- `transcript` keeps whole messages, newest first, counted with `count_tokens`. A message that
  would pass min(checkpoint budget, B) is skipped and older ones are still tried
  (`CognitiveAgentTrialExecutor._bounded_prior`). `check-efficiency` checks the same window.
- `transcript-full` reads the whole history: 20x to 161x the budget on the default tier. The
  header states the ratio of the worlds actually run. It is a ceiling over budget and never the
  best control. A paid sweep needs the model's context window: `context_window_tokens` in
  `configs/models.yaml`, or `--context-window-tokens`. No priced model there states one today,
  so give the flag. The sweep is refused when the window is below the history plus the prompt.

Agent trials (`--agent-trials N`, default 1):

- Every arm asks the agent N times on the same read. The extra answers are never stored or fed
  forward; a row keeps them as `answer_replicates` and their scores as
  `evaluation_replicates`. Reads and ingestion happen once, so only agent calls multiply (the
  estimate counts them).
- `compare-v2` scores a world by the mean over its trials, in every table and paired test. A
  row's cost and token columns stay those of its first trial.
- Use at least 3 for a result. With one trial, the mean of a 12-world group moved by 0.05 to
  0.14 on identical reads (`results/aggregated/efficiency-long-history-replay-20261208.md`), so
  a one-trial difference under about 0.1 on one group cannot be read.
- A protocol registered with one trial per world keeps one trial.

Budget counter (`--budget-counter`, default `words`):

- A read budget limits what a checkpoint shows the agent: a system's read, a control's search
  results, the transcript window. The budget counter decides how that text is counted, and it
  is the same for every arm.
- `words` counts one token per word or punctuation mark. Every result up to 2026-12-08 used it,
  and the protocol registered on 2026-12-07 (confirmatory held-out run) keeps it.
- `o200k` counts tiktoken's `o200k_base` tokens, the encoding of the GPT-4o and GPT-5 family
  (`pip install -e ".[o200k]"`; tiktoken checks the encoding file against a fixed hash).
- Why there are two: on the long-history tier's read contexts the word counter gave 14 to 19%
  fewer tokens than `o200k_base`. Arms that fill a `words` budget showed the reader 1 to 13%
  more model tokens than the budget; an arm that fits its text in model tokens showed 2 to 6%
  less (`results/aggregated/efficiency-long-history-replay-20261208.md`). Under `o200k` every
  arm is held to the same number of model tokens.
- A protocol registered from 2026-12-09 on names its counter. New protocols use `o200k`.
  Results under different counters are not pooled, and `compare-v2` refuses to compare arms
  counted differently. No published result is re-scored.
- What stays in words under either counter: generated worlds (byte-identical), history sizes,
  the tier's ratio rule, `check-efficiency`, the sweep's cost estimate, and the session text
  counted for ingestion caps and prices.
- The worlds' window check is in words too, and a smaller budget in model tokens does not
  imply it: punctuation runs count for less in `o200k_base`, and the window skips a message
  that does not fit and goes on to older ones. So before a sweep under another counter runs,
  it checks the transcript window it will replay with that counter, for every world and
  budget, and refuses when a window reaches the member's own events.
- A run under `o200k` records `budget_counter` in its rows and manifests, and also the word
  count of what each checkpoint showed (`retrieved_context_words`, `historical_context_words`).
  The sweep report prints both: `0.66 (1,179 tok; 1,008 in words)`.
- A read is counted as the agent is shown it: its items joined by newlines. The runner checks
  every checkpoint's shown text against its budget with the run's counter; a read over budget
  is an invalid trial, not a silent pass.
- `mindgraph-natural` asks the server for the budget and trims what comes back over it. Start
  the server with `MINDGRAPH_CONTEXT_BUDGET_TOKENIZER=on`, so it fits its text in `o200k_base`
  itself instead of being cut by the adapter.
- Other commands (`run-cognitive-v2`, `run-controls-v2`) take the counter from
  `COGMEMBENCH_BUDGET_COUNTER`. It is read when the command starts, so a missing `tiktoken`
  fails before anything is ingested.

The worlds must be efficiency worlds. A budget above their `ratio_budget`, or one that leaves a
history under `ratio x B` tokens, is refused: past it, the transcript window can reach the
subject's own events. `--allow-plain-worlds` runs other worlds without that check.

The guard is p3's campaign guard. The estimate has one cell per (arm, budget) and counts
tokens: a call sends about 500 prompt tokens plus min(B, H) of read context (H for
`transcript-full`, none for `stateless`) and gets 150 answer tokens back, at the model's list
prices. `--prompt-overhead-tokens` and `--answer-tokens` change the two assumptions.
`dense-content` adds the embedding of every event at each budget. A named system adds one
ingestion of the history per world and per budget: MindGraph at its rate per session, and
Supermemory at $0.005 per 1,000 tokens (a lower bound). A paid sweep exits 2 unless
`--acknowledge-estimate` covers the estimate and `--max-sweep-usd` covers the required cap
(the estimate plus 0.25 x the largest runner run, the unit the stop check uses; the budget-free
run, stateless plus transcript-full, is usually the largest; plus the guard headroom). The
guard headroom is one conservative call per runner run at the run's largest request, priced as
the runtime guard prices it (see `run-controls-v2` above); it is printed on its own line
(`Guard headroom: $X, one conservative call per runner run`) and recorded as
`estimate.headroom_usd` and `estimate.headroom_by_run`. It is room for each run's guard to
allow the run's last call, not expected spend: the guard refuses any call whose bound would
cross the run's cap, and a run whose cap is close to its estimate (a small sweep: a 12-world
pilot refused 38 control trials) would otherwise lose its last calls. The cap less the headroom
is split between runner runs by their estimates, each run's agent cap then gets its own
headroom, and a run that could pass the cap is not started. A named system's run gets the
campaign's limits (`campaign_cost.unit_limits`) from its share: MindGraph a
`max_extraction_tokens` cap, Supermemory a `max_ingest_tokens` cap from its capture price, and
the agent a cap of twice its own estimate plus its headroom. MindGraph's extraction count
restarts at each run.
With `--usage-log` (the server's `MINDGRAPH_LLM_USAGE_LOG`), each run is charged the ledger's
extraction spend; without it, the estimate. Without `--shared-ingestion`, start the dedicated
server yourself, with `COGMEMBENCH_MINDGRAPH_DEDICATED=1`; the sweep does not start one. Named
systems are refused without `--allow-reingestion` or `--shared-ingestion`, and an adapter with
no price is refused. With `deterministic-v1` and
free adapters the sweep is free and needs no flags.

On the default tier (72 worlds, 144 checkpoints, 48,000-token histories) with `strong-model`,
the estimate is $9.06 for the controls: $1.09 per budget-bound arm over four budgets, $1.37 for
dense with embeddings, $0.15 stateless and $5.36 for `transcript-full`. The guard headroom is
$0.51 over 9 runner runs ($0.31 of it for the budget-free run), and the required cap is $10.95
(the budget-free run is $5.51). MindGraph would add $4,268 ($1,067 per budget: sessions x
the family rate, plus a $0.01 sentinel per run) and Supermemory at least $70.55, because each
re-ingests the history at every budget. With `--shared-ingestion` MindGraph adds $92.55
instead (next section).

`compare-v2 --sweep` prints accuracy by budget (see SCORING.md, "Views by read budget"); without
`--sweep`, compare-v2 is unchanged.

### Budget sweep: shared ingestion

Each member world of a history group is H, then that member's own checkpoints. H holds every
member's observed events, interleaved with filler, so the members share it byte for byte.
Without sharing, a named system extracts H again for every world at every budget.
`--shared-ingestion` extracts it once per group. Today only `mindgraph-natural` supports it.

```bash
cogmembench run-budget-sweep --scenarios W.jsonl --model strong-model --sweep-id S \
  --system mg=mindgraph-natural --shared-ingestion \
  --server-command ../mindgraph-rs/target/release/mindgraph-server \
  --server-env MINDGRAPH_WIKI_AUTOCOMPILE=off --server-env MINDGRAPH_BIBLIO_ENRICHMENT=off \
  --context-window-tokens N --max-sweep-usd CAP --acknowledge-estimate EST \
  [--artifacts-dir DIR]
```

Steps:

1. **Plan.** A world's sessions are its runs of events with one session id. Each run is one
   `POST /ingest/session`. The shared prefix is the longest run of sessions that every member
   has, byte for byte, before any checkpoint. On efficiency worlds it is H, and its hash equals
   `efficiency_history.history_sha256`.
2. **Snapshot.** Per group, a fresh server on a new database runs the portability preflight,
   ingests the prefix as a trial would and waits for every job. Then it is stopped, and the
   database is kept with the saved-graph store ([SAVED_GRAPHS.md](SAVED_GRAPHS.md)) under
   `<artifacts root>/graphs/<group id>/<S>--<name>--prefix/`. The manifest records the prefix
   hash, the group hash, each member's public hash and the extraction usage. A rerun with the
   same sweep id reuses a matching snapshot without extraction, and refuses one that differs.
   It runs the members again; what an earlier attempt left is moved to `<dir>.attempt-<n>`.
3. **Members.** Each member gets a copy of the snapshot (an APFS clone on macOS) and a server
   on it. The adapter never clears the graph and skips the sessions the server holds. It sends
   the member's own sessions just before the next read, in order.
   - A decision-lineage member has one checkpoint. One server serves all budgets. Every
     budget reads the same graph at the same logical time, and nothing is ingested between
     the reads.
   - A bitemporal member has three checkpoints. The question and the agent's answer at each
     checkpoint are written back, and the next read sees them. The answers differ by budget, so
     each budget gets its own copy of the snapshot. Only those small sessions are extracted per
     budget.

A member's read sees what an unshared run of that member sees: the same sessions, sent in the
same order, nothing from its own future and nothing from another member. Two things differ.
The session after the last read is not ingested, since no read sees it. And one extraction of
H serves every member and budget of the group (see LIMITATIONS.md).

Rows keep the runs `S-b<B>-<name>` and today's shape, so `compare-v2 --sweep` and the amortised
tables read them unchanged. Each row adds `shared_ingestion`: the group id and hash, the prefix
hash, the snapshot's artifact id and database hash, `extraction_counted_once: true`,
`reads_per_ingestion` (K x c) and the member's session counts. In the amortised tables, N as
run is then the group's reads per extraction, and a usage ledger is split over the group
snapshots, not the trials. The sweep writes every server's log to
`results/raw/<S>-<name>.llm-usage.jsonl`; pass it to `compare-v2 --sweep` as
`--usage-ledger <name>=PATH`.

Cost guard. The estimate counts H's sessions once per group, each member's own sessions once
per server, one $0.01 preflight sentinel per group and the agent reads at every budget. Each
group is one block of the guard: before it, a group that could pass the cap is not started.
The system's share of the cap (without headroom) sets one `max_extraction_tokens` cap over all
its servers. Each budget's agent gets twice its estimate plus its guard headroom. Each group is charged its servers' usage logs; a group
whose servers wrote no log is charged its estimate. The estimate prints the shared total next to
the unshared one.

Servers. The sweep starts every server itself (p3's `SubprocessServer`, health by
`wait_for_health`). It sets `MINDGRAPH_DB_PATH`, `MINDGRAPH_PORT` (a free loopback port) and
`MINDGRAPH_LLM_USAGE_LOG`. Everything else comes from the sweep's own environment and
`--server-env`: the server's LLM and embedding provider settings and keys, and
`MINDGRAPH_WIKI_AUTOCOMPILE=off` and `MINDGRAPH_BIBLIO_ENRICHMENT=off`. Work directories are
under `<artifacts root>/.sweep-work/<S>/`. A member's database copy is removed after it runs;
server logs stay. The artifacts root is `$COGMEMBENCH_ARTIFACTS_DIR` or
`~/.local/share/cogmembench`, or `--artifacts-dir`.

Refused, with nothing run: a system other than `mindgraph-natural`; `--observation-turns
respond` (the history would hold budget-dependent replies); `--usage-log` (the sweep sets each
server's log); no `--server-command`; a world outside a history group; an artifacts root in a
temporary or scratchpad directory.

Default tier with `strong-model` (72 worlds): $101.61 for the whole sweep. MindGraph is $92.55
of it: $91.46 to extract 6 histories and 288 member sessions (9,741 sessions in all) and $1.09
for its reads at four budgets. Unshared it was $4,267.92. The required cap is $106.20, $0.61 of
it guard headroom over 13 runner runs. Decision lineage only (36 worlds): $47.23 for the sweep,
MindGraph $44.89 against $2,142.07, required cap $51.59. One decision-lineage group (12 worlds):
$15.75, required cap $20.11 (it was $19.49 before the headroom, and at that cap 38 control
trials were refused). Each history is about 1,530 to 1,620 one-event sessions. The rate per
session was measured on the bank worlds' longer sessions, so treat the extraction figure as a
rough guide until the first snapshot's usage log is in.

### Cost per correct answer

The sweep report ends with cost per correct answer, amortised over the reads one ingestion
serves (METRICS.md, "Cost per correct answer"): one table per family for `stateless` and
`transcript-full`, then one per budget and family. A single comparison adds the same tables
with `--amortise`:

```bash
cogmembench compare-v2 --bundle C.controls.json --system sys.jsonl --worlds W.jsonl --amortise \
  [--usage-ledger mindgraph-natural=server-usage.jsonl]
cogmembench compare-v2 --sweep results/raw/S.sweep.json \
  [--usage-ledger NAME=server-usage.jsonl]
```

`--usage-ledger ARM=PATH` sets the arm's E from a server usage log (sum of `provider_cost_usd`,
over the arm's trials). In a sweep, name the system as given to `--system`; the log is split over
its trials at every budget. Without `--worlds`, "if shared" falls back to each world's own
checkpoint count. Without `--amortise` and `--sweep`, compare-v2 output is byte-identical.
