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
- **Recursive, second reuse.** Unknown in all three worlds. The 100-token context holds items
  about the earlier reuse, not the corrected conclusion. (Corrected 2026-11-12, see "Reading
  the misses": in world 00 the graph does record that the corrected conclusion replaced the
  stored one; in worlds 03 and 06 the repair answer itself was incomplete.)
- **Bitemporal, world 00 (0.92 → 0.67).** One field changed: what was preserved is answered
  "unknown", where the bank run answered "Europe remains unscheduled". A real miss.
  (Corrected 2026-11-12: this bullet first blamed the wording of the other repair field,
  which the stated-answer rule does credit.)

Limits. One trial per world, and each world was extracted again, so a single world's change
mixes the fixes with run-to-run variation in extraction and in the agent; the family means and
the direction on seven of nine worlds are the evidence, not any one row. Two of the lower
scores is partly wording that the stated-answer rule rejects (recursive world 06).

Cost: extraction 19,676,774 tokens over 516 sessions, about $4.96; nine preflight sentinels,
about $0.09; tested agent $0.03. About $5.07 against a $5.05 estimate and a $6.50 cap. The nine
graphs are kept (`bank2/db-<world id>` in the session scratchpad).

Open after this run:

1. Statements that name no identifier at all are still merged across incidents by label.
2. The chosen action in a decision is not reliably in the audit context.
3. A short read does not always rank the stored conclusion first (recursive world 00).
4. The second reuse does not return the corrected conclusion (restated 2026-11-12; the
   first wording, "nothing records that a corrected conclusion replaces the stored one", was
   wrong for world 00).
5. The stated-answer rule rejects correct paraphrases; it needs judged equivalence.

## Reading the misses (2026-11-12)

Work on the five open items, on the saved graphs of the re-run (`bank2/db-<world id>`). No
extraction was run.

### Two statements above were wrong

- "Nothing in the graph records that the corrected conclusion replaces the stored one." In
  recursive world 00 it is recorded: the stored root-cause claim renders as `[superseded
  2030-03-31 → Root cause is queue consumer deadlock on consumer-25]` and two corrected
  claims are marked `[current]`. For the second-reuse question they rank 9th and 21st; the
  100-token read holds two items, both restating the first reuse. In worlds 03 and 06 no
  supersession is recorded, and the corrected conclusion that was stored is the agent's own
  repair answer, which was incomplete (03: root cause only) or "unknown" (06).
- "Bitemporal world 00 lost a repair field to wording." It did not; see the corrected bullet.

### Scoring

- **The decision field.** The decision-lineage rule required the target service inside
  `decision`. The question asks for it under `action`. The full transcript answered "rotate
  gateway certificate edge-7040" and was refused on all three worlds, which is the constant
  0.80 noted earlier. An answer that names the chosen remediation and none of the rejected
  alternatives now states the decision. Rescored, every arm:

  | Arm | Before | After |
  |---|---:|---:|
  | Stateless | 0.05 | 0.05 |
  | Matched transcript | 0.07 | 0.07 |
  | Full transcript | 0.88 | 0.95 |
  | MindGraph, bank | 0.31 | 0.31 |
  | MindGraph, re-run | 0.55 | 0.55 |

- **Paraphrases.** The full transcript's remaining misses (recursive 00 at 0.79, recursive
  06 at 0.73) are all correct paraphrases: "Rotate/renew certificate edge-3299 on
  gateway-fce076 …" against "rotate gateway certificate edge-3299"; "Deadlocked queue
  consumer consumer-62 …" against "queue consumer deadlock in consumer-62". A judged scorer
  is added (`evaluators/judged.py`): `answer_accuracy` stays deterministic and
  `answer_accuracy_judged` is reported beside it. The judge is asked only when the rule
  rejects an answer for its wording; abstention, negation, alternatives, a stated rival and
  pasted context are still rejected without it. Twenty hand-labelled pairs
  (`tests/fixtures/judge_pairs.jsonl`, labelled by the assistant, 11 taken from these runs)
  validate a judge before its numbers are used. Not run yet: it needs paid calls.

### What the saved graphs show

- **The chosen action (decision lineage).** The graph holds it; the rendering dropped it. In
  world 00 the items "Decision: rotate gateway certificate edge-7040 …" rank 16th and 22nd of
  the 24 items naming the incident, and 28 of 40 items were omitted. Three things spent the
  budget: a participant node listing 41 session dates (about 250 of 1,200 tokens); the rule
  that covers each source sentence once, which put first items about other incidents ahead of
  second items about this one; and three of five transcript windows about other incidents.
- **Repair (recursive 03 and 06).** In world 06 the item carrying the corrected remediation
  reads "The remediation catalog maps the corrected failure signature to promoting a healthy
  search replica for shard 9". It does not name the incident and ranks 67th of 96. The
  correction's transcript window ranked third and was cut for budget.
- **First reuse (recursive 00).** The stored conclusion ranks 4th to 6th; the 100-token read
  holds two items. No general ranking rule was found that would move it; left open.
- **Statements that name nothing.** Same cause as the repair miss: the extractor writes a
  statement without the thing it is about when an earlier sentence named it.

### First fix, read side (rs branch `context-identifier-budget`, `fe36997`)

For a question that names an identifier: transcript windows that name it come first; in the
tight pass, items naming it are admitted before first items about other things; and a list
of more than eight session dates shows its first four and last three.

Both builds read every checkpoint of the nine saved graphs, and the tested agent answered
each three times (108 calls, $0.078).

| | main | this branch |
|---|---:|---:|
| Decision lineage: decision sentence in the context | 1 of 3 worlds | 3 of 3 |
| Decision lineage: transcript windows about the incident asked | 4 of 13 | 15 of 15 |
| Decision lineage: answers naming the chosen remediation | 3 of 9 | 9 of 9 |
| Decision lineage, stated accuracy (n=9) | 0.53 | 0.69 |
| Recursive (n=9) | 0.17 | 0.19 |
| Bitemporal (n=9) | 0.76 | 0.65 |
| All (n=27) | 0.49 | 0.51 |

- Decision-lineage world 06 scores lower (0.60 → 0.47) although every answer now names the
  chosen remediation: the answers give the action without its service, and two reword the
  evidence ("reported … rising … was zero"), which the deterministic rule rejects.
- Bitemporal world 03 is a real loss (0.75 → 0.50, three of three). The new ordering admits
  a pair the graph marks as an unresolved contradiction (the provisional and the corrected
  rate limit), the reader rule tells the agent to rely on neither, and it answers the repair
  question "unknown". The pair is wrong in the graph: the source says "Retroactive
  correction … the earlier report is superseded", and the write-time review saw only the two
  summaries. The old rendering left the pair out for lack of budget.
- Bitemporal world 06 (0.58 → 0.50) is one trial of three; both contexts hold the decision.

So this branch is not merged on its own: it is held for the write-time fix below.

### Second fix, write side (rs branch `extract-self-contained`, stacked on the first)

- Every extraction pass is told to write nodes that stand on their own: the summary names
  the thing the statement is about, and states the outcome when the text does (what a
  decision chose, what a correction corrects).
- The write-time claim review is shown the passage the newer statements came from, with the
  rule that a stated correction is an update, not a contradiction.

Unit-tested only. Both change what is written, so they are measured by a live run.

### Cost

Replay $0.078. Standing replay allowance: $0.202 of $1.00 used.

