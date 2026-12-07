# Cognitive Substrate Implementation Status

Updated: 2026-08-31

This status separates implemented code from validation-gate claims. No gate passes merely because
the corresponding interface exists.

## Implemented

- Schema-v2 public events with stable IDs, lifecycle phases, valid/event time, and
  report/transaction time; schema-v1 serialization and public hashes remain compatible.
- Canonical cognitive artifact, relation, time-interval, and audit-receipt models.
- Representation-neutral adapter-v2 protocol with clock modes, quiescence, namespace isolation,
  dual-axis snapshots, bounded retrieval, capability manifests, and explicit usage fidelity.
- Deterministic native-clock reference adapter with idempotent commits/revisions, historical
  snapshots, lineage relations, retrieval traces, and decision-time audit filtering.
- Flat canonical-text Okapi BM25 baseline using fixed parameters and temporal/relation metadata;
  audit export is explicitly capability-absent.
- Rolling extractive summary, standalone vector, and BM25/vector RRF hybrid adapters over the
  same canonical rendering, with ranking-leg traces and complete harness-side embedding usage.
- Event-sourced hidden world ledger and deterministic procedural bitemporal belief-revision
  generator with seeded causal values and three controlled realization tiers.
- Phase-driven oracle-capture executor and deterministic RQ3/RQ4 evaluator for
  `belief(V, K)`, dependency-invalidation F1, and unaffected-artifact preservation.
- Deterministic service-incident environment with seeded parameterized causal mechanisms,
  tiered dependency topologies, costly probes and remediations, execution scoring, replay,
  snapshots, and isolated counterfactual branches.
- Recursive-investigation generator with mechanical derivation DAG depth/breadth, budget
  asymmetry, premise dispersion, trace-verified conclusion reuse, and environment execution.
- Decision-lineage generator and oracle evaluator with harness-logged decision context,
  action/outcome lineage, rationality scoring, and matched faithful/contaminated audit receipts.
- CLI generation, reusable adapter conformance audits, and mechanical gold-ceiling validation.
- Agent-facing five-treatment executor plus a full-transcript ceiling, with balanced scheduling,
  automatic passive context, standardized active tools, genuinely budget-matched transcript
  replay, fresh namespaces, and complete observable model/tool/retrieval traces.
- Representation-neutral outcome-track scorers for all three core families, with backend
  instrumentation reported as available/unavailable rather than silently scored as zero.
- Cognitive-v2 runner and manifest with scenario/schedule hashes, condition contracts, adapter
  capability and usage reports, raw and evaluated JSONL, and deterministic CI support.
- Steering reports with per-family treatment cells, capture-mode failure localization,
  longitudinal score deltas, regression/improvement lists, and capability-manifest changes.
- External adapter kit with native/mapped/sidecar evidence declarations, remote append-only
  canonical journals, capability-aware portability audits, and live-test selection.
- Mapped walking-skeleton adapters for MindGraph public HTTP, self-hosted Mem0 OSS REST, and Zep
  Cloud Graph API v2. The adapters are accepted by the cognitive-v2 runner and CLI.
- External cognitive-v2 runs require a passing portability audit before scheduling any trial and
  embed the declared-versus-observed audit result in the run manifest.
- Local BM25, summary, vector, and hybrid runs use the same mandatory preflight; all four pass the
  contract, isolation, reset, temporal snapshot, relation, and accounting probes in CI.
- A deterministic three-family smoke completed 12/12 valid automatic-passive trials across those
  four local adapters with matched scenario, schedule, item, and read-token budgets.
- Structural fingerprints now distinguish lifecycle, ledger, and derivation topology from domain
  wording. Each family has three patterns across unbounded procedural causal worlds, with guards for
  duplicate rows, template concentration, causal-world reuse, internal-ID leakage, and direct
  checkpoint-answer leakage.
