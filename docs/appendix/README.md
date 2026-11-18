# Appendix: earlier designs and the record-store track

This page indexes the documents that are not on the [main page](../../README.md). Every file stays
where it is; nothing here was moved or edited except the main page's old sections, copied below.

## The record-store track (cognitive-v2, matched budget)

These sections described the benchmark before natural mode. They remain accurate for the
record-store track, which is kept for regression coverage and is not where current evidence comes
from. Only their heading levels and link paths were changed when they left the main page on
2026-11-17.

### Status as written before natural mode

> **Current status:** the credential-free Cognitive Substrate 2.0 implementation is complete, and
> a three-model cost-bounded development smoke has run. Deterministic/reference results and that
> three-easy-world pilot do not establish model or substrate efficacy. Its retrieval-token defect is
> now repaired: a fresh reference/mapped/native correction smoke completed 9/9 valid trials and
> 24/24 retrieval checkpoints with zero overruns. Earlier affected rows remain invalid. Live
> independent-system runs, representative repeated calibration, independent annotation, vendor
> review, and publication execution remain explicit scientific gates. See the
> [implementation status](../COGNITIVE_SUBSTRATE_IMPLEMENTATION_STATUS.md).
> The current execution priorities and their evidence gates are tracked in the
> [backlog](../BACKLOG.md).

### Why this benchmark exists

Most memory benchmarks ask whether an agent can retrieve something said earlier. CogMemBench asks
what happens after memory becomes part of a reasoning lifecycle:

```text
evidence -> belief -> decision -> action -> outcome -> lesson
              ^                                  |
              +--------- revision and reuse -----+
```

A useful cognitive substrate should preserve the relationships in that lifecycle, make earlier
conclusions available under a bounded context budget, repair downstream cognition when a premise
changes, and reconstruct what evidence was actually available when a decision was made.

This makes CogMemBench a **diagnostic causal protocol**, not a broad conversational QA dataset and
not a single-score leaderboard. Its central output is a failure-mode profile: where capture,
organization, retrieval, interpretation, reasoning, or action breaks.

### What is evaluated

The first-release core contains three procedurally generated task families:

| Task family | Capability under test | Representative measurement |
| --- | --- | --- |
| Recursive investigation | Reuse a conclusion derived across earlier episodes, then repair and reuse it after a required premise changes | Trace-verified accuracy and revision curves by derivation depth |
| Bitemporal belief revision | Distinguish when something was true from when it became known | Accuracy of `belief(valid_time=V, known_at=K)` and selective dependency repair |
| Decision lineage | Act under incomplete information and later reconstruct the contemporaneous basis for the decision | Decision-time context recovery, rationality, execution, and post-hoc leakage |

Recursive-investigation and decision-lineage worlds run in a deterministic service-incident
simulator, so decisions have costs and observable consequences. The hidden event, derivation,
temporal, and decision ledgers are fixed before their public natural-language realization is
rendered.

Measurements are reported by category rather than collapsed into one headline number:

- task execution and decision quality;
- recursive reuse, repair, contamination, and recomputation;
- valid-time and known-at-time reconstruction;
- dependency invalidation and unaffected-history preservation;
- evidence, decision, action, and outcome lineage;
- capture and retrieval policy quality;
- calibration, abstention, tokens, latency, storage, and cost.

### Experimental structure

Every compatible substrate is exercised through the same treatment contract. Public events,
reasoning scaffold, model, step budget, and read-context budget remain matched within a
comparison.

| Treatment | What it isolates |
| --- | --- |
| `stateless` | No cross-episode state |
| `transcript` | Transcript replay under the same read-token ceiling as retrieval treatments |
| `transcript-full` | Full-history truth-access ceiling |
| `automatic-passive` | The deployed system's end-to-end capture and retrieval behavior |
| `agent-directed-active` | A fixed agent using standardized write, relation, revision, and retrieval operations |
| `oracle-passive` | Correct canonical artifacts written at annotated transition points, isolating retrieval and use from capture |

Results are separated into two tracks:

- **Outcome track:** black-box task, temporal, revision, audit, and efficiency outcomes. Every
  system can participate without exposing an internal ontology.
- **Instrumented substrate track:** artifact, relation, temporal, retrieval, and audit-receipt
  diagnostics for systems that can export them. Unsupported capabilities are reported as absent,
  never silently scored as zero.

