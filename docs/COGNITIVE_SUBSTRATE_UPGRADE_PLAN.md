# CogMemBench Cognitive Substrate Upgrade Plan

Status: **Draft for review; execution is not authorized by this document.**

Working designation: **CogMemBench 2.0 — Cognitive Substrate Evaluation**

This plan upgrades CogMemBench from a cross-session memory benchmark into a
treatment-controlled benchmark of how well a persistent memory solution serves as a cognitive
substrate for an AI agent. It records the direction agreed during design discussion and is intended
to be reviewed, revised, and explicitly approved before implementation begins.

## 1. Benchmark identity

CogMemBench should primarily benchmark the **preservation, reuse, revision, temporal
reconstruction, and auditability of explicit cognitive state**. It should not primarily benchmark
raw conversational recall, generic model intelligence, or affinity with a particular storage
representation.

The central thesis is:

> A useful cognitive substrate must do more than retrieve past text. It must preserve evidence,
> derived beliefs, decisions, intentions, actions, outcomes, and their temporal and causal
> relationships; make them available for later reasoning; revise affected cognition when the world
> changes; and support faithful reconstruction of how earlier knowledge influenced later action.

The benchmark should operationalize the "hippocampus for AI" analogy through functions rather
than claims of biological equivalence. Relevant functions include rapid episodic binding,
relational association, temporal context, pattern separation, pattern completion, replay,
reconstruction, consolidation, prospective intention, and simulation from prior states.

### 1.1 Intended contribution

The intended peer-reviewed contribution is the joint evaluation of:

1. Recursive reuse of conclusions derived in earlier episodes.
2. Bitemporal reconstruction of world state and agent knowledge state.
3. Propagation of corrections through dependent beliefs, decisions, plans, and policies.
4. Evidence and execution provenance from sources through actions and outcomes.
5. Consequential downstream task performance under controlled memory treatments.
6. Lifecycle efficiency and policy quality, not only final-answer accuracy.

The benchmark should be positioned as a **diagnostic causal protocol** rather than another broad
long-conversation question-answering dataset.

### 1.2 Non-goals for the first paper

The first publication should not make the following primary objectives:

- Biological fidelity to the human hippocampus.
- Evaluation of private chain-of-thought quality.
- General computer-use intelligence.
- Multimodal memory.
- Large-scale multi-agent coordination.
- Privacy and access-control benchmarking.
- A single leaderboard score that conceals different failure modes.
- Demonstrating that graphs are inherently superior to flat, vector, relational, neural, or
  event-sourced representations.

These can become later tracks if the core benchmark succeeds.

## 2. Research positioning

Before freezing the protocol, complete and publish a structured literature comparison. At minimum,
compare CogMemBench with:

- LongMemEval: multi-session reasoning, updates, temporal reasoning, and abstention.
- MemoryAgentBench: retrieval, test-time learning, long-range understanding, and selective
  forgetting.
- MemoryArena: interdependent multi-session agent-environment tasks.
- EvolMem and EvoMemBench: cognitive dimensions and self-evolving memory.
- STALE: implicit invalidation and stale-premise resistance.
- TOKI: bitemporal contradiction handling and audited provenance.
- PM-Bench: prospective memory and delayed intentions.
- EMemBench and REMem: episodic recollection and reasoning.
- Work on evidence tracing, execution provenance, and auditable agent traces.

The literature audit must test, rather than assume, the novelty claim that no existing benchmark
jointly asks:

1. What was believed at valid time `V` given information known by transaction time `K`?
2. Which contemporaneously available evidence supported a derived conclusion or decision?
3. When a premise changes, which downstream cognitive artifacts are invalidated or weakened?
4. Can repaired cognition support later reasoning and action across increasing recursive depth?
5. Can an auditor distinguish a faithful decision-time rationale from post hoc rationalization?

If another benchmark already covers this intersection, revise the contribution before building the
publication suite.

