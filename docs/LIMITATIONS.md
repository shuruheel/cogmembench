# Limitations

- Deterministic smoke/development runs validate harness behavior, not language-model ability.
- The reference structured backend is not MindGraph and cannot support product claims.
- Actual session extraction and vector retrieval require configured providers.
- HTTP instrumentation observes request timing and snapshots, not internal database timing.
- BM25 uses fixed, auditable Okapi parameters (`k1=1.5`, `b=0.75`); it is not tuned per family.
- The credential-free vector provider is deterministic feature hashing for contract and CI runs.
  It is not a semantic embedding model and its scores are not scientific vector-baseline evidence.
  Real vector/hybrid runs require a pinned embedding endpoint and model.
- The rolling summary baseline is deterministic and extractive. It retains canonical source
  artifacts for temporal filtering and conformance, and does not represent the quality or cost of
  an LLM-generated hierarchical summary.
- The four schema-v1 families are compatibility coverage, not cognitive-substrate publication
  evidence. Cognitive v2 now has oracle and agent-facing treatment paths for all three core
  families. A 450-world publication-shaped mechanical release rehearsal passes, but live external
  portability, representative-model calibration, and the frozen publication study remain
  incomplete.
- Every real-model result before 2026-11-10 used worlds whose bitemporal and decision-lineage
  histories fit inside the matched read budget (history pressure 0.08–0.13), and no transcript
  treatment was run on a real model. Those results cannot show a substrate beating transcript
  replay. Use `--history-pressure tiered` worlds for that comparison.
- Background history is drawn from sibling worlds of the same generator, so its distractors are
  confusable by construction but not adversarially chosen. A background incident's text may state
  a clock time ("at time 20") that differs from its position in the shared timeline.
- In default generation the decision-lineage difficulty tiers add assumption and risk artifacts
  to the hidden ledger only, so the tiers do not change the public task. With
  `--history-pressure tiered` the assumption (medium, hard) and risk (hard) are stated publicly,
  vary by world, and are scored.
- `mindgraph-v2` and `mindgraph-native-v2` store the benchmark's canonical records as plain
  nodes and read them back by keyword search: they measure MindGraph as a record store.
  `mindgraph-natural` runs real ingestion, extraction and `/retrieve/context`, but has been run
  live only as a two-world canary (2026-11-10, one trial per world), supports only
  `automatic-passive`, and cannot take part in the instrumented track. Its isolation is a
  whole-graph clear, so it needs a dedicated server.
- `supermemory-natural` is written from the public API documentation and tested against a
  fake transport; no live call has been made, so every request and response shape is
  unverified. Its as-of bound depends on search results carrying the session date. A memory
  that a later session updated is dropped from an earlier-dated read even if part of it was
  already known, which can under-credit Supermemory on historical checkpoints; the usage
  metadata counts those drops. The search API takes no valid-time parameter.
- `mem0-natural` and `zep-natural` are written from the public API documentation read on
  2026-11-17 and tested against fake transports only. No live call has been made, so every
  request and response shape is unverified. Unverified in particular: whether Mem0's event
  `results` carry memory ids, whether Mem0's list filters on metadata, Zep's message batch
  limit, whether Zep's date filters apply to nodes, and whether Zep context results carry
  `created_at` and episode lists.
- Mem0 search has no valid-time parameter; Zep's valid-time filter is sent. A fact that a later
  session updated (Mem0) or expired (Zep) may be missing from an earlier-dated read.
- `mem0-natural` learns which memories a session updated from the memory ids in its add event.
  If an event names no ids, or a stalled add is taken as accepted without its event, that
  session could have updated any memory. Every result is then dropped from reads dated before
  it (`later_update_unverified` in the usage metadata). Without this, a later value could leak
  into an earlier-dated read. If the live service never returns ids, earlier-dated reads after
  a later session are empty. `adds_assumed_accepted` counts stalled adds taken as accepted
  because a listed memory named that session part. When the listing names no such part, the
  trial stops, since the add may or may not have been accepted.