- An eleven-case matched adversarial evaluator corpus accepts bounded hedging, registered paraphrases,
  equivalent one-item granularity and valid remediation wording while rejecting stale beliefs,
  overbroad answers, unsupported reuse, and post-hoc evidence.
- Added mechanically supported stale-intrusion, supersession, snapshot-isolation, downstream
  repair, retrieval precision/recall, unsupported-inference, recomputation, source-attribution,
  temporal-provenance, minimal-support, replay, abstention, and confidence-coverage diagnostics.
- A real disposable MindGraph 1.9.0 HTTP execution passed that mandatory preflight and all six
  automatic-passive/agent-directed-active trials across the three-family smoke suite.
- Cognitive-v2 generation profiles now cover smoke, development, lite, calibration, and a
  450-scenario publication shape without modifying locked schema-v1 scale definitions.
- A publication-shape mechanical rehearsal produced 150 unique causal worlds per family with
  exactly balanced easy/medium/hard tiers; all 450 gold oracles and all 450 initial/corrected
  incident counterfactual/snapshot branch validations passed.
- Runner rows and manifests retain safe difficulty/realization controls, and steering reports
  aggregate task success by difficulty and condition so calibration does not require hidden-world
  answer joins.
- All nine required single-feature ablations have explicit contracts. Canonical substrate
  removals alter stored state/capabilities, policy removals alter available tools, and runner rows
  distinguish applied, inapplicable, and unablated control cells.
- World-first hierarchical analysis provides nested bootstrap intervals, matched treatment and
  ablation deltas, difficulty/depth/repair summaries, variance components, missingness, and a
  preregistered mixed-effects target formula.
- Recursive worlds now invalidate a required ancestor premise after initial conclusion reuse,
  require a superseding conclusion for a different causal mechanism on the same service graph,
  and score trace-verified repaired reuse, stale intrusion, and failure-amplification avoidance by
  derivation depth.
- Cognee joins Mem0 and Zep as a mapped external adapter, with a dataset-scoped lifecycle,
  multipart ingestion, blocking cognification, lexical retrieval, exact remote reconstruction,
  fake-service tests, configuration, and opt-in live test.
- The verified literature matrix tests the narrow joint novelty claim against primary artifacts;
  the protocol and reviewer registry define the external review and response process without
  fabricating outreach.
- Lifecycle cost projection, paired-world power analysis, confidence calibration, and the staged
  failure taxonomy are executable reports. Unknown external costs remain explicit lower bounds.
- Release preparation embeds one canary in every scenario and records public, causal-content,
  causal-world, structural, realization, and lexical overlap. The publication holdout pack changes
  both structure and realization while explicitly recording that it is not independently authored.
- Blinded relation-annotation packets keep answer keys separate; agreement scoring reports Fleiss'
  kappa, majority gold accuracy, preregistered thresholds, missing items, and pass/fail status.
- Immutable protocol freezes record repository state and hashes for scenarios, their verified
  passing release manifest, configurations, prompts, evaluators, runners, model snapshots,
  endpoints, exclusions, and analysis rules; verification detects later drift.
- The reproducibility package, external adapter kit, review protocol/registry, iteration log,
  lite profile, Apache-2.0 code license, and CC BY 4.0 dataset license are present.
- A separately seeded 450-world release rehearsal passed all mechanical validations and had zero
  public-hash, causal-content, causal-world, structural-fingerprint, and realization-pattern
  overlap with development.
- The current MindGraph 1.12.0 mapped adapter passed the full portability audit and a deterministic
  60-world/360-trial lite run with no invalid trials. A second identical run against the populated
  server produced byte-identical evaluated records after removing wall-clock latency. Repository,
  server-source, and binary provenance are recorded in the run manifest.
- Mnestic and MindGraph now have an unreleased candidate-aware exact-scope FTS path. Candidate keys
  are type-checked once, postings are filtered before score-map construction and top-k selection,
  and global BM25 corpus statistics are retained. Exact pure and hybrid search recover a scoped
  target below 1,050 stronger foreign matches; an instrumented engine regression reduces base-row
  fetches from 51 to 1 for a one-record scope.