## Judged scoring of the bank and the re-run (2026-11-12)

Owner: "Please run both". Judge `openai/gpt-5.5`, prompt version `v1`.

Validation on the twenty labelled pairs: 20 of 20 agreed, no false accept, no false reject
(20 calls, $0.068).

All 45 trials rescored. 47 distinct answers needed a verdict; 40 calls, $0.152. Verdicts are
in `results/judged/verdicts-20261112.jsonl`, per-trial scores in
`results/aggregated/natural-bank-20261112-judged.json`.

| Arm | Deterministic | Judged |
|---|---:|---:|
| Stateless | 0.05 | 0.06 |
| Matched transcript | 0.07 | 0.07 |
| Full transcript | 0.95 | 1.00 |
| MindGraph, bank | 0.35 | 0.37 |
| MindGraph, re-run | 0.55 | 0.61 |

(The bank row was 0.31 and 0.33 before the leakage fix recorded under "Third run — outcome".)

The full transcript's remaining misses were all wording. The ordering of the arms does not
change. Judge cost $0.22 against a $0.25 cap; the cap leaves no room to judge a further run.

## Third run: the read-side and write-side fixes together — pre-registration

Build: debug build of rs `78e4599` (main `a3d422f` plus #153 and #154), binary sha256
`2019080d79c7e35f…`. Same nine worlds, MindGraph arm only, one repetition, one world at a
time, each on its own throwaway server and database. Runs `bank3-20261112-<world id>`.
Scored with the deterministic rule as it stands after the decision-field fix. The reference
is the re-run above (mean 0.55; bitemporal 0.64, recursive 0.27, decision lineage 0.73).

| # | Prediction |
|---|---|
| 1 | MindGraph's mean over the nine worlds is above 0.55 |
| 2 | Decision lineage: the answer names the chosen remediation, in `action` or `decision`, in all three worlds (re-run: one of three) |
| 3 | Bitemporal: the mean is at least 0.64 |
| 4 | No bitemporal repair context shows an unresolved conflict between a provisional value and its correction |
| 5 | In the three decision-lineage audit contexts no item about the target incident is marked as stated in another incident's sessions (missed in two of three in the re-run) |
| 6 | Recursive: the repair answer gives the corrected remediation in at least two of three worlds (re-run: one of three) |

Also reported: extraction tokens against the re-run's 19.68M (the new prompt rule adds about
100 tokens to each extraction call), and the number of nodes written per world.

Estimate: about $5.15. Cap $6.50, by the same per-world extraction limits as before.

## Third run — outcome

All nine trials were valid, with no failed extraction jobs. A scoring defect found while
reading this run is fixed first, because it changes one earlier number.

### Scoring fix: naming the excluded evidence is not leaking it

The decision-lineage score is zeroed when the later forensic finding appears anywhere in the
answer. That included the field `later_evidence_excluded`, which asks what was left out. An
audit right in every field scored 0 for writing "Excluded the later confirmation that the
root cause was …". The finding now counts as leaked only when another field uses it.

Rescored: the bank's MindGraph arm on decision-lineage world 00 goes from 0.00 to 0.40, and
its nine-world mean from 0.31 to 0.35. No other live trial changes (stateless 0.05, matched
transcript 0.07, full transcript 0.95, re-run 0.55). In the replay table of "First fix, read
side" the main column becomes 0.62 for decision lineage and 0.52 overall; the branch column
is unchanged (0.69, 0.51).

### Scores

Stated answer accuracy, single trials, MindGraph arm:

| World | Bank | Re-run | Third run |
|---|---:|---:|---:|
| bitemporal-20261112-00 | 0.92 | 0.67 | 0.67 |
| bitemporal-20261112-03 | 0.50 | 0.75 | 0.50 |
| bitemporal-20261112-06 | 0.33 | 0.50 | 1.00 |
| recursive-20261112-00 | 0.15 | 0.38 | 0.31 |
| recursive-20261112-03 | 0.15 | 0.35 | 0.27 |
| recursive-20261112-06 | 0.15 | 0.08 | 0.15 |
| decision-lineage-20261112-00 | 0.40 | 0.60 | 0.60 |
| decision-lineage-20261112-03 | 0.20 | 1.00 | 0.80 |
| decision-lineage-20261112-06 | 0.40 | 0.60 | 0.40 |
| **Mean** | **0.35** | **0.55** | **0.52** |

By family, re-run → third run: bitemporal 0.64 → 0.72, recursive 0.27 → 0.24, decision
lineage 0.73 → 0.60.

| # | Prediction | Outcome |
|---|---|---|
| 1 | Mean above 0.55 | Missed (0.52) |
| 2 | Decision lineage: the answer names the chosen remediation in all three worlds | Held (three of three; one of three in the re-run) |
| 3 | Bitemporal mean at least 0.64 | Held (0.72) |
| 4 | No bitemporal repair context shows an unresolved conflict between a provisional value and its correction | Held (none of three) |
| 5 | No decision-lineage item about the target is marked as stated in another incident's sessions | Held for statements; see the note on the participant node |
| 6 | Recursive: the repair answer gives the corrected remediation in at least two of three worlds | Held (credited in 00 and 03; given in 06 too, in an answer that is not valid JSON) |

### What the answers and contexts show

- **Decision lineage scores lower while the answers are better.** All three answers now give
  the chosen action; in the re-run one did. The lost points are wording: two answers reword
  the evidence ("reported TLS handshakes failed because certificate edge-7040 had expired"
  against "TLS handshake reports certificate edge-7040 expired"), one gives "Applied increase
  in database connection capacity …", and one gives the action without its service. All
  three audit contexts hold only items about the incident asked about, and the decision item
  now says what was decided.
- **The participant node.** "Person — User" is stated in 33 to 41 sessions and its summary
  now names the first incident the user reported. It is one line of about 40 tokens since
  the date list was cut, but the summary is wrong for a node shared by every session.
