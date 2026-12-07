# Protocol: long-history tier, MindGraph vs Supermemory (registered 2026-12-07, before the run)

Committed before any model call of this run. Written by MindGraph's authors.

## Question

[The 2026-12-07 comparison](efficiency-supermemory-20261207.md) used 48,000-token histories, which
the reader can take whole. Pasting the history won on accuracy (0.94–0.96) and, with a cheap
reader and the provider's automatic prompt cache, on cost below about 3,500 reads per history.
This run asks what changes when the history is four times longer: 192,239 tokens, 6,122
sessions. That is still within the reader's 400,000-token window. Read budgets go up to 9,600
tokens (the tier rule: history ≥ 20 × budget).

## Design

- **Worlds.** One decision-lineage group of 12 worlds sharing one history:

  ```
  cogmembench generate-efficiency --family decision_lineage --groups 1 --group-size 12 \
    --ratio 20 --ratio-budget 9600 --subject-references alias --seed 20261207
  ```

  sha256 of the file: `c58fe90e71bbf36ce9dd41f34f2e960d736c098451054674ab229b38e814182b`.
  `check-efficiency` passes at budgets 300, 600, 1,200, 2,400, 4,800 and 9,600. Its offline
  proxy, search given the transcript, scores 0.17 to 0.44.
- **Exploratory.** One group, below the three-group minimum, so this is a lead, not a confirmed
  result. Any follow-up groups get their own registration.
- **Systems.** Both in natural mode, history ingested once (`--shared-ingestion`), read budgets
  300, 600, 1,200, 2,400, 4,800 and 9,600.
  - **MindGraph:** the same server binary and models as the 2026-12-07 comparison (mindgraph-rs
    `61b2ad23`; Haiku 5.5 on Bedrock for reality, intent, action and memory;
    `qwen/qwen3.6-plus` for epistemic). One change: prompt caching on, as in production since
    2026-12-07. The usage ledger records cache reads and writes, so a cost without caching can
    be computed from it.
  - **Supermemory:** API v5, product defaults (profile plus search, 10 results), processing
    timeout 7,200 s.
- **Controls.** In the same sweeps: keyword search, dense search, the transcript cut to the
  budget, no memory, and the whole transcript.
- **Code.** This repository at `dfb2498`. It includes the Supermemory adapter's repeat of
  transient server errors (#5); scoring and retrieval are unchanged. Scoring `natural-v3`.
  Reader `strong-model` (`openai/gpt-5.4-mini`).
- **Spend.** The estimate is $62.40 for MindGraph (cap $79.15, which assumes no caching) and at
  least $4.04 for Supermemory (cap $6.32). The owner approved the tier on 2026-12-07.

## What will be reported

- Accuracy by budget for every arm, with per-world MindGraph − Supermemory win/loss/tie counts.
- **Cost per correct answer, calculated four ways.** The reader is billed (a) as run, with
  whatever the provider cached, and (b) at full input price. Each is also recalculated at two
  frontier readers' list prices.
- Ingestion cost and time for each system, and MindGraph's cost with caching removed.
- Every result, whether it favours MindGraph or not, and every failed attempt.

## Predictions (written before the run)

1. **The whole transcript stays the most accurate arm.** We expect at least 0.85, though
   accuracy over a 256,000-token prompt may fall below the 0.94–0.96 seen at 48,000 tokens.
2. **MindGraph at 1,200 tokens scores within 0.15 of its short-history 0.66.** Its read cost
   does not grow with history length.
3. **MindGraph leads Supermemory at 1,200 and 2,400 tokens and trails it or ties at 300.**
4. **MindGraph's break-even against the whole transcript stays in the thousands of reads with
   a cheap, cached reader.** Ingestion and transcript reads both grow with history length. It
   falls to the low hundreds or below with a frontier reader at full price.
