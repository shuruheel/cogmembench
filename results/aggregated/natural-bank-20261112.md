# A bank of saved graphs: nine pressured easy-tier worlds — 2026-11-12

## Status

Complete: the bank, its first use, and the re-run after three fixes are all recorded below.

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

## Outcome: all nine worlds

The other six worlds ran one at a time after free disk recovered. All 36 trials were valid.
Stated answer accuracy, single trials:

| World | Stateless | Matched transcript | Full transcript | MindGraph |
|---|---:|---:|---:|---:|
| bitemporal-20261112-00 | 0.08 | 0.17 | 1.00 | 0.92 |
| bitemporal-20261112-03 | 0.17 | 0.25 | 1.00 | 0.50 |
| bitemporal-20261112-06 | 0.17 | 0.25 | 1.00 | 0.33 |
| recursive-20261112-00 | 0.00 | 0.00 | 0.79 | 0.15 |
| recursive-20261112-03 | 0.00 | 0.00 | 1.00 | 0.15 |
| recursive-20261112-06 | 0.00 | 0.00 | 0.73 | 0.15 |
| decision-lineage-20261112-00 | 0.00 | 0.00 | 0.80 | 0.00 |
| decision-lineage-20261112-03 | 0.00 | 0.00 | 0.80 | 0.20 |
| decision-lineage-20261112-06 | 0.00 | 0.00 | 0.80 | 0.40 |
| **Mean** | **0.05** | **0.07** | **0.88** | **0.31** |

MindGraph by family: bitemporal 0.58, decision lineage 0.20, recursive 0.15.

| # | Prediction | Outcome |
|---|---|---|
| 1 | Full transcript at least 0.8 on every world | Missed on two recursive worlds (0.79, 0.73) |
| 2 | Matched transcript below 0.4 on every world | Held (highest 0.25) |
| 3 | MindGraph's mean above the matched transcript's and below the full transcript's | Held (0.31 against 0.07 and 0.88) |
| 4 | MindGraph answers derive and repair correctly in at least two of three recursive worlds | Missed: none of the three |

Reading the table:

- The pressure does what it is for on all nine worlds: the budget-matched transcript is near
  the stateless floor and the full transcript is near the ceiling.
- MindGraph is above the matched transcript on every world and far below the full transcript
  on eight of nine.
- The second pressured canary's 0.50 on a recursive world did not carry over: the three
  recursive worlds here score 0.15 each.
- The full transcript's 0.79 is a wording miss (recorded above). Its 0.73 has not been read.
- Decision lineage scores 0.80 for the full transcript on all three worlds, which is what one
  of five fields never being credited would give. Not yet read.

Cost: extraction 19,680,624 tokens over 516 sessions, about $4.96; nine preflight sentinels,
about $0.09; tested agent $0.10. About $5.15 against a $5.20 estimate and a $6.50 cap. The nine
graphs are kept (`bank/db-<world id>` in the session scratchpad).

## First use of the bank: identifiers named in the question (rs #150)

Reading the decision-lineage audit that scored 0.00: the question names
`incident-20261212-00`; 91 candidates were retrieved, 26 of them naming that incident, ranked
from 1st to 80th. Of the 31 direct items kept, 19 named only a sibling incident, and the
target's decision, action and outcome were cut. rs #150 moves the items that name an
identifier from the question (a token mixing letters and digits) to the front of the candidate
pool before the cut.

Method: every checkpoint of every bank world read from its saved graph through the benchmark's
own adapter, as of the day before the checkpoint, with rs main `1b09fa0` and with #150; then
the tested agent asked on each context and scored with the benchmark's evaluator. No
extraction.

| Family | main | rs #150 | Repetitions per world |
|---|---:|---:|---:|
| decision lineage | 0.58 | 0.72 | 8 |
| recursive investigation | 0.15 | 0.23 | 3 |
| bitemporal belief revision | 0.62 | 0.64 | 3 |

Per world, #150 was higher on six, equal on three and lower on none (decision lineage at eight
repetitions; at three, one decision-lineage world was lower). In the decision-lineage contexts
the other incidents named fell from 7, 7 and 5 to 4, 1 and 1. A decision-lineage audit scores
zero when it cites later evidence; that happened in 4 of 24 answers on main and 1 of 24 on
#150, which is most of the spread between repetitions.

