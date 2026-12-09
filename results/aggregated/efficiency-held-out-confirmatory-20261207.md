# Confirmatory held-out run: MindGraph vs Supermemory on decision-lineage audits (four unseen history groups)

Run 2026-12-08 to 2026-12-09 under [the protocol registered on 2026-12-07](efficiency-held-out-confirmatory-20261207-protocol.md)
(PR #9), before any model call on these worlds. Written by MindGraph's authors, who build this
benchmark and use it to improve MindGraph. The headroom gate's verdict was committed before any
system score existed ([verdict](efficiency-held-out-confirmatory-20261207-gate-verdict.md), PR #17).

## Result

**Confirmed on held-out worlds.** At 1,200 tokens, on medium and hard decision-lineage audits,
MindGraph answers more accurately than Supermemory.

| | Value |
|---|---:|
| Mean lead, MindGraph minus Supermemory (`answer_accuracy`) | **+0.31** |
| 95% interval (mean ± 3.182 × SE) | +0.11 to +0.52 |
| t (df = 3), two-sided | 4.89, p = 0.016 |
| Groups ahead | 4 of 4 |
| Worlds won, lost, tied | 24, 2, 6 |
| Worlds left out (invalid trial in either system) | 0 of 32 |

| Group | MindGraph | Supermemory | Lead | Worlds won, lost, tied |
|---|---:|---:|---:|---|
| `ho1` | 0.51 | 0.22 | +0.29 | 5, 0, 3 |
| `ho2` | 0.47 | 0.25 | +0.21 | 5, 2, 1 |
| `ho3` | 0.65 | 0.15 | +0.50 | 8, 0, 0 |
| `ho4` | 0.51 | 0.26 | +0.25 | 6, 0, 2 |
| Mean | 0.53 | 0.22 | +0.31 | |

- **The test.** One value per history group (the mean over its 8 medium and hard worlds of
  MindGraph's score minus Supermemory's), a one-sample t-test on the four values with df = 3,
  two-sided, α = 0.05. This is the group-estimate t-test of Ibragimov and Müller (2010), as
  registered. It was computed once, after all four groups had run.
- **Sensitivity analysis.** The registered version scores a left-out world 0 for the system
  whose trial was invalid. No world was left out, so it gives the same numbers.
- **Against the exploratory comparator.** The open groups' lead on the same endpoint was 0.39
  (SD 0.07). The held-out lead is 0.31 (SD 0.13), smaller and more spread out, and its interval
  contains 0.39.

## What this does not show

- **One task family, one reader.** These are decision-lineage audits read by `gpt-5.4-mini`
  through one scaffold. Nothing here says how the systems compare on other memory tasks.
- **Supermemory as shipped.** Supermemory ran with its product defaults, plus one replay at its
  strongest exploratory setting (`search_limit` 64, below). Other settings were not tried.
- **Neither system comes close to the whole transcript.** Pasting the 48,000-token history
  scored 0.98 on the same worlds. MindGraph trails it in every one of the 32 worlds.
- **At 300 tokens MindGraph trails.** See the secondary table.
- **The authors wrote the benchmark and the system.** The worlds were held out from both, and
  the protocol was fixed before the run, but every design choice in the benchmark was made by
  people who also build MindGraph.

## Secondary results

All registered secondaries, reported whatever they show. They are not corrected for
multiplicity; the t statistic uses df = 3 throughout.

| Comparison (medium and hard worlds unless stated) | Mean | 95% interval | p | Groups ahead | Worlds won, lost, tied |
|---|---:|---:|---:|---|---|
| MindGraph − Supermemory, 300 tokens | −0.05 | −0.16 to +0.05 | 0.22 | 1 of 4 | 7, 15, 10 |
| MindGraph − Supermemory, 600 tokens | +0.15 | +0.00 to +0.30 | 0.047 | 4 of 4 | 23, 5, 4 |
| MindGraph − Supermemory, 2,400 tokens | +0.33 | +0.15 to +0.50 | 0.010 | 4 of 4 | 27, 4, 1 |
| MindGraph − Supermemory, 1,200 tokens, **all tiers** (replication of the exploratory 0.42) | +0.28 | +0.10 to +0.46 | 0.016 | 4 of 4 | 38, 3, 7 |
| MindGraph − Supermemory, 1,200 tokens, easy only (diagnostic) | +0.21 | +0.06 to +0.36 | 0.021 | 4 of 4 | 14, 1, 1 |
| MindGraph − Supermemory with `search_limit` 64, 1,200 tokens | +0.27 | +0.03 to +0.52 | 0.039 | 4 of 4 | 24, 4, 4 |
| Supermemory `search_limit` 64 − default 10, 1,200 tokens | +0.04 | −0.01 to +0.09 | 0.081 | 3 of 4, 1 tie | 10, 4, 18 |
| MindGraph − better of keyword and dense search, 1,200 tokens | +0.33 | +0.16 to +0.51 | 0.009 | 4 of 4 | 26, 3, 3 |
| MindGraph @1,200 − whole transcript | −0.44 | −0.58 to −0.31 | 0.002 | 0 of 4 | 0, 32, 0 |

Scores by system and budget, medium and hard worlds, mean of the four group means:

| Read budget | MindGraph | Supermemory |
|---:|---:|---:|
| 300 | 0.11 | 0.16 |
| 600 | 0.36 | 0.21 |
| 1,200 | 0.53 | 0.22 |
| 2,400 | 0.53 | 0.20 |

Controls at 1,200 tokens on the same worlds, mean of the group means: keyword search 0.20 (the
better search arm in every group), dense search 0.08, the transcript cut to 1,200 tokens 0.15,
no memory 0.00, the whole transcript 0.98. Supermemory with `search_limit` 64 scored 0.26.

### Judged accuracy

`answer_accuracy_judged` (judge `openai/gpt-5.5`, prompt v1, scoring `natural-v3`) on the same
64 trials at 1,200 tokens. All 191 fields that needed a verdict were judged, so there are no
ranges; the judge cost $0.86 against the $3 cap.

| Group | MindGraph | Supermemory | Lead |
|---|---:|---:|---:|
| `ho1` | 0.72 | 0.51 | +0.22 |
| `ho2` | 0.71 | 0.45 | +0.26 |
| `ho3` | 0.90 | 0.30 | +0.60 |
| `ho4` | 0.74 | 0.38 | +0.36 |
| Mean | 0.77 | 0.41 | **+0.36** (95% interval +0.09 to +0.63, t = 4.19, p = 0.025) |

Worlds won, lost and tied under the judge: 28, 2, 2. The judge raises both systems' scores,
because it accepts paraphrased fields that the deterministic rule rejects. The lead rises from
+0.31 to +0.36.

## Where MindGraph loses

- **At 300 tokens** MindGraph scores 0.11 against Supermemory's 0.16 and trails in three groups
  of four. The exploratory run showed the same, and it is still not diagnosed.
- **Against the whole transcript** it loses in every world (0.53 against 0.98).
- **Ingestion is expensive and slow.** One history cost MindGraph $16.51–$16.62 and each
  MindGraph sweep, mostly ingestion, took about 3 hours 20 minutes. Supermemory cost at least
  $0.26 per history (a lower bound: its API does not report processing cost) and was ready
  after 16–17 minutes.

## Cost

| | `ho1` | `ho2` | `ho3` | `ho4` |
|---|---:|---:|---:|---:|
| MindGraph ingestion (exact usage ledger) | $16.62 | $16.51 | $16.58 | $16.60 |
| Dry-run estimate | $15.75 | $15.74 | $15.75 | $15.75 |
| Supermemory ingestion (lower bound) | ≥ $0.26 | ≥ $0.26 | ≥ $0.26 | ≥ $0.26 |
| Supermemory ready after (client poll) | 16.6 min | 16.3 min | 16.7 min | 17.0 min |
| MindGraph reads per history before it beats the whole transcript per correct answer, as run (1,200 tokens) | 3,980 | 5,291 | 3,301 | 4,163 |

The reader costs about $0.0017 per question at 1,200 tokens for either system. Ingestion stayed
within 1.06 times its estimate in every group, under the 1.5 times stop rule. [What the
break-even depends on](efficiency-supermemory-20261207.md#what-the-break-even-depends-on)
applies here unchanged.

**Spend for the whole study: $79.04.** The run measured $78.18: the gate at both attempts' caps
($6), four MindGraph sweeps ($68.19), four Supermemory sweeps ($2.87), four replays ($0.08) and
Supermemory's service at the protocol's $0.26 per group. The judge added $0.86. The cap was
$110. As a cross-check against the providers' accounts: from the gate's start to the last
replay, OpenRouter usage rose $48.87 and the Bedrock share of MindGraph's ingestion was $32.21,
$81.08 in all. That figure includes other sessions' use of the same OpenRouter key and leaves
out Supermemory's service and the judge.

## Deviations and disclosures

- **Gate attempt 1 was void.** Disclosed in the
  [gate verdict](efficiency-held-out-confirmatory-20261207-gate-verdict.md).
- **Two defects in the run script's stop logic, found after group 1 and fixed before any system
  score was read.** Recorded in the run log at 02:18 UTC on 2026-12-09.
  - *The spend tally counted twice.* It added the OpenRouter account's increase, shared with
    other sessions, to each group's priced MindGraph ingestion, which already contains the
    OpenRouter share. After group 1 it read $37.26 against $24.11 measured by the run, and it
    would have stopped the run before group 4.
  - *The 1.5 times ingestion check read the wrong estimate.* It used the estimate of the last
    sweep that exited 0. Group 1's MindGraph sweep exited 1 (one control trial was invalid, see
    below), so that check was skipped. It was done by hand: $16.62 against 1.5 × $15.75 = $23.63.
    Later groups' checks ran against their own estimates.
  - *What happened.* The script was left running unchanged; every stop it could make fell
    between sweeps. It stopped itself at 14:43 UTC on 2026-12-09, before group 4's Supermemory
    sweep, on the double-counted tally ($114.76). A corrected script, with the same code,
    settings and per-sweep caps, started that sweep at 14:49 UTC. Nothing was repeated. A
    signal sent at about 02:20 UTC to pause the original script had no effect.
- **Invalid trials: none in either system.** Two control trials were invalid, neither in the
  primary comparison: dense search at 300 tokens in group 1 (OpenRouter HTTP 402, in-flight
  credit limit) and dense search at 600 tokens in group 2 (embedding provider HTTP 503). The run
  log labels both sweeps' exit code 1 as "failed_after_scoring"; both finished all their trials.
- **Supermemory ran on its hosted service between 00:51 and 16:24 UTC on 2026-12-09.** Any
  change to the service between groups would be in the results. The adapter version was
  `v5-document+search-v1` throughout.

## Data

- **Every trial row, evaluation, trace, sweep report and run log**, both gate attempts, the
  `search_limit` 64 replays, the judge ledger and verdicts, MindGraph's usage ledgers and server
  logs, and the run scripts: release
  [`results-efficiency-held-out-confirmatory-20261207`](https://github.com/shuruheel/cogmembench/releases/tag/results-efficiency-held-out-confirmatory-20261207),
  file `cogmembench-efficiency-held-out-confirmatory-20261207-trials.tar.zst` (59 MB; sha256
  `56bde80b66cc36be9727e513e31da5454fd9c4344308d20f4abccf70de0ece53`).
- **Held-out seeds:** published on 2026-12-09 (PR #19) as `scenarios/held-out/*.reveal.json`.
  Every held-out world regenerates from them with `verify-held-out --regenerate`, so the
  archive holds no world files. See "Sets drawn" in [`docs/HELD_OUT.md`](../../docs/HELD_OUT.md).
- **Analysis:** [`efficiency-held-out-confirmatory-20261207/`](efficiency-held-out-confirmatory-20261207/)
  holds the scripts that computed every number above (`primary_test.py`, `judged_test.py`,
  `tdist.py`) and their outputs (`results.json`, `judged.json`). To reproduce them, extract the
  archive into `DIR` and run, from that folder,
  `python primary_test.py DIR/held-out-confirmatory-20261207 results.json` and
  `python judged_test.py DIR/held-out-confirmatory-20261207 DIR/held-out-confirmatory-20261207/judge/ledger.json judged.json`.
  Both reproduce the committed files byte for byte.
- **Not published:** the saved MindGraph databases (about 270 MB per group) and the Supermemory
  namespaces, which live in a hosted account. Ask in an issue if you need a graph.
