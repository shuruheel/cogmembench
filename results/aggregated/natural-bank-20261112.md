# A bank of saved graphs: nine pressured easy-tier worlds — 2026-11-12

## Status

Pre-registration. Outcomes are added below after the runs.

## Purpose

Extraction is where the money goes (about one cent per session), and it is paid once per
world. With the graphs saved, a read-side change to MindGraph can be scored by reading the
saved graphs and replaying the tested agent, for cents, on nine worlds instead of one. The
same runs give the first four-arm table over more than one world per family.

## Design

- Worlds: seed 20261112, `--history-pressure tiered`, the three easy-tier variants (0, 3, 6)
  of each family: bitemporal belief revision (66 sessions each), recursive investigation (45),
  decision lineage (61). 516 sessions in all. Generated at overlay `3a059d0`.
- Arms: stateless, matched transcript, full transcript, automatic capture through
  `mindgraph-natural` (operating mode `natural`, silent observation turns). One repetition.
- Tested agent: `openai/gpt-5.4-mini` via OpenRouter (`strong-model`).
- MindGraph: the debug build of rs `9b33a92` used in the second pressured canary (binary
  sha256 `27d5ffde0629673b…`), one throwaway loopback server and database per world,
  extraction models as before.
- Order: one world of each family first; the other six only if those three are valid and the
  full transcript answers them. Decision lineage has never been run with a model.
- Runs: `bank-20261112-<world id>`.

## Predictions, registered before the runs

| # | Prediction |
|---|---|
| 1 | The full transcript's stated accuracy is at least 0.8 on every world |
| 2 | The matched transcript's is below 0.4 on every world |
| 3 | MindGraph's mean over the nine worlds is above the matched transcript's mean and below the full transcript's |
| 4 | MindGraph answers both 1,200-token checkpoints (derive and repair) correctly in at least two of the three recursive worlds |

No prediction for decision lineage: it has not been run before.

## Cost

Estimate: about $5.20 (516 sessions at about one cent, nine preflight sentinels, about $0.30
of agent calls). Quoted to the owner as about $5.50. Cap $6.50, enforced by a per-world
extraction limit (3.2M tokens for a bitemporal world, 2.3M recursive, 3.0M decision lineage).

## First wave: one world per family

All twelve trials were valid. Stated answer accuracy, single trials, scored with the `basis`
rule added the same day (a `basis` counts only when the conclusion it describes is right):

| World | Stateless | Matched transcript | Full transcript | MindGraph |
|---|---:|---:|---:|---:|
| bitemporal-20261112-00 | 0.08 | 0.17 | 1.00 | 0.92 |
| recursive-20261112-00 | 0.00 | 0.00 | 0.79 | 0.15 |
| decision-lineage-20261112-00 | 0.00 | 0.00 | 0.80 | 0.00 |

Against the predictions so far (three of nine worlds):

- **1 (full transcript at least 0.8 everywhere): missed on the recursive world, 0.79.** Its
  answers are right; "Rotate/renew certificate edge-3299 on gateway-fce076…" is not credited
  against "rotate gateway certificate edge-3299", and the `basis` at that checkpoint goes with
  it. Before the `basis` fix the same answers scored 0.85.
- **2 (matched transcript below 0.4 everywhere): holds** (0.17, 0.00, 0.00).
- **3 and 4** need the other six worlds.

What MindGraph answered:

- **Bitemporal:** current value, historical value and repair, one field missed.
- **Recursive:** derive gave the right remediation with service and cause "unknown". Repair
  gave the right remediation, the component `consumer-25` as the service (gold:
  `worker-fce076`) and "queue consumer deadlock" as the cause (gold adds "in consumer-25").
  The first reuse returned the stored conclusion; the second answered "unknown".
- **Decision lineage:** the audit named the evidence and the constraint and answered
  "unknown" for decision, action and outcome. The full transcript answered all of them. This
  family had not been run with a model before.

The second wave was not started. Free disk fell from 8.1 GB to 3.6 GB during the first wave
while the run's own files came to 65 MB: the machine's swap grew to 15 GB with three servers
and three runners in parallel. The remaining six worlds will run one at a time once free disk
is back above the 8 GB floor.

Cost so far: extraction 6,552,438 tokens over 172 sessions, about $1.65; three preflight
sentinels, about $0.03; tested agent $0.034. About $1.72 of the $6.50 cap. The three graphs
are kept (`bank/db-<world id>` in the session scratchpad).