- `zep-natural`'s as-of fence assumes Zep processes one user's messages in order. If it does
  not, an earlier fact created after a later session started is dropped from earlier-dated
  reads. Zep entity and thread summaries without an episode list are always dropped from such
  reads. Context assembly selects no episodes, so raw session text never reaches the agent.
- A `mindgraph-natural` checkpoint context cannot be regenerated after the run. Sessions
  ingested later go into the same graph and change what the same request returns (canary
  re-run: five transcript windows at the checkpoint, two afterwards). The stored row is the
  only record of what the agent saw; to test a server change, replay the agent on a copy of
  the run's database and compare builds on that copy.
- Extraction is not deterministic: two runs of one world named the same claim's subject
  differently, which removed a marker the first run's context carried. One trial per world
  cannot separate a server change from that variance.
- `answer_accuracy` accepts a gold value stated with surrounding wording (the gold words in
  order, no competing gold value, no negation, bounded length). `answer_accuracy_strict` and
  `task_success` still require the gold phrase itself, which scored a full-transcript arm at
  0.27 on a world it had answered correctly (canary, 2026-11-10). The lenient rule was written
  after reading those outputs and has not been audited by a human annotator.
- In the bitemporal family the question names the scope, so the `scope` field can be answered
  without memory.
- In the recursive family nothing intervenes between the stored conclusion and its reuse, so a
  matched transcript still holds the conclusion as its most recent message. Background history
  is not yet inserted there.
- MindGraph will not render context under 256 tokens. Before rs #139, at 256 its legend and
  reader rule used the whole budget; a server built from #139 renders evidence there. For
  smaller budgets `mindgraph-natural` keeps only top-ranked graph item
  lines, which excludes transcript windows; on the canary the stored conclusion's values were
  only in the transcript.
- The strict equivalence rule rejects any answer field containing a negation, so a correct
  answer phrased with "not" scores as wrong. Gold phrases are worded positively for that reason.
- Exact deterministic checks can miss stylistic or nuanced reasoning quality; optional LLM
  judging is not enabled in CI.
- The evaluator equivalence policy intentionally recognizes only registered, bounded
  paraphrases and leading uncertainty phrases. It rejects ambiguous alternatives and negation,
  but cannot establish broad natural-language equivalence without the planned blind human audit.
- The procedural generators expose three controlled tiers and passed a 450-scenario mechanical
  uniqueness rehearsal. Those tiers vary structural burden, but their empirical difficulty has
  not yet been calibrated on representative models. The realizations also come from one generator
  implementation rather than multiple independent authors.
- The ablation adapter removes canonical benchmark features consistently, but does not prove that
  a vendor's native feature toggle is equivalent. Vendor-native and canonical-wrapper ablations
  must be reported separately. Only one feature is removed per run to preserve causal
  interpretability.
- `no-lesson-consolidation` has no opportunity in the current three-family core. Recursive
  failure amplification now exists, but uses one forensic cross-wiring correction pattern; it
  still needs independently authored and lexically broader realizations.
- Nested-bootstrap intervals are world-first and protect against checkpoint inflation, but they
  cannot rescue sparse or unbalanced pilot data. Intervals may collapse when a stratum has no
  within-stratum variation. The mixed-effects formula is recorded but not yet fitted.
- Development-scale confidence intervals are diagnostic. Publication claims require held-out
  scenarios, real models, repeated sampling and human audit.
- The three-world deterministic replacement C2c validates public supersession state but cannot
  show downstream value: its typed-repair control already achieved 9/9 repaired verified reuse
  with zero stale context, exactly matching revision-aware supersession. The preregistered
  difference gate stopped, and R1 candidate-depth testing was inapplicable because every revised
  target was already a top-eight candidate. This is lifecycle conformance evidence, not efficacy.
- A 2026-08-27 audit found that retrieval adapters enforced `max_context_tokens` with a word-only
  regex while the agent/evaluator measured rendered evidence with the punctuation-aware benchmark
  counter. All nine persistent automatic recursive pilot rows and all 40 mapped/native
  deterministic-lite automatic recursive rows exceeded the 100-token checkpoint ceiling. The
  implementation now shares one counter and invalidates residual overruns; a fresh 9-trial,
  24-checkpoint correction smoke had zero overruns. Earlier affected rows remain invalid and are
  not retrospectively rescored.
