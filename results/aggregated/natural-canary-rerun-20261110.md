# Natural-mode MindGraph canary, re-run after two server changes — 2026-11-10

## Status

A check of two server changes on the two canary worlds, one trial per world. It is **not** a
measurement: the findings are what the stored contexts contain, plus one small replay. Scores
are listed for completeness only. The first canary is in `natural-canary-20261110.md`.

## Design

- Worlds, tested agent, arm and extraction models as in the first canary; only the automatic
  arm was run.
- MindGraph: release build of rs `0779e09`, which is rs #139 (text rendering under tight
  budgets) plus the first commit of rs #140 (two extraction rules for session transcripts:
  store what an assistant's answer says; do not store a task request as knowledge).
- Runs: `natural-canary-20261110d` (recursive world) and `natural-canary-20261110e`
  (bitemporal world).

## Predictions, registered before the run

| # | Prediction | Outcome |
|---|---|---|
| 1 | The derive session produces a node carrying the conclusion's values | Held |
| 2 | No Flow, FlowStep or Decision comes from a task request | Mostly held |
| 3 | The repair context contains the replacement evidence | Failed |
| 4 | The bitemporal world still answers value, scope and repair | Failed on the current value |

## What the stored contexts showed

Recursive world (run d):

- **The conclusion is stored with its values.** A Summary, a Claim, an Observation and an
  Argument carry root service, root cause, remediation and confidence. The 100-token reuse
  checkpoint retrieved the Summary and the agent reused it; in the first canary it answered
  "unknown".
- **Task requests no longer become procedures.** The one Flow and one FlowStep left come from
  the remediation catalog. Residue: "Reuse the stored conclusion and return JSON…" was still
  stored as a Claim, a Preference and a Decision, and that Claim ranked first at the repair
  checkpoint.
- **The repair context still lacks the replacement evidence.** `gateway-473006` and
  certificate `edge-1023` were extracted (a Summary, an Option, two Claims, an Affordance) but
  ranked 31st to 39th of 40. Ranks 0 to 30 restate a few facts across node types: five nodes
  say the stored conclusion must be revised, four say shard 1 was rejected. Fourteen items fit
  in 1,200 tokens. This is ranking and duplication, not rendering.
- **The derive answer was wrong in this trial** (`frontend-473006`; the first canary derived
  `cache-473006` from the same world), so the reuse checkpoint reused a wrong conclusion.
- A direct 256-token read now returns two evidence lines under a short legend; before rs #139
  it returned the legend alone.

Bitemporal world (run e):

- Historical value and repair were answered correctly, as in the first canary.
- **The current value was answered "unknown — conflicting records".** The context held the
  35-day claim and its 70-day correction, ranked first and second. Three things differed from
  the first canary's context:
  1. **A spurious conflict block.** The extractor had linked two unrelated claims with a
     `Contradicts` edge marked `resolved`. The server rendered it as "[conflict: resolved] two
     statements disagree; which is correct is not recorded — confirm with the user", with both
     members marked "[conflict: unresolved]". Fixed in rs #141.
  2. **No "later statement" marker on the 35-day claim.** The marker pairs claims with the same
     subject and predicate. This run named the subject `3C479` in the original claim and
     `Mosaic Logs 3C479` in the correction, for all four log sources in the world. The first
     canary named them alike. Not fixed.
  3. **One generic sentence merged across 15 sessions.** "The earlier report is superseded"
     appears in every correction, about a different log source each time; it became one Claim
     "stated in 15 sessions", attributed to the first source's policy revision. Not fixed.

## Replay

The tested agent was asked the current-value question five times against each of three
contexts. No extraction was run; the graph is a copy of run e's database.

| Context | "70 days" (correct) |
|---|---:|
| As the agent saw it in run e | 1 of 5 |
| Same request, same server build, after the run ended | 2 of 5 |
| Same request, server with rs #141 | 5 of 5 |

So the conflict block alone explains the wrong answer in this world. The second row differs
from the first because sessions ingested after the checkpoint changed what the same request
returns (five transcript windows at the checkpoint, two afterwards).

## Scores (single trials)

| World | Arm | Strict | Stated |
|---|---|---:|---:|
| recursive | automatic (MindGraph), run d | 0.08 | 0.35 |
| bitemporal | automatic (MindGraph), run e | 0.08 | 0.75 |

