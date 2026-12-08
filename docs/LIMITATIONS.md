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
  `mindgraph-natural` runs real ingestion, extraction and `/retrieve/context`. It has been run
  live on a two-world canary (2026-11-10) and on nine bank worlds (2026-11-12 to 2026-11-15,
  one extraction per world; `results/aggregated/natural-bank-20261112.md`). It supports only
  `automatic-passive`, and cannot take part in the instrumented track. Its isolation is a
  whole-graph clear, so it needs a dedicated server.
- Read budgets were counted in words and punctuation marks in every result up to 2026-12-08.
  That count runs 14 to 19% under the reader's own tokens on the long-history read contexts,
  so arms did not get the same budget in model tokens: Supermemory's reads were about 15%
  larger than MindGraph's at each budget up to 2,400. Runs from a protocol that names
  `--budget-counter o200k` hold every arm to the same count (docs/RUNNING.md, "Budget counter").
  How much accuracy the difference was worth has not been measured.
- `run-budget-sweep --shared-ingestion` extracts a history group's shared history once and
  copies the database to every member and budget. Each read sees the same sessions an unshared
  run would, but the extraction is one sample: the members and budgets of a group share its
  noise, and differences between budgets are measured on one graph. A member's last session is
  not ingested, since no read sees it. The snapshot server is stopped and restarted before the
  reads; whether a restart or the wall-clock gap changes `/retrieve/context` has been checked
  only against a stub server, not a real one.
- `supermemory-natural` is written from the public API documentation and tested against a
  fake transport. It has run live once, on the nine bank worlds (2026-11-12, one trial per
  world, mean 0.72; same record). Request and response shapes outside those runs are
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
  the run's database and compare builds on that copy. `replay-graph` does this on a saved graph
  ([SAVED_GRAPHS.md](SAVED_GRAPHS.md)).
- Extraction is not deterministic: two runs of one world named the same claim's subject
  differently, which removed a marker the first run's context carried. On the nine bank
  worlds the extraction SD is about 0.12, the agent SD (same context, three trials) 0.04, and
  the world x system SD 0.21 (`docs/REPETITIONS.md`). Nine worlds resolve about 0.25 between
  systems; 0.10 needs 40 to 50 worlds. Each figure rests on 8 degrees of freedom. One
  extraction per world still cannot separate a server change from extraction noise;
  `run-campaign --extractions` repeats it.
- `answer_accuracy` accepts a gold value stated with surrounding wording (the gold words in
  order, no competing gold value, no negation, bounded length). `answer_accuracy_strict` and
  `task_success` still require the gold phrase itself, which scored a full-transcript arm at
  0.27 on a world it had answered correctly (canary, 2026-11-10). The lenient rule was written
  after reading those outputs and has not been audited by a human annotator.
- In the bitemporal family the question names the scope, so the `scope` field can be answered
  without memory.
- In classic recursive worlds no event of the world itself sits between the stored conclusion
  and its reuse. Only background history does: in the bank (natural-bank-20261112) two
  sessions from other incidents are inserted before each reuse question. Without
  `--history-pressure`, a matched transcript still holds the conclusion as its most recent
  message. The opt-in apply variant adds follow-up sessions and the session opening the new
  case (13 to 16 follow-ups per world for seed 20261112), so a transcript cut to the 256-token
  reuse budget does not hold the stored runbook, with or without background history. The
  first follow-up is sized so the window has less room left than the smallest JSON answer
  that carries the runbook (`{"runbook": "RB-12345"}`, 11 tokens). This holds for answers of
  any length, checked with gold, `confidence` 1, no `confidence` and runbook-only answers at
  budgets 64 to 1,024. Background history re-sizes that follow-up after it inserts donor
  events.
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
  `run-campaign --agent-trials` asks the same context again and measures it (SD 0.04 on the
  bank worlds).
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

### Reader qualification and scoring versions

- `natural-v3` is the default scoring version from 2026-12-07 (owner ruling; `natural-v2`
  was from 2026-11-18). `natural-v1` and `natural-v2` stay frozen and selectable
  (`--scoring-version`). Every consumer refuses rows
  scored under two versions. The committed bank was scored under natural-v1; all 301 of its
  answers score the same under natural-v2, but a pooled table must still rescore every row
  under one version.