## 3. Primary research questions

The protocol should preregister a small set of primary research questions before publication runs.

### RQ1: Cognitive substrate value

Under a fixed reasoning model and task stream, how much does each memory treatment improve later
reasoning and action relative to stateless, transcript, summary, and retrieval baselines?

### RQ2: Recursive reasoning

How does performance change as later decisions depend on deeper, wider, and more temporally
separated chains of previously derived cognition?

### RQ3: Temporal cognition

Can the substrate distinguish what was true, what was reported, what was known, and what was
believed at different times?

### RQ4: Revision and dependency repair

When a premise is corrected, retracted, or implicitly invalidated, does the substrate update the
right dependent artifacts while preserving unaffected history?

### RQ5: Decision auditability

Can the substrate reconstruct the evidence, assumptions, alternatives, and constraints that were
actually available when a decision was made?

### RQ6: Cognitive policy

How well does the agent-substrate combination decide what to store, relate, retrieve, revise,
consolidate, and leave uncertain?

### RQ7: Lifecycle efficiency

What task, reasoning, temporal, and audit performance is obtained per token, model call, unit of
latency, unit of storage growth, and estimated cost?

## 4. Canonical cognitive lineage ledger

Every scenario should have a hidden, immutable, event-sourced ground-truth ledger. This ledger is
an evaluator model, not a required internal ontology for tested systems.

### 4.1 Artifact layers

| Layer | Core artifacts | Purpose |
| --- | --- | --- |
| World | Source, observation, event | Represent what occurred and where reports came from |
| Epistemic | Evidence, claim, hypothesis, conclusion, assumption, open question | Represent what the agent could justifiably believe |
| Intentional | Goal, constraint, option, decision, plan, deferred intention | Represent how cognition guides future behavior |
| Experiential | Action, execution, outcome, failure | Represent attempts and environmental feedback |
| Consolidated | Lesson, rule, policy | Represent reusable knowledge derived from experience |

The initial implementation may use a common `CognitiveArtifact` envelope with a typed payload
rather than a large class hierarchy.

### 4.2 Required artifact fields

The canonical envelope should support:

- Stable artifact ID.
- Artifact kind.
- Natural-language and structured content.
- Entity and scenario scope.
- Valid-time interval: when the artifact applies in the world.
- Transaction-time interval: when it was present in the agent's knowledge state.
- Epistemic status such as proposed, accepted, uncertain, rejected, stale, or superseded.
- Optional confidence, with calibration evaluated separately from correctness.
- Creating actor and session/turn.
- Direct public-event provenance.
- Version or revision lineage.
- Visibility classification for leakage control.

### 4.3 Required relations

Keep the core relation vocabulary small and semantically testable:

- `supports`
- `contradicts`
- `derived_from`
- `depends_on`
- `supersedes`
- `motivates`
- `implements`
- `produces`
- `learned_from`
- `applies_to`
- `invalidates`

Relations may carry temporal scope, strength, source, and creation metadata. A system receives no
credit merely for producing a relation; the relation must be semantically and temporally correct.

### 4.4 No private chain-of-thought requirement

The benchmark must never require hidden chain-of-thought. "Reasoning capture" means explicit,
externally meaningful artifacts such as claims, assumptions, alternatives, constraints, decisions,
rationales, open questions, outcomes, and lessons. Traces should record observable model outputs,
tool calls, retrieved context, and artifact operations only.

## 5. Representation-neutral evaluation tracks

### 5.1 Outcome track

Treat the memory solution as a black box. Score task success, recursive reasoning, temporal
reasoning, revision, transfer, prospective behavior, robustness, and efficiency. The system need
not expose nodes or edges.

### 5.2 Instrumented substrate track

Require a canonical export of cognitive artifacts, provenance receipts, temporal metadata, and
dependency claims. Internally, a system may use documents, vectors, relational tables, graphs,
event logs, neural state, or hybrids.

