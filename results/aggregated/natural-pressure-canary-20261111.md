# Natural-mode canary on a pressured recursive world — 2026-11-11

## Status

One world, one repetition, four arms. It checks that the recursive family's new background
history (overlay #28) does what it was built to do with a real model, and gives a first look
at MindGraph on a recursive world that a pasted transcript cannot hold. Every cell is a
single trial: leads, not measurements.

## Design

- World: `scenarios/diagnostic/natural-pressure-canary-20261111.jsonl` (sha256
  `e97b738f4ce9d189…`): `recursive-20261111-00`, easy tier, generated with
  `--history-pressure tiered`. It is the incident of the earlier canaries with two sibling
  incidents between its evidence and the derive checkpoint and two background events before
  each reuse checkpoint: 31 sessions, 2,288 observed tokens (671 its own).
- Arms: stateless, matched transcript, full transcript, automatic capture through
  `mindgraph-natural` (operating mode `natural`, silent observation turns).
- Tested agent: `openai/gpt-5.4-mini` via OpenRouter (`strong-model`).
- MindGraph: debug build of rs `e3f2f2e` (main `a34f280` with #143, plus the two commits of
  #146), binary sha256 `4c5236c1cdf6003c…`, throwaway loopback server, wiki autocompile and
  bibliographic enrichment off, extraction models as in the earlier canaries.
- Run: `natural-canary-20261111h`.

## Predictions, registered before the run

| # | Prediction |
|---|---|
| 1 | The full transcript answers at least 0.8 of the world (stated answer accuracy) |
| 2 | The matched transcript gets the derive checkpoint wrong: its 1,200 most recent tokens are the sibling incidents |
| 3 | The matched transcript gets the first reuse checkpoint wrong: its 100 most recent tokens are background, not the stored conclusion |
| 4 | MindGraph gets the derive root cause and remediation right. No prediction on the root service |

Estimate: about $0.35 (31 sessions of extraction at about one cent each, a preflight sentinel,
about 16 agent calls). Cap $0.50, enforced by an extraction limit of 1,600,000 tokens and an
agent limit of $0.05.

## Outcome

All four MindGraph-arm checkpoints and the two cheaper arms ran in `natural-canary-20261111h`.
The full-transcript arm was refused there by the agent cost limit I had set ($0.05, checked
against a conservative upper bound per request); it was re-run alone as
`natural-canary-20261111i` with a $0.20 limit and no other change.

| # | Prediction | Outcome |
|---|---|---|
| 1 | The full transcript answers at least 0.8 of the world | Held: 0.875 |
| 2 | The matched transcript gets the derive checkpoint wrong | Held: "unknown" on all three fields |
| 3 | The matched transcript gets the first reuse checkpoint wrong | Held: it answered with the background incident (`gateway-41634b`) |
| 4 | MindGraph gets the derive root cause and remediation right | Held on reading the answer; the scorer credits only the remediation |

Scores (single trials):

| Arm | Stated | Strict |
|---|---:|---:|
| stateless | 0.06 | 0.00 |
| matched transcript | 0.19 | 0.06 |
| full transcript | 0.88 | 0.52 |
| automatic (MindGraph) | 0.15 | 0.15 |

What each arm answered:

| Checkpoint | Matched transcript | Full transcript | MindGraph |
|---|---|---|---|
| derive | unknown | correct | cause and remediation correct; root service `catalog-983` (the namespace, not `cache-473006`) |
| reuse | the background incident | correct | reused its stored conclusion, wrong service included |
| repair | service, cause and remediation correct | correct | unknown |
| reuse (repaired) | wrong | correct | unknown |

## What the run shows about the benchmark

- **The background history does its job.** Unpressured, both transcript arms answered 0.94 of
  this incident. Here the full transcript still answers it and the budget-matched transcript
  falls to 0.19.
- **The reuse gap works.** With two background events before it, the matched transcript no
  longer finds the stored conclusion at the reuse checkpoint; MindGraph does, in 61 tokens.
- **The repair checkpoint is still answerable from recency.** The forensic correction is one
  self-contained 77-token message ten logical days before the question, so the matched
  transcript holds it. Background between the correction and the repair question would close
  this, as it did for reuse.
- **`basis` is not reachable by wording.** The full transcript answered "Matched failure
  signature to the previously derived conclusion…" and was not credited at either reuse
  checkpoint; no arm was. The gold values are "stored conclusion" and "revised conclusion",
  which the question does not state. This caps an honest arm at 0.875 on this world.
- **The stated rule still rejects a correct cause.** MindGraph's "poisoned cache entries
  causing invalid payloads on cache hits in catalog-983" is not credited against "poisoned
  cache entries in namespace catalog-983".

## What the run shows about MindGraph

One world; leads to test on more worlds, not measurements.

- **Selection by subject held up.** With two sibling incidents in the graph, the derive
  context names the target incident 16 times and the siblings 3 times.
- **Derive: the namespace is taken for the service.** The context quotes shard 1 twice (once
  under an item, once as a transcript window) and carries shards 4 and 5. Shards 2, 3 and 6
  appear only as "Event — incident… with diagnostic shard 3 examined as part of it". Both
  transcript windows repeat sentences already quoted under items, with their telemetry.
- **Repair: half of one message.** The context holds the first and last sentences of the
  correction ("…shard 1… is rejected", "…must be revised"), each quoted under a top-ranked
  item. The two sentences between them, which name the replacement service, the corrected
  cause and the remediation, are absent. The two transcript windows are the derive and reuse
  sessions, which restate the conclusion already shown as items. The whole correction is 77
  tokens.
- **A "later statement" marker joined two incidents.** The target's remediation-catalog claim
  is marked "[later statement 2030-01-30: Remediation catalog mapping for
  incident-21261114-01]". The marker is meant for the same subject stated again with a
  different value; these are two incidents.

The repair failure and the wasted windows point at one change: choose transcript windows from
the source messages of the top-ranked items, and skip text already quoted. Not built; to be
tested against more than one world.

## Cost

| Item | USD |
|---|---:|
| Extraction, run h (31 sessions; 1,070,016 input and 158,773 output tokens) | ≈ 0.31 |
| Preflight sentinel | ≈ 0.01 |
| Tested agent, run h (16 calls) | 0.015 |
| Tested agent, run i (5 calls) | 0.006 |
| **Total** | **≈ 0.34** |

Extraction is priced by scaling the earlier canaries' cost per token (job telemetry at the
BEAM R5 price table), not read from a billing record. Five of 36 requests to the Epistemic
model failed and were retried; no job reported an error. Estimate: about $0.35; cap $0.50.