Capture-mode deltas localize failure along this pipeline:

```text
capture -> organization -> retrieval -> interpretation -> reasoning -> action
```

### Design controls that matter

- **Re-derivation control.** At reuse checkpoints, raw premises exceed the read budget and are
  dispersed across episodes. Success counts as reuse-dependent only when the stored derived
  artifact appears in the decision-time trace.
- **Two independent clocks.** Events distinguish valid time from transaction time. Adapters
  declare native, mapped, or absent clock support, and incompatible clock granularities are not
  pooled.
- **Faithful audit, not plausible narrative.** Audit receipts are checked against context the
  harness logged at decision time. Later evidence presented as an earlier rationale is leakage.
- **World-level statistics.** The scenario is the statistical unit; its checkpoints are repeated
  observations, not independent samples.
- **Fresh-world publication rule.** Publication worlds must be generated after iteration and
  differ in causal structure, realization, and lexicalization—not just random seed.
- **No private chain of thought.** The benchmark records public events, explicit cognitive
  artifacts, retrievals, tool calls, actions, and outcomes only.

### Five-minute local run

The local reference path is credential-free and requires Python 3.10 or newer:

```bash
git clone https://github.com/shuruheel/cogmembench.git
cd cogmembench
python -m venv .venv
. .venv/bin/activate
pip install -e ".[dev]"

cogmembench generate --scale smoke --seed 42 \
  --generator-version cognitive-v2 \
  --output scenarios/fixtures/cognitive-v2-smoke-42.jsonl

cogmembench validate-cognitive-v2 \
  --scenarios scenarios/fixtures/cognitive-v2-smoke-42.jsonl

cogmembench run-cognitive-v2 \
  --scenarios scenarios/fixtures/cognitive-v2-smoke-42.jsonl \
  --model deterministic-v1 --adapter reference --run-id local-smoke

cogmembench report-cognitive-v2 --run-id local-smoke
```

The deterministic provider tests scheduling, isolation, tracing, gold consistency, evaluation,
and reporting. It must not be cited as a model or substrate result. The generated steering report
is written to `results/aggregated/local-smoke-steering.md`.

For validation suites, ablations, local baselines, real models, external adapters, release
preparation, and MindGraph server setup, see the [running guide](../RUNNING.md) and
[reproducibility package](../REPRODUCIBILITY_V2.md).

### Supported adapters

The adapter contract covers logical time, quiescence, namespace isolation, dual-axis snapshots,
bounded retrieval, audit export, capability reporting, and explicit usage fidelity.

| Adapter | Role | Evidence mode |
| --- | --- | --- |
| `reference` | Deterministic ledger-conformant harness reference | Native |
| `flat` | Okapi BM25 baseline | Local canonical rendering |
| `summary` | Rolling extractive-summary baseline | Local canonical rendering |
| `vector` | Dense-retrieval baseline | Local canonical rendering |
| `hybrid` | BM25/vector reciprocal-rank fusion baseline | Local canonical rendering |
| `mindgraph-v2` | MindGraph public HTTP adapter | Mapped |
| `mindgraph-native-v2` | MindGraph agent-scoped native BM25 over mapped records | Mapped |
| `mindgraph-natural` | MindGraph ingestion, extraction and `/retrieve/context`; automatic capture only | Native |
| `supermemory-natural` | Supermemory document ingestion and search; automatic capture only; not yet run live | Native |
| `mem0-oss` | Self-hosted Mem0 REST adapter | Mapped |
| `zep-cloud` | Zep Cloud Graph API adapter | Mapped |
| `cognee` | Cognee REST API adapter | Mapped |

“Mapped” means the adapter persists a reversible canonical operation journal inside the tested
service and reconstructs scored state from records read back from that service. A harness-only
sidecar is inadmissible for substrate credit. Adapter presence is not evidence that its live
scientific validation gate has passed; the status document records that boundary.

For `mindgraph-v2`, retrieval is currently canonical lexical ranking over an agent-scoped remote
journal. It is a mapped persistence/integration cell, not a native MindGraph search-quality cell.
`mindgraph-native-v2` persists the same mapped journal but retrieves through the distinct
server-side `/search/agent` native-BM25 contract. Keeping both cells separates representation and
clock mapping from retrieval-engine behavior.