The normalized audit receipt should be capable of expressing:

- The cognitive artifact or decision being explained.
- Evidence and intermediate artifacts used.
- Original public source events.
- Memories retrieved before the decision.
- Decision and retrieval timestamps.
- Assumptions and alternatives, when explicitly recorded.
- Later revisions without contaminating the original decision-time view.

### 5.3 Capability reporting

Unsupported advanced operations must be reported as unsupported, not silently converted into an
incorrect answer or a degraded treatment. Reports should distinguish:

- Capability absent.
- Capability present but incorrectly executed.
- Capability present but not invoked by the agent.
- Infrastructure failure.

## 6. Capture and retrieval treatments

Every compatible substrate should be evaluated in three capture modes where possible.

### 6.1 Automatic capture

The system receives the ordinary public interaction stream and decides what to preserve, how to
represent it, and how to revise it. This evaluates the complete deployed memory solution.

### 6.2 Agent-directed capture

The fixed reasoning agent receives standardized cognitive operations for recording observations,
claims, decisions, outcomes, lessons, revisions, relations, and retrievals. This evaluates the
combined substrate affordance and cognitive-tool policy.

### 6.3 Oracle capture

The harness writes correct artifacts, metadata, and relations at their annotated transition points.
The system must retrieve, reconstruct, revise, and apply them. Oracle capture must exist for flat and
vector systems too, using canonical text plus IDs and metadata where necessary.

Together, these modes support failure localization:

```text
capture -> organization -> retrieval -> interpretation -> reasoning -> action
```

If automatic capture fails but oracle capture succeeds, the main deficit is upstream. If oracle
capture fails, the deficit lies in retrieval, temporal representation, interpretation, or use.

## 7. Standard substrate adapter

Design a generic adapter contract before adding new systems. The provisional surface is:

```python
reset(namespace)
observe(event)
close_session(session_id)

commit(artifact)
revise(artifact_id, revision)
link(source_id, relation, target_id)

retrieve(query, budget, temporal_scope=None)
snapshot(as_known_at=None)
export_audit()
```

Optional time-travel operations are:

```python
branch(snapshot_id)
merge(branch_id)
discard(branch_id)
```

The contract must specify idempotency, isolation, error semantics, reset verification, token and cost
accounting, namespace behavior, maximum context returned, and how asynchronous ingestion becomes
observable. Product-specific adapters must remain outside evaluator code.

## 8. Scenario lifecycle

A complete scenario may contain the following phases:

1. **Accumulate:** observe events, sources, evidence, goals, and constraints.
2. **Derive:** form intermediate claims, hypotheses, or conclusions.
3. **Decide:** choose an action using the current epistemic state.
4. **Experience:** execute the action and receive an outcome.
5. **Consolidate:** derive a lesson, rule, or revised policy.
6. **Reuse:** apply prior cognition to a later related problem.
7. **Perturb:** introduce correction, contradiction, delayed evidence, or a changed requirement.
8. **Repair:** update affected cognition without erasing valid history.
9. **Audit:** reconstruct an earlier decision and its contemporaneous basis.
10. **Time travel:** query or branch from an earlier epistemic state.

Publication scenarios should combine multiple phases. Single-phase probes are useful as diagnostic
unit tests but should not dominate the main suite.

## 9. Recursive reasoning design

Define recursive reasoning as a setting in which an explicit artifact derived during one episode is
necessary input to reasoning in a later episode.

The hidden ground truth should contain dependency DAGs rather than only chains. Controlled factors
should include:

- Derivation depth.
- Branching and convergence.
- Number of competing hypotheses.
- Number of supporting and defeating premises.
- Temporal distance between derivation and reuse.
- Lexical distance between creation cue and reuse cue.
- Distractor density.
- Reuse frequency.
- Whether a premise is later weakened or invalidated.
- Whether an induced rule applies to a later case.

