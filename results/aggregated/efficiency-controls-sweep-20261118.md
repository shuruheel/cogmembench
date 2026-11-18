# Efficiency tier, controls-only budget sweep (2026-11-18)

Owner go-ahead 2026-11-18 ("Let's start with the controls only sweep"). Estimate $9.06, cap
$10.44. **Spent $3.35**: $3.07 agent calls (from the rows' `estimated_inference_cost_usd`) plus
about $0.28 of embeddings. No memory system was run.

## Setup

- Worlds: `generate-efficiency --family decision_lineage,bitemporal_belief_revision --groups 3
  --group-size 12 --ratio 20 --ratio-budget 2400 --subject-references alias --seed 20261112`.
  72 worlds in 6 history groups (one group per family and tier). Histories 48,206 to 48,297
  tokens. 144 scored checkpoints (1 per decision-lineage world, 3 per bitemporal world).
  `check-efficiency` passed on all 72. scenario sha256 `3176f040…2f3f`.
- Agent: `strong-model` (openai/gpt-5.4-mini via OpenRouter, 400K context), natural mode,
  silent observation turns. Scoring `natural-v2`. The reader has no qualification record
  (`reader_qualified: false`); the ladder has not been run.
- `run-budget-sweep --budgets 300,600,1200,2400`, k policy `fill` (k 8, 16, 32, 64).
- Raw rows (747 MB with the worlds) are kept outside the repository, in
  `~/.local/share/cogmembench/runs/eff-controls-20261118/`. Regenerate the worlds with the
  command above; the sweep manifest is `results/raw/eff-controls-20261118.sweep.json` there.
- 7 of 144 dense-content trials at 600 tokens are invalid: the embedding API returned HTTP 500.
  Their worlds are left out of that cell's mean.

## Accuracy by read budget (mean over checkpoints; tokens read per checkpoint)

| Arm | 300 | 600 | 1,200 | 2,400 |
|---|---:|---:|---:|---:|
| Keyword search (bm25-content) | 0.50 (266) | 0.51 (502) | 0.54 (985) | 0.54 (1,961) |
| Dense search (dense-content) | 0.44 (276) | 0.41 (545) | 0.45 (1,085) | 0.49 (2,163) |
| Transcript cut to the budget | 0.27 (293) | 0.27 (594) | 0.23 (1,191) | 0.23 (2,392) |
| Stateless | 0.18 | 0.18 | 0.18 | 0.18 |
| Full transcript (48,277 tokens) | 0.98 | 0.98 | 0.98 | 0.98 |

By family (mean of the three tiers):

| Family | Arm | 300 | 600 | 1,200 | 2,400 |
|---|---|---:|---:|---:|---:|
| Decision lineage | Keyword | 0.17 | 0.17 | 0.19 | 0.24 |
| Decision lineage | Dense | 0.11 | 0.05 | 0.07 | 0.11 |
| Decision lineage | Transcript cut | 0.21 | 0.18 | 0.16 | 0.19 |
| Decision lineage | Full transcript | 0.95 | | | |
| Bitemporal | Keyword | 0.61 | 0.62 | 0.66 | 0.64 |
| Bitemporal | Dense | 0.55 | 0.53 | 0.57 | 0.62 |
| Bitemporal | Transcript cut | 0.29 | 0.30 | 0.25 | 0.25 |
| Bitemporal | Full transcript | 0.99 | | | |

No budget-limited arm reaches 0.9 x the ceiling at any budget. Keyword search beats dense
search at every budget in both families.

## Headroom gate

The gate measures its controls at k 8 and 1,200 tokens. The sweep ran k 8 only at 300 tokens
and k 32 at 1,200, so the gate proper reports every stratum as "not measured" (its message now
names the other settings instead of saying "not run"). Applying the gate's rule (better of
keyword and dense; one-sided 95% world-bootstrap bounds, 10,000 resamples, seed 1729) to the
sweep's rows at two settings, as information only:

| Stratum | Control (k 32, 1,200) mean / upper | Control (k 8, 300) mean / upper | Full transcript mean / lower | Verdict at both settings |
|---|---:|---:|---:|---|
| Decision lineage, easy | 0.18 / 0.20 | 0.20 / 0.20 | 0.87 / 0.82 | fails: ceiling lower bound 0.82 < 0.85 |
| Decision lineage, medium | 0.17 / 0.17 | 0.17 / 0.17 | 0.97 / 0.94 | passes |
| Decision lineage, hard | 0.21 / 0.32 | 0.13 / 0.14 | 1.00 / 1.00 | passes |
| Bitemporal, easy | 0.61 / 0.71 | 0.49 / 0.56 | 0.99 / 0.98 | fails: control upper bound > 0.40 |
| Bitemporal, medium | 0.56 / 0.65 | 0.51 / 0.58 | 0.97 / 0.94 | fails: control upper bound > 0.40 |
| Bitemporal, hard | 0.58 / 0.67 | 0.53 / 0.60 | 1.00 / 1.00 | fails: control upper bound > 0.40 |

The control is keyword search in every stratum.

## Headroom gate at its own settings (added 2026-11-18)

Keyword and dense search re-run at the gate's settings (k 8, 1,200 tokens) on the same 72
worlds; stateless and the full transcript come from the sweep's budget-free run. Agent spend
$0.17 (owner go-ahead for the remaining sweeps). `cogmembench headroom` result, natural-v2:

| Stratum | Keyword | Dense | Control upper | Full transcript (lower) | Verdict |
|---|---:|---:|---:|---:|---|
| Decision lineage, hard | 0.14 | 0.02 | 0.17 | 1.00 (1.00) | passes |
| Decision lineage, medium | 0.17 | 0.06 | 0.19 | 0.97 (0.94) | passes |
| Decision lineage, easy | 0.20 | 0.08 | 0.20 | 0.87 (0.82) | fails: ceiling lower bound 0.82 < 0.85 |
| Bitemporal, easy | 0.50 | 0.44 | 0.56 | 0.99 (0.98) | fails: control upper bound 0.56 > 0.40 |
| Bitemporal, medium | 0.51 | 0.42 | 0.58 | 0.97 (0.94) | fails: control upper bound 0.58 > 0.40 |
| Bitemporal, hard | 0.53 | 0.49 | 0.62 | 1.00 (1.00) | fails: control upper bound 0.62 > 0.40 |

Raw rows and the gate report: `~/.local/share/cogmembench/runs/eff-gate-20261118/`.

## What this shows

- **The tier works as an efficiency test.** The full transcript (48K tokens) scores 0.98. Every
  arm limited to 2,400 tokens or less scores 0.54 or below. The 0.44-point gap is room a memory
  system can win inside a budget.
- **Decision lineage has headroom; bitemporal does not.** Decision-lineage controls stay at or
  under 0.24 at every budget. Two of three strata pass the gate's rule, and easy fails only on
  the ceiling (the full transcript scores 0.87 there; its lower bound is 0.82). Bitemporal keyword search
  scores 0.61 to 0.66: the current value is still findable by keyword.
- **More budget barely helps search.** Keyword goes from 0.50 to 0.54 between 300 and 2,400
  tokens. The answer is not in the next 2,000 tokens of search results; it needs following the
  alias to other sessions.
- **Keyword's decision-lineage score is one field.** Keyword search scores exactly 1/6 on all
  12 medium worlds. Corrected 2026-11-18 (an earlier version said a shared constraint): the
  field is `evidence`, the observation sentence, which keyword search finds because it shares
  words with the question. The decision, action, constraint, outcome, assumption and risk
  fields need the alias followed to the incident's sessions (see
  `efficiency-mindgraph-pilot-20261118.md`). The upper bound equals the mean there.

## Caveats

- Corrected 2026-11-18: each stratum's 12 worlds come from three history groups, four from
  each (an earlier version said one group). Worlds of one group share a history, and the world
  bootstrap treats them as independent, so its bounds are somewhat too narrow.
- One extraction-free run per arm; no repetitions.
- The reader is not qualified.
- The gate's own setting (k 8 at 1,200 tokens) was not run. Measuring it costs about $0.6
  (estimate; keyword and dense only).

## Cost per correct answer

On these controls the budget-free arms anchor the comparison: the full transcript costs
$0.0065 per correct bitemporal answer and $0.0109 per correct decision-lineage answer. Keyword
search is cheaper per correct answer at every budget, but answers far fewer questions. The full
amortised tables are in the sweep report (`compare-v2 --sweep`).
