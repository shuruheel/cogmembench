# MindGraph vs Supermemory on the decision-lineage efficiency tier (three history groups)

Run 2026-12-03 (groups `g00`, `g02`) and 2026-12-07 (group `g01`). Written by MindGraph's
authors, who build this benchmark and use it to improve MindGraph. Every trial row, log and
report behind these numbers is published (see [Data](#data)); the worlds regenerate byte for
byte from a public command.

## Where MindGraph loses

- **At the smallest read budget (300 tokens), MindGraph scores 0.09.** That is below both
  Supermemory (0.18) and plain keyword search (0.19), and it trails Supermemory in all three
  groups (3–19–14 worlds). We have not diagnosed why.
- **Against pasting the whole transcript, MindGraph loses on accuracy.** The transcript scores
  0.94–0.96; MindGraph's best is 0.66. The transcript is 48,000 tokens, 20 to 160 times the read
  budgets, and fits easily in the reader's 400,000-token window.
- **Pasting is also cheaper per correct answer for most usage.** That holds until a history has
  been read about 3,200–3,600 times (1,200-token budget). In this benchmark a history is read a
  few dozen times, which makes MindGraph about 200 times more expensive per correct answer than
  the transcript.
- **Ingestion is expensive and slow.** Ingesting one history cost MindGraph $16.26–$16.36 and
  about three hours. Supermemory cost at least $0.26, a lower bound because its API does not
  report processing cost, and was ready in about 18–25 minutes (median wait for processing on `g00` and `g02`).

## Where MindGraph leads

Each history group is 12 worlds sharing one 48,000-token history (about 1,530 short sessions).
Results are one trial per world, 36 worlds in all, deterministic `answer_accuracy`, read by
`openai/gpt-5.4-mini`.

| Read budget (tokens) | MindGraph | Supermemory | Keyword search | MindGraph − Supermemory | Worlds W–L–T | Groups ahead |
|---:|---:|---:|---:|---:|---:|---:|
| 300 | 0.095 | 0.180 | 0.190 | −0.085 | 3–19–14 | 0 of 3 |
| 600 | 0.378 | 0.204 | 0.183 | +0.175 | 25–7–4 | 2 of 3 |
| 1,200 | 0.662 | 0.241 | 0.166 | +0.421 | 33–2–1 | 3 of 3 |
| 2,400 | 0.637 | 0.239 | 0.203 | +0.398 | 34–1–1 | 3 of 3 |
| Whole transcript (48,288 tokens) | 0.94–0.96 | | | | | |

Per-group differences, MindGraph − Supermemory:

| Budget | `g00` | `g01` | `g02` |
|---:|---:|---:|---:|
| 300 | −0.021 | −0.075 | −0.159 |
| 600 | −0.010 | +0.262 | +0.273 |
| 1,200 | +0.348 | +0.492 | +0.423 |
| 2,400 | +0.387 | +0.388 | +0.417 |

At 1,200 tokens, three agent trials per world on the saved ingestion give MindGraph 0.626
(groups 0.618 / 0.638 / 0.623) and Supermemory 0.280 (0.314 / 0.246 / 0.281).

**Supermemory with more search results.** Supermemory's default asks for 10 search results.
Asking for 64 helps it, but it still trails:

| Supermemory setting | 1,200 tokens | 2,400 tokens |
|---|---:|---:|
| Default (profile + search, 10 results) | 0.241 | 0.239 |
| Profile + search, 64 results (pre-registered) | 0.315 | 0.386 |
| Search only, 64 results (a follow-up diagnostic on 2026-12-03, run identically on `g01`) | 0.315 | 0.413 |
| MindGraph default | 0.662 | 0.637 |

**How strong the evidence is.** Three groups is the benchmark's minimum for reporting a
comparison (`MIN_GROUPS = 3`). At three groups, a group-level sign-flip test cannot go below
p = 0.25 (two-sided) even when every group agrees, as all three do at 1,200 and 2,400 tokens.
The world-level record (33–2–1 and 34–1–1) is stronger, but the worlds in a group share one
history and are not independent. Read the size of the gap, not a p-value.

## The trade-off behind both

MindGraph does its work when it writes. Each session goes through five extraction calls that
turn it into typed records (claims, decisions, evidence, actions, outcomes) with provenance and
time validity, and new records are reconciled against old ones. That is why its answers fit in
about 1,000 tokens and why it leads Supermemory from 600 tokens up. It is also why one history
cost about $16 and three hours.

Most of that cost is fixed instruction text sent with every call. These sessions average about
33 tokens, so the instructions outweigh the content many times over. Two things address it:

- **Prompt caching.** Production turned it on on 2026-12-07, after these runs. In a matched
  20-session test it cut extraction cost 57% at list prices. It was off in every run reported
  here.
- **Combining the extraction passes.** Planned, not built.

When the whole history fits in the reader's context, as it does here, pasting it is the more
accurate answer and usually the cheaper one. Memory earns its cost when histories outgrow the
context window, or are read thousands of times. This tier caps the read budget at one
twentieth of the history (2,400 tokens for 48,000), so it does not measure that regime.
Answering it needs longer histories, not larger budgets on these.

## Setup

- **Worlds.** Decision-lineage worlds from:

  ```
  cogmembench generate-efficiency --family decision_lineage,bitemporal_belief_revision \
    --groups 3 --group-size 12 --ratio 20 --ratio-budget 2400 \
    --subject-references alias --seed 20261112
  ```

  Regenerated on 2026-12-07 with this repository's `main`, all 36 worlds came out byte-identical
  to the ones that were run. Group files' sha256:
  - `g00` `9869b7e31d650860f593360993a278797bb35856f2df63401bd9a552c37e863f`
  - `g01` `b4a868b09af96008c15c5c99f6c74e988ff0f589604c2288fee6a013ab7ccf76`
  - `g02` `a7f76af88145aee8356527d493dac107046c52d160f7ce28de34471dbc085310`
- **Natural mode.** Both systems receive each session transcript as a deployed agent would hand
  it over, and are read through their own read path. Each group's history is ingested once
  (`--shared-ingestion`), and its 12 worlds' reads use that one ingestion.
- **Benchmark code.** Commit `0384b2b` of this repository for every run, unchanged between
  2026-12-03 and 2026-12-07. Scored under `natural-v2`; re-scoring all 1,583 trial rows under
  `natural-v3`, the default since 2026-12-07, changes none.
- **Reader.** `strong-model` (`openai/gpt-5.4-mini` via OpenRouter), `models.yaml` sha256
  `bcf70aeb8e4faab33816dcad2a2cd872029004009b9e9abcd8aba9e776137d6c`, scaffold `canonical-v1`. Its qualification record under `natural-v2` is missing,
  so these runs warn; it passed under `natural-v3`
  ([reader qualification](../../docs/READER_QUALIFICATION.md)).
- **MindGraph.** `mindgraph-server` built from mindgraph-rs `61b2ad23` (binary sha256
  `7900cba1fcd1c479d9dfa5380173e51bf0e0c7246d5b50d25bcfa6fc30d89a95`).
  - Extraction models: Claude Haiku 5.5 on Bedrock for reality, intent, action and memory;
    `qwen/qwen3.6-plus` for epistemic. Production uses Claude Opus 5.5 there.
  - Prompt caching off.
  - Read settings: `node_limit` 40, `chunk_limit` 5.
- **Supermemory.** Hosted API v5 at the time of each run: 2026-12-03 for `g00` and `g02`,
  2026-12-07 for `g01`.
  - Default reads: profile plus hybrid search, 10 results, with `--k-policy fill` for the
    controls.
  - Its processing (dreaming) is opaque to the client, so its ingestion cost is a lower bound:
    submitted text at $0.005 per 1,000 tokens.
- **Controls.** Run in the same sweeps: keyword search (`bm25-content`), dense search, the
  transcript cut to the budget, no memory, and the whole transcript.

## What happened during the runs

- **Group `g01` was added after the `g00`/`g02` results had been seen.** Those two were below
  the three-group minimum. It ran with the same frozen code, binary, models, settings and caps.
- **Supermemory `g01` failed twice on Supermemory's side before completing.**
  - First attempt: HTTP 500 when the adapter's preflight deleted its probe namespace.
  - Second attempt: HTTP 503 while uploading sessions.
  - The adapter retries only HTTP 429, so each error ended the run. The third attempt
    completed unchanged.
  - The failed attempts' controls cost about $1.20. Their logs are in the archive (`sm/`, `sm2/`).
- **One trial was invalid:** Supermemory `g01`, 64 results at 1,200 tokens (11 of 12 worlds
  scored). Every other cell has 0 invalid trials.
- **Larger budgets were refused.** A follow-up run at 4,800–19,200 tokens was refused by the
  tier rule above, and nothing was spent.

## Cost

| | `g00` | `g01` | `g02` |
|---|---:|---:|---:|
| MindGraph ingestion (exact usage ledger) | $16.26 | $16.36 | $16.30 |
| Supermemory ingestion (lower bound) | ≥ $0.26 | ≥ $0.26 | ≥ $0.26 |
| MindGraph reads per history before it beats the whole transcript per correct answer (1,200 tokens) | 3,576 | 3,207 | 3,597 |

The reader costs about $0.0017 per question at 1,200 tokens for either system, and about
$0.0096 per correct answer with the whole transcript. At 300 tokens MindGraph never breaks
even. The per-group reports have the full table, including cost per correct answer at every
budget.

## Data

- **Reports** (in [`efficiency-supermemory-20261207/`](efficiency-supermemory-20261207/)):
  - per-group sweep reports, `reports/{mg,sm}-g0N-sweep.{md,json}`, each with its own warnings;
  - Supermemory's 3-trial replays and sensitivity runs, `reports/sm-*`;
  - MindGraph's 3-trial replays by world, `reports/mg-replay-b1200-by-world.json`;
  - the combination above, `combined-n3.json`, produced by `combine.py`.
- **Every trial row, log and saved-run manifest**: release
  [`results-efficiency-supermemory-20261207`](https://github.com/shuruheel/cogmembench/releases/tag/results-efficiency-supermemory-20261207),
  file `cogmembench-efficiency-supermemory-20261207-trials.tar.zst` (24 MB; sha256
  `958cd882c0a21c2e5d27dca3d7223a78fe74dae7125fcbd1bd2f7f93498f2d7f`). To reproduce the tables:
  extract it into `DIR`, then run `python combine.py DIR`.
- **Not published:** the saved MindGraph graphs (about 265 MB per group) and the Supermemory
  namespaces, which live in a hosted account. Ask in an issue if you need a graph.