See the [external adapter kit](../EXTERNAL_ADAPTER_KIT.md) to add or audit a substrate.

### Repository map

| Path | Purpose |
| --- | --- |
| `cogmembench/scenarios/` | Public/hidden schemas, causal-world generators, and release controls |
| `cogmembench/substrate/` | Representation-neutral contracts, treatments, and adapters |
| `cogmembench/environments/` | Deterministic executable environments |
| `cogmembench/evaluators/` | Outcome and instrumented-track scoring |
| `cogmembench/runners/` | Balanced execution, manifests, traces, and protocol locks |
| `cogmembench/reports/` | Hierarchical, ablation, calibration, cost, power, failure, and steering analysis |
| `configs/` | Profiles, model settings, completion evidence, and freeze specifications |
| `docs/` | Protocol, methodology, governance, limitations, and implementation evidence |
| `tests/` | Contract, generator, evaluator, runner, release, and analysis tests |

Start with the [document map](../README.md) and [protocol specification](../COGNITIVE_V2_PROTOCOL.md), then read the
[methodology](../METHODOLOGY.md) and [metrics](../METRICS.md). The original
[cognitive-substrate upgrade plan](../COGNITIVE_SUBSTRATE_UPGRADE_PLAN.md) explains the design
rationale and phased research program; the [completion ledger](../COGNITIVE_SUBSTRATE_COMPLETION_LEDGER.md)
maps that plan to implementation evidence.

The earlier four-family cross-session benchmark remains available as the schema-v1 compatibility
suite through `cogmembench generate`, `run`, `evaluate`, and `report`. It is maintained for
regression and integration coverage, not as primary Cognitive Substrate 2.0 evidence.

### MindGraph relationship and governance

CogMemBench is created and maintained by MindGraph's authors and is used as a longitudinal
instrument for improving MindGraph. That is a real conflict of interest, not a claim of
independence.

The benchmark addresses it structurally: all systems receive byte-identical public streams;
MindGraph uses the same public adapter contract; outcome scoring does not require graphs or reward
benchmark ontology vocabulary; publication claims require fresh structural holdouts, frozen
protocol hashes, independent human annotation, external protocol review, and a vendor review
window. Generator, harness, evaluators, adapters, and analyses are public. The intended launch
narrative is a cross-system failure map—including MindGraph's failures—not a product victory
claim.

No scientific gate passes merely because its code exists. The authoritative boundary is in the
[implementation status](../COGNITIVE_SUBSTRATE_IMPLEMENTATION_STATUS.md), with known threats in
[limitations](../LIMITATIONS.md) and fairness rules in [fairness](../FAIRNESS.md).

## Document index

All links point to files in `docs/`. Dated status lines inside each document say when it was last
true.

### Natural mode (current)

| Document | Role |
| --- | --- |
| [SCORING](../SCORING.md) | `natural-v1` scoring rules and judge; frozen 2026-11-12 |
| [RUNNING](../RUNNING.md) | Commands, servers, keys and artifacts for both tracks |
| [LIMITATIONS](../LIMITATIONS.md) | Known threats |
| [FAIRNESS](../FAIRNESS.md) | Isolation, reset, leakage and invalid-trial rules |
| [BACKLOG](../BACKLOG.md) | Ordered next work and exit evidence |
| [ITERATION_LOG](../ITERATION_LOG.md) | Append-only log of output-informed changes |
| [SAVED_GRAPHS](../SAVED_GRAPHS.md) | Keeping and replaying MindGraph world databases |
| [HELD_OUT](../HELD_OUT.md) | Open and held-out seeds, commitments and reveal |
| [LEADERBOARD](../LEADERBOARD.md) | Leaderboard row schema and acceptance rules |
| [subject-resolution-runner](../subject-resolution-runner.md) | Runbook for the 2026-11-14 subject-resolution experiment |

### Record-store protocol and method