- Real-model runs now support provider-locked, fallback-free routing and a conservative per-run USD
  guard. Response-level provider costs, model identifiers, routing policy, request counts, and
  refusals are retained in traces and manifests.
- Retrieval selection, passive context, and active retrieval tools now share the benchmark's exact
  rendered-evidence counter. Active requests cannot exceed the checkpoint ceiling, and residual
  post-render overruns raise an invalid-trial error rather than entering scientific scoring.

## Current MindGraph iteration baseline

The current credential-free baseline is
`mindgraph-v2-1.12.0-lite-20260827`: 60 worlds, 20 per family, six matched conditions, and the
deterministic-v1 provider. It validates the benchmark-to-MindGraph integration and deterministic
treatment behavior; it does **not** measure language-model quality, production extraction, native
MindGraph search, or semantic embeddings.

| Condition | Task success | 95% nested-bootstrap interval |
| --- | ---: | ---: |
| `agent-directed-active` | 0.778 | [0.763, 0.792] |
| `automatic-passive` | 0.467 | [0.449, 0.485] |
| `oracle-passive` | 1.000 | [1.000, 1.000] |
| `stateless` | 0.000 | [0.000, 0.000] |
| `transcript` | 0.778 | [0.763, 0.792] |
| `transcript-full` | 0.778 | [0.763, 0.793] |

The family profile is more informative than the aggregate: active succeeds at 1.000 on
bitemporal revision and decision lineage but 0.333 on recursive investigation; automatic is
1.000, 0.400, and 0.000 respectively. Oracle is 1.000 in all three families. See the
[steering report](../results/aggregated/mindgraph-v2-1.12.0-lite-20260827-steering.md),
[hierarchical analysis](../results/aggregated/mindgraph-v2-1.12.0-lite-20260827-analysis.json),
and [run manifest](../results/raw/mindgraph-v2-1.12.0-lite-20260827.manifest.json).

Budget audit after the real-model pilot found a harness mismatch: retrieval selection used a
word-only token estimate, while injected-context evaluation used the punctuation-aware benchmark
counter. All 20 mapped automatic recursive rows exceeded their 100-token ceiling; seven active
repaired-reuse rows also exceeded it. The aggregate and family values remain integration-history
artifacts, but affected recursive cells are not valid matched-budget comparisons.

The correction is now implemented and validated on fresh credential-free smoke runs. Reference,
mapped MindGraph, and native-search MindGraph each completed 3/3 valid automatic-passive trials;
all 24 retrieval checkpoints were within budget. Recursive initial/repaired context was 99/68 tokens
for reference and mapped, and 96/96 for native, against the 100-token ceiling. See the
[budget-invariant validation](../results/aggregated/retrieval-budget-invariant-validation-20260827.md).
This repair does not retroactively validate the historical rows above.

The next recursive P0 is also complete at its diagnostic/preregistration gate. Five fresh
easy/medium/hard worlds produced 50/50 valid deterministic trials across reference, mapped, and
native cells. The oracle passed full recursive success in 15/15 backend-world cells. Active capture
never stored a typed derive or repair conclusion; automatic capture stored both correct responses
as observations. Native retrieval recovered the initial semantic answer in 5/5 automatic worlds,
but no ordinary cell exposed a first-class revised conclusion at repaired reuse. This localizes the
primary residual to conclusion capture and revision lifecycle, with ranking secondary. The
`recursive-residual-v1` taxonomy and four paired stop/go tests are frozen in the
[residual-failure report](../results/aggregated/recursive-failure-taxonomy-preregistration-20260827.md).
The inspected worlds are excluded from later scoring, and no model-efficacy claim is made.