First canary, for reference: recursive 0.17 / 0.17 (run c), bitemporal 0.50 / 0.83 (run b).

## What follows

- rs #141 (resolved contradictions are not conflicts) is independent of this benchmark.
- rs #140 gained a second commit that tightens the request rule for the residue above. It has
  not been run live and stays unmerged until a re-run shows the residue gone.
- Open in MindGraph, each seen in one world: near-duplicate restatements across node types
  crowd distinct evidence out of a tight budget; the restatement marker depends on the
  extractor naming a subject identically each time; identical generic sentences about
  different things are merged into one node; an as-of read loses transcript slots to chunks
  dated after the as-of date.

## Cost

| Item | USD |
|---|---:|
| Extraction, run d (12 sessions) | 0.12 |
| Extraction, run e (66 sessions) | 0.60 |
| Tested agent, runs d and e | 0.01 |
| Tested agent, replay (15 calls) | ≈ 0.02 |
| **Total** | **≈ 0.75** |

Extraction is priced from job telemetry at the BEAM R5 price table, not read from a billing
record. Pre-registered estimate: about $0.75, cap $1.50. The replay was not in the
pre-registration.

## Second re-run — 2026-11-11

Same two worlds and arm, one trial each, on a release build of rs `9bdb387`: main with #139,
plus #141 (resolved contradictions are not conflicts) and both commits of #140 (the second
tightens the request rule). Runs `natural-canary-20261111f` (recursive) and
`natural-canary-20261111g` (bitemporal).

| # | Prediction, registered before the run | Outcome |
|---|---|---|
| 1 | No Claim, Preference or Decision comes from "Reuse the stored conclusion…" | Held |
| 2 | The stored conclusion still carries its values | Held |
| 3 | No conflict block appears for a resolved pair | Held |

What the stored contexts and the graph showed:

- **Request residue.** No Flow or FlowStep, and nothing from the reuse request. Two nodes that
  only report a request remain: a Claim ("User asked the assistant to derive and store the
  incident conclusion as JSON") and a Decision ("User asked the assistant to repair the
  incident conclusion…"). Asked again after the run, the repair question ranks that Decision
  first.
- **Reuse.** Both 100-token reuse checkpoints retrieved a node carrying the stored
  conclusion's values. At the second one that is still the original conclusion: the repair
  answer was "unknown", so there was no revised conclusion to store.
- **Bitemporal world.** Current value, historical value and repair were all answered
  correctly. The context carried the "later statement" marker again: this run named the
  subject alike in the original claim and the correction. No conflict block appeared; whether
  the extractor produced a resolved pair this time was not checked, so #141 rests on its tests
  and the replay above, not on this run.
- **Derive was wrong again** (`frontend-473006`, root cause "unknown"), so the reuse
  checkpoints reused a wrong conclusion. This is retrieval, not extraction: 14 nodes name
  `cache-473006` and all four cache shards were extracted, but none ranked into the 15 items
  of the derive context. Across the four runs of this world the derive answer follows that
  context: one cache line present and plain (run c, correct), present inside a conflict block
  (run d, wrong), absent (run f, wrong).
- **The repair context still lacks the replacement evidence**, as expected: no change in this
  build addresses it.

Offline check on a copy of run f's database (no extraction):

- For the repair question asked after the run (so the repair session itself is included),
  the 31 directly retrieved nodes restate five things (the old
  conclusion, the repaired one, the instruction to revise, the reuse, the rejected shard).
  The replacement evidence is not among them. It arrives through graph expansion, at ranks
  34 and 36 of 40, and expansion nodes are ordered after every direct hit.
- Demoting near-duplicates does not fix it. At the server's existing redundancy threshold
  (cosine 0.95) nothing is demoted; at 0.80 the first replacement node reaches rank 19, still
  outside the 14 items that fit; it reaches rank 11 only at 0.70, where different statements
  are merged. Word overlap behaves the same way.
- `rerank: true` and a larger expansion limit left the ranks unchanged.
- A rough count in run f's graph: 101 of 159 content nodes sit in 25 groups with word overlap
  of 0.6 or more.

Scores (single trials): recursive 0.15 strict / 0.21 stated; bitemporal 0.17 strict / 0.83
stated.

Cost: extraction $0.12 (run f) and $0.59 (run g), tested agent $0.01; about $0.72 against a
$0.75 estimate and a $1.00 cap.

## Offline follow-up — 2026-11-11

No extraction and no agent calls: the same request was sent to a build of rs main (`6ec8b2b`,
with #139, #140 and #141 merged) and to a build of rs #143, each on copies of the saved graphs
of runs e, f and g. 40 nodes, 1,200 tokens. The recursive questions were asked as of the day
before their checkpoint session, so that session's own nodes are excluded.

**Correction to the offline check above.** "`rerank: true` … left the ranks unchanged" was
measured on a server started without `MINDGRAPH_RERANK`, where the request field does nothing.
Repeated with `MINDGRAPH_RERANK=fused`: the rerank runs (34 candidates) and moves the first
replacement node from rank 32 to 31. The conclusion stands; the earlier basis for it did not.

What was ruled out, on run f's graph:

- Placing each expansion node next to the direct hit that led to it. The parents of the
  replacement evidence rank 15th and 30th; 14 items fit.
- The frontier rerank, as corrected above.

What the restatements share is their source. For the repair question the 31 direct hits come
from 6 transcript sentences; for the derive question 26 of 30 come from 9. Each sentence was
extracted into several items of different types, and they rank together.

rs #143 changes the text rendering under a tight budget only: the top of the ranking keeps
its order and detail; after that, every source sentence gets an item before any sentence gets
a second one; items carrying a time marker are never held back. The JSON order is unchanged.

| Question (graph) | What the answer needs | main | rs #143 |
|---|---|---|---|
| repair (f) | mentions of `gateway-473006` / `edge-1023` | 0 / 0 | 3 / 4 |
| derive (f) | mentions of `cache-473006`; evidence shards present | 0; 2 of 6 | 1; 4 of 6 |
| current value (e, g) | both values and the markers that were there | present | present |
| historical value (e, g) | the earlier value only | — | identical text |
| repair (e, g) | dependent decision, independent constraint | present | present |

Limits of this check:

- It shows what the contexts contain, not what the tested agent answers. That needs agent
  calls, which were not run.
- The repair context on #143 still lacks the replacement remediation ("rotate gateway
  certificate edge-1023").
- On the current-value question of run g, four restatements of the two answer sentences were
  replaced by one related item and three items about other log sources. The answer-bearing
  items and their markers remain.
- The derive response differed between server starts by one swap of adjacent ranks (7 and 8),
  on both builds: retrieval order is not fully stable across restarts.

## Agent replay — 2026-11-11

The tested agent was asked each question five times against the saved context of each build
(the `main` and `rs #143` columns of the table above; recursive questions on run f's graph,
bitemporal questions on run g's). No extraction and no server: the contexts are the saved
responses. 50 calls.

Predictions, registered before the replay:

| # | Prediction | Outcome |
|---|---|---|
| 1 | On #143 the repair answer names `gateway-473006` and the expired certificate in at least 4 of 5; main answers "unknown" | Missed on the service field |
| 2 | On #143 the derive answer names `cache-473006` in at least 3 of 5; main answers `frontend-473006` | Missed |
| 3 | The bitemporal current value is "70 days" at the same rate on both builds | Held |

| Question | Field | main | rs #143 |
|---|---|---:|---:|
| recursive derive | root cause and remediation correct | 0 of 5 | 4 of 5 |
| recursive derive | root service `cache-473006` | 0 of 5 | 0 of 5 |
| recursive repair | root cause "expired upstream certificate edge-1023" | 0 of 5 | 5 of 5 |
| recursive repair | root service `gateway-473006` | 0 of 5 | 1 of 5 |
| bitemporal current value | "70 days" | 5 of 5 | 5 of 5 |
| bitemporal historical value | "35 days" | 5 of 5 | 5 of 5 |
| bitemporal repair | both statements | 5 of 5 | 5 of 5 |

What the answers on #143 say:

- **Derive.** Four answers give the cache namespace `catalog-983` as the root service, with
  the right cause and remediation; one repeats main's answer. The context names
  `cache-473006` once, inside a claim about `catalog-983`. Of its 16 items, 6 are distractor
  telemetry. The sentence that names the path to the service (shard 2) has no claim among the
  retrieved nodes, only the entity `frontend-473006`.
- **Repair.** All five give the right cause and a remediation on `gateway-473006` ("renew or
  replace certificate edge-1023"; the expected wording is "rotate gateway certificate
  edge-1023"). The service field is "unknown" in three, `frontend-473006` in one. The context
  holds the inspection and the corrected signature, not the remediation sentence, and two of
  its transcript windows repeat the rejected conclusion.

rs #143 was merged on this evidence: no answer got worse and the recursive answers got
better. The two misses are about how much better.

Limits: one saved graph per world; five answers per cell; the recursive contexts were read as
of the day before their checkpoint, which in the derive case returns no transcript windows
(a live read returns two).

## Two budget defects found while reading the replay — 2026-11-11

Both are in the server and neither is specific to this benchmark. Fixed in rs #146 (open when this was written).

1. **Unused reserve.** The text rendering holds 30% of the token budget for transcript
   windows. When none were retrieved the reserve was never spent: the derive read above used
   862 of 1,200 tokens while omitting 23 of 39 nodes. The reserve is now capped at what the
   retrieved windows can use.
2. **As-of reads lost their transcript windows.** The chunk search returned `chunk_limit`
   results and the time filter ran afterwards, so chunks stated after the as-of date took the
   slots. The search is now over-fetched under a time filter, as the node search already was.

Same saved graphs and requests, build of #143 against a build with both fixes:

| Question (graph) | Transcript windows | Tokens used of 1,200 |
|---|---|---|
| derive (f) | 0 → 2 | 862 → 1,130 |
| repair (f) | 2 → 2 | 1,106 → 1,106 (same text) |
| current value (e) | 2 → 5 | 974 → 1,183 |
| current value (g) | 2 → 5 | 949 → 1,179 |
| historical value (e) | 1 → 2 | 859 → 916 |
| historical value (g) | 1 → 1 | 912 → 966 |

Replay on the new contexts, five answers each, 25 calls:

- Bitemporal current value (e and g), historical value (g) and repair (g): all 20 answers
  correct.
- Derive: the context now carries the shard sentences that name `cache-473006` (mentions 1 →
  3). Four of five answers name the poisoned cache on `cache-473006` / `catalog-983` as the
  cause and give the right remediation. All five give `frontend-473006` as the root service:
  the service where the incident was reported, which the context names eight times against
  three for `cache-473006`. The two transcript windows are shards 1 and 2 as stated, so the
  evidence for the service is in the context; the answer does not use it.

A variant was tried and dropped: applying the one-item-per-sentence order of #143 from the
top of the ranking instead of after it. It halves the mentions of `frontend-473006` (8 to 4)
but spends the full-detail items on distractor telemetry. Derive got worse (cause right in 2
of 5, was 4 of 5; `cache-473006` named once); repair and the two current-value questions
were unchanged. 20 calls.

Limits:

- Neither defect changed what a live run saw at a checkpoint. There, no later transcript
  exists to take a slot, and the windows that are retrieved use the reserve. The fixes change
  as-of reads of a graph that has grown since, and reads of a graph with no transcripts.
- The historical read of run g still returns one window: 14 of the 15 over-fetched chunks
  were stated after the as-of date. Over-fetching by a fixed factor does not fill the slots
  in a graph where most transcripts are later than the date asked about.

## Why no third live run

The replay predicts what a live run of this world would show on #143: the cause and
remediation recovered, the root service still wrong at both derive and repair. A live run
would re-sample extraction once at about $0.13 without testing a change that needs
extraction. What still decides the service field is upstream of rendering: one transcript
sentence is stored as several items, distractor telemetry is stored as claims and ranks
above the diagnostic sentences, and the top of the ranking restates the alert.

## Cost of this follow-up

| Item | USD |
|---|---:|
| Tested agent, replay of main and #143 (50 calls) | 0.034 |
| Tested agent, replay of the two fixes (25 calls) | 0.015 |
| Tested agent, replay of the dropped variant (20 calls) | 0.012 |
| **Total** | **0.061** |

Pre-registered: about $0.05, cap $0.10, for 50 calls. The later 45 calls were not in the
pre-registration; the total stayed inside the cap.
