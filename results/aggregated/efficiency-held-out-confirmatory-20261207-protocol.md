# Protocol: confirmatory held-out run, MindGraph vs Supermemory (registered 2026-12-07, before the run)

Committed before any model call on the held-out worlds. Written by MindGraph's authors. An
independent pre-run audit (2026-12-07) returned twelve findings; all are folded in below.

## Question

[The 2026-12-07 comparison](efficiency-supermemory-20261207.md) found MindGraph ahead of
Supermemory from 600 tokens up. At 1,200 tokens the scores were 0.66 against 0.24 over all
tiers, and MindGraph was ahead in all three history groups. Those groups were seen while the
system and the benchmark were developed, and one was added after the other two had been read,
so that result is exploratory. At three groups the report's sign-flip test cannot go below
p = 0.25.

This run asks one question once, on history groups nobody has seen: **at 1,200 tokens, on
medium and hard decision-lineage audits, does MindGraph answer more accurately than
Supermemory?**

## Worlds and scope

- **Held out, committed before this protocol.** Four decision-lineage history groups of 12
  worlds each, drawn from secret seeds with `split-worlds --generator generate-efficiency
  --recipe "--family decision_lineage --groups 1"`:
  - `scenarios/held-out/efficiency-dl-20261207.commitment.json`: two groups, PR #8;
  - `scenarios/held-out/efficiency-dl-20261207b.commitment.json`: two groups, this PR.

  Each group is 4 easy, 4 medium and 4 hard worlds.
- **Primary scope: medium and hard, 8 worlds per group, 32 in all (owner ruling, 2026-12-07).**
  On the open worlds only these strata passed the headroom gate. Easy failed on the transcript
  side: its lower bound was 0.82, against the gate's 0.85. Disclosures about this scope:
  - The ruling was made after the exploratory per-tier tables were public.
  - It lowers MindGraph's exploratory lead. On medium and hard worlds at 1,200 tokens the open
    groups' leads were 0.42, 0.44 and 0.31 (mean 0.39, SD 0.07), against 0.42 over all tiers,
    because easy worlds favoured MindGraph in two groups.
  - The exploratory comparator for the primary endpoint is therefore 0.39.
  - Easy worlds are run and reported as diagnostic. They are never promoted into the primary
    endpoint, even if they pass the gate here.

## Headroom gate, decided before any system score is aggregated

1. For each group, the gate controls run **first**, through `run-controls-v2` at the gate's
   settings: natural mode, silent observation turns, k 8, 1,200 tokens, with the four standard
   arms.
2. After all four groups' controls exist, run `cogmembench headroom` on the 48 held-out worlds.
   Its verdict is committed to the repository **before any MindGraph or Supermemory score is
   aggregated**.
3. **Rule.** The primary endpoint uses the primary strata that pass. A stratum the gate reports
   as "not measured" counts as failed. If medium and hard both fail, the primary endpoint is
   "not measured: no headroom".

## Systems and settings

These match the exploratory comparison, except for the code differences listed under Code.

- **MindGraph**
  - Server built from mindgraph-rs `61b2ad23`, binary sha256
    `7900cba1fcd1c479d9dfa5380173e51bf0e0c7246d5b50d25bcfa6fc30d89a95`.
  - Extraction models:
    - reality, intent, action, memory and ontology: `bedrock:anthropic/claude-haiku-5.5`
      (us-east-1);
    - epistemic: `qwen/qwen3.6-plus` through OpenRouter, sorted by throughput;
    - fallback: `openai/gpt-5.5`.
  - Embeddings: `text-embedding-3-small`.
  - Server settings:
    - reasoning off;
    - wiki compilation off;
    - bibliographic enrichment off;
    - **prompt caching off.** Production turned caching on on 2026-12-07, and the long-history
      protocol uses it on. This run keeps it off, as the exploratory run had it.
  - Read flags on: source default, budget tokenizer, subject first, supersedes promote, seed id
    bridge, changes block.
  - W1 settings: semantic collisions on, triage `openai/gpt-6-luna`, confirm
    `qwen/qwen3.6-plus`, retraction suppression on.
  - Adapter read settings: `node_limit` 40, `chunk_limit` 5.
  - History ingested once per group (`--shared-ingestion`).
- **Supermemory**
  - API v5 with product defaults: profile plus search, `search_limit` 10, hybrid search,
    dynamic dreaming.
  - One neutral namespace per group (`sessions-<hash>`), and **`processing_timeout_seconds`
    3,600**, the exploratory value.
  - The run date and any API version header are recorded for each group. The hosted service
    can change between groups.