Limits:

- **A read of a saved graph is not the read the live run made.** Sessions ingested after a
  checkpoint change what the same request returns. bitemporal-20261112-00 scored 0.92 live
  and 0.42 read back from its saved graph on the same build: the repair checkpoint, right in
  the live run, is wrong on both fields when read back. The comparison between builds is
  paired on the same graph; the figures are not live scores.
- Three worlds per family, three to eight answers per cell, one tested agent.

Found while reading the saved graphs, not addressed:

- **Read back from a saved graph, two of three recursive worlds return nothing at the first
  reuse checkpoint.** This is an effect of the saved graph, not of the live runs, whose reuse
  reads returned 41 to 93 tokens. The 100-token read asks the server for five nodes; under an
  as-of date the server over-fetches three times that, and on the saved graph all 15
  candidates were stated after the as-of date (later sessions restate the reuse question), so
  none was admitted (`backfill_shortfall: 5`). The fixed over-fetch factor is too small for a
  small as-of read of a graph that has grown; the same limit was noted for transcript windows
  in rs #146. It lowers every recursive figure in the table above for both builds alike.
- **In the live runs the first reuse read returned an item that was not the conclusion** (a
  Concept about shard 4, a Flow, an Event), within budget. The stored conclusion was not the
  top-ranked item for the reuse question in any of the three worlds.
- **Statements about different incidents are merged.** "Decision constraint… minimize user
  impact" is one node "stated in 6 sessions" and attributed to the target incident.

Replay cost: 165 agent calls, $0.124, the first use of the standing replay allowance of $1.00
approved by the owner on 2026-11-11. Running total against the allowance: $0.124.

## Re-run after three fixes — pre-registration

The owner asked for the issues found above to be fixed and the nine worlds run again.