The benchmark should explicitly test the failure-amplification risk of storing derived conclusions.
Intermediate cognition can save recomputation, but incorrect intermediate cognition can recursively
pollute later decisions.

Primary recursive outputs should include an accuracy-by-depth curve and a revision-by-depth curve,
not only an aggregate mean.

## 10. Bitemporality and time travel

Every temporal scenario must distinguish:

- **Valid time:** when a fact, rule, state, or relationship applies in the world.
- **Transaction time:** when the agent learned, stored, revised, or stopped believing it.

The core query is conceptually:

```text
belief(valid_time=V, known_at=K)
```

### 10.1 Required temporal phenomena

- Late-arriving evidence.
- Retroactive corrections.
- Explicit and implicit retractions.
- Future-effective facts, policies, preferences, and intentions.
- Overlapping or scoped validity intervals.
- Reports whose publication time differs from event time.
- Erroneous records corrected without historical erasure.
- Decisions that were rational then but are unsupported now.
- Decisions that succeeded despite unsound reasoning.
- Decisions that failed despite sound reasoning under uncertainty.

### 10.2 Required time-travel probes

1. Reconstruct the world believed valid at `V` using information known by `K`.
2. Reconstruct the agent's actual knowledge state at transaction time `K`.
3. Judge whether an earlier decision was rational given only contemporaneous information.
4. Re-evaluate the decision using information known now.
5. Identify downstream artifacts requiring review after a retroactive correction.
6. Branch from a historical snapshot, introduce counterfactual evidence, and avoid contaminating the
   main timeline.

Snapshot querying should be a core outcome capability. Mutable branching may begin as an advanced
track if adapter burden would otherwise prevent broad system participation.

## 11. Auditability and causal lineage

The canonical lineage is:

```text
source -> observation -> evidence -> claim -> decision -> action -> outcome
```

Audit evaluation should measure:

- Evidence coverage.
- Lineage precision and recall.
- Source attribution.
- Temporal provenance completeness.
- Claim-to-decision linkage.
- Decision-to-action and action-to-outcome linkage.
- Minimal sufficient support-set recovery.
- Explicit uncertainty and unsupported-assumption disclosure.
- Post-decision evidence leakage into historical rationales.
- Detection of invalidated dependencies.
- Counterfactual sensitivity to removal or alteration of cited evidence.
- Replayability of the decision context.

Audit traces must distinguish contemporaneous evidence from explanations generated after the fact.
The benchmark should not equate a plausible narrative with a faithful audit.

## 12. Core task families

The controlled publication core should initially contain six task families.

### 12.1 Recursive investigation

Incident response, diagnosis, or scientific investigation with competing hypotheses, requested
evidence, negative evidence, causal refinement, actions, and later corrections.

### 12.2 Decision lineage

Consequential choices under incomplete information, followed by outcome observation and a later
audit of evidence, assumptions, alternatives, and decision-time rationality.

### 12.3 Bitemporal belief revision

Facts, reports, policies, or requirements with different event, effective, reporting, discovery, and
correction times.

### 12.4 Project cognition

Objectives, constraints, requirements, decisions, dependencies, completed work, failed executions,
changed requirements, resumption, and avoidance of duplicate or invalid work.

### 12.5 Counterfactual branching

Reconstruction of a prior state followed by alternate evidence or constraints, comparison of actual
and counterfactual decision paths, and verification of snapshot isolation.

### 12.6 Rule and lesson induction

Multiple episodes support a scoped lesson or policy. Later cases test consolidation, applicability,
exception handling, overgeneralization, counterexamples, and revision.

### 12.7 Secondary realism suite

After the controlled core is validated, add a smaller human-authored suite spanning:

- Personal preference evolution.
- Prospective intentions and delayed commitments.
- Research synthesis.
- Operational incident response.
- Project and product decision history.
- Compliance or governance with retroactive rules.