- `judge-cognitive-v2 --trials` without `--run-id` judges under the version the rows record
  (two versions are refused); raw trials are judged under the default, or under `--scoring-version`. The `--run-id` path
  uses the run manifest's version, and a manifest without one is natural-v1.
- No reader has run the reader qualification ladder (`docs/READER_QUALIFICATION.md`) with a
  model, so no natural run is qualified. Natural runs warn by default and do not block; use
  `--reader-qualification require` to block. The deterministic provider fails every rung.
- Answer schema 2 (decision lineage without `later_evidence_excluded`, with a stated read
  cutoff) has not been run with a model. The deterministic provider does not answer its audit
  question, so deterministic scores on schema-2 worlds mean nothing.
- The `strong-reader` profile uses `openai/gpt-5.5`, the same model as the judge. It has not
  been called.

### Recursive apply variant

- The apply variant (`--recursive-variant apply`) and its aggregation checkpoint
  (`--aggregation-checkpoints`) have not been run with a model. That every answer is present
  and unambiguous is shown by a template-reading oracle over the public transcript
  (`check-transcript-oracle`). It is not a model ceiling.
- The stale-conclusion trap (keyword search ranks a session stating the outdated runbook
  above every session stating the corrected one) is shown on `bm25-content` only, for seed
  20261112: 36 of 36 world setups (9 worlds; plain, background, nickname, both), with and
  without aggregation. Dense or hybrid retrievers may rank differently.
- The window guarantee and the trap assume silent observation mode. In respond mode the agent
  adds assistant turns that the generator's window check does not model.
- Aggregation exists in one family (recursive, apply variant) and one kind: which logged cases
  were closed with the original runbook, and how many. Counts of revisions in bitemporal worlds
  and "which incidents used this remediation" in decision-lineage worlds are not built: both
  need new events that move existing gold or take gold from background donors.
- The aggregate is not search-proof. The share of the needed case logs in the control's top 8
  for the aggregate question is 0 to 1 per world, mean 0.45 over the 36 setups above. It is
  reported per world as a diagnostic (`aggregate_keyword_coverage`), not gated.
- `count` must be a numeral: "three" is refused under the natural-v1 string rules.
- The reuse budget (`--recursive-reuse-budget`) must be 64 to 1,024 tokens. Below 64 the
  stored conclusion does not fit; at 1,024 a world needs 90 to 92 follow-ups.
- Background donors whose original or corrected cause matches the world's are skipped, so the
  remediation catalog never maps one cause to two runbooks.
- The recursive selection policies act at `apply` and `apply_repaired` as they do at `reuse`
  and `reuse_repaired`.
- `oracle-passive` is not defined for apply worlds; those trials stay recorded invalid. The
  failure report lists apply trials as `unsupported_world_variant` and gives them no classic
  schema findings. Their primary label and flags come from the apply metrics
  (`derivation`, `apply`, `dependency_repair`, `apply_repaired`, `aggregate`, and
  `stale_or_contaminated_memory` from `stale_conclusion_applied`).
- `validate-cognitive-v2` reports apply worlds under `recursive_investigation:apply` in
  `primary_ceiling_metrics`, gated on `answer_accuracy` from the transcript oracle, not on the
  classic trace metrics.
- The transcript oracle refuses worlds with disjoint subject references, and `generate` refuses
  `--subject-references disjoint` together with `--recursive-variant apply`.

### Judged scoring

- The judge is validated on 20 pairs labelled by the assistant, not by people. Human labels
  are not collected yet.
- The judge only sees fields refused for wording. Its error rate says nothing about the other
  refusals (wrong value, rival value, hedging).
- The judge cap assumes OpenRouter routes `openai/gpt-5.5` to a standard tier and that UTF-8
  bytes bound input tokens. A priority-tier route could cost up to 2.5 times the bound per
  call. The ledger records the provider's reported cost, so an overrun would be visible.

### Search-resistant worlds and the headroom gate

- The headroom gate's control is the better of keyword and dense search, and a stratum passes
  on one-sided 95% world-bootstrap bounds (rulings 2026-11-18). Dense search has never run on
  the committed worlds, so no committed stratum is measured. Nickname decision lineage would
  pass on keyword search alone (upper bound 0.33); the bank cannot pass, since keyword search
  alone scores 0.68 to 0.94.
