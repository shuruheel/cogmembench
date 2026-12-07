# CogMemBench Cognitive Substrate 2.0 Methodology

CogMemBench estimates the causal effect of a persistent-memory treatment while holding the public
world, model snapshot, reasoning scaffold, non-memory tools, step budget, and read-context budget
fixed. It measures persistent reasoning and action across separated sessions, not isolated recall.

This document describes the primary Cognitive Substrate 2.0 protocol. The earlier four-family
schema-v1 methodology is retained separately in
[`METHODOLOGY_V1_COMPATIBILITY.md`](METHODOLOGY_V1_COMPATIBILITY.md) for regression and historical
result interpretation.

## Evaluation object and statistical unit

A substrate is a stateful service that transforms a public, logically timed event stream into
durable cognitive artifacts and later exposes bounded evidence to an otherwise fixed agent. The
substrate and its integration policy are the treatment.

The scenario/world is the statistical unit. Checkpoints, questions, derivation nodes, retrieved
items, and sessions are repeated observations within a world and never inflate sample size. A
comparison pairs rows by public-world identity, model snapshot, and repetition. Conditions receive
byte-identical public events; hidden causal state, gold artifacts, and scoring rules remain
evaluator-only.

## Core task families

The first-release core contains three procedurally generated families:

- `recursive_investigation`: derive, store, reuse, invalidate, repair, and reuse a conclusion in an
  executable service-incident world. Raw premises are dispersed and exceed the reuse read budget,
  so success requires trace-visible access to the stored conclusion rather than silent
  re-derivation.
- `bitemporal_belief_revision`: reconstruct a belief at valid time `V` using only information known
  by report time `K`, then selectively repair downstream cognition after a retroactive correction.
- `decision_lineage`: act under incomplete information and reconstruct the contemporaneous
  evidence, alternatives, assumptions, action, and outcome without leaking later evidence into the
  earlier rationale.

Hidden event, derivation, temporal, and decision ledgers are fixed before public natural-language
realization. Incident-backed families execute probes and remediations in a deterministic
environment with observable costs and outcomes.

## Treatment matrix

The required cells are:

- `stateless`: current-session state only.
- `transcript`: prior public history replayed under the same read-token ceiling as retrieval cells.
- `transcript-full`: complete public history as a truth-access ceiling, reported separately.
- `automatic-passive`: the deployed substrate's end-to-end capture and retrieval behavior.
- `agent-directed-active`: the same fixed agent scaffold with standardized write, relation,
  revision, and retrieval operations.
- `oracle-passive`: canonical gold operations committed at annotated transitions, isolating
  storage/retrieval/use from automatic capture quality.

Matched-budget mode fixes retrieval item and token ceilings. Natural mode uses separately frozen,
vendor-reviewed substrate settings. The two modes are never pooled. Capture-mode and ablation
deltas localize failure along `capture -> organization -> retrieval -> interpretation -> reasoning
-> action`; they do not establish that an entire stage is causal without the corresponding
single-feature control.

## Evidence tracks and adapter policy

The outcome track measures representation-neutral behavior: execution, reuse, temporal accuracy,
selective repair, audit fidelity, calibration, and efficiency. Every compatible substrate can
participate.

The instrumented substrate track measures artifacts, relations, time intervals, retrievals, and
decision-time audit receipts where the adapter can export them. Unsupported capabilities are
reported as absent or `null`, never silently scored as zero.

Adapter evidence is declared `native`, reversibly `mapped` inside the tested service, or
inadmissible sidecar state. A mapped journal earns credit only when records are persisted in and
read back from the tested service. Every external run must pass contract, isolation, reset,
temporal-snapshot, relation, quiescence, and accounting portability checks before trials are
scheduled.

## Execution and observability

Each condition and repetition receives a fresh namespace. Public events are delivered
sequentially under logical scenario time; asynchronous substrates must quiesce before checkpoint
reads. Runner manifests record scenario and schedule hashes, adapter capability and usage reports,
condition contracts, scaffold and prompt hashes, model/provider identifiers, budgets, repository
state, and retry history.

Read ceilings apply to the exact context rendering injected into the model. Adapter selection and
post-render accounting use the same deterministic benchmark counter; a residual overrun is an
invalid trial, not a low task score.

The harness records public events, explicit artifacts, retrievals, injected context, tool calls and
results, actions, outcomes, token usage, latency, storage growth, and observable cost. Private chain
of thought is never requested or stored. Provider failures remain append-only attempts; resume
selects the latest valid attempt for each stable trial ID without overwriting earlier evidence.

## Primary and diagnostic endpoints

The primary endpoints are:

- RQ2: `trace_verified_reuse_accuracy` and `trace_verified_repaired_reuse_accuracy`.
- RQ3: `belief_v_k_accuracy`.
- RQ4: `dependency_invalidation_f1` and `unaffected_artifact_preservation_rate`.

Task success, stale intrusion, recomputation, audit fidelity, lineage, retrieval/capture quality,
tool policy, calibration, abstention, tokens, latency, storage, and cost remain disaggregated
secondary or diagnostic endpoints unless a frozen manifest says otherwise. Structural vocabulary
cannot improve outcome scores merely because a system uses typed nodes or graph relations.

Deterministic checks take precedence where the hidden world supplies a mechanical answer.
Registered equivalences accept bounded paraphrases but do not claim broad semantic judgment.
Independent blinded annotation is a hard validity gate before publication.

## Analysis

Paired differences match scenario, model snapshot, and repetition. The nonparametric primary check
uses a family-stratified nested bootstrap over structural template, world, and within-world
observations. Difficulty, derivation depth, repair depth, missingness, and provider/model variance
remain visible rather than being collapsed into one score.

The preregistered mixed-effects target is `treatment * depth_tier + treatment * model`, with random
intercepts for worlds nested in structural templates nested in families. Effect thresholds,
multiplicity handling, exclusions, and empirical power are fixed from a non-publication pilot.
Development-scale confidence intervals are steering evidence, not publication evidence.

## Leakage, fairness, and release discipline

Generation validates causal-world uniqueness, structural diversity, template concentration,
re-derivability controls, counterfactual outcome divergence, snapshot isolation, and absence of
internal IDs or direct checkpoint answers in public text. Publication worlds must be generated
after iteration and differ from development in public hash, causal content, causal world,
structural fingerprint, and realization pattern.

Before publication execution, the scenario pack, passing release audit, evaluators, conditions,
prompts, model snapshots, endpoints, exclusions, and analyses are hash-frozen under a new immutable
protocol ID. Corrections require a new ID and an append-only disclosure entry. Independent human
annotation, independently authored realizations, external protocol review, and vendor
configuration review remain explicit gates because CogMemBench is maintained by MindGraph's
authors.

## Interpretation boundary

The benchmark estimates effects for the tested substrate integration, model, scaffold, budgets,
and worlds. It does not establish that graphs generally outperform retrieval, that a mapped
canonical journal proves a vendor's native ontology semantics, or that deterministic/reference
runs demonstrate product quality. Negative deltas and unsupported capabilities are first-class
results. Publication claims require the gate-ordered held-out study defined in
[`COGNITIVE_V2_PROTOCOL.md`](COGNITIVE_V2_PROTOCOL.md).