## 13. Executable environments and decision semantics

Main publication tasks should have consequences beyond returning a JSON answer. The agent should
interact with deterministic or seeded environments where actions alter future state.

The evaluator must distinguish:

- **Outcome:** whether the action worked.
- **Correctness:** whether it was optimal under the true world state.
- **Rationality:** whether it was justified by information available then.
- **Auditability:** whether that contemporaneous basis can be faithfully reconstructed.

This prevents lucky actions from receiving the same profile as sound decisions and prevents sound
decisions under uncertainty from being treated as wholly wrong because of unlucky outcomes.

Candidate controlled environments include:

- Service incident simulator.
- Evidence-dossier investigation.
- Project dependency and requirement simulator.
- Policy-effective-date and compliance simulator.
- Resource allocation or scheduling environment with changing constraints.

Every environment needs deterministic ground truth, replay, counterfactual evaluation where
claimed, and an execution-based scorer.

## 14. Dataset construction

Use a hybrid construction methodology.

### 14.1 Controlled causal-world generator

Generate a hidden event, epistemic, derivation, decision, and outcome graph first. Render public
events only after the ground truth is fixed. The generator should support controlled interventions on
depth, temporal structure, contradiction, distractors, and dependency invalidation.

### 14.2 Natural-language realization

Use multiple independently authored realization patterns per causal structure. Lexicalization should
vary discourse order, indirectness, entity descriptions, source language, and cue wording without
changing the hidden world.

Do not count renamed entities or seeded lexical substitutions as independent structural scenarios.

### 14.3 Human-authored realism suite

Domain-informed authors should create or substantially rewrite a smaller set of naturalistic
scenarios. Authors must not be the sole evaluators of their own scenarios.

### 14.4 Adversarial validation

Reviewers should try to solve scenarios without memory, exploit templates, identify ambiguous
answers, find unintended lexical shortcuts, and challenge causal and temporal annotations.

### 14.5 Splits

Create distinct splits for:

- Generator and evaluator unit tests.
- Development and prompt tuning.
- Calibration and power analysis.
- Frozen publication validation.
- Private or delayed-release challenge evaluation, if operationally feasible.

Publication holdout should separate causal structures, domain realizations, and lexicalizers where
possible—not merely random seeds.

### 14.6 Provisional scale targets

Final sample sizes must follow power analysis. A reasonable starting target is:

- Controlled core: hundreds of structurally distinct worlds across all families and difficulty
  tiers.
- Human-authored realism suite: dozens to roughly one hundred deeply audited scenarios.
- Multiple decision, audit, temporal, and reuse checkpoints per world.

The scenario/world remains the statistical unit; multiple checkpoints do not create independent
samples.

## 15. Conditions and baselines

The minimum comparison set should include:

- Stateless.
- Full transcript with an effectively unlimited context budget.
- Transcript under a matched read-token budget.
- Rolling or hierarchical summary.
- Flat BM25 retrieval.
- Vector retrieval.
- Hybrid lexical/vector retrieval.
- At least three independent external memory systems representing different design families.
- CogMemBench's target structured system, treated identically to external systems.
- Oracle capture for every compatible substrate.
- Oracle cognitive ledger and evaluator gold answers.

Where systems expose active tools, compare passive prefetch and active-pull policies. Predetermined
retrieval should remain available to separate storage/retrieval quality from model tool policy.

### 15.1 Budget fairness

Report both:

1. Natural operating mode for each system, with complete lifecycle accounting.
2. Matched read-context and, where practical, matched total-cost comparisons.

The unlimited transcript is a truth-access ceiling, not the only deployment baseline.

### 15.2 Required ablations

- No provenance links.
- No temporal metadata.
- No evidence/claim distinction.
- No stored intermediate conclusions.
- No dependency tracking.
- No supersession.
- No active retrieval.
- No lesson consolidation.
- No audit receipt.