The frozen seed-20260828 sequence has now executed. C1 completed 18/18 valid rows within the
100-token checkpoint ceiling, but typed capture changed verified reuse only in mapped MindGraph
(0/3 to 3/3); reference remained 0/3 and native moved from 3/3 to 2/3. The cross-backend stop rule
therefore prevented C2 and R1 from running. The independent S1 strong-model canary completed 24/24
schema-valid responses in both arms combined, so its already-perfect control triggered the
nondiscriminative stop. Spend was $0.0632025 against the $1 cap. Exact run IDs, invalid-attempt
provenance, and claim boundaries are in the
[frozen-sequence report](../results/aggregated/recursive-frozen-sequence-20260828.md).

A preregistered replacement C1b now passes on three fresh seed-20260829 worlds. It retained each
adapter's top-eight candidate window but applied typed-Conclusion priority and exact-content
deduplication before the unchanged 100-token renderer. All 18 rows were valid; intervention targets
were present in 9/9 candidate sets and produced 9/9 semantic/verified reuse. Reference improved
0/3 to 3/3, mapped remained 3/3, and native improved 0/3 to 3/3, with no paired loss. This supports
the candidate-to-context mechanism only. See the
[C1b report](../results/aggregated/recursive-selection-v2-20260829.md).

The newly frozen replacement C2c has also completed on three separated seed-20260831 worlds. All
18 rows were valid, every repair answer was fully correct, and both arms achieved 9/9 initial and
9/9 repaired trace-verified reuse with contexts no larger than 83 tokens. Intervention snapshots
passed 9/9 public supersession audits, but control matched every repaired outcome and had no stale
repaired context either. The registered downstream-difference gate therefore stopped with zero
paired gains, losses, or stale-context reductions. R1 was not run: all 9/9 revised targets were
already top-eight candidates, so candidate depth had no registered decision value. This closes the
recursive P0 mechanism chain without an efficacy claim; see the
[C2c report](../results/aggregated/recursive-revision-v4-20260831.md).

The mapped cell persists the canonical append-only journal in MindGraph, reads it back through an
agent-scoped node listing, and applies canonical lexical ranking in the adapter. This is admissible
mapped-persistence evidence, but it deliberately does not claim native MindGraph retrieval quality.

The first P0 retrieval follow-up is implemented as the distinct experimental
`mindgraph-native-v2` cell against an unreleased MindGraph 1.12.0 server build. It persists the same
mapped journal and clocks but retrieves through server-side agent-scoped native BM25/FTS. Both the
mapped and native cells completed 360/360 valid trials on the same 60 worlds:

| Condition | Mapped lexical | Native BM25 | Observed delta |
| --- | ---: | ---: | ---: |
| `agent-directed-active` | 0.778 | 0.778 | 0.000 |
| `automatic-passive` | 0.467 | 0.647 | +0.180 |
| `oracle-passive` | 1.000 | 1.000 | 0.000 |
| `stateless` | 0.000 | 0.000 | 0.000 |
| `transcript` | 0.778 | 0.778 | 0.000 |
| `transcript-full` | 0.778 | 0.778 | 0.000 |

The automatic delta is localized to decision lineage (0.400 mapped versus 0.940 native);
bitemporal remains 1.000 and recursive remains 0.000. An accumulated-state repeat preserved
retrieved artifact ordering and every outcome while raw BM25 scores shifted with global index IDF.
See the native [steering report](../results/aggregated/mindgraph-native-v2-1.12.0-lite-20260827-steering.md),
[analysis](../results/aggregated/mindgraph-native-v2-1.12.0-lite-20260827-analysis.json), and
[manifest](../results/raw/mindgraph-native-v2-1.12.0-lite-20260827.manifest.json). This remains
deterministic integration evidence, not representative-model or production extraction evidence.