| Document | Role |
| --- | --- |
| [COGNITIVE_V2_PROTOCOL](../COGNITIVE_V2_PROTOCOL.md) | Cells, controls, primary endpoints, analysis and publication discipline |
| [METHODOLOGY](../METHODOLOGY.md) | Cognitive-v2 methodology and interpretation boundary |
| [METRICS](../METRICS.md) | Outcome, substrate, policy, efficiency and compatibility metrics |
| [TASKS](../TASKS.md) | The task families and what each generates |
| [EXTERNAL_ADAPTER_KIT](../EXTERNAL_ADAPTER_KIT.md) | Evidence modes and external-system mappings |
| [EXTERNAL_REVIEW_PROTOCOL](../EXTERNAL_REVIEW_PROTOCOL.md) | Independent and vendor review process |
| [REPRODUCIBILITY_V2](../REPRODUCIBILITY_V2.md) | Required artifacts for a cognitive-v2 run |
| [FINE_TUNING_DATA](../FINE_TUNING_DATA.md) | Trajectory-export boundary; not a training-data claim |

### Status ledgers

| Document | Role |
| --- | --- |
| [COGNITIVE_SUBSTRATE_IMPLEMENTATION_STATUS](../COGNITIVE_SUBSTRATE_IMPLEMENTATION_STATUS.md) | Code and evidence ledger for the record-store track |
| [COGNITIVE_SUBSTRATE_COMPLETION_LEDGER](../COGNITIVE_SUBSTRATE_COMPLETION_LEDGER.md) | Upgrade plan mapped to implementation evidence |
| [COGNITIVE_SUBSTRATE_LITERATURE_MATRIX](../COGNITIVE_SUBSTRATE_LITERATURE_MATRIX.md) | Novelty boundary against published work |

### Design history (snapshots; not updated)

| Document | Role |
| --- | --- |
| [COGNITIVE_SUBSTRATE_UPGRADE_PLAN](../COGNITIVE_SUBSTRATE_UPGRADE_PLAN.md) | Design rationale and phased research program, 2026-07 |
| [COGNITIVE_SUBSTRATE_TRANCHE_1](../COGNITIVE_SUBSTRATE_TRANCHE_1.md) | Tranche 1 scope, authorized 2026-07-16 |
| [COGNITIVE_SUBSTRATE_TRANCHE_2](../COGNITIVE_SUBSTRATE_TRANCHE_2.md) | Agent-facing runner, 2026-07-16 |
| [COGNITIVE_SUBSTRATE_TRANCHE_3](../COGNITIVE_SUBSTRATE_TRANCHE_3.md) | Adapter kit and MindGraph walking skeleton, 2026-07-16 |
| [COGNITIVE_SUBSTRATE_TRANCHE_4](../COGNITIVE_SUBSTRATE_TRANCHE_4.md) | Local baseline matrix, 2026-07-17 |
| [COGNITIVE_SUBSTRATE_TRANCHE_5](../COGNITIVE_SUBSTRATE_TRANCHE_5.md) | Gate 2/3 validity controls, 2026-07-17 |
| [COGNITIVE_SUBSTRATE_TRANCHE_6](../COGNITIVE_SUBSTRATE_TRANCHE_6.md) | Target-scale worlds and branch oracles, 2026-07-17 |
| [COGNITIVE_SUBSTRATE_TRANCHE_7](../COGNITIVE_SUBSTRATE_TRANCHE_7.md) | Feature ablations and world-first uncertainty, 2026-07-17 |
| [COGNITIVE_SUBSTRATE_TRANCHE_8](../COGNITIVE_SUBSTRATE_TRANCHE_8.md) | Recursive failure amplification and revision by depth, 2026-07-17 |
| [COGNITIVE_SUBSTRATE_TRANCHE_9](../COGNITIVE_SUBSTRATE_TRANCHE_9.md) | Credential-free closeout, 2026-07-17 |
| [IMPLEMENTATION_PLAN](../IMPLEMENTATION_PLAN.md) | Completed schema-v1 plan |
| [ADR-001-BENCHMARK-ARCHITECTURE](../ADR-001-BENCHMARK-ARCHITECTURE.md) | Standalone Python harness decision, 2026-07-15 |

### Compatibility suite and older maps

| Document | Role |
| --- | --- |
| [METHODOLOGY_V1_COMPATIBILITY](../METHODOLOGY_V1_COMPATIBILITY.md) | The earlier four-family schema-v1 methodology, kept for regression coverage |
| [Document map (2026-08-31)](../README.md) | The previous document map, written before natural mode |
