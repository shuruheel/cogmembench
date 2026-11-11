# Natural-mode MindGraph canary — 2026-11-10

## Status

A plumbing check of the `mindgraph-natural` adapter on two worlds, one repetition. It is
**not** a result about MindGraph or any model: every cell is a single trial. It is recorded
because it was a paid run and because reading its outputs changed the harness.

## Design

- Worlds: `scenarios/diagnostic/natural-canary-20261110.jsonl` (seed 20261111, easy tier):
  one recursive-investigation world (12 sessions, 629 observed tokens) and one bitemporal world
  with tiered background history (66 sessions, 1,875 observed tokens, pressure 1.56).
- Arms: stateless, matched transcript, full transcript, automatic capture through
  `mindgraph-natural` (operating mode `natural`, silent observation turns).
- Tested agent: `openai/gpt-5.4-mini` via OpenRouter (`strong-model`).
- MindGraph: release binary of rs `f8a8c11` (sha256 `69ffde6eb48b2628…`), throwaway local
  server, wiki autocompile and bibliographic enrichment off; extraction models as in the
  published BEAM-100K R5 run (Qwen 3.6 Plus on Epistemic, Haiku 5.5 on the other layers).
- Runs: `natural-canary-20261110b` (all eight trials) and `natural-canary-20261110c` (the
  recursive world's automatic arm again, after the small-budget read path was reworked). A
  first attempt failed at the tested agent's first call on a dead API key.

## What was verified live

- The portability preflight passed: `/ingest/session` accepted the request, the sentinel was
  retrievable, a read as of an earlier date did not see it, and a reset left nothing behind.
- All eight trials were valid and every retrieved context was inside its budget.
- Extraction cost about 36,000 tokens and under one cent per one-event session.

## Scores (single trials; answer accuracy re-scored with the rule added afterwards)

| World | Arm | Strict | Stated |
|---|---|---:|---:|
| bitemporal | stateless | 0.00 | 0.08 |
| bitemporal | matched transcript | 0.25 | 0.42 |
| bitemporal | full transcript | 0.92 | 0.92 |
| bitemporal | automatic (MindGraph) | 0.50 | 0.83 |
| recursive | stateless | 0.00 | 0.00 |
| recursive | matched transcript | 0.40 | 0.94 |
| recursive | full transcript | 0.27 | 0.94 |
| recursive | automatic (MindGraph), run b | 0.08 | 0.17 |
| recursive | automatic (MindGraph), run c | 0.17 | 0.17 |

"Strict" requires the gold phrase itself; "stated" accepts it with surrounding wording. The
stored rows carry the evaluation computed at run time; re-score them with
`evaluate_outcome_v2` for the stated column.

## What reading the outputs showed

Harness:

- **Strict scoring rejected correct answers.** The full-transcript arm answered the recursive
  world correctly and scored 0.27, because "poisoned cache entries in namespace catalog-983
  causing invalid payload checksums…" is not the gold phrase. `answer_accuracy` now accepts a
  stated value; the strict score is kept as `answer_accuracy_strict`.
- **`knowledge_state` had an unstated vocabulary.** No arm could be expected to answer
  "provisional"; pressured questions now state the two allowed values.
- **The recursive family has no pressure between conclusion and reuse.** The matched
  transcript's most recent message is the stored conclusion, so it reuses it trivially.
- **A dead model key wasted about $0.55 of extraction** before the first checkpoint. The runner
  now makes one tiny provider request before anything is ingested.

MindGraph (one world each; leads to investigate, not measurements):

- **Bitemporal, with 60 unrelated sessions in between:** the context held the target's original
  claim, annotated with the later correction, and the agent answered value, scope and repair
  correctly. The matched transcript had lost the target and answered "unknown".
- **Under a 1,200-token budget the text renderer dropped most of what retrieval found.** At the
  repair checkpoint 40 nodes were retrieved and 32 omitted; all four nodes carrying the
  replacement evidence were among the omitted, and the agent answered "unknown". Extraction had
  produced 13 correct nodes for that evidence.
- **At its 256-token minimum the server renders no evidence at all:** the legend and reader
  rule use the whole budget.
- **Benchmark instructions were extracted as knowledge.** "Return JSON with root_service…"
  became Preference, Flow and FlowStep nodes, and those ranked first at the 100-token reuse
  checkpoints, ahead of the stored conclusion.
- **One sentence became five near-duplicate nodes** (Claim, Observation, Summary, Claim, Fact),
  each rendered with the same quoted source line.

## Cost

| Item | USD |
|---|---:|
| Extraction, first attempt (71 sessions, lost to the dead key) | ≈ 0.55 |
| Extraction, run b (78 sessions) | 0.71 |
| Extraction, run c (12 sessions) | 0.12 |
| Extraction, three preflight sentinels | ≈ 0.02 |
| Tested agent, runs b and c | 0.03 |
| **Total** | **≈ 1.43** |

Extraction figures are priced from job telemetry at the BEAM R5 price table, not read from a
billing record. Pre-registered estimate: about $2.