- The cognitive-v2 reference executor uses oracle capture to validate the ledger, clock, snapshot,
  repair, and evaluator contracts. Its perfect score is a mechanical ceiling and says nothing
  about automatic capture, retrieval policy, model reasoning, or MindGraph quality.
- The current automatic reference treatment stores public events and model outputs directly; it
  validates treatment plumbing, not production extraction quality. The agent-directed CI policy
  is deliberately simple and should not be interpreted as an optimized cognitive policy.
- `oracle-passive` replays canonical gold operations into the selected substrate. This isolates
  capture quality from retrieval/storage quality, but mapped external adapters still test the
  canonical journal representation rather than proving native ontology equivalence.
- Steering localization is causal only at the treatment-bundle level. For example,
  oracle-minus-automatic can implicate capture or organization but cannot separate those stages
  by itself; the implemented single-feature ablations are needed for finer attribution and still
  do not establish interactions among removed features.
- External mapped journals establish contract portability but do not prove that a vendor's
  native ontology, temporal query engine, or dependency semantics implement the canonical
  operations. Native and mapped evidence must remain stratified in reports.
- The current MindGraph 1.12.0 mapped cell retrieves the agent-scoped remote journal and ranks
  records with the benchmark's deterministic lexical overlap. This prevents cross-world
  starvation because MindGraph's public `/search` endpoint has no agent filter, but it means the
  cell measures MindGraph-backed persistence plus canonical retrieval—not MindGraph's native
  search, embeddings, or graph traversal quality.
- The experimental `mindgraph-native-v2` cell uses MindGraph's server-side agent-scoped BM25/FTS
  route over the same mapped journal. Exact scopes of at most 20,000 nodes now pass typed
  candidates into Mnestic before score-map construction and top-k selection, preventing foreign
  records from exhausting the returned result window and bounding downstream base-row fetches.
  The posting range scan and BM25 corpus statistics remain global by design, so unrelated writes
  can still shift raw scores; this is not tenant-local score calibration or corpus-independent
  latency. Broad scopes retain the prior search path.
- The MindGraph live walking skeleton used an in-memory 1.9.0 server without LLM extraction or
  embeddings. It validates scoped reset, remote persistence, text retrieval, revision replay,
  snapshot reconstruction, and audit export—not production automatic extraction quality.
- Mem0 OSS, Zep Cloud, and Cognee request mappings are covered by deterministic fake-service
  tests, but no live service or credential was available in this tranche. Their portability
  status remains unverified until the opt-in live tests pass.
- The built-in publication holdout pack changes causal structure and realization identifiers, but
  is implementation-team-authored and explicitly marked non-independent. It cannot satisfy the
  independently authored realization requirement or replace the blinded human audit.
- Cost reports refuse to silently price unknown external inference, embedding, or hosting at zero.
  Consequently, external projections remain lower bounds until those services expose or provide
  complete billable usage.

## Hybrid and strong-model smoke runs

- `smoke-hybrid-qwen-20260716` and `smoke-hybrid-gpt54mini-20260716` are diagnostic smoke
  runs with four scenarios each. They verify true FTS/vector retrieval but are too small for
  roadmap or publication claims.
- The strong model used memory tools and explicitly retrieved in every active trial. Its
  active-condition failures therefore cannot be attributed solely to an inability to emit
  tool calls; retrieval quality, tool-result interpretation, graph pollution and integration
  policy remain live explanations.
- Trace audit found brittle wording in the initial failure-learning evaluator and a generator
  that advertised a parser inconsistent with its delimiter. Those artifacts are retained as
  debug evidence, but a corrected clean rerun is required before treating their task scores
  as benchmark results.
- The clean smoke trace audit added deterministic equivalences for an explicit superseding
  preference update, CSV/quoted-delimited parser terminology, and explicit exclusion of
  fixed-width binary data. The raw rows preserve their run-time pre-audit evaluations; the
  generated report is a deterministic post-audit rescore of the unchanged model outputs.
  These rules are locked by tests before any development run, but the adjustment was informed
  by smoke outputs and must be disclosed as benchmark-development iteration.