The candidate-aware follow-up was exercised as
`mindgraph-native-v2-1.12.0-candidate-lite-20260827` against a fresh isolated debug server. The
portability audit passed and all 360 trials were valid. All six condition task-success means match
the preceding native cell: 0.778 active, 0.647 automatic, 1.000 oracle, 0.000 stateless, and 0.778
for both transcript conditions. Retrieval order changed in 34 trials; seven recursive automatic
diagnostics changed, with six improving and one regressing, while the aggregate task-success cells
were unchanged. See the candidate [steering report](../results/aggregated/mindgraph-native-v2-1.12.0-candidate-lite-20260827-steering.md),
[analysis](../results/aggregated/mindgraph-native-v2-1.12.0-candidate-lite-20260827-analysis.json),
and [manifest](../results/raw/mindgraph-native-v2-1.12.0-candidate-lite-20260827.manifest.json).
Because this cell used a debug binary, its wall-clock latency is not compared with the prior release
build; the deterministic base-row-fetch regression is the current bounded-work evidence.

## Representative-model calibration pilot

The first cost-bounded pilot ran Qwen 3 32B, Gemini 2.5 Flash, and GPT-5.4 mini on one easy world
from each family. Each model had a stateless control and automatic-passive cells for the reference,
mapped MindGraph, and native-search MindGraph adapters. All 36 trials were valid and all 300
requests had provider-reported costs; the manifest total was $0.10563339. “Valid” here is the
runner's execution-time status; the later budget audit disqualifies the nine persistent automatic
recursive rows from matched-budget interpretation.

| Model | Stateless | Reference automatic | Mapped automatic | Native automatic |
| --- | ---: | ---: | ---: | ---: |
| Qwen 3 32B | 0.028 | 0.000 | 0.194 | 0.000 |
| Gemini 2.5 Flash | 0.000 | 0.000 | 0.000 | 0.000 |
| GPT-5.4 mini | 0.000 | 0.583 | 0.606 | 0.278 |

This is one-repetition, three-easy-world development evidence. It neither completes the
representative-model gate nor supports an efficacy ranking. The strongest native regression was
localized to top-eight context selection in the decision-lineage world, and several failures were
strict schema-adherence errors. Every persistent automatic recursive row exceeded its declared
100-token ceiling (147–248 initial reuse and 106–176 repaired reuse), so recursive zeroes are
budget-enforcement diagnostics rather than matched-budget model/substrate results.
See the [pilot report](../results/aggregated/representative-model-calibration-pilot-20260827.md).

## Gate boundary

| Gate | Current evidence status | What prevents a formal pass |
| --- | --- | --- |
| 0 | Literature and scope artifacts ready | Owner governance signoff |
| 1 | Contracts, endpoints, unit, and cost model ready | Owner formal freeze/signoff |
| 2 | Mechanical criteria pass at publication shape | Nothing mechanical |
| 3 | Gold and adversarial criteria pass | Independent blinded human agreement |
| 4 | Three-model smoke, corrected budget invariant, closed recursive P0 mechanism chain, and calibration/cost/power machinery | Repeated provider-native snapshot observations, monotonicity, and saturation evidence |
| 5 | Local/reference and live MindGraph evidence pass | Live external full-protocol evidence |
| 6 | Failure, cost, power tooling, and terminal recursive mechanism evidence ready | Frozen multi-model pilot and human/vendor inputs |
| 7 | Release and immutable-freeze tooling ready | Gate 6 and the actual owner-authorized freeze |
| 8 | Held-out runner and analyses ready | Execution after the real Gate 7 freeze |

## Deferred execution

Live Mem0, Zep, and Cognee evidence; repeated snapshot-pinned calibration/pilot runs; complete provider/server
costs; empirical power; and publication execution remain credential- or endpoint-gated. Independent
annotations, independently authored realizations, named external review, vendor review, owner
signoff, arXiv submission, and launch are external-human acts. Their packets, registries,
thresholds, and procedures are implemented, but no result or approval is claimed before it exists.

The prioritized next actions are in `docs/BACKLOG.md`. The detailed phase/deliverable mapping is in
`configs/cognitive_v2_completion.json` and `docs/COGNITIVE_SUBSTRATE_COMPLETION_LEDGER.md`.
