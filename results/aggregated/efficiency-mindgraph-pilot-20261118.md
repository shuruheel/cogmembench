# MindGraph on the efficiency tier: one-group pilot (2026-11-18)

Owner go-ahead 2026-11-18 ("You have my go-ahead for the remaining sweeps"; "Please proceed").
First real use of shared group ingestion (`run-budget-sweep --shared-ingestion`).

## Result in one line

MindGraph scores 0.16 to 0.19 at 300 to 2,400 tokens, no better than keyword search (0.20 to
0.25), against 0.97 for the full transcript. On the five fields that need the nickname
followed to the incident's sessions, MindGraph got 1 of 240 field checks right (12 worlds x 4
budgets x 5 fields); keyword search got 15 of 240.

## Setup

- Worlds: history group `efficiency-decision_lineage-20261112-g01` of the efficiency tier
  (`efficiency-controls-sweep-20261118.md`): 12 decision-lineage worlds (4 easy, 4 medium,
  4 hard) sharing one 48,288-token history of 1,532 one-event sessions.
- MindGraph: release build of rs `e1ed7ea`, binary sha256 `6d6be2214e9cd92c…`, extraction models
  as in the published bank runs (Qwen 3.6 Plus default and Epistemic, Haiku 5.5 on the other
  layers and ontology, GPT-5.5 fallback, reasoning off, provider sort by throughput,
  `text-embedding-3-small`), `MINDGRAPH_CONTEXT_SOURCE_DEFAULT=on`, wiki autocompile and
  bibliographic enrichment off. One server extracted the history once; the database was saved
  and each member's reads at all four budgets ran on a copy (shared ingestion).
- Reader `strong-model` (gpt-5.4-mini), natural mode, silent observation turns, natural-v2,
  k fill (8, 16, 32, 64). The reader has no qualification record.
- Controls rerun on the same 12 worlds in the same sweep.

## Prediction (registered before the run)

MindGraph at 1,200 tokens 0.20 to 0.40 (point 0.30); above keyword by less than 0.15 at every
budget; below 0.50 at every budget; rising by under 0.10 from 300 to 2,400. **Result: 0.19 at
1,200, below keyword at every budget.** The low end of the prediction failed: MindGraph did not
beat keyword search at all. The other two parts held.

## Accuracy by read budget (12 worlds)

| Arm | 300 | 600 | 1,200 | 2,400 |
|---|---:|---:|---:|---:|
| MindGraph | 0.16 (247 tok) | 0.17 (498) | 0.19 (1,034) | 0.17 (2,170) |
| Keyword search | 0.20 (250) | 0.21 (559) | 0.21 (1,049) | 0.25 (2,029) |
| Dense search | 0.16 (299) | 0.09 (591) | 0.06 (1,198) | 0.05 (2,390) |
| Transcript cut to the budget | 0.23 | 0.19 | 0.19 | 0.27 |
| Stateless | 0.00 | | | |
| Full transcript (48,288 tok) | 0.97 | | | |

Field by field (correct out of 12 worlds; decision-lineage worlds score six fields):

| Arm, budget | evidence | decision | action | constraint | outcome | assumption / risk |
|---|---:|---:|---:|---:|---:|---:|
| MindGraph 300 | 11 | 0 | 0 | 0 | 0 | 0 / 0 |
| MindGraph 1,200 | 12 | 1 | 0 | 0 | 0 | 0 / 0 |
| MindGraph 2,400 | 12 | 0 | 0 | 0 | 0 | 0 / 0 |
| Keyword 1,200 | 12 | 0 | 0 | 1 | 0 | 1 / 1 |
| Keyword 2,400 | 12 | 1 | 0 | 2 | 0 | 2 / 2 |
| Dense 1,200 | 4 | 0 | 0 | 0 | 0 | 0 / 0 |

Every arm that reads memory gets the `evidence` field, the observation sentence that shares
words with the question. Almost nothing gets the rest. A typical MindGraph answer resolves the
nickname ("The team refers to incident-20261212-36 as 'Pine Jetty'") and then answers
"unknown" for decision, action and outcome: the graph links the alias to the incident id but its
read does not bring back the sessions where the decision was made.

## Cost

| Item | USD |
|---|---:|
| History extraction, once (14,150 model calls, from the server's usage ledger) | 14.65 |
| Agent reads, all arms, three attempts | 0.74 |
| Embeddings (dense control) | about 0.05 |
| **Total** | **about 15.45** |

Estimate was $15.74. The per-session extraction rate ($0.0096) matched the estimate's rate
($0.0097). Without shared ingestion the same pilot was estimated at $713.90.

Cost per correct answer at 1,200 tokens: MindGraph about $6.54 ($14.65 extraction over 12
reads, accuracy 0.19), against $0.0094 for the full transcript. The sweep report shows
MindGraph's extraction as "unknown" because the ledger was not passed with `--usage-ledger`.

## Attempts

1. Every extraction call returned HTTP 404: the server was given
   `MINDGRAPH_LLM_BASE_URL=https://openrouter.ai/api/v1`, and it appends `/v1/chat/completions`
   itself. The right value is `https://openrouter.ai/api`. 38 control calls were also refused
   by too-tight per-run caps, fixed in overlay #116. Spend: $0.14 of agent calls.
2. Extraction and the snapshot completed. The sweep stopped before the members because free
   disk fell under the 1 GiB guard (other work on the machine). Spend: $14.65 extraction, $0.20
   agent.
3. Same sweep id: the saved snapshot was reused (no extraction), controls rerun, members read.
   Spend: $0.40 agent.

One claim-review call got a provider HTTP 520; four claim pairs got no edges.

## What this means

- The efficiency tier finds a real gap: the answer is in the history (0.97), search cannot
  reach it (0.21), and neither can MindGraph today (0.19).
- The failure is specific: alias resolution works, but the read stops at the incident id and
  does not pull the decision sessions. This is the same symptom as the nickname bank worlds
  (MindGraph 0.33, keyword 0.27, full transcript 1.00) and is the RD3/RD4 subject-resolution
  and graph-leg work.
- Running the other two decision-lineage groups (about $31) would tighten the interval on a
  result near zero on the substantive fields. It is not needed to reach this conclusion.

Raw rows, evaluations, the sweep manifest, the usage ledger and the saved history graph are in
`~/.local/share/cogmembench/runs/eff-mg-pilot-20261118/` and
`~/.local/share/cogmembench/graphs/efficiency-decision_lineage-20261112-g01/`.
