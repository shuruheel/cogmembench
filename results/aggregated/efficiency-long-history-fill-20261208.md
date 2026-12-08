# Long-history tier, re-read with the read counts lifted (exploratory, one group)

Run 2026-12-08 15:15 to 17:48 UTC. Written by MindGraph's authors. Not registered before the
run: it re-reads the saved graph of the [long-history tier](efficiency-long-history-20261207.md)
(#10) to measure one thing that run found. One history group of 12 worlds and one trial per world,
so this is a lead, not a confirmed result.

## Why

In #10, MindGraph's reads stopped at about 3,500 tokens whatever the budget. The adapter sent
`node_limit` 40 and `chunk_limit` 5 at every budget, and those counts ended the read: transcript
windows stopped at 5 from 1,200 tokens, graph items at 40 from 4,800. The 4,800 and 9,600 budgets
were the same 3,456-token read. Supermemory's adapter fills the budget (`--k-policy fill`), so the
two arms were not read the same way.

`fill_budget` (#11, #12) raises the counts with the budget: `node_limit` to budget/40, at most the
server's 96, and `chunk_limit` to budget/240. Up to 1,200 tokens the counts are unchanged.

Everything else is the run of #10: the same saved graph (database sha256 unchanged, no extraction
re-run), the same server build and settings, the same reader (`gpt-5.4-mini`) and scoring
(natural-v3).

## Results

| Budget (tokens) | 1,200 | 2,400 | 4,800 | 9,600 |
|---|---:|---:|---:|---:|
| Tokens read, #10 | 1,008 | 2,006 | 3,456 | 3,456 |
| Tokens read, re-read | 1,008 | 2,031 | 4,024 | 7,930 |
| Windows / items, #10 | 4.7 / 11.6 | 5 / 32.1 | 5 / 40.1 | 5 / 40.1 |
| Windows / items, re-read | 4.7 / 11.6 | 9.8 / 24.2 | 19.6 / 52.4 | 38.7 / 90.9 |
| MindGraph, #10 | 0.528 | 0.586 | **0.682** | 0.672 |
| MindGraph, re-read | 0.602 | 0.651 | 0.588 | **0.769** |

The whole transcript (256,008 tokens) scored 0.806 in #10 and 0.797 and 0.839 in the two re-read
runs that reached it, on identical input.

Paired by world, against the run-to-run noise:

| Comparison | Mean | Worlds won–lost–tied | Sign-flip p |
|---|---|---|---:|
| 1,200: byte-identical reads, two runs (noise) | 0.528 → 0.602 | 6–2–4 | 0.17 |
| 2,400: #10 → re-read | 0.586 → 0.651 | 7–3–2 | 0.39 |
| 4,800: #10 → re-read | 0.682 → 0.588 | 4–8–0 | 0.27 |
| 9,600: #10 → re-read | 0.672 → 0.769 | 6–1–5 | 0.09 |
| Whole transcript, #10 → re-read (identical input) | 0.806 → 0.839 | 2–2–8 | 0.63 |
| 9,600, MindGraph against the whole transcript, #10 | 0.806 → 0.672 | 3–7–2 | 0.10 |
| 9,600, MindGraph against the whole transcript, re-read | 0.839 → 0.769 | 2–6–4 | 0.34 |

## What it shows

- **The reader moves 0.07 between runs on identical reads.** All 12 reads at 1,200 tokens were
  byte-identical to #10 and scored 0.07 higher. Within one run, #10's identical 4,800 and 9,600
  reads differed by 0.01. A one-group difference under about 0.08 across runs is noise.
- **At 9,600 tokens the cap cost about 0.10.** Reading 7,930 tokens instead of 3,456 raised
  MindGraph from 0.67 to 0.77 (6–1–5, p 0.09). The gap to pasting the whole transcript narrowed
  from about 0.13 to 0.07, at 32 times fewer tokens (7,930 against 256,008).
- **At 4,800 tokens lifting the cap did not help, and may have hurt.** The read grew only 568
  tokens but its make-up changed: 20 windows instead of 5, 52 items instead of 40. It scored
  0.59 against 0.68 (4–8–0, p 0.27). A rule of one window per 240 budget tokens may give windows
  too large a share of a mid-sized budget. That is the next thing to check, not a finding.
  *Follow-up, same day:* a [five-trial reader replay](efficiency-long-history-replay-20261208.md)
  put the 4,800 difference at −0.03 (noise) and the 9,600 gain at +0.10 (p 0.033).
- **At 2,400 tokens nothing changed beyond noise.** The read stayed the same size, with windows
  taking items' place (9.8 windows and 24 items instead of 5 and 32).

## Spend

$2.16 recorded by the sweeps ($1.14 for 1,200 and 2,400, $1.02 for 4,800 and 9,600), plus a first
attempt that ran its controls and stopped when the reader's provider returned an error at
MindGraph's preflight (its rows are in the release). The 4,800 and 9,600 rows of the second
attempt are invalid and not used: the server refuses `node_limit` above 96 (fixed in #12).

## Data

Every trial row and log of all three attempts:
[release `results-long-history-fill-20261208`](https://github.com/shuruheel/cogmembench/releases/tag/results-long-history-fill-20261208),
`cogmembench-long-history-fill-20261208-trials.tar.zst`, sha256
`3c64326cc4b918781f1a0de33cd20481df4a96a56771321829f5d9589cc0e895`. Sweep reports:
[1,200 and 2,400](efficiency-long-history-fill-20261208/reread-b1200-b2400.md),
[4,800 and 9,600](efficiency-long-history-fill-20261208/reread-b4800-b9600.md).
