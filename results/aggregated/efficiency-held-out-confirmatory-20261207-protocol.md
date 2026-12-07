# Protocol: confirmatory held-out run, MindGraph vs Supermemory (registered 2026-12-07, before the run)

Committed before any model call on the held-out worlds. Written by MindGraph's authors.

## Question

[The 2026-12-07 comparison](efficiency-supermemory-20261207.md) found MindGraph ahead of
Supermemory from 600 tokens up: at 1,200 tokens 0.66 against 0.24, ahead in all three history
groups (lead 0.35, 0.49 and 0.42). Those groups were seen while the system and the benchmark were
developed, and one was added after the other two had been read, so the result is exploratory. At
three groups the report's sign-flip test cannot go below p = 0.25.

This run asks the same question once, on history groups nobody has seen: **at 1,200 tokens, does
MindGraph answer decision-lineage audits more accurately than Supermemory?**

## Worlds

- **Held out, committed before this protocol.** Four decision-lineage history groups of 12
  worlds, drawn from secret seeds with `split-worlds --generator generate-efficiency --recipe
  "--family decision_lineage --groups 1"`:
  - `scenarios/held-out/efficiency-dl-20261207.commitment.json` (two groups, PR #8);
  - `scenarios/held-out/efficiency-dl-20261207b.commitment.json` (two groups, this PR).
- **Scope (owner ruling 2026-12-07).** The primary endpoint uses the medium and hard worlds
  (8 per group, 32 in all). On the open worlds only these strata passed the headroom gate (full
  transcript lower bound ≥ 0.85, best of keyword and dense search upper bound ≤ 0.40); easy failed
  on the transcript side (0.82). Easy worlds are run and reported as diagnostic.
- **Headroom on these worlds.** The gate is measured on the held-out worlds themselves, with the
  standard controls at the gate's settings (`run-controls-v2`: natural mode, silent observation
  turns, k 8, 1,200 tokens). A primary stratum that fails here is reported as diagnostic, and the
  primary endpoint uses the stratum that passes. If neither passes, the primary endpoint is
  reported as "not measured: no headroom".
- **Reveal.** After the results are merged, both private manifests are published and
  `verify-held-out --private … --regenerate` is run on each.

## Systems and settings

Unchanged from the 2026-12-07 comparison, so this run confirms that result and nothing else:

- **MindGraph:** server binary `mindgraph-server-61b2ad2333d4` (mindgraph-rs `61b2ad23`), the
  server settings of that comparison's group-g01 script (sha256
  `5da7e67252f411172a40c479adb88a3386df5c80dbba08ca422753ecf1264905`): Haiku 5.5 on Bedrock for
  reality, intent, action, memory and ontology; `qwen/qwen3.6-plus` for epistemic; wiki
  compilation off. History ingested once per group (`--shared-ingestion`).
- **Supermemory:** API v5, product defaults (profile plus search, 10 results), shared namespace
  per group, processing timeout as in that comparison.
- **Controls,** in the same sweeps: keyword search, dense search, the transcript cut to the
  budget, no memory, and the whole transcript.
- **Budgets** 300, 600, 1,200 and 2,400 tokens, `--k-policy fill`.
- **Reader** `strong-model` (`openai/gpt-5.4-mini`), qualified under `natural-v3` (record
  `reader-90bd428948cc-20261206T225547Z`). **Scoring** `natural-v3`. Its deterministic
  `answer_accuracy` is identical to `natural-v2`'s, which the 2026-12-07 comparison used.
- **Code:** this repository at the merge commit of this protocol. Before any model call,
  `verify-held-out --regenerate` must pass for both sets at that commit.

## Primary endpoint and test

- **Endpoint:** MindGraph minus Supermemory, deterministic `answer_accuracy`, at 1,200 tokens,
  on the medium and hard held-out worlds.
- **Unit:** the history group. Its members share one history and one ingestion, so worlds within
  a group are not independent. One value per group: the mean over its primary worlds of
  MindGraph's score minus Supermemory's.
- **Test:** a one-sample t-test on the four group values, three degrees of freedom, two-sided,
  α = 0.05 (critical value 3.182). This is the group-estimate t-test of Ibragimov and Müller
  (2010). It stays valid with few groups and with different variances across groups at this
  level. The exact sign-flip test cannot reach p < 0.05 with fewer than six groups.
- **Power, computed before the run:** with the open groups' spread (SD 0.07 across groups), four
  groups detect a lead of 0.42 with probability above 0.99. They detect 0.25 (SD 0.10) with
  probability 0.90, and 0.15 with probability 0.53.
- **Reported with it:** the mean lead and its 95% interval (mean ± 3.182 × SE), the four group
  values, and world-level win/loss/tie counts.
- **One primary comparison.** Everything below is secondary and is not corrected for
  multiplicity.

## Secondary and guard results (all reported, whatever they show)

- The same group-level statistic at 300, 600 and 2,400 tokens. We expect MindGraph to trail or
  tie at 300.
- MindGraph against the better of keyword and dense search, and against the whole transcript. We
  expect the whole transcript to stay more accurate.
- All tiers, easy included, as diagnostic.
- Judged accuracy (`answer_accuracy_judged`), with a judge budget. Unjudged pairs are shown as
  ranges.
- Ingestion cost and time per system, read cost, and cost per correct answer, as in the
  2026-12-07 report.

## Invalid rows and failures

- Invalid trials are counted and listed. A world with an invalid trial in either system is left
  out of both systems' group values. If more than two of a group's eight primary worlds are left
  out, that group is reported but not counted, and the test runs on the remaining groups, with
  its degrees of freedom stated.
- **Before any result is read,** a run that fails for infrastructure reasons may be repeated once
  into a fresh namespace or database, with the reason disclosed. Examples: a provider 5xx at
  ingestion, or the server not starting.
- **Never after a result is read.** A completed run is not repeated.
- If MindGraph's extraction ends with errors on any session, the run continues and the count is
  reported.

## Order, machine and spend

- Runs start only after the long-history run (`results/aggregated/efficiency-long-history-20261207-protocol.md`)
  has finished. No two MindGraph servers share the machine, and no builds run during the run.
- Groups run one after another: MindGraph, then Supermemory, then the gate controls.
- **Spend, from the 2026-12-07 g01 run:**

  | Item | Per group | Four groups |
  |---|---:|---:|
  | OpenRouter, MindGraph epistemic extraction + reader + controls | ~$8.8 | ~$35 |
  | OpenRouter, Supermemory reads | ~$0.2 | ~$1 |
  | Bedrock (AWS credits), MindGraph extraction | separate | separate |
  | Supermemory | ≥ $0.26 | ≥ $1 |
  | Gate controls and judge | | ~$2 |

  Each sweep runs under the cap its dry run prints. The owner approves the total before the first
  call.

## Data the system was tuned on

MindGraph's read path and the benchmark were developed on the open groups `g00`–`g02` (seed
20261112) and earlier development worlds. The four held-out groups come from secret seeds drawn on
2026-12-07, after that development. No run of any system has read them.

## Predictions (written before the run)

1. At 1,200 tokens MindGraph leads Supermemory by at least 0.25 on the primary worlds. The lead
   is positive in all four groups, and the t-test rejects at α = 0.05.
2. At 300 tokens MindGraph trails or ties Supermemory.
3. The whole transcript is more accurate than MindGraph at every budget.
4. The held-out lead is smaller than the open groups' 0.42, by regression to the mean, but not
   below 0.25.
