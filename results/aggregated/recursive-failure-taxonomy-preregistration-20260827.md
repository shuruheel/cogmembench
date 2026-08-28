# Recursive residual-failure freeze and ablation preregistration

Date: 2026-08-27

Status: development diagnostic complete; publication claim not authorized

## Outcome

The residual recursive failure is primarily a capture and lifecycle problem, not a token-budget
problem. Across five fresh easy/medium/hard worlds, every reference, mapped MindGraph, and native
MindGraph row was valid and within the 100-token reuse ceiling. The mechanical oracle scored 5/5
on full recursive task success on all three backends.

Ordinary capture did not create the benchmark's required first-class conclusion lifecycle:

- `agent-directed-active` stored raw evidence but not the correct derive or repair response as a
  Conclusion. Initial and repaired retrieval were therefore blocked by capture in 5/5 worlds on
  every backend.
- `automatic-passive` stored both correct responses as generic observations. Reference and mapped
  lexical retrieval omitted the initial semantic answer in 5/5 worlds. Native BM25 recovered the
  initial semantic answer in 5/5, raising initial verified reuse to 5/5, but none of the three
  backends retrieved a revised first-class conclusion at repaired reuse.
- The deterministic provider returned valid required-key JSON at all model-facing checkpoints.
  Schema adherence therefore remains a clean-canary hypothesis, not an observed fresh-world
  failure. Earlier paid pilot rows that motivated it remain diagnostic and include budget-invalid
  recursive cells.

Task-success means were 1.000 for every oracle cell; 0.333 for every active cell; 0.000 for
reference/mapped automatic; and 0.333 for native automatic. These are deterministic mechanism
checks, not language-model or product efficacy estimates.

## Frozen taxonomy

`recursive-residual-v1` adds trace-derived detail beneath the existing multi-label failure report:

| Stage | Frozen distinctions |
| --- | --- |
| Capture | Initial/revised conclusion missing versus present only as an untyped artifact |
| Retrieval | Candidate present but not selected versus retrieval blocked by missing capture |
| Interpretation | Relevant context present but used incorrectly versus a correct answer without verified context |
| Repair | Incorrect revision answer, revised candidate omitted, capture-blocked repair, or stale intrusion |
| Schema adherence | Invalid JSON object versus missing checkpoint-required keys |

The mechanical oracle is excluded from this residual classifier because its raw trace shape differs
from model-facing outcome rows. The original primary taxonomy remains intact for compatibility.

## Preregistered micro-ablations

The machine-readable freeze is
[`configs/preregistrations/recursive-residual-v1-20260827.json`](../../configs/preregistrations/recursive-residual-v1-20260827.json).
It fixes four single-change paired tests before implementation:

1. Promote the parseable derive response to one typed Conclusion without hidden-truth access.
2. Compare a second current typed conclusion with revision-aware `revise` plus `Supersedes`.
3. Compare candidate windows 8 versus 32 while keeping the exact 100-token ceiling fixed.
4. Compare `canonical-v1` with one frozen JSON self-check sentence in a strong-model canary.

The first three are credential-free mechanism tests. The fourth is capped at $1.00 aggregate and
remains canary evidence because the configured router model is provider-pinned but not
snapshot-pinned. Every ablation has an exact stop/go rule; nondiscriminative cells stop rather than
triggering a broader sweep.

The evaluation worlds will be generated only after implementation from seed `20260828`, one world
per difficulty tier, and all frozen cells must execute before any result is interpreted. The five
worlds inspected here are excluded from ablation and canary scoring.

## Evidence and boundaries

- Fresh suite:
  [`scenarios/diagnostic/recursive-development-20260827.jsonl`](../../scenarios/diagnostic/recursive-development-20260827.jsonl),
  SHA-256 `dc433c18bb06a1925a192570c32d521ba33a89e3415ed4e85890245d2ccc7d4a`.
- Schema/oracle validation passed for 5/5 scenarios; counterfactual validation passed for all ten
  initial/corrected worlds. Recursive-family generator thresholds passed. The suite-level generator
  gate correctly remains false because this targeted artifact omits the other two core families.
- Public-hash and causal-world-ID overlap with observed seed-42 smoke and lite suites was zero.
- Run IDs: `recursive-taxonomy-reference-20260827`,
  `recursive-taxonomy-mindgraph-mapped-20260827`, and
  `recursive-taxonomy-mindgraph-native-20260827`.
- Failure reports: `results/aggregated/<run-id>-failures.json`.
- Native execution used an isolated debug server from dirty, unreleased MindGraph/Mnestic working
  trees. The server was stopped and its temporary database was moved to Trash. This is neither
  release nor latency evidence.
- No paid provider call was made.

The next executable P0 is the frozen C1 typed-conclusion capture cell, followed by C2 revision-aware
supersession only if C1 passes. The retrieval-window cell runs only after typed targets exist; the
paid schema canary runs last.
