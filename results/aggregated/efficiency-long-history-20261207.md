# Long-history tier: MindGraph vs Supermemory (exploratory, one group)

Run 2026-12-07 19:01 to 2026-12-08 12:58 UTC, under the
[protocol registered before the run](efficiency-long-history-20261207-protocol.md) (#6).
Written by MindGraph's authors. One history group of 12 worlds, so this is a lead, not a
confirmed result.

The worlds' shared history is four times longer than in the
[2026-12-07 comparison](efficiency-supermemory-20261207.md): 192,239 tokens and 6,122 sessions,
which the reader sees as 256,008 tokens. Read budgets go up to 9,600 tokens.

## Where MindGraph loses

- **Pasting the whole history is still the most accurate arm.** It scores 0.77–0.81, against
  MindGraph's best of 0.68.
- **At 300 tokens MindGraph scores 0.11**, against Supermemory's 0.13 and keyword search's 0.12
  (worlds 2–3–7 against Supermemory).
- **Ingestion took 12 hours 13 minutes and cost $56.49** ($65.00 without the prompt caching used
  here). Supermemory's whole sweep (ingestion, processing, every read and its controls) took about 4
  hours, and its ingestion cost at least $1.02.
- **Pasting the history is cheaper per correct answer when the reader is cheap and the provider
  caches the transcript.** That holds until a history has been read about 4,400–5,000 times
  ([break-even](#cost-and-break-even)).

## Results

| Read budget (tokens) | 300 | 600 | 1,200 | 2,400 | 4,800 | 9,600 |
|---|---:|---:|---:|---:|---:|---:|
| MindGraph | 0.111 | 0.411 | 0.528 | 0.586 | 0.682 | 0.672 |
| Supermemory | 0.127 | 0.156 | 0.139 | 0.163 | 0.182 | 0.194 |
| Worlds, MindGraph vs Supermemory (W–L–T) | 2–3–7 | 8–0–4 | 12–0–0 | 11–1–0 | 12–0–0 | 11–0–1 |
| Keyword search | 0.12 | 0.14 | 0.17 | 0.17 | 0.17 | 0.28 |
| Dense search | 0.14 | 0.07 | 0.12 | 0.05 | 0.00 | 0.10 |
| Whole transcript (256,008 reader tokens) | 0.81 | | | | | |

The two sweeps each ran the controls on their own, so the control rows come from MindGraph's
sweep. In Supermemory's sweep keyword search scored within 0.04 of these, and the whole
transcript 0.77.

- **MindGraph reads stop at about 3,500 tokens.** Its read settings (`node_limit` 40,
  `chunk_limit` 5) cap them there, so the 4,800 and 9,600 budgets are the same read (3,456
  tokens on average) and score the same. At 4,800 tokens MindGraph reaches 0.68 with 1/56 of the
  transcript's tokens. *Follow-up, 2026-12-08:* a [re-read with the counts
  lifted](efficiency-long-history-fill-20261208.md) scored 0.77 at 9,600 tokens and 0.59 at 4,800
  (exploratory; the reader moves about 0.07 between runs).
- **The gap to the whole transcript shrank** from 0.29 at the shorter history (0.66 against
  0.95) to 0.13 here (0.68 against 0.81). Most of that is the transcript getting worse: with four
  times the history in the prompt, its accuracy fell by about 0.15.
- **Supermemory stays between 0.13 and 0.19 at every budget.** It returns at most about 4,500
  tokens.
- No trial was invalid (312 rows per sweep). The Supermemory adapter repeated no server errors.

## The registered predictions

| Prediction | Result |
|---|---|
| 1. The whole transcript stays the most accurate arm, at least 0.85 | **Wrong on the number.** It is still the most accurate arm, but at 0.77–0.81 |
| 2. MindGraph at 1,200 tokens within 0.15 of its short-history 0.66 | Held, with little room: 0.53 (−0.13) |
| 3. MindGraph leads Supermemory at 1,200 and 2,400 tokens, and trails or ties at 300 | Held: 12–0–0 and 11–1–0; 0.11 against 0.13 at 300 |
| 4. The break-even stays in the thousands with a cheap, cached reader, and falls to the low hundreds or below at frontier full price | Held: about 4,400–5,000 reads, and 67–170 |

## Cost and break-even

- **MindGraph ingestion:** $56.49 as run. That is $32.27 for epistemic extraction (Qwen), $23.21
  for Haiku 5.5 and $1.01 for review. Without prompt caching the Haiku share would have been
  $31.72, for a total of $65.00.
- **Supermemory ingestion:** at least $1.02 (submitted text only; its processing is not
  reported).
- **Reader cost per question with `gpt-5.4-mini`:**
  - MindGraph: $0.0017 at 1,200 tokens, $0.0037 at 4,800.
  - Whole transcript: $0.19 on the first read of a group, then $0.021 once the provider has
    cached the history (11 of 12 reads).

When MindGraph becomes cheaper per correct answer than the whole transcript, in reads per
history (method as in the [2026-12-07 report](efficiency-supermemory-20261207.md#what-the-break-even-depends-on);
ingestion $56.49, whole transcript 0.806):

| Reader | 1,200 tokens (MindGraph 0.528), full price | 1,200, every read cached | 4,800 tokens (0.682), full price | 4,800, every read cached |
|---|---:|---:|---:|---:|
| `openai/gpt-5.4-mini` (this run) | 450 | 5,000 | 360 | 4,400 |
| Claude Sonnet 5.5 | 170 | 4,200 | 130 | 4,400 |
| Claude Opus 5.5 | 85 | 2,100 | 67 | 2,200 |

The break-even barely moved from the 48,000-token tier, as the protocol expected. MindGraph's
ingestion and the transcript's read cost both grow with the length of the history, so their
ratio stays roughly constant. What changed is accuracy. At four times the length the transcript lost about 0.15. MindGraph
lost 0.13 at 1,200 tokens, but with room for about 3,500 tokens it matched its short-history
best (0.68 against 0.66).

## Disclosures

- **One group.** It is below the benchmark's three-group minimum. With 12 worlds, the 12–0–0
  records are strong within this history, but they say nothing about other histories.
- **Same configuration as before, except caching.** MindGraph ran with the same binary and
  models as the 2026-12-07 comparison, plus prompt caching (production's setting since
  2026-12-07). Code `dfb2498`, scoring `natural-v3`.
- **Reader-qualification warning.** The run printed one for `strong-model` under `natural-v3`:
  the passing qualification record was not in the run's code copy. Scoring is unaffected.
- **Restarts.**
  - The first start, at 18:57, was stopped after its 300-token controls because the host's root
    disk was 99% full. It restarted from scratch at 19:01 on another volume, and nothing from the
    first start is used.
  - Another session started an unrelated run on the same host at 22:51. MindGraph's ingestion
    rate did not change (about 535 sessions an hour before and after).

## Data

- Per-system sweep reports: [`efficiency-long-history-20261207/`](efficiency-long-history-20261207/)
  (`mg-sweep.md`, `sm-sweep.md` and their JSON).
- Every trial row, both sweeps' logs, MindGraph's ingestion usage ledger and the run script:
  release
  [`results-long-history-20261207`](https://github.com/shuruheel/cogmembench/releases/tag/results-long-history-20261207),
  file `cogmembench-long-history-20261207-trials.tar.zst` (111 MB; sha256
  `cc080f87ee4ca122b294fc14b0dba1b2ff308570abf23539336ed9b3cb76c469`).
- The worlds regenerate from the command in the protocol (sha256
  `c58fe90e71bbf36ce9dd41f34f2e960d736c098451054674ab229b38e814182b`).