- Tested-agent and flat-hybrid embedding costs are measured. MindGraph extraction-model and
  server-side embedding token usage/cost remain unavailable, so total treatment cost is a
  lower bound even though wall time includes those operations.
- The 2026-08-27 calibration pilot provider-pinned the OpenRouter routes for
  `qwen/qwen3-32b`, `google/gemini-2.5-flash`, and `openai/gpt-5.4-mini`, disabled fallbacks, and
  recorded model/provider identifiers. The router aliases were not provider-native snapshot pins;
  exact publication reproducibility requires stable snapshot identifiers where available.
- That pilot contains one easy world per family and one provider sample. Its cell means have no
  useful uncertainty estimate and cannot establish a model or substrate ranking.
- The first Qwen active-pull artifact predates explicit tool-result context-token accounting;
  its total provider input is valid, but its retrieved-context subtotal is understated. The
  strong-model run and subsequent runs use the corrected accounting.

## First OpenRouter/local run

- `smoke-openrouter-local-debug2-20260715` contains four scenarios and 20 matched valid
  trials. Its confidence intervals are descriptive and it is not publication evidence. A later
  cognitive-v2 three-model development smoke completed on 2026-08-27; it remains too small and
  budget-confounded in the recursive family to satisfy representative calibration.
- The local server had no OpenAI embedding key. MindGraph context retrieval therefore used
  its documented FTS fallback. This run does not measure vector/hybrid MindGraph retrieval.
- The reported cost covers tested-agent OpenRouter calls only. Server-side extraction made
  additional OpenRouter calls whose token usage and cost are not exposed by the HTTP API.
- Five initial attempts timed out or had transient connection resets. Raw JSONL preserves all
  25 attempts; resume produced one latest valid attempt for each of the 20 stable trial IDs.
- `temperature=0` does not eliminate provider/model variance. Publication runs need repeated
  matched executions and should separate scenario variance from provider variance.
- Active memory made useful writes but never invoked explicit retrieval: appropriate retrieval
  was 0 and missed retrieval was 1.0. This is evidence about the tested Qwen tool policy, not a
  general upper bound on active cognitive memory.
- Session extraction created roughly 145--153 nodes plus edges per scenario on average. The
  resulting memory recall was high but precision was below 0.10, so graph growth and memory
  pollution remain major failure modes.
- The server's automatic wiki task is registered as a job but can finish a graph write after
  `/clear` has cancelled jobs and returned. A live probe reproduced a post-reset Article write.
  The benchmark run therefore set `MINDGRAPH_WIKI_AUTOCOMPILE=off`; wiki synthesis is not part
  of Conditions D/E. The server lifecycle bug remains a documented core limitation.
- A separate reset race was found in detached automatic embedding writes: an embedding request
  started before `/clear` could finish afterward and recreate an orphan embedding row. The
  local core now invalidates in-flight auto-embedding generations on clear and has a blocked-
  provider regression test. Repeated delayed contamination probes passed after the fix.

### Comparison, dense control and vendor adapters

- `dense-content` under `deterministic-v1` uses feature hashing, not a learned embedding. Its
  scores test the plumbing only and are labelled as not evidence in rows, bundles and reports.
- `dense-content` ignores `valid_at`, like `bm25-content`. A valid time named in the question
  reaches both controls only through the question's words.
- The controls bundle does not run the matched transcript by default. Earlier evidence found it
  is not a meaningful control.
- Capture latency is observed by the client, polling lazily at the next read. A submission
  already ready at its first poll is censored: its time is only an upper bound and is kept out
  of p50 and p90. The Supermemory, Mem0 and Zep adapters poll the oldest pending submission until
  it is ready, so later submissions are usually censored and their measured values are mostly
  the first submission of each wait. MindGraph polls every pending job on each pass. Server-reported times exist only when the service returns them.
- Memory cost per world is unknown for MindGraph until extraction model prices are filled in
  `configs/capture_prices.json`. It is unknown for Mem0 and Zep (plan and credit billing).
  Supermemory's figure counts submitted tokens only, so it is a lower bound.