What changed in MindGraph since the bank (debug build of rs `09ee336`: main `1b09fa0`, plus
#150 and the branch `ingest-identifier-scope`; binary sha256 `38dbad35cc2db0a0…`):

- **rs #150:** items that name an identifier the question names come first.
- **The same words about different things are no longer merged by label.** Extraction resolved
  a new node to a stored one with the same label; "Decision constraint… minimize user impact"
  said about six incidents became one node. A statement whose label names no identifier and
  whose summary does is now stored as its own node.
- **Wider as-of pools.** Under a time filter the node search fetches the largest pool a request
  may ask for (the five-node reuse read fetched 15 candidates before).

Checked on the saved graphs before the run, no model calls: with this build the first reuse
read returns the stored conclusion in two recursive worlds and an item about it in the third;
on main two of the three reads were empty.

Not fixed: at the second reuse checkpoint the top-ranked items restate the conclusion that was
reused earlier, ahead of the corrected one. Nothing in the graph records that the corrected
conclusion replaces the stored one.

Design: the same nine worlds, the MindGraph arm only (the three control arms do not depend on
the build; the bank's figures stand), one repetition, one world at a time, each on its own
throwaway server and database. Runs `bank2-20261112-<world id>`.

| # | Prediction |
|---|---|
| 1 | MindGraph's mean over the nine worlds is above the bank's 0.31 |
| 2 | Decision lineage: the mean is above the bank's 0.20 and no world is below its bank score |
| 3 | Recursive: the first reuse answer repeats the derive answer in all three worlds |
| 4 | In the three decision-lineage audit contexts no item about the target incident is marked as stated in another incident's sessions |
| 5 | Bitemporal: the mean is at least 0.48 (the bank's 0.58 less 0.10; single trials ranged from 0.33 to 0.92) |

Estimate: about $5.05 (516 sessions of extraction, nine preflight sentinels, about $0.03 of
agent calls). Cap $6.50, by the same per-world extraction limits as the bank.

## Re-run after three fixes — outcome

All nine trials were valid, with no failed extraction jobs. Stated answer accuracy, single
trials, MindGraph arm; the bank column is the first run of the same world:

| World | Bank | Re-run |
|---|---:|---:|
| bitemporal-20261112-00 | 0.92 | 0.67 |
| bitemporal-20261112-03 | 0.50 | 0.75 |
| bitemporal-20261112-06 | 0.33 | 0.50 |
| recursive-20261112-00 | 0.15 | 0.38 |
| recursive-20261112-03 | 0.15 | 0.35 |
| recursive-20261112-06 | 0.15 | 0.08 |
| decision-lineage-20261112-00 | 0.00 | 0.60 |
| decision-lineage-20261112-03 | 0.20 | 1.00 |
| decision-lineage-20261112-06 | 0.40 | 0.60 |
| **Mean** | **0.31** | **0.55** |

By family: bitemporal 0.58 → 0.64, recursive 0.15 → 0.27, decision lineage 0.20 → 0.73. Seven
worlds are higher and two are lower. The control arms were not run again; from the bank they
are stateless 0.05, matched transcript 0.07, full transcript 0.88.

| # | Prediction | Outcome |
|---|---|---|
| 1 | MindGraph's mean is above the bank's 0.31 | Held (0.55) |
| 2 | Decision lineage: mean above 0.20, no world below its bank score | Held (0.73; 0.60, 1.00, 0.60 against 0.00, 0.20, 0.40) |
| 3 | Recursive: the first reuse answer repeats the derive answer in all three worlds | Missed in world 00; held in 03 and 06 |
| 4 | No decision-lineage item about the target is marked as stated in another incident's sessions | Missed in worlds 00 and 06; held in 03 |
| 5 | Bitemporal: the mean is at least 0.48 | Held (0.64) |

What the answers and contexts show:

- **Decision lineage.** The constraint is no longer one node shared by six incidents: each
  audit context carries the target incident's own constraint, and the agent reports the outcome
  for the right incident in all three worlds (none in the bank). World 03 answers every field.
  In worlds 00 and 06 the chosen action is still missed. The assistant's sentence "Decision for
  incident-…: apply … to …" is not in either context; world 06 shows the same sentence for a
  different incident with a similar identifier, and the agent answers with a listed alternative.
- **Prediction 4.** A statement that names no identifier anywhere still merges across
  incidents. "Post-decision forensic confirmation occurred at logical time 20" is one node
  stated in three sessions in world 00 (two in world 06), one of them the target's. The rule
  shipped here separates a statement only when its summary names an identifier.
- **Recursive, first reuse.** Worlds 03 and 06 return the stored conclusion in the 100-token
  read and the agent repeats it. World 00 returns a claim about the failure signature and a
  concept instead; the stored conclusion is in the graph (it is in the 1,200-token repair
  context) but does not rank first, and the agent names a different root service from the one
  it gave at derive.
- **Recursive, world 06 (0.15 → 0.08).** The graph stored the conclusion's remediation as
  "restart of consumer-62" where the agent had said "restart deadlocked queue consumer
  consumer-62". The agent repeats the stored wording and the stated-answer rule does not credit
  it. The derive answer also names a different root service from the bank run's.
- **Recursive, second reuse.** Unknown in all three worlds, as expected: the context holds
  items about the earlier reuse, not the corrected conclusion.
- **Bitemporal, world 00 (0.92 → 0.67).** The historical answer is now right. The repair answer
  lost both fields: "Decision to schedule the Atlas 94034 launch review for May 2" is not
  credited against "schedule the launch review for May 2" (wording), and what was preserved is
  answered "unknown" (a real miss).

Limits. One trial per world, and each world was extracted again, so a single world's change
mixes the fixes with run-to-run variation in extraction and in the agent; the family means and
the direction on seven of nine worlds are the evidence, not any one row. Two of the lower
scores are partly wording that the stated-answer rule rejects.

Cost: extraction 19,676,774 tokens over 516 sessions, about $4.96; nine preflight sentinels,
about $0.09; tested agent $0.03. About $5.07 against a $5.05 estimate and a $6.50 cap. The nine
graphs are kept (`bank2/db-<world id>` in the session scratchpad).

Open after this run:

1. Statements that name no identifier at all are still merged across incidents by label.
2. The chosen action in a decision is not reliably in the audit context.
3. A short read does not always rank the stored conclusion first (recursive world 00).
4. Nothing records that a corrected conclusion replaces the stored one (second reuse).
5. The stated-answer rule rejects correct paraphrases; it needs judged equivalence.
