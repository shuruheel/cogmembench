# CogMemBench document map

Updated: 2026-08-31

Use this page to distinguish current controls from historical design records. Evidence artifacts,
not roadmap prose, establish whether a run or gate exists.

## Start here

1. [Implementation status](COGNITIVE_SUBSTRATE_IMPLEMENTATION_STATUS.md) — current code and
   evidence, with claim boundaries.
2. [Execution backlog](BACKLOG.md) — ordered next work, gates, and blockers.
3. [Cognitive-v2 protocol](COGNITIVE_V2_PROTOCOL.md) — normative experimental contract.
4. [Methodology](METHODOLOGY.md) and [metrics](METRICS.md) — evaluation and analysis semantics.
5. [Running guide](RUNNING.md) and [reproducibility package](REPRODUCIBILITY_V2.md) — commands and
   required artifacts.
6. [Limitations](LIMITATIONS.md) and [iteration log](ITERATION_LOG.md) — known threats and
   output-informed changes.

The latest real-model development evidence is the
[2026-08-27 calibration pilot](../results/aggregated/representative-model-calibration-pilot-20260827.md).
Its recursive cells are not matched-budget evidence because a tokenizer mismatch allowed every
persistent automatic cell to exceed the declared 100-token checkpoint ceiling. The defect was
subsequently repaired and passed a fresh 9-trial, 24-checkpoint credential-free
[budget-invariant validation](../results/aggregated/retrieval-budget-invariant-validation-20260827.md)
with zero overruns. This does not retroactively validate the pilot rows.

The latest recursive mechanism evidence is the
[2026-08-28 frozen-sequence report](../results/aggregated/recursive-frozen-sequence-20260828.md).
C1 helped only the mapped adapter and stopped the dependent C2/R1 branch; S1 stopped because its
canonical control was already 12/12 schema-valid. These are three-world development stop/go
results, not efficacy evidence.

The superseding [C1b selection report](../results/aggregated/recursive-selection-v2-20260829.md)
records a cross-backend candidate-to-context mechanism pass on a fresh seed. The subsequent
[C2c supersession report](../results/aggregated/recursive-revision-v4-20260831.md) closes the
recursive P0 chain: all lifecycle and accuracy audits passed, but the control matched the
intervention downstream, so the registered difference gate stopped and R1 candidate-depth testing
was not run. The next P0 is repeated provider-native snapshot calibration with an aggregate
campaign budget guard.

## Normative and live documents

| Document | Role |
| --- | --- |
| [COGNITIVE_V2_PROTOCOL.md](COGNITIVE_V2_PROTOCOL.md) | Required cells, controls, primary endpoints, analysis, and publication discipline |
| [METHODOLOGY.md](METHODOLOGY.md) | Primary cognitive-v2 methodology and interpretation boundary |
| [METRICS.md](METRICS.md) | Outcome, substrate, policy, efficiency, and compatibility metrics |
| [FAIRNESS.md](FAIRNESS.md) | Treatment isolation, reset, leakage, and invalid-trial rules |
| [EXTERNAL_ADAPTER_KIT.md](EXTERNAL_ADAPTER_KIT.md) | Evidence modes and external-system mappings |
| [EXTERNAL_REVIEW_PROTOCOL.md](EXTERNAL_REVIEW_PROTOCOL.md) | Independent and vendor review process |
| [COGNITIVE_SUBSTRATE_LITERATURE_MATRIX.md](COGNITIVE_SUBSTRATE_LITERATURE_MATRIX.md) | Verified novelty boundary; must be refreshed before Gate 7 |
| [FINE_TUNING_DATA.md](FINE_TUNING_DATA.md) | Observable trajectory-export boundary; not a current training-data claim |

## Status and execution

| Document | Role |
| --- | --- |
| [COGNITIVE_SUBSTRATE_IMPLEMENTATION_STATUS.md](COGNITIVE_SUBSTRATE_IMPLEMENTATION_STATUS.md) | Human-readable evidence ledger |
| [BACKLOG.md](BACKLOG.md) | Current priorities and exit evidence |
| [COGNITIVE_SUBSTRATE_COMPLETION_LEDGER.md](COGNITIVE_SUBSTRATE_COMPLETION_LEDGER.md) | Phase/gate mapping paired with `configs/cognitive_v2_completion.json` |
| [RUNNING.md](RUNNING.md) | Operational commands |
| [REPRODUCIBILITY_V2.md](REPRODUCIBILITY_V2.md) | Validation, freeze, and publication bundle |
| [LIMITATIONS.md](LIMITATIONS.md) | Current validity and evidence limitations |
| [ITERATION_LOG.md](ITERATION_LOG.md) | Append-only disclosure log; never rewrite prior entries |

## Historical and compatibility records

- [COGNITIVE_SUBSTRATE_UPGRADE_PLAN.md](COGNITIVE_SUBSTRATE_UPGRADE_PLAN.md) is the detailed design
  and gate rationale. Its implementation-era language is historical; use the status and backlog
  for current state.
- `COGNITIVE_SUBSTRATE_TRANCHE_1.md` through `COGNITIVE_SUBSTRATE_TRANCHE_9.md` are immutable
  delivery snapshots. Test counts and deferrals describe their dates, not today.
- [IMPLEMENTATION_PLAN.md](IMPLEMENTATION_PLAN.md) records the completed schema-v1 plan.
- [METHODOLOGY_V1_COMPATIBILITY.md](METHODOLOGY_V1_COMPATIBILITY.md) and [TASKS.md](TASKS.md)
  preserve compatibility-family behavior and current core-family definitions.
- [ADR-001-BENCHMARK-ARCHITECTURE.md](ADR-001-BENCHMARK-ARCHITECTURE.md) records the accepted
  standalone-harness architecture.

`DATA_LICENSE.md` governs generated scenarios and datasets; `LICENSE` governs code and
configuration.
