# Long-history re-read: reader replay and token-count check (exploratory, one group)

Run 2026-12-08. Written by MindGraph's authors. Two follow-ups to the
[re-read with the read counts lifted](efficiency-long-history-fill-20261208.md) (#13). Both use
stored trial rows only: no server, no retrieval, no new ingestion. The same 12 worlds the
`fill_budget` rule was first tried on, so this is development evidence, not confirmation.

## 1. Reader replay: which of #13's changes are real

#13 ran one reader trial per world and found that identical reads moved 0.07 between runs. Here
each stored reader prompt was sent again five times, capped and lifted reads in one shuffled job,
and scored with the same rules (natural-v3). The
[gate](efficiency-long-history-fill-20261208/replay/GATE.md) was written before the first call
(sha256 `e0215cca…`). All 72 stored answers rescored to their stored values before anything was
sent. 360 calls, none invalid, $0.59.

| Comparison (12 worlds, 5 trials each) | Capped | Lifted | Difference | Worlds won–lost–tied | Sign-flip p |
|---|---:|---:|---:|---|---:|
| 2,400 tokens | 0.615 | 0.639 | +0.024 | 6–5–1 | 0.63 |
| 4,800 tokens | 0.658 | 0.626 | −0.032 | 3–7–2 | 0.43 |
| 9,600 tokens | 0.658 | 0.759 | **+0.101** | 8–4–0 | 0.033 |

Against the gate (a decision needs a difference of at least 0.05 and p < 0.05):

- **9,600: the cap's cost is real.** +0.10, p 0.033. That clears the stated threshold but not the
  Bonferroni line for three comparisons (0.017).
- **4,800: #13's drop (0.68 → 0.59) was mostly noise.** The difference is −0.03, inside the ±0.05
  band, so no search for a better mix of windows and items is owed on this evidence. Twelve
  worlds cannot rule out a small loss: 7 of 12 worlds were lower.
- **2,400: no change.**

Not in the gate, so descriptive only: the lifted read at 9,600 beat the lifted read at 4,800 in
all 12 worlds (0.626 → 0.759).

**Noise of a one-trial run.** The five one-trial group means of a single arm spread this far:

| Arm | n1200 | c2400 | f2400 | c3456 | f4800 | f9600 |
|---|---:|---:|---:|---:|---:|---:|
| Lowest – highest | 0.51–0.63 | 0.60–0.64 | 0.62–0.68 | 0.62–0.70 | 0.56–0.70 | 0.73–0.79 |
| Standard deviation | 0.050 | 0.017 | 0.024 | 0.031 | 0.054 | 0.023 |

The reader profile omits the temperature, so the provider's default applies. A single-trial group
mean on this tier can move by 0.05 to 0.14 on identical input. #13's 0.588 at 4,800 and 0.602 at
1,200 both sit inside their arm's range here.

## 2. Token counts: the benchmark's counter against the reader's tokenizer

MindGraph's reads fill about 84% of every budget by the benchmark's count
(`cogmembench.telemetry.tokens.count_tokens`, one token per word or punctuation mark), while
Supermemory's fill 96–99%. The question was whether MindGraph's server counts conservatively.

It does not. The server fits its text to the budget in o200k_base tokens, the reader's tokenizer
family. The benchmark's counter gives 14–19% fewer tokens than o200k_base on these contexts.
Stored contexts of the long-history run (#10), mean over 12 worlds, as a share of the budget:

| Budget | 300 | 600 | 1,200 | 2,400 |
|---|---:|---:|---:|---:|
| MindGraph, benchmark count | 82% | 85% | 84% | 84% |
| MindGraph, o200k_base | 94% | 98% | 98% | 97% |
| Supermemory, benchmark count | 96% | 98% | 99% | 99% |
| Supermemory, o200k_base | 110% | 112% | 113% | 113% |
| Keyword search, benchmark count | 88% | 92% | 91% | 86% |
| Keyword search, o200k_base | 101% | 107% | 107% | 103% |

- **Every arm obeys the benchmark's rule.** No read exceeds its budget by the benchmark's count.
- **In the reader's own tokens the arms do not get the same budget.** At 1,200, MindGraph shows
  the reader 1,179 tokens, keyword search 1,279 and Supermemory 1,354: Supermemory reads about
  15% more than MindGraph at every budget up to 2,400.
- **Above 2,400 both systems were capped in #10**: MindGraph at 3,456 benchmark tokens and
  Supermemory at 4,522, so their 4,800 and 9,600 reads are the same read.
- **What this does not show:** how much accuracy 15% more tokens is worth. It was not measured.

No rule is changed here. Counting budgets with the reader's tokenizer for every arm would be a
protocol change and needs its own registered version; the registered confirmatory protocol (#9)
keeps the current counter.

## Data

[`efficiency-long-history-fill-20261208/replay/`](efficiency-long-history-fill-20261208/replay/):
the gate, `replay.py`, `analyze.py` and its output, all 360 replay rows with answers
(`replay.jsonl`), and `count_three_ways.py`. The contexts counted are in the trial rows of
releases `results-long-history-20261207` and `results-long-history-fill-20261208`.