The graph of run h is kept (`canary-db-h` in the session scratchpad) as the first saved graph
for replay.

## Follow-up: transcript windows from the sources of the top items — 2026-11-11

The change named above was built as rs #147: transcript windows are admitted in the order of
the highest-ranked item that cites each chunk as its source, instead of chunk-search order.
Only chunks the search already returned are used.

Offline check, no extraction: ten saved questions on four saved graphs (runs e, f, g and this
run's h), build of rs main `09ebf8f` against #147, then the tested agent five times on each
context that changed. The recursive questions were read as of the day before their
checkpoint.

| Question (graph) | Transcript windows | Agent, five answers |
|---|---|---|
| repair (h, pressured) | derive, reuse → derive, correction | service, cause and remediation correct: 0 of 5 → 5 of 5 |
| repair (f) | derive, reuse → derive, correction | all three correct 5 of 5 (before: cause 5, service 1) |
| derive (h, pressured) | shards 1, 2 → shards 1, 5 | root service correct: 1 of 5 → 4 of 5 |
| derive (f) | shards 1, 2 → alert, shard 4 | root service correct: 0 of 5 → 2 of 5 |
| repair (g, bitemporal) | 4 windows → 3 | both statements correct 5 of 5, as before |
| five other bitemporal reads (e, g) | text identical | not replayed |

"Before" for the two questions on graph f and the one on graph g comes from the earlier
replays of the same contexts (`natural-canary-rerun-20261110.md`); the two on graph h were
replayed on both builds here.

Limits: two worlds, saved graphs, five answers per cell; no live run on #147. In both derive
reads the window for shard 2, which the search had ranked high and no item cites, was dropped,
and the answers improved all the same.

Cost: 35 agent calls, $0.025. With the earlier replays ($0.061) that is $0.086 against the
$0.10 replay cap approved on 2026-11-11. These calls were not individually pre-registered.

## Second run: the corrected world on a build with rs #147 — pre-registration

- World: `scenarios/diagnostic/natural-pressure-canary-20261111b.jsonl` (sha256
  `708b2aeea0c5f41f…`): the same incident, generated after overlay #32. A read budget of
  background (14 events) now sits between the forensic correction and the repair checkpoint,
  and the reuse questions state the two `basis` values. 45 sessions, 3,513 observed tokens.
- Arms, tested agent and extraction models as in the first run.
- MindGraph: debug build of rs `9b33a92` (main `09ebf8f` with #143 and #146, plus the commit
  of #147), binary sha256 `27d5ffde0629673b…`.
- Run: `natural-canary-20261111j`.

| # | Prediction |
|---|---|
| 1 | MindGraph answers the repair checkpoint correctly on service, cause and remediation |
| 2 | MindGraph's stated answer accuracy is above the matched transcript's |
| 3 | The matched transcript no longer answers repair: its 1,200 most recent tokens are background |
| 4 | The full transcript still answers at least 0.8, and is credited for `basis` at both reuse checkpoints |

Estimate: about $0.50 (45 sessions of extraction, a preflight sentinel, about 16 agent calls).
Cap $0.65: extraction limit 2,200,000 tokens; the agent limit is set to $0.25 only because the
runner checks each request against a conservative upper bound (expected agent spend: $0.03).

## Second run: outcome

All four arms were valid in `natural-canary-20261111j`.

| # | Prediction | Outcome |
|---|---|---|
| 1 | MindGraph answers repair correctly on service, cause and remediation | Held, and the superseded conclusion too |
| 2 | MindGraph's stated accuracy is above the matched transcript's | Held: 0.56 against 0.06 |
| 3 | The matched transcript no longer answers repair | Held: it named a background service |
| 4 | The full transcript answers at least 0.8 and is credited for `basis` | Held: 1.00 |

| Arm | Stated | Strict |
|---|---:|---:|
| stateless | 0.13 | 0.13 |
| matched transcript | 0.06 | 0.06 |
| full transcript | 1.00 | 0.52 |
| automatic (MindGraph) | 0.56 | 0.44 |

MindGraph by checkpoint: derive correct on all three fields (`cache-473006`); repair correct
on all four; both 100-token reuse checkpoints "unknown".

What the run shows:

- **The two 1,200-token checkpoints are now answered.** In the first run derive had the wrong
  service and repair was "unknown". Between the runs: rs #147, and a world with more
  background. One trial each, so the change is a lead, not a measurement.
- **The 100-token reuse read rests on one item, and this time it was the wrong one.** Below
  the server's 256-token minimum the adapter returns the top-ranked item lines. In the first
  run that was the stored conclusion (61 tokens). Here it was the Event node for the incident
  itself, "stated in 8 sessions", whose line used the whole 100 tokens.
- **An "unknown" answer was stored and then outranked the repaired conclusion.** At the second
  reuse checkpoint the two items returned both record that the assistant had answered
  "unknown" at the first one. The correct repaired conclusion, stored one checkpoint earlier,
  was not returned.
- **`basis` is now guessable.** The stateless arm scored 0.13 by answering "stored conclusion"
  and "revised conclusion" with every other field "unknown": the question names the value.
  `basis` should count only when the conclusion it describes is right. Scoring is computed
  after the run, so stored rows can be re-scored.

Cost of the second run: extraction 1,576,846 input and 228,535 output tokens over 45 sessions,
about $0.46 at the first run's cost per token; preflight about $0.01; tested agent $0.017 (17
calls). About $0.48 against a $0.50 estimate and a $0.65 cap. The graph is kept
(`canary-db-j`).

Re-scored with the `basis` rule added afterwards (a `basis` counts only when the conclusion it
describes is right), the second run reads: stateless 0.00, matched transcript 0.00, full
transcript 1.00, MindGraph 0.50.
