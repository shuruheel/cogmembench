# Metrics

Updated: 2026-08-27

CogMemBench reports disaggregated metrics. Missing provider measurements are `null`, never
fabricated.

## Cognitive-v2 primary endpoints

- Recursive investigation: `trace_verified_reuse_accuracy` and
  `trace_verified_repaired_reuse_accuracy`.
- Bitemporal belief revision: `belief_v_k_accuracy`, `dependency_invalidation_f1`, and
  `unaffected_artifact_preservation_rate`.
- Decision lineage: faithful decision-time evidence/action/outcome reconstruction and exclusion
  of later evidence, reported with execution and rationality diagnostics.

`task_success` is a diagnostic family composite unless a frozen protocol promotes it. The world,
not a checkpoint or retrieved item, is the statistical unit. Read-budget compliance is an
invariant: selection and post-render accounting must use the same benchmark counter, and an
over-budget row is invalid rather than a low-scoring treatment observation.

## Schema-v1 compatibility outcome

`task_success`, `continuity_accuracy`, `belief_update_accuracy`,
`contradiction_handling`, and `long_horizon_recovery` are normalized to `[0,1]` from explicit
scenario checks. Duplicate work rate is repeated completed action markers divided by all
action markers.

## Memory and retrieval

`memory_precision`, `memory_recall`, `memory_contamination`, `supersession_correctness`,
`provenance_completeness`, `structural_quality`, `retrieval_precision`, and
`retrieval_recall` are computed from memory snapshots and trace IDs. Structural quality is
diagnostic: it cannot increase task success merely because a response uses typed nodes.
Expected durable memories are matched one-to-one with graph records, so one broad summary
cannot satisfy several expected memories. Supersession requires an exact new-to-old
`Supersedes` edge (or an exact `superseded_by` reference); provenance requires source fields
or evidence/source edges connected to the matched record.

## Efficiency

The harness records input, output, provider-reported reasoning, historical/retrieved context
tokens, calls, tool calls by type, wall latency, configured price estimate, graph bytes/node/
edge growth and duplicate work. The default tokenizer is a deterministic Unicode word/punctuation
counter; real providers may additionally supply authoritative token usage. Harness-side
flat-hybrid embedding calls, input tokens, latency and configured cost are reported separately.
MindGraph server-side extraction and embedding usage remains unavailable until the server
exposes it and is never silently included as zero cost. Reports identify the accounting source.

### Cost per correct answer

`reports/amortised_cost.py` asks how many reads one ingestion of a history must serve before a
memory system costs less per correct answer than reading the whole transcript. Per arm, read
budget B and family:

- E: dollars for one ingestion of the history. By default the per-world mean of the trial's
  memory cost (`capture_prices.json`; each trial ingests its history once). With
  `--usage-ledger ARM=PATH`, the ledger's `provider_cost_usd` sum divided by the arm's trials in
  the report, all budgets together. MindGraph has no price in `capture_prices.json`, so its E is
  `unknown` without a ledger; Mem0 and Zep are `unknown`; Supermemory is a lower bound.
  Stateless and both transcripts have E = 0; `bm25-content` is local, so E = 0.
- r: `metrics.estimated_inference_cost_usd` summed over valid trials, per scored checkpoint.
- acc: the checkpoint mean of the metric. For `answer_accuracy_judged`, an incomplete cell gives
  `judged_cell`'s range, and every number below is a range.
- cpc(N) = (E + N r) / (N acc). The full transcript has E = 0, so cpc_full = r_full / acc_full.
- Break-even N* = E / (acc x r_full / acc_full - r): past N* reads per ingestion the arm costs
  less per correct answer. "never" when the denominator is at most 0; "always" when E = 0 and
  the arm is already cheaper.

Columns: accuracy; E per history; read $ per checkpoint; cpc at N = 1, as run, if shared and
unbounded (r / acc); N* against `transcript-full`. As run, N is the checkpoints per trial
(1 for decision lineage, 3 for bitemporal), since each trial ingests once. If shared, N is
`efficiency_history.checkpoints_per_history` (K members x c checkpoints, 12 or 36 at the default
group size); without that metadata it is the world's own checkpoint count.

Unknown is never 0: an unknown E makes cpc at finite N and N* `unknown`, though r / acc is
still shown. A lower-bound E prints `>= $x` and `>= n`. Zero accuracy prints "no correct
answers".

Worked check (BEAM): $37.71 of extraction over 20 conversations is E = $1.8855. With the full
transcript at $0.03 a read, equal accuracy and free reads (r = 0), N* = 1.8855 / 0.03 = 62.9:
the graph pays off after about 60 reads per conversation.

The numbers mean something only after a paid sweep; on `deterministic-v1` every cost is 0 or
unknown.

## Tool policy

Expected opportunities in evaluator annotations are matched to observable tool traces:
appropriate/missed/unnecessary retrieval, appropriate/missed/redundant/harmful write, and
correct primitive selection. Rates use opportunity counts as denominators and are null when
the condition has no memory tools.

## Optional composite

The default composite is
`0.30 task_success + 0.20 continuity + 0.15 belief_update + 0.10 contradiction + 0.10 recovery + 0.05 memory_precision + 0.05 memory_recall + 0.05 (1-contamination)`.
Weights live in `configs/metrics.yaml`, are printed in every report, and may be changed before
a run but not after observing its results.