- With 3 worlds per stratum the bounds are wide. A control at 0.30, 0.30 and 0.60 (mean 0.40)
  fails at an upper bound of 0.50. Gating on bounds rather than means makes small strata fail
  more often, on purpose.
- Release evidence is per stratum. A passing stratum makes all its worlds releasable, also worlds
  that were never measured; the manifest says so per stratum (`evidence`).
- The committed runs do not record their operating mode on each row; the gate shows them as
  `unrecorded`. Rows from newer runs carry it, and the gate drops rows not run in `natural`.
- Disjoint subject references put every handle in one bridge sentence. A reader that misses the
  bridge cannot answer, and a real team rarely names one thing four ways in one breath. A pronoun
  reference is resolvable only by its place in the transcript. On the proxy, disjoint references
  alone do not lower keyword search below the nickname worlds (0.67, 0.40, 0.77). Only the
  subject's names are disjoint: sessions still share world-unique tokens such as hash suffixes
  (42 of 70 decision-lineage pairs, 63 of 191 recursive pairs). Answerability is checked by
  string containment; no model has read a disjoint transcript.
- Bitemporal lexical traps push the correction out of keyword search's top 8 only together with
  alias or disjoint references (7 of 7 worlds; 3 of 7 alone). Donors now state another
  constraint than the target's, but the repair checkpoint still gets easier: the target's own
  decision ranks higher among same-template decisions. The proxy's bitemporal
  search-given-transcript rises from 0.67 to 0.72 under disjoint references (0.78 before donors
  varied the constraint). The trap is experimental and release refuses trapped worlds.
- Session turns pad each fact with generic small talk that a reader could learn to skip. They
  relabel timestamps rather than keep them, so time phrases carry new numbers (10 becomes 52 at
  5 turns), while build records in the hidden world keep the old ones. On the proxy they move
  keyword search by up to 0.14 either way; the cause was not investigated, and they are not shown
  to lower the control. No world with
  turns, traps or disjoint references has been measured.
- The offline proxy measures containment, not accuracy: a context can hold the gold and the
  superseded value together. It is a screen for which worlds to measure, not a headroom result.
  It screens keyword search only; a stratum it clears can still fail on dense search.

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
- A `mem0-natural` or `zep-natural` campaign is capped in session tokens submitted per unit
  (`max_ingest_tokens`), not in dollars: neither vendor has a per-token price in
  `configs/campaign_rates.json`, so the campaign estimate leaves their extraction cost out.
- `compare-v2` checks recipe strata and the headroom gate only when it is given the worlds
  (`--worlds`). Without them it says so in a warning, and a family that mixes recipes is one
  cell. Rows without a public hash are refused unless the worlds are given.
- The `run-controls-v2` cap bounds agent spend at run time; dense embedding spend is bounded only
  by the estimate reserved from the cap, and spend the rate file cannot price is not bounded.

### Saved graphs, held-out split and leaderboard

- A graph saved by `--save-graphs` is copied while its server runs, so it is crash-consistent,
  not a clean shutdown: it is kept only if no database file changed between the hashes taken
  before and after the copy, and RocksDB replays its log on open. Its consistency label is
  `unknown` when an extraction job may still have been running. `saved-graphs verify --open`
  checks that a copy opens; `saved-graphs import` of a stopped server's database avoids the
  question.
- The held-out commitment can be verified only with its private copy (`split.private.json`).
  Losing that file makes the commitment unverifiable. Where the private copy is kept is an
  owner decision, and no held-out set has been drawn.
- Raw rows carry `scenario_seed`, so held-out raw rows must stay private until the set is
  revealed. A leaderboard row holds only aggregates and hashes.
- The leaderboard keeps its own judged-cell logic: world-weighted means, with a range when a
  verdict is missing, read through `CachedVerdicts`. `compare-v2` and the steering report use
  trial-level judged columns (`judged_columns`). The two can differ on the same trials until
  the leaderboard is rebuilt on `build_comparison_report` and `LedgerJudge` (BACKLOG).
- A leaderboard row's `per_family` splits a family that mixes recipe strata only when the row
  is built with `--scenarios`; a row built from evaluated rows alone groups by family.