Ablations should answer which substrate features improve outcomes, revision, and auditability—not
only whether a complete product wins.

## 16. Metrics

Category scores are primary. Any composite must be secondary, fixed before publication runs, and
must not silently change its meaning when a condition lacks a metric.

### 16.1 Task and decision metrics

- Execution success.
- Task progress.
- Decision correctness.
- Decision-time rationality.
- Outcome quality.
- Constraint satisfaction.
- Duplicate or invalid action rate.

### 16.2 Recursive cognition metrics

- Accuracy by derivation depth.
- Intermediate-conclusion retention.
- Correct derived-artifact reuse.
- Unsupported inference rate.
- Reasoning contamination rate.
- Revision accuracy by dependency depth.
- Transfer and scope accuracy.
- Recomputation avoided and recomputation required.

### 16.3 Capture and retrieval metrics

- Durable artifact precision and recall.
- Artifact-type accuracy.
- Relation precision and recall.
- Non-durable contamination.
- Retrieval precision, recall, and ranking quality.
- Useful context per retrieved token.
- Stale and temporally inapplicable retrieval rate.

### 16.4 Revision metrics

- Stale conclusion intrusion.
- Dependency invalidation precision and recall.
- Downstream repair accuracy.
- Unaffected-artifact preservation.
- Supersession correctness.
- Appropriate uncertainty retention.

### 16.5 Bitemporal metrics

- Current-state accuracy.
- Valid-time accuracy.
- Known-at-time accuracy.
- Historical belief reconstruction.
- Decision-time context reconstruction.
- Late-arrival handling.
- Future-effective-state handling.
- Snapshot isolation.
- Branch contamination and restoration.

### 16.6 Audit metrics

- Evidence-to-claim lineage F1.
- Claim-to-decision lineage F1.
- Source attribution accuracy.
- Temporal provenance completeness.
- Minimal support-set accuracy.
- Post hoc evidence leakage.
- Replay reconstruction success.
- Counterfactual rationale fidelity.

### 16.7 Cognitive policy metrics

- Appropriate and missed writes.
- Harmful, speculative, and redundant writes.
- Appropriate, missed, and unnecessary retrievals.
- Correct revision operation.
- Premature or unjustified consolidation.
- Correct primitive selection where primitives exist.

### 16.8 Efficiency metrics

- Total lifecycle tokens and cost.
- Memory-construction tokens and cost.
- Retrieval and read-context tokens.
- Model and embedding calls.
- Latency by lifecycle phase.
- Storage and index growth.
- Cost per successful task.
- Cost per correct recursive step.
- Cost per correct audit.
- Reuse savings relative to recomputation.

Missing provider measurements must remain missing, not zero.

## 17. Experimental design and statistics

### 17.1 Factorial design

The intended design crosses:

- Reasoning model.
- Memory substrate.
- Capture mode.
- Retrieval policy.
- Task family.
- Difficulty/depth tier.
- Repetition.

Use at least three materially different reasoning-model classes and multiple independent memory
systems. Pin model snapshots and providers where possible.

### 17.2 Statistical unit and dependence

The world/scenario is the primary unit. Sessions, checkpoints, and questions within a world are
repeated measures. Seeded renderings of the same causal structure must not be treated as wholly
independent evidence.

### 17.3 Analysis

- Paired condition differences within world, model, and repetition.
- Hierarchical bootstrap that resamples worlds before within-world observations.
- Mixed-effects or hierarchical models for substrate-by-model and substrate-by-depth interactions.
- Family and structural-template variance.
- Effect sizes and uncertainty intervals, not only significance tests.
- Preregistered primary endpoints and multiplicity handling.
- Failure, timeout, and missingness analysis by condition.
- Sensitivity analyses excluding ambiguous or infrastructure-affected cases.

Perform power analysis after a frozen pilot and before fixing publication sample sizes.

## 18. Validity and fairness controls