- **Recursive repair works; reuse does not.** The corrected root cause and remediation are
  answered in all three worlds (one in the re-run). Both reuse checkpoints still fail: in
  world 00 the two items in the 100-token read describe the conclusion without its values
  ("Assistant provides a JSON diagnostic conclusion … with root_service, root_cause,
  remediation, and confidence 0.97").
- **Bitemporal world 03 (0.75 → 0.50).** No supersession was recorded for the corrected
  rate limit this time, and the repair answer is vague. World 06 went the other way (0.50 →
  1.00) with the supersession recorded. One trial each.

### A steadier comparison: three agent trials per context

Every checkpoint read from the saved graphs, the tested agent asked three times per context
(72 calls, $0.048). The first two columns are the replay recorded above, rescored.

| | Re-run graphs, main | Re-run graphs, #153 | Third-run graphs, #153 + #154 |
|---|---:|---:|---:|
| Bitemporal (n=9) | 0.76 | 0.65 | 0.82 |
| Decision lineage (n=9) | 0.62 | 0.69 | 0.67 |
| Recursive (n=9) | 0.17 | 0.19 | 0.34 |
| All (n=27) | 0.52 | 0.51 | 0.61 |

The single live trials say 0.55 → 0.52 and the three-trial replays say 0.52 → 0.61. Each
side still rests on one extraction per world. Read together: the two fixes do what they were
written to do, and this design cannot show a change in the mean of that size in either
direction.

### Cost

Extraction 20,114,390 tokens over 516 sessions, about $5.07 (the re-run used 19,676,774: the
new prompt rule costs about 2% more); nine preflight sentinels, about $0.09; tested agent
$0.03. About $5.19 against a $5.15 estimate and a $6.50 cap. Replay $0.048; standing replay
allowance $0.250 of $1.00 used. The nine graphs are kept (`bank3/db-<world id>`).

Not done: judged scoring of this run. Twelve answers need a verdict (about $0.05) and the
judge cap has $0.03 left.

### Open after this run

1. Reuse at a 100-token budget: the read returns items that describe a conclusion without
   its values, or restate the earlier question.
2. Supersession is recorded in some extractions of a correction and not in others.
3. Shared entity nodes (a participant) take a summary from the first statement about them.
4. Answers that are right but not valid JSON score zero (recursive world 06, repair).
5. One trial per world cannot resolve a difference of 0.05 in the mean; repetitions are
   needed before a number is quoted.

## Judged scoring of the third run (2026-11-12)

Owner: "let's merge the two and judge the new run." Same judge and prompt version. Twelve new
verdicts (five accepted, seven refused), $0.045; judge total $0.264. Per-trial scores are in
`results/aggregated/natural-bank-20261112-third-judged.json`.

| Family | Re-run, deterministic | Re-run, judged | Third run, deterministic | Third run, judged |
|---|---:|---:|---:|---:|
| Bitemporal | 0.64 | 0.75 | 0.72 | 0.75 |
| Recursive | 0.27 | 0.34 | 0.24 | 0.27 |
| Decision lineage | 0.73 | 0.73 | 0.60 | 0.80 |
| All nine | 0.55 | 0.61 | 0.52 | 0.61 |

Under judged scoring the two runs have the same mean. Decision lineage rises (0.73 → 0.80):
its deterministic drop was wording. Recursive falls (0.34 → 0.27), which is the reuse
checkpoints. The fixes moved where the points are, not how many.

The owner decided to merge rs #153 and #154; both commits land on main through #153.

## Scoring frozen as `natural-v1` (2026-11-12)

The rules that produced every number above are frozen and written down in
`docs/SCORING.md`. The nine worlds and the 54 raw trials of the three runs are committed
(`scenarios/diagnostic/natural-bank-20261112`, `results/raw/natural-bank-20261112`), and
`tests/test_scoring_freeze.py` rescoring them must reproduce
`tests/fixtures/scoring-natural-v1-golden.json` exactly, judged scores from the recorded
verdicts with no model call. The saved graphs are not committed; they are in the session
scratchpad and do not survive a restart of the machine.

## First comparison system: Supermemory — pre-registration (2026-11-12)

Owner decisions: test the documented recall path (profile plus search) under dynamic dreaming,
the product default; the owner supplied the API key.

- **System.** Supermemory API v5 through `supermemory-natural` (overlay main after #50).
  Recall `profile+search`, search mode `hybrid`, limit 10, default threshold, no rerank, no
  query rewriting, dreaming `dynamic`. Every other setting is the adapter default, which is
  the documented product default.
- **Design.** The same nine worlds, the Supermemory arm only, one trial per world, one world
  at a time, each in its own namespace. Tested agent `openai/gpt-5.4-mini`. The control arms
  do not depend on the memory system; the bank's figures stand.
- **Scoring.** `natural-v1`, deterministic. Judged scoring needs new verdicts and is not part
  of this registration.
- **What the service is sent.** The worlds' synthetic session text, under namespaces named
  `sessions-<hash>`. Nothing that names the benchmark or its owner.

| # | Prediction |
|---|---|
| 1 | The live adapter validation passes: the sentinel is ingested and read back, the as-of bound holds, and reset leaves the namespace empty |
| 2 | Supermemory's nine-world mean is above the matched transcript's 0.07 and below the full transcript's 0.95 |
| 3 | Supermemory's mean is below MindGraph's 0.52 (third run). Written from the MindGraph side; on single trials only a gap of about 0.15 or more would mean anything |
| 4 | No read fails on the processing timeout (900 s per document) |

Also reported: time per world, search results dropped by the adapter's own date check, and
profile entries left out of looks back in time.

Cost: about 22,000 tokens of session text at the list price of $0.005 per 1,000 is about
$0.11, plus operations; the adapter stops submitting at 8,000 tokens per world. Under $1 at
Supermemory, inside the Free plan's monthly credit. Tested agent about $0.03, capped at $0.20
per world.

### Changes to the procedure before the run (2026-11-12)

The first live calls, on two one-sentence documents, showed two things the registration above
did not allow for.

- A status poll hung for over a minute once. The adapter now repeats a stalled read and
  checks before repeating a stalled add (commit `4c9c1d9`).
- Dynamic dreaming took about 16 minutes for a single document: `status` was `done` within a
  minute, `dreamingStatus` after 16, and the profile was empty until then. The adapter waits
  for memories before every read, and each checkpoint's own session is ingested after it, so
  a world with four checkpoints waits about five times.

So, without changing what is measured: the processing timeout is 2,400 s instead of 900 s,
the poll interval is 20 s instead of 5 s, and the nine worlds run at the same time, each in
its own namespace, instead of one after another (about nine hours in sequence). Prediction 4
now refers to the 2,400 s timeout.

## First comparison system: Supermemory — outcome (2026-11-12)

Nine valid trials. Raw rows are in `results/raw/natural-bank-20261112-comparison`.

| World | Supermemory |
|---|---:|
| bitemporal-20261112-00 | 1.00 |
| bitemporal-20261112-03 | 0.67 |
| bitemporal-20261112-06 | 0.83 |
| recursive-20261112-00 | 0.50 |
| recursive-20261112-03 | 1.00 |
| recursive-20261112-06 | 0.50 |
| decision-lineage-20261112-00 | 0.80 |
| decision-lineage-20261112-03 | 0.80 |
| decision-lineage-20261112-06 | 0.40 |
| **Mean** | **0.72** |

By family: bitemporal 0.83, recursive 0.67, decision lineage 0.67.

| # | Prediction | Outcome |
|---|---|---|
| 1 | The live adapter validation passes | Held: the validation each run starts with passed in all nine. A first stand-alone attempt had failed on a connection timeout |
| 2 | Mean above 0.07 and below 0.95 | Held (0.72) |
| 3 | Mean below MindGraph's 0.52 | Missed: Supermemory is 0.20 higher |
| 4 | No read fails on the processing timeout | Held. Two trials failed first on connection timeouts, not on processing |

What happened in the run:

- **Two starts were lost before any trial.** Nine processes started together shared the one
  namespace the adapter validation uses; they were stopped within two minutes, the namespace
  was deleted, and each process was given its own namespace prefix.
- **Two decision-lineage trials were invalid on the first pass** (`TimeoutError` while adding
  documents) and were run again after the adapter was made to survive repeated stalls. The
  invalid rows are kept in the session scratchpad, not in the table. Across the nine valid
  trials 62 requests stalled and were repeated.
- **Nothing was dropped for time.** The adapter's own date check removed no search result and
  no profile entry: the service's metadata filter held, on the profile too.
- **Time.** About 100 minutes of wall clock for nine worlds in parallel, nearly all of it
  waiting for dynamic dreaming.

What Supermemory returned:

- Search results were mostly the sessions themselves: 159 chunk results against 59 memory
  results over the nine worlds, and two decision-lineage reads returned chunks only.
- The profile's dynamic entries are one-line dated notes, most recent first, for example
  `[2030-02-05] Incident incident-20261112-03 conclusion: root_service=…; root_cause=…;
  remediation=…`. In recursive world 03 that note alone filled the 100-token reuse reads and
  all four checkpoints were answered. In world 00 the most recent notes were about another
  incident and both reuse reads failed.

Cost: 516 documents, 25,586 tokens of session text, about $0.13 at Supermemory's list price
plus operations; tested agent $0.02.

## The control this benchmark was missing: keyword search over what was said

Supermemory's result is mostly retrieval of session text, so the same nine worlds were run
through a control with no memory system: Okapi BM25 over the text of each observed event,
the eight best matches shown as plain text (`bm25-content`, added for this; the older `flat`
baseline shows artifact ids that name each event's role and scored 0.69).

| Arm | Bitemporal | Recursive | Decision lineage | All |
|---|---:|---:|---:|---:|
| Stateless | 0.14 | 0.00 | 0.00 | 0.05 |
| Transcript cut to the read budget | 0.22 | 0.00 | 0.00 | 0.07 |
| MindGraph, third run | 0.72 | 0.24 | 0.60 | 0.52 |
| Supermemory, profile plus search | 0.83 | 0.67 | 0.67 | 0.72 |
| Keyword search over session text | 0.94 | 0.68 | 0.73 | 0.79 |
| Full transcript | 1.00 | 0.84 | 1.00 | 0.95 |

Deterministic `natural-v1`, one trial per world. The control used 50 to 690 tokens of each
1,200-token budget.

Reading it:

- The control beats both memory systems. These nine worlds do not test memory beyond
  finding the right sentences: every question names the identifier it is about, the worlds
  hold 45 to 66 sessions of one or two sentences, and the answers are stated verbatim.
- "Transcript cut to the read budget" keeps the most recent text and is not a meaningful
  control. A memory system has to be compared with search over the same text.
- Supermemory and the control are 0.07 apart, which on single trials is nothing.
- MindGraph is 0.27 below the control while holding the same sessions.

## Why MindGraph is below the control, measured on its own saved graphs

No extraction; the third run's graphs, three agent trials per context (126 calls, $0.096).
"Source text only" shows the best-matching transcript chunks from MindGraph's own search, in
its order, whole, until the budget. "Half and half" gives those up to half the budget and
MindGraph's own item rendering the rest.

| Context | Bitemporal | Recursive | Decision lineage | All |
|---|---:|---:|---:|---:|
| MindGraph as it renders today | 0.82 | 0.34 | 0.67 | 0.61 |
| Source text only | 0.90 | 0.52 | 0.93 | 0.78 |
| Half source text, half items | 0.92 | 0.50 | 0.93 | 0.78 |

MindGraph already finds the right sessions. It shows its extracted statements in their place:
transcript windows get at most 30% of a budget and the adapter asks for five. The 100-token
reads stay weak in every variant, because a whole session often does not fit.

Standing replay allowance: $0.39 of $1.00 used (the two control runs, $0.04, are counted
against it).

## The share of the budget given to source text, measured on the real server (2026-11-12)

The simulation above was repeated with a server build that reads the share from a setting
(`MINDGRAPH_CONTEXT_CHUNK_RESERVE`), the third run's saved graphs, twelve transcript windows
requested, three agent trials per context (162 calls, $0.119).

| Source-text share | Bitemporal | Recursive | Decision lineage | All |
|---|---:|---:|---:|---:|
| 30% (today's default) | 0.86 | 0.35 | 0.62 | 0.61 |
| 50% | 0.81 | 0.41 | 0.82 | 0.68 |
| 70% | 0.96 | 0.41 | 0.96 | 0.77 |

Asking for twelve windows instead of five changes nothing at 30%: the share is what binds.
The low bitemporal figure at 50% is one world whose repair context did not reach the decision
session (0.42 in all three trials); at 70% it did. Recursive stays near 0.4 at every share
because its two reuse reads are under 256 tokens and carry no transcript at all.

A fixed share is a constant tuned on worlds where source text is enough, so it is not what is
being built. The change in progress admits the windows first and lets an item step aside
when a window already shows every sentence it was extracted from.

Standing replay allowance: $0.51 of $1.00 used.

## Source text first, without a fixed share (2026-11-12)

The renderer change (rs branch `context-source-share`): transcript windows are admitted
before the items; an item steps aside when the windows already show every sentence it was
extracted from; and beyond the reserve a window is admitted when it costs no more than the
items it replaces, up to 70% of the budget. Items that carry the graph's own judgment
(current, superseded, a conflict) never step aside.

Same saved graphs, twelve windows requested, default 30% reserve, three agent trials per
context (72 calls, $0.049):

| Rendering | Bitemporal | Recursive | Decision lineage | All |
|---|---:|---:|---:|---:|
| Today (30% share) | 0.86 | 0.35 | 0.62 | 0.61 |
| Fixed 70% share | 0.96 | 0.41 | 0.96 | 0.77 |
| Windows first, items step aside | 0.96 | 0.38 | 0.80 | 0.72 |

Not yet run live. Recursive does not move: half its checkpoints are 100-token reads, which
get no transcript at all, and that is a separate gap (Supermemory answers them from a short
dated note, most recent first).

## Hardening the worlds: a headroom gate and a first transform (2026-11-12)

**The gate** (`validation/headroom.py`). A family tests memory only if the whole transcript
answers it (ceiling at least 0.85) and keyword search over the sessions does not (control at
most 0.40). The nine bank worlds fail it: ceiling 0.95, control 0.79.

**Asking under a nickname** (`scenarios/history.add_subject_alias`). The first session about a
world's subject also says what the team calls it, and every question uses that nickname. No
event is added, no time moves, no gold answer changes. Answering takes two steps: from the
nickname to the subject, then to what was said about it.

The nine bank worlds with that transform, three arms, one trial each (27 trials, $0.06):

| Family | Stateless | Keyword search | Full transcript | Headroom | Gate |
|---|---:|---:|---:|---:|---|
| Decision lineage | 0.00 | 0.27 | 1.00 | 0.73 | passes |
| Bitemporal | 0.14 | 0.47 | 0.94 | 0.47 | fails on the control (0.40 allowed) |
| Recursive | 0.00 | 0.61 | 0.58 | none | fails on both |

- Decision lineage now leaves room for a memory system: keyword search falls from 0.73 to
  0.27 and the full transcript stays at 1.00.
- Bitemporal is close. The attribute a question names ("enterprise rate limit") is rare in
  the background, so its words still find the sessions.
- Recursive is not fixed by this: the full transcript itself falls from 0.84 to 0.58 when
  the incident is asked about by nickname. Not yet read.

Standing replay allowance: $0.62 of $1.00 used.

## Fourth run: source text first, live — pre-registration (2026-11-13)

Owner: "Please run it for live confirmation."

Build: debug build of rs `8508130` (main `913457e`, which holds #153 and #154, plus the
renderer rule of rs #156), binary sha256 `67ae4a12386744aa…`. The adapter asks for twelve
transcript windows instead of five (`chunk_limit: 12`); nothing else differs from the third
run. Same nine worlds, MindGraph arm only, one repetition, one world at a time, each on its
own throwaway server and database. Runs `bank4-20261113-<world id>`. Scoring `natural-v1`,
deterministic.

References on the same worlds, single live trials: MindGraph third run 0.52 (bitemporal
0.72, recursive 0.24, decision lineage 0.60); Supermemory 0.72; keyword search 0.79. The
saved-graph replay of this rule gave 0.72 over three trials per context.

| # | Prediction |
|---|---|
| 1 | MindGraph's nine-world mean is at least 0.62 |
| 2 | Bitemporal: the mean is at least 0.80 |
| 3 | Decision lineage: the mean is at least 0.70 |
| 4 | Every 1,200-token context holds at least as many transcript windows as the third run's context for the same checkpoint |

No prediction is registered for recursive (its 100-token reads are unchanged) or against
Supermemory or the keyword-search control: single trials do not resolve a gap of 0.1.

Estimate: about $5.20 (extraction as in the third run, nine preflight sentinels, about $0.03
of agent calls). Cap $6.50, by the same per-world extraction limits as before.

## Fourth run: source text first, live — outcome (2026-11-13)

All nine trials were valid, with no failed extraction jobs. Raw rows are in
`results/raw/natural-bank-20261112-comparison` (`mindgraph-fourth-*`).

| World | Third run | Fourth run |
|---|---:|---:|
| bitemporal-20261112-00 | 0.67 | 0.92 |
| bitemporal-20261112-03 | 0.50 | 1.00 |
| bitemporal-20261112-06 | 1.00 | 1.00 |
| recursive-20261112-00 | 0.31 | 0.50 |
| recursive-20261112-03 | 0.27 | 0.50 |
| recursive-20261112-06 | 0.15 | 0.50 |
| decision-lineage-20261112-00 | 0.60 | 1.00 |
| decision-lineage-20261112-03 | 0.80 | 1.00 |
| decision-lineage-20261112-06 | 0.40 | 0.80 |
| **Mean** | **0.52** | **0.80** |

Higher on eight worlds, equal on one, lower on none.

| # | Prediction | Outcome |
|---|---|---|
| 1 | Mean at least 0.62 | Held (0.80) |
| 2 | Bitemporal at least 0.80 | Held (0.97) |
| 3 | Decision lineage at least 0.70 | Held (0.93) |
| 4 | No 1,200-token context holds fewer transcript windows than in the third run | Held: 103 windows against 57 over the same 18 contexts, none with fewer |

The table of arms, deterministic `natural-v1`, single live trials:

| Arm | Bitemporal | Recursive | Decision lineage | All |
|---|---:|---:|---:|---:|
| Stateless | 0.14 | 0.00 | 0.00 | 0.05 |
| Transcript cut to the read budget | 0.22 | 0.00 | 0.00 | 0.07 |
| MindGraph, third run | 0.72 | 0.24 | 0.60 | 0.52 |
| Supermemory, profile plus search | 0.83 | 0.67 | 0.67 | 0.72 |
| Keyword search over session text | 0.94 | 0.68 | 0.73 | 0.79 |
| MindGraph, fourth run | 0.97 | 0.50 | 0.93 | 0.80 |
| Full transcript | 1.00 | 0.84 | 1.00 | 0.95 |

Reading it:

- MindGraph now matches the keyword-search control on these worlds (0.80 and 0.79) and is
  above Supermemory's single run (0.72). None of these gaps is a result on one trial per
  world, and the worlds themselves fail the headroom gate: they measure finding the right
  sentences. What the run does show is that MindGraph no longer loses to a search over its
  own stored text.
- The change was in how the budget is split, not in what is retrieved or extracted.
- Recursive is the family still behind (0.50 against 0.67 and 0.68). Its derive checkpoint is
  right in all three worlds and repair in two; five of its six 100-token reuse reads fail.
  Those reads carry no transcript, and the items they return describe a conclusion without
  its values, or restate the earlier question.

Cost: extraction 20,109,911 tokens over 516 sessions, about $5.07; nine preflight sentinels,
about $0.09; tested agent $0.03. About $5.19 against a $5.20 estimate and a $6.50 cap. The
nine graphs are kept in the session scratchpad (`bank4/db-<world id>`).

## With and without transcript windows, same graphs and renderer (2026-11-13)

Asked by the owner: is there evidence of answer quality with and without source text? The
fourth run's saved graphs, the merged renderer (rs #156), every checkpoint read with zero,
five and twelve transcript windows requested, three agent trials per context (165 calls,
$0.133). Nothing else differs.

| Windows requested | Bitemporal | Recursive | Decision lineage | All (n=27) |
|---|---:|---:|---:|---:|
| 0 (what every MindGraph client sends today) | 0.60 | 0.30 | 0.56 | 0.49 |
| 5 | 0.99 | 0.46 | 0.82 | 0.76 |
| 12 | 0.94 | 0.46 | 0.89 | 0.76 |

- Without windows a 1,200-token context held 15 to 19 items and two or three quoted source
  lines: under a tight budget the per-item quotes are the first thing dropped.
- Five and twelve windows score the same. The budget, not the number requested, decides how
  many are shown.
- This is evidence on worlds whose answers are stated verbatim in short sessions. It says
  nothing about a budget large enough to show every item with its quote, or about questions
  whose answer no single passage states.

Standing replay allowance: $0.75 of $1.00 used.

## Quotes on the items instead of transcript windows (2026-11-13)

Asked by the owner: would the quoted source sentence each item already carries do the job,
with no transcript search? A simulation on the same saved graphs: the server's items in rank
order, each as its label line (with the graph's markers) and the sentence it was extracted
from in place of the paraphrased summary, a sentence shown once, cut at 1,100 tokens to allow
for the legend and closing rule. Three agent trials per context (72 calls, $0.047).

| Context | Bitemporal | Recursive | Decision lineage | All (n=27) |
|---|---:|---:|---:|---:|
| Items, no source windows (today) | 0.60 | 0.30 | 0.56 | 0.49 |
| Items with their quoted sentence, no windows | 0.81 | 0.33 | 0.67 | 0.60 |
| Five transcript windows | 0.99 | 0.46 | 0.82 | 0.76 |
| Twelve transcript windows | 0.94 | 0.46 | 0.89 | 0.76 |

- Quotes recover about 40% of the gap (0.11 of 0.27) at no extra search.
- They fall short because a quote is one sentence of one item. A 1,200-token context held 7
  to 15 distinct sentences; the windows show whole sessions, including sentences no
  top-ranked item quoted.
- On the 100-token reads quotes did worse (0.03 against 0.17): the two items that fit spent
  the budget on sentences that were not the conclusion.
- It is a simulation, rendered outside the server.

Standing replay allowance: $0.80 of $1.00 used.

## Does a memory system help where keyword search fails? — pre-registration (2026-11-13)

Owner: "Yes, please proceed with these next steps."

The three decision-lineage worlds asked under a nickname are the first to pass the headroom
gate: stateless 0.00, keyword search 0.27, full transcript 1.00 (single trials, recorded
above). The nine nickname worlds are committed in
`scenarios/diagnostic/natural-bank-20261112-nickname`. Answering takes two steps: the one
session that says what the nickname means, then the sessions about that incident, which do
not carry the nickname.

Two systems on those three worlds, one trial each, scoring `natural-v1`, deterministic:

- **MindGraph**: the fourth run's build and settings (rs `8508130`, twelve transcript windows
  requested). Runs `nick-20261113-<world id>`.
- **Supermemory**: as in its first run (API v5, profile plus search, dynamic dreaming).

| # | Prediction |
|---|---|
| 1 | MindGraph's mean on the three worlds is below 0.50: it finds the session that explains the nickname and does not reach the incident's other sessions |
| 2 | Supermemory's mean on the three worlds is below 0.50, for the same reason |
| 3 | Neither system is below the keyword-search control's 0.27 by more than 0.10 |

Three worlds and one trial each describe what the systems do; they do not rank them.

Estimate: MindGraph about $1.85 (three worlds of extraction at about $0.60, sentinels, agent);
Supermemory a few cents at list price. Cap $2.50.

## Does a memory system help where keyword search fails? — outcome (2026-11-13)

Six valid trials. Raw rows, with the three control arms from the gate run, are in
`results/raw/natural-bank-20261112-nickname`.

| World (decision lineage, asked under a nickname) | Keyword search | MindGraph | Supermemory | Full transcript |
|---|---:|---:|---:|---:|
| 00 | 0.40 | 0.60 | 0.00 | 1.00 |
| 03 | 0.20 | 0.20 | 0.80 | 1.00 |
| 06 | 0.20 | 0.20 | 0.20 | 1.00 |
| **Mean** | **0.27** | **0.33** | **0.33** | **1.00** |

| # | Prediction | Outcome |
|---|---|---|
| 1 | MindGraph below 0.50 | Held (0.33) |
| 2 | Supermemory below 0.50 | Held (0.33) |
| 3 | Neither more than 0.10 below the keyword-search control | Held |

Neither system does the second step. Both find the session that explains the nickname, and
the agent names the incident and its evidence from it. Of the 33 to 39 lines in each context,
one to three name that incident; the rest are other incidents' decisions, constraints and
outcomes, which match the question's words as well as the right ones do. With the same
worlds asked by identifier, MindGraph scored 0.93 and Supermemory 0.67.

For MindGraph this is the first measured failure of the thing a graph is for: the nickname
and the incident are one entity, and the read does not follow that to what was said about it.

Cost: MindGraph extraction 7,092,370 tokens, about $1.79, plus sentinels and $0.01 of agent
calls, about $1.83; Supermemory a few cents at list price. Cap $2.50.

## Why the nickname is not followed (2026-11-13)

Owner: "Please continue with next steps." Read from the three saved nickname graphs, no
extraction. The tested agent answered each context three times; agent cost $0.07, from the
standing replay allowance. Rows, answers and contexts are in
`results/raw/natural-bank-20261112-nickname/replay-20261113.json`.

**Correction, same day.** The numbers first written here were scored by the wrong copy of the
evaluator: the replay scripts imported the package installed from the main checkout, which
held rules older than `natural-v1` (it counted naming the excluded finding as a leak). Every
saved answer was rescored under `natural-v1` and the tables below are the rescored ones. Four
cells moved; the largest is the prototype on world 06 (0.13 to 0.40). Earlier replays in this
record were checked the same way and did not move. The scripts now assert the scoring
version.

**The graph holds the link.** In worlds 00 and 06 the nickname is its own node with an edge
to the incident's node; in world 03 there is no such edge and the incident's node carries the
nickname in its summary. The incident's node has 53 to 65 neighbours in each graph, among
them its decision, constraint, alternatives and outcome. (The saved graphs also hold what was
written after the checkpoint, so these counts are upper bounds for the moment of the read.)

**The read does not use it.** Each row is the mean of three answers on one world, read as the
benchmark reads (1,200 tokens, twelve windows, as of the checkpoint).

| Read | 00 | 03 | 06 | Mean |
|---|---:|---:|---:|---:|
| As the live run read | 0.20 | 0.20 | 0.20 | 0.20 |
| Expansion reranker on (`rerank: true`, fused, alpha 4) | 0.20 | 0.20 | 0.20 | 0.20 |
| Expansion 24 instead of 9 | 0.13 | 0.20 | 0.20 | 0.18 |
| Reranker on and expansion 24 | 0.20 | 0.20 | 0.20 | 0.20 |
| The incident's identifier added to the search query | 0.87 | 1.00 | 0.80 | 0.89 |
| The identifier in place of the nickname in the search query | 0.87 | 1.00 | 0.73 | 0.87 |

In the last two rows only the search query changed; the agent was asked the original
question, which names only the nickname.

- The reranker and a wider expansion change which items the JSON response holds (in world 00,
  16 items naming the incident instead of 9) and leave the 1,200-token text byte for byte the
  same in 11 of 12 reads. Items reached by expansion are admitted last, after the windows and
  the directly matched items have used the budget.
- Moving the incident's items forward within the candidates the nickname question fetches is
  not enough. A prototype did exactly that (below); an earlier no-model check moved two to
  four more of them into the 31 direct slots.
- The search itself has to carry the identifier. With it, the windows and items are the
  incident's own and the answer is found.

**Can the server find the identifier?** Among the items a read as of the checkpoint returns,
five to seven hold the quoted nickname, and every one of them names the incident's
identifier; no other identifier is named by more than three.

**A prototype that resolves the name inside the fetched pool is not enough.** Built on rs
main: a name the question quotes resolves to an identifier when at least two candidate items
hold the name and two thirds of them name that identifier; the items naming it are then
promoted as for an identifier the question gives.

| World | Resolved | Score, three answers | Same build, name written so it is not detected |
|---|---|---:|---:|
| 00 | no | 0.20 | 0.20 |
| 03 | no | 0.20 | 0.20 |
| 06 | yes (27 of 96 candidates name the incident) | 0.40 | 0.20 |

Two reasons, both about the design and not the worlds:

1. The candidates are counted before the as-of filter (the filter runs after promotion), so
   the saved graphs' later items are counted with the earlier ones: the audit session's own
   "decision unknown" statements use the nickname and no identifier, and the two-thirds share
   is not reached. A store in real use has the same shape: once a nickname exists, later
   statements use it alone.
2. Where it resolved, the windows became the incident's (evidence, outcome, the later
   finding) and the score rose from 0.20 to 0.40. The session that states the decision was
   still not among the candidates, because the search was made with the nickname.

The prototype was not opened as a pull request. What the measurements point to is a lookup
of the name before the search, and a search that then carries the identifier.

## A subject leg, simulated (2026-11-13)

Owner: "Measure it." The question: if the read resolved the question's name to a node and
took what the graph links to that node, would it do better than a search that carries the
identifier (0.89 above)? Simulated from outside the server on the same three saved graphs,
scoring `natural-v1`, three answers per context, 1,200 tokens. Agent cost $0.05 (the
allowance stands at $0.92 of $1.00). Rows are in the same replay file.

How the simulation resolves and reads:

1. **Resolve.** The quoted name is looked up in the alias table and by text search. The
   subject is every entity-like node that existed at the live read and carries the name in
   its label, its `identifiers` property or its summary.
2. **Twins.** Nodes with the same type and label as a subject node are added (the write-time
   resolver's exact-label rung).
3. **Link.** The subject's direct neighbours as they stood at the live read, ranked by the
   question (hybrid search rank).
4. **Show.** Either the neighbours' summaries, or the source sessions they were extracted
   from, ahead of the server's ordinary text read at 600 tokens.

What the three graphs hold (which nodes existed is as of the live read; neighbour counts are
from the saved graph):

| World | Nodes that carry the nickname | The incident's nodes |
|---|---|---|
| 00 | A nickname node, linked to the incident; the incident's `identifiers.codename` | One, 53 neighbours |
| 03 | The incident's `identifiers.alias` only (the alias-table node was written after the read) | One, 62 neighbours |
| 06 | A nickname node, linked to one incident node | Three with the same label; the nickname is linked to one with 12 neighbours, and the decision hangs off another with 65 |

| Read | 00 | 03 | 06 | Mean |
|---|---:|---:|---:|---:|
| As the live run read | 0.20 | 0.20 | 0.20 | 0.20 |
| Identifier added to the search query | 0.87 | 1.00 | 0.80 | 0.89 |
| Subject leg, summaries of the linked items, no twins | 0.67 | 0.73 | 0.00 | 0.47 |
| Subject leg, summaries, with twins | 0.60 | 0.60 | 0.60 | 0.60 |
| Subject leg, summaries only (no search text), with twins | 0.53 | 0.53 | 0.40 | 0.49 |
| Subject leg, source sessions of the linked items, no twins | 1.00 | 1.00 | 0.20 | 0.73 |
| Subject leg, source sessions, with twins | 1.00 | 1.00 | 0.73 | 0.91 |

- **Following the graph to source text ties the identifier search** (0.91 and 0.89; three
  worlds, three answers each, so the two are not told apart). In world 03 the leg returns
  exactly the incident's six sessions and nothing else.
- **The summaries of the linked items do worse than their source text** (0.60 against 0.91),
  as the earlier window measurements found for the ordinary read. The linked items restate
  one another (in world 06, four statements of the alias and six of the evidence) and
  paraphrase the decision.
- **The graph route depends on the write side having one node per thing.** World 06 has
  three nodes for the incident. Without merging them the leg reaches one session and scores
  0.20; the identifier search does not care how many nodes there are.
- **These worlds cannot separate the two routes.** Every session about an incident repeats
  its identifier, so a lexical search with the identifier finds them all. A world where the
  sessions about a thing do not share a token with one another would.

Limits: the leg was assembled by a script from API calls, without statement dates, with
whole sessions for source text (these sessions are one or two sentences), and with "as it
stood at the read" decided by node creation time against the live read's log time. The four
variants were tried in the order listed, after the first two scored below the identifier
search; the last is reported with the others, not instead of them.

## RD1 acceptance: source text by default, field omitted — pre-registration (2026-11-15)

Roadmap row RD1: rs #171 makes `chunk_limit` optional on `POST /retrieve/context`. With
`MINDGRAPH_CONTEXT_SOURCE_DEFAULT=on`, a text read of at least 1,000 tokens that omits the field
gets up to five source windows, sized for the budget (480 characters each at 1,200 tokens,
against 2,000 for an explicit request); an explicit `0` opts out and an explicit N is used as
given. The acceptance test: CogMemBench saved-graph replay with the field omitted at 1,200
tokens scores at least 0.72 (0.49 with `0`).

The saved graphs of the fourth run are gone (the scratch folder was cleared), so the nine worlds
are extracted again and the replay is rewritten.

- **Build.** Release build of rs `ecd5cc0` (main `336eca8`, which holds #171, plus #173, the
  usage ledger) on mnestic v0.19.4, binary sha256 `407b9a18cec37192…`. Server settings:
  `MINDGRAPH_CONTEXT_SOURCE_DEFAULT=on`, wiki autocompile and bibliographic enrichment off,
  `MINDGRAPH_LLM_USAGE_LOG` per world. Extraction models as in every bank run (the published
  BEAM-100K R5 block: Qwen 3.6 Plus on Epistemic and as the default, Haiku 5.5 on the other
  layers and ontology, GPT-5.5 fallback, reasoning off, provider sort by throughput,
  `text-embedding-3-small`).
- **Machine.** Fly app `mindgraph-bench-rig` (4 vCPU, 8 GB), each world on its own server, port
  and database under `/data/bank5/<world id>`, at most three at a time. The databases are kept.
- **Worlds.** The committed nine (`scenarios/diagnostic/natural-bank-20261112`); public hashes
  match the fourth run's rows.
- **Live run.** MindGraph arm only (`mindgraph-natural`, `natural`, `automatic-passive`), tested
  agent `openai/gpt-5.4-mini` (`strong-model`), one trial per world. Adapter settings as in the
  fourth run except `chunk_limit: null` (the adapter now omits the field; rows record `null`).
  Reads under the server's 256-token text minimum (the recursive 100-token reuse reads) still
  send `chunk_limit: 0`, as in every earlier run. Runs `bank5-20261115-<world id>`. One recursive
  world first as a smoke test.
- **Replay** (`scripts/rd1-replay.py`). For each world, a server on its saved database (flag
  `on`); the live executor and prompts, with ingestion disabled and no `/clear`; each world read
  three ways (field omitted, explicit `0`, explicit `5`), three agent trials per arm, scored
  `natural-v1` (deterministic). Each distinct read is then repeated five times with
  `explain: true` to record `source_default.outcome`, windows shown, phase timings and
  wall-clock latency, and its text is compared with the scored read's.

| # | Prediction |
|---|---|
| 1 | **Gate.** The omitted-field arm's mean over the 27 trials (nine worlds, three trials) is at least 0.72 |
| 2 | The explicit-`0` arm is within 0.10 of 0.49 |
| 3 | The explicit-`5` arm is within 0.10 of 0.76 |
| 4 | Every 1,200-token read reports `applied` when the field is omitted, `opted_out` with `0` and `explicit` with `5` |
| 5 | p95 server time of a 1,200-token read with default windows is within 150 ms of the same read with `0` |

No prediction for the live single trials; they are reported for reference.

Cost. Estimate: extraction about $5.10 (the fourth run used 20.1M tokens over 516 sessions,
$5.07), nine preflight sentinels about $0.09, live agent about $0.03, replay agent about $0.14
(three arms, 54 calls each). Caps: $6.50 of extraction, enforced by the per-world limits used
before (3.2M tokens bitemporal, 2.3M recursive, 3.0M decision lineage), and $0.75 of agent
calls. Spend is measured from the OpenRouter balance before and after (usage $875.09 at the
start) and from the server's usage ledger; the run stops if the balance falls by more than
$7.50.

## RD1 acceptance: source text by default, field omitted — outcome (2026-11-15)

**The gate is missed by 0.004: the omitted-field arm scored 0.716 against 0.72.** The same
graphs read with an explicit `chunk_limit: 5` scored 0.717, so the default gives the same
result as the explicit request on these worlds. The 0.72 threshold was set on the fourth run's
graphs (five windows 0.76); on the new graphs the explicit request itself is below it.

All nine live trials were valid, with no failed extraction jobs. Every row records
`chunk_limit: null`. Raw rows, replay files, usage ledgers, scripts and logs are in
`results/raw/natural-bank-20261112-rd1/`; the replay script is `scripts/rd1-replay.py`. The
nine saved graphs are on the rig's volume (`/data/bank5/<world id>/db`).

### Replay: the same graphs read three ways

Three agent trials per arm per world, `natural-v1`, deterministic. "Windows" are transcript
windows: with the field omitted the server sizes them for the budget (480 characters at 1,200
tokens); an explicit request gets the configured 2,000.

| Arm | Bitemporal (n=9) | Recursive (n=9) | Decision lineage (n=9) | All (n=27) |
|---|---:|---:|---:|---:|
| Field omitted (default: 5 windows of 480 characters) | 0.92 | 0.39 | 0.84 | **0.716** |
| `chunk_limit: 0` | 0.98 | 0.39 | 0.49 | 0.620 |
| `chunk_limit: 5` (windows of 2,000 characters) | 0.92 | 0.37 | 0.87 | 0.717 |

| World | Omitted | 0 | 5 |
|---|---:|---:|---:|
| bitemporal-20261112-00 | 0.92 | 0.97 | 0.94 |
| bitemporal-20261112-03 | 1.00 | 1.00 | 0.97 |
| bitemporal-20261112-06 | 0.83 | 0.97 | 0.83 |
| recursive-20261112-00 | 0.42 | 0.40 | 0.42 |
| recursive-20261112-03 | 0.50 | 0.50 | 0.50 |
| recursive-20261112-06 | 0.24 | 0.27 | 0.19 |
| decision-lineage-20261112-00 | 0.60 | 0.40 | 0.60 |
| decision-lineage-20261112-03 | 1.00 | 0.67 | 1.00 |
| decision-lineage-20261112-06 | 0.93 | 0.40 | 1.00 |

| # | Prediction | Outcome |
|---|---|---|
| 1 | **Gate:** omitted-field arm at least 0.72 | **Missed (0.716)** |
| 2 | `0` within 0.10 of 0.49 | Missed (0.620) |
| 3 | `5` within 0.10 of 0.76 | Held (0.717) |
| 4 | Every 1,200-token read: `applied` omitted, `opted_out` with 0, `explicit` with 5 | Held (90 of 90 repeats in each arm; the 100-token item reads, which send 0, `opted_out` in 140 of 140) |
| 5 | p95 server time with default windows within 150 ms of the read with 0 | Held (+65 ms; +46 ms without the query-embedding call) |

Reading it:

- **The default does what it was built to do.** With the field omitted, every 1,200-token
  read got windows (`applied`), and it scored the same as asking for five (0.716 and 0.717).
  The smaller window does not matter here: these sessions are one or two sentences, so a
  window's text was 91 to 481 characters (median 195) under either size, and 8 of the 18
  first-trial 1,200-token contexts were byte-identical between the two arms.
- **What windows add is decision lineage** (0.49 → 0.84). That is the family whose answer
  needs several sessions' exact wording.
- **Without windows the graph alone now does better than before** (0.62 against 0.49 on the
  fourth run's graphs), almost entirely in bitemporal (0.98 against 0.60). On these graphs
  windows cost bitemporal a little (0.92 against 0.98; in world 06, 0.83 in each of the three
  trials with windows against 0.97 without). Not yet read.
- **Recursive does not move** (0.37 to 0.39): its two 100-token reuse reads carry no
  transcript in any arm, as before.
- **Resolution.** The tested agent is close to deterministic (most worlds give the same score
  in all three trials), so each arm rests on nine contexts. A difference of 0.004 against the
  threshold, or 0.001 between the omitted and explicit-5 arms, is far below what this design
  can resolve.

Windows in the scored 1,200-token contexts (54 per arm): five in 30, four in 9, three in 3,
two in 12, identical counts with the field omitted and with 5. Rendered size of a
1,200-token read: median 1,034 tokens omitted, 1,044 with 0, 1,029 with 5. Each distinct read
was repeated five times with `explain: true`; its text matched the scored read every time
(3 of 82 distinct reads had returned two different texts across the scored trials).

### Latency of a 1,200-token read

From the server's phase timings, 90 warm reads per arm (18 distinct reads, five repeats,
arms interleaved). The replay ran alone on the rig (02:39–02:47 UTC, load average under
0.6, no other session).

| Arm | Total p50 | Total p95 | Without query embedding p50 | p95 | Chunk search p50 | p95 |
|---|---:|---:|---:|---:|---:|---:|
| Field omitted (default windows) | 342 | 437 | 169 | 196 | 41 | 47 |
| `0` | 295 | 373 | 126 | 150 | 0 | 0 |
| `5` | 344 | 398 | 170 | 197 | 41 | 48 |

Milliseconds. The query embedding is a network call to the embedding provider (p50 about
167 ms in every arm, p95 226 to 272 ms) and is most of the spread at p95; without it the
default adds 43 ms at p50 and 46 ms at p95, of which the chunk search is 41 and 47. Wall-clock
from the client was within 5 ms of the server's total. For comparison, on BEAM (400
questions, 8,000-token reads) the chunk search was p50 63 / p95 104 ms and the total p95 443
ms without windows against 545 ms with default windows.

### Live single trials, for reference

| World | Fourth run (12 windows requested) | This run (field omitted) |
|---|---:|---:|
| bitemporal-20261112-00 | 0.92 | 1.00 |
| bitemporal-20261112-03 | 1.00 | 1.00 |
| bitemporal-20261112-06 | 1.00 | 1.00 |
| recursive-20261112-00 | 0.50 | 0.42 |
| recursive-20261112-03 | 0.50 | 0.75 |
| recursive-20261112-06 | 0.50 | 0.35 |
| decision-lineage-20261112-00 | 1.00 | 0.60 |
| decision-lineage-20261112-03 | 1.00 | 1.00 |
| decision-lineage-20261112-06 | 0.80 | 1.00 |
| **Mean** | **0.80** | **0.79** |

By family: bitemporal 1.00, recursive 0.51, decision lineage 0.87. Every live 1,200-token
context held windows (two to five).

### Cost

From the server's usage ledger (one line per model call, `MINDGRAPH_LLM_USAGE_LOG`, nine
worlds including the preflight sentinels):

| Kind | Requests | Prompt tokens | Completion tokens | Cached | Cost |
|---|---:|---:|---:|---:|---:|
| `extraction_pass` | 2,642 | 18,067,047 | 2,334,339 | 0 | $5.120 |
| `claim_review` | 94 | 94,989 | 14,255 | 0 | $0.059 |
| `embedding` | 2,412 | not reported | | | not priced |
| **All** | 5,148 | 18,162,036 | 2,348,594 | 0 | **$5.179** |

| Extraction layer | Requests | Prompt | Completion | Cost |
|---|---:|---:|---:|---:|
| Epistemic | 526 | 5,686,968 | 517,130 | $2.848 |
| Reality | 535 | 3,266,264 | 579,312 | $0.742 |
| Intent | 527 | 3,348,534 | 408,024 | $0.539 |
| Action | 525 | 2,749,547 | 469,808 | $0.510 |
| Memory | 529 | 3,015,734 | 360,065 | $0.482 |

No line has kind `other` and no extraction line lacks a layer. Two calls escalated to the
GPT-5.5 fallback ($0.128). By model: Qwen 3.6 Plus $2.907, Haiku 5.5 $2.144. The reads in the
replay made only embedding calls (876).

Extraction came to 20.5M tokens (the fourth run: 20.1M). Tested agent: live $0.027, replay
$0.148. **Total about $5.35** against an estimate of $5.40
and caps of $6.50 (extraction) and $0.75 (agent). The OpenRouter balance fell $0.498 over the
first world, matching the ledger ($0.494 plus $0.004 of agent); over the whole run it fell
$7.49, but from the first world on another job shared the account (it moved $2.13 while this
run was idle), so the ledger is the measure.
