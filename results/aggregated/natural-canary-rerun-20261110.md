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