- Byte-identical public event streams across matched conditions.
- Hidden world, derivation, temporal, and scoring fields inaccessible to agents and substrates.
- Fresh namespace and verified reset per trial.
- Balanced condition order.
- Fixed prompts, tools, budgets, and model configuration within a comparison.
- Exact preservation of model requests, responses, retrievals, writes, revisions, and environment
  actions.
- Model and substrate version hashes.
- No evaluator tuning on publication outputs.
- Human audit conducted blind to condition and product identity.
- Explicit disclosure of benchmark-development changes prompted by pilot failures.
- Equal opportunity for non-graph systems to provide provenance through IDs, metadata, or receipts.
- No task-success reward for using benchmark ontology vocabulary.

## 19. Validation gates

Implementation and publication should advance only through explicit gates.

### Gate 0: Identity and scope approval

- Benchmark identity, non-goals, research questions, and paper claim approved.
- Literature comparison supports a distinct contribution.

### Gate 1: Formal specification freeze

- Artifact, relation, temporal, adapter, condition, and trace contracts frozen.
- Primary metrics and statistical unit defined.
- No product-specific fields in the canonical evaluator contract.

### Gate 2: Generator validity

- Hidden causal and temporal ledgers are internally consistent.
- Counterfactual and snapshot answers are mechanically derivable.
- Structural diversity tests prevent template-count inflation.

### Gate 3: Evaluator validity

- Gold answers score perfectly.
- Independent human annotations meet a preregistered agreement threshold.
- Paraphrase and alternative-valid-action tests pass.
- Incorrect, stale, temporally leaked, and post hoc rationales are rejected.

### Gate 4: Difficulty calibration

- Stateless baselines establish a meaningful floor.
- Full-information and oracle conditions establish interpretable ceilings.
- Flat or transcript baselines do not saturate all primary tasks.
- Retrieval `k` is small relative to corpus size on retrieval-sensitive tiers.
- Difficulty increases monotonically enough to support depth analysis.

### Gate 5: Adapter portability

- At least one flat, one vector/hybrid, and two independent external memory systems complete the
  same protocol.
- Unsupported capabilities are reported consistently.
- Reset, isolation, and accounting audits pass.

### Gate 6: Frozen pilot

- Pilot uses non-publication scenarios.
- Failure analysis confirms metrics localize errors.
- Power analysis and publication matrix are fixed.
- Any prompt or evaluator changes occur before publication freeze.

### Gate 7: Publication freeze

- Held-out scenarios, evaluators, prompts, conditions, models, analysis, and exclusion rules frozen.
- Protocol hashes and repository state recorded.

### Gate 8: Publication execution

- Runs complete without post hoc protocol changes.
- Infrastructure failures and retries remain append-only and auditable.
- Human audit and statistical analysis follow the frozen protocol.

## 20. Phased delivery plan

### Phase A: Research specification

Deliverables:

- Literature matrix and novelty statement.
- Formal definition of cognitive substrate evaluation.
- Research questions and candidate hypotheses.
- Artifact, relation, and bitemporal specifications.
- Outcome and instrumented-track contracts.

Exit: Gates 0 and 1 pass.

### Phase B: Generic harness foundation

Deliverables:

- Representation-neutral substrate adapter.
- Event-sourced scenario and world-state schema.
- Cognitive artifact and audit-receipt schema.
- Capture modes and condition contracts.
- Backward-compatible import or archival path for current MVP artifacts.

Exit: Existing MVP tests remain valid or are intentionally versioned; generic contract tests pass.

### Phase C: Controlled world and environment generators

Deliverables:

- Derivation-DAG generator.
- Bitemporal event generator.
- Revision/dependency propagation oracle.
- Deterministic executable environments.
- Counterfactual and snapshot oracle.
- Structural-diversity and leakage tests.

Exit: Gate 2 passes.

### Phase D: Evaluators and metrics

Deliverables:

- Execution, rationality, recursive, temporal, revision, audit, policy, and efficiency evaluators.
- Depth and repair curves.
- Hierarchical aggregation and uncertainty analysis.
- Evaluator adversarial test corpus.

Exit: Gate 3 passes.

### Phase E: Core task suites

Deliverables:

- Six controlled task families.
- Difficulty tiers.
- Multiple independent realization patterns.
- Human-authored realism pilot.
- Annotation and review guidelines.

Exit: Gate 4 passes.

### Phase F: Baselines and external adapters

Deliverables:

- Transcript, summary, BM25, vector, hybrid, and oracle baselines.
- At least three external memory-system adapters.
- Natural-mode and matched-budget configurations.
- Capability and cost-accounting manifests.

Exit: Gate 5 passes.

### Phase G: Pilot and protocol freeze

Deliverables:

- Multi-model pilot results.
- Human audit and evaluator agreement report.
- Failure taxonomy.
- Power analysis.
- Preregistered publication protocol.

Exit: Gates 6 and 7 pass.

### Phase H: Publication study

Deliverables:

- Frozen held-out benchmark execution.
- Complete raw traces and manifests.
- Primary, ablation, interaction, cost, and failure analyses.
- Reproducibility package.
- Paper and model/system cards for benchmark use.

Exit: Gate 8 passes and all primary claims are traceable to frozen evidence.

## 21. Migration from the current benchmark

Preserve useful current infrastructure:

- Public/evaluator data separation.
- Paired treatment execution.
- Backend provenance labels.
- Protocol locks and artifact hashes.
- Append-only retry evidence.
- Reset and contamination checks.
- Observable traces without hidden chain-of-thought.
- Token, latency, storage, and cost accounting.
- Deterministic CI providers and reference backends.

Version the current four task families as an MVP compatibility or integration suite. They should not
be counted as primary evidence for recursive cognition or long-horizon capacity. Reuse concepts such
as preference revision, project continuation, and failure learning inside deeper, executable,
bitemporal scenarios rather than simply expanding their lexical variants.

## 22. Paper framing

A provisional paper framing is:

> **From Memory Store to Cognitive Substrate: Treatment-Controlled Evaluation of Recursive,
> Temporal, and Auditable Agent Memory**

Expected paper contributions:

1. A formal model of persistent cognitive artifacts and bitemporal lineage for agent evaluation.
2. A controlled benchmark where derived cognition is reused, revised, audited, and acted upon.
3. A representation-neutral protocol separating capture, retrieval, policy, reasoning use, and
   action.
4. Metrics for recursive decay, dependency repair, temporal reconstruction, and decision audit.
5. A multi-model, multi-substrate empirical study with causal ablations and complete lifecycle cost.

The paper should remain valuable if the target structured system loses. Negative results and
architecture-specific failure modes are first-class evidence.

## 23. Decisions to review before execution

The following defaults are recommended but not yet approved:

1. Keep the CogMemBench name and use "Cognitive Substrate Evaluation" as the subtitle.
2. Use the six controlled families in Section 12 as the first-paper core.
3. Make snapshot/as-of queries core and mutable counterfactual branches an advanced track.
4. Require outcome-track compatibility from all systems; require audit export only for the
   instrumented track.
5. Use a hybrid controlled-generator plus human-authored realism methodology.
6. Treat the scenario/world, not the checkpoint, as the statistical unit.
7. Keep category profiles and depth curves primary; avoid a headline composite.
8. Require at least three independent external memory systems before making benchmark-wide claims.
9. Freeze prompts and evaluators only after a non-publication pilot and human validation.
10. Publish the benchmark independently of any claim that a particular product wins.

## 24. Authorization boundary

This document authorizes no implementation, generation, external-system integration, paid model
run, or publication submission. Execution should begin only after review resolves Section 23,
approves Gate 0, and records a separately scoped implementation tranche.