- **Controls,** in the same sweeps: keyword search, dense search, the transcript cut to the
  budget, no memory, and the whole transcript.
- **Budgets and reading**
  - Read budgets 300, 600, 1,200 and 2,400 tokens, `--k-policy fill`, as in the exploratory
    run.
  - One trial per world.
  - Reader `strong-model`: `openai/gpt-5.4-mini` with provider `openai` only, temperature
    omitted, output cap 1,024, scaffold `canonical-v1`. `configs/models.yaml` has sha256
    `bcf70aeb8e4faab33816dcad2a2cd872029004009b9e9abcd8aba9e776137d6c`, unchanged since the
    exploratory run.
  - The reader is qualified under `natural-v3` (record `reader-90bd428948cc-20261206T225547Z`),
    and runs use `--reader-qualification require`.
- **Code:** this repository at the merge commit of this protocol. Changes since the exploratory
  commit `0384b2b`:
  - **Supermemory adapter:** server errors 500, 502, 503 and 504 are repeated, up to six
    attempts (#5). It changes behaviour only when the service fails.
  - **Config parser:** the no-PyYAML fallback now reads bare flow lists and inline comments.
    The bench environment has no PyYAML. On 2026-12-07 the old and new parsers gave identical
    results for every config this run reads; the only difference was in
    `models-readers.yaml`, which this run does not use.
  - **Scoring:** `natural-v3` is the default. Its deterministic `answer_accuracy` is identical
    to `natural-v2`'s, under which the exploratory run was scored.
  - **Other:** a variable rename in the MindGraph adapter (no behaviour change); reader
    qualification; held-out splitting; judge and annotation command options.
  - Before any model call, `verify-held-out --regenerate` must pass for both sets at this
    commit.

## Primary endpoint and test

- **Endpoint:** MindGraph minus Supermemory, deterministic `answer_accuracy`, at 1,200 tokens,
  on the primary worlds.
- **Unit: the history group.** Members of a group share one history and one ingestion, so they
  are not independent. Each group contributes one value: the mean, over its primary worlds, of
  MindGraph's score minus Supermemory's.
- **Test:**
  - a one-sample t-test on the group values, with q − 1 degrees of freedom, two-sided,
    α = 0.05;
  - with four groups, df = 3 and the critical value is 3.182;
  - this is the group-estimate t-test of Ibragimov and Müller (2010). At this level it stays
    conservative with few groups and with variances that differ between groups;
  - an exact sign-flip test cannot reach p < 0.05 with fewer than six groups.
- **Computed once,** after all four groups have run. All four groups run to completion,
  whatever the interim results show.
- **Power, computed before the run.** It assumes normal group values, 20,000 simulations.

  | Groups | True lead | Group SD | Power |
  |---|---|---|---:|
  | 4 | 0.39 | 0.07 | > 0.99 |
  | 4 | 0.25 | 0.10 | 0.90 |
  | 4 | 0.25 | 0.15 | 0.62 |
  | 4 | 0.15 | 0.10 | 0.53 |
  | 3, if one group is lost | 0.25 | 0.10 | 0.62 |

  The SD is estimated from three groups, so the interval around it is wide.
- **Reported with the result:**
  - the mean lead and its 95% interval (mean ± t × SE);
  - the four group values;
  - world-level win, loss and tie counts.
- **One primary comparison.** Everything under "Secondary results" is secondary and is not
  corrected for multiplicity.

## What each outcome means

| Outcome | Claim allowed | What follows |
|---|---|---|
| Rejects, mean > 0 | Confirmed on held-out worlds: MindGraph is more accurate than Supermemory at 1,200 tokens on medium and hard decision-lineage audits, with the interval | Published as the confirmatory result |
| Does not reject | "Not confirmed on held-out worlds", with the interval. Not "underpowered" | Published as not confirmed; the exploratory result stays labelled exploratory |
| Rejects, mean < 0 | Supermemory is more accurate on this endpoint | Published as such |
| Not measured (no headroom, or fewer than three groups) | No claim on the endpoint | Published with the reason |

No groups are added to this study after any result. A follow-up is a new, separately
registered study.

## Secondary results (all reported, whatever they show)

- The same group-level statistic at 300, 600 and 2,400 tokens. We expect MindGraph to trail or
  tie at 300.
- **All tiers at 1,200 tokens, as a named replication of the exploratory 0.42.** Easy is
  included here only.
- MindGraph against the better of keyword and dense search, and against the whole transcript.
- **Supermemory at its strongest exploratory setting:** `search_limit` 64 at 1,200 tokens,
  replayed on each group's saved namespace with no new ingestion. In the exploratory run it
  scored 0.315 against 0.24.
- Judged accuracy (`answer_accuracy_judged`) under a $3 judge cap, with unjudged pairs shown as
  ranges.
- Ingestion cost and time for each system, read cost, and cost per correct answer, as in the
  2026-12-07 report.
- Invalid trials counted for each system.

## Invalid rows and failures

- **Invalid worlds**
  - A world with an invalid trial in either system is left out of both systems' group values.
  - If more than 25% of a group's primary worlds are left out, that group is reported but not
    counted.
  - **Sensitivity analysis, specified now:** the same test, with each left-out world scored 0
    for the system whose trial was invalid.
- **Failed runs**
  - A run that ends before writing any scored row may be repeated once, into a fresh namespace
    or database, without opening its partial output. Examples: an ingestion error, a provider
    5xx that the retries do not clear, the server not starting.
  - A second failure makes that group "not measured".
  - A run that wrote scored rows is never repeated.
  - No new groups are drawn.
  - If fewer than three groups are measured, the primary endpoint is "not measured".
- **Extraction errors:** if MindGraph's extraction ends with errors on any session, the run
  continues and the count is reported.

## Held-out integrity until reveal

- Run, bundle and sweep ids use `ho1`–`ho4` and never contain a seed. Group ids such as
  `efficiency-decision_lineage-<seed>-gNN` and ledger paths carry the seed, so per-group sweep
  reports, trial rows and logs stay off this repository until reveal.
- Before every commit of results, run `verify-held-out --commitment … --worlds … --private …
  --scan-repo .` for both sets.
- After the results merge, both private manifests are published, and `verify-held-out
  --regenerate` is run on each. The world rows and logs then go into a release, as in the
  2026-12-07 report.
- No leaderboard row is produced in this study. A row's world set would be the 32 primary
  worlds, while the commitments cover 48. That is a later step.

## Order, machine, spend and stop rule

- **Order**
  - Runs start only after the long-history run has finished
    (`results/aggregated/efficiency-long-history-20261207-protocol.md`).
  - No two MindGraph servers share the machine, and no builds run during the run.
  - For each group: gate controls, then MindGraph, then Supermemory, then the `search_limit` 64
    replay. The groups run one after another.
- **Spend,** estimated from the 2026-12-07 g01 run:

  | Item | Per group | Four groups |
  |---|---:|---:|
  | MindGraph ingestion, all-in (Bedrock on AWS credits plus OpenRouter) | ~$16.3 | ~$65 |
  | OpenRouter for MindGraph's run: epistemic extraction, reader and sweep controls (part of the line above for extraction) | ~$8.8 | ~$35 |
  | OpenRouter for Supermemory reads and the 64-result replay | ~$0.4 | ~$2 |
  | Supermemory service | ≥ $0.26 | ≥ $1 |
  | Gate controls | | ~$1 |
  | Judge (cap) | | $3 |

  - **Total cap: $110 across all providers.**
  - Each sweep also runs under the cap its dry run prints.
  - The owner approves the total before the first call.
  - `spend_ledger.py snapshot` is taken before the first group and after the last.
- **Stop rules**
  - If a group's MindGraph ingestion ledger exceeds 1.5 times its dry-run estimate, stop before
    the next group and report.
  - If cumulative spend would pass $110, stop and report.

## Data the system was tuned on

MindGraph's read path and the benchmark were developed on the open groups `g00`–`g02`
(seed 20261112) and on earlier development worlds. The four held-out groups come from secret
seeds drawn on 2026-12-07, after that development. No run of any system has read them.

## Predictions (written before the run)

The confirmatory criterion is prediction 1 only. Each of the others is scored separately and
reported, right or wrong.

1. **Criterion:** the test rejects with a mean lead above 0.
2. The mean lead is at least 0.25. It is below the open groups' 0.39 (regression to the mean),
   but not below 0.25.
3. The lead is positive in all four groups.
4. At 300 tokens MindGraph trails or ties Supermemory.
5. The whole transcript is more accurate than MindGraph at every budget.
6. With `search_limit` 64, Supermemory stays at least 0.20 behind MindGraph at 1,200 tokens.
