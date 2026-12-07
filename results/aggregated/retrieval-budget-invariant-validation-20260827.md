# Retrieval-budget invariant validation — 2026-08-27

## Status

The retrieval-budget enforcement defect discovered after the representative-model pilot is repaired
and passes fresh credential-free correction smoke. This is harness-correctness evidence, not model
or substrate efficacy evidence, and it does not retroactively rehabilitate earlier over-budget rows.

## Correction

- Reference, mapped-external, flat BM25, summary, vector, and hybrid selection now use the shared
  punctuation-aware benchmark token counter on the representation exposed to the agent.
- Canonical, content, and summary renderings share one rendering function between adapter selection,
  passive prefetch, and active retrieval tools.
- Active retrieval requests are capped by the checkpoint ceiling even when the model requests a
  larger limit or omits one.
- Passive and active paths re-count the rendered evidence after retrieval. A residual overrun raises
  `RetrievalBudgetError`, which the runner records as an invalid trial instead of scoring it.
- Summary construction reserves its header tokens, uses the shared counter, and prioritizes
  query-relevant current evidence when the exact ceiling cannot hold every line.

The read ceiling applies to rendered retrieved evidence. Fixed chat/tool protocol framing remains
visible in model-input telemetry but is not charged as treatment evidence.

## Regression evidence

- Full test suite: 186 passed, 7 skipped.
- Changed-file Ruff checks: passed.
- Adversarial coverage proves a deliberately nonconforming adapter produces an invalid runner row.
- Reference and mapped-external punctuation fixtures reject a four-token rendering under a
  three-token ceiling.
- Exact-rendering checks cover flat, summary, vector, and hybrid local baselines.
- Active-tool tests cover checkpoint caps and the post-render fail-closed guard.

## Fresh smoke

All runs used `deterministic-v1`, `automatic-passive`, seed 42, the three easy worlds in
`scenarios/fixtures/cognitive-v2-smoke-42.jsonl`, and fresh adapter namespaces. There were no paid
provider calls.

| Adapter | Valid trials | Invalid trials | Portability | Recursive initial reuse | Recursive repaired reuse |
| --- | ---: | ---: | --- | ---: | ---: |
| Reference | 3 | 0 | In-process reference | 99 / 100 tokens | 68 / 100 tokens |
| MindGraph mapped | 3 | 0 | Passed | 99 / 100 tokens | 68 / 100 tokens |
| MindGraph native search | 3 | 0 | Passed | 96 / 100 tokens | 96 / 100 tokens |

Across all nine trials and 24 retrieval checkpoints, there were zero overruns. Maximum observed
budget utilization was 99%. The native smoke used an isolated debug server built from the dirty,
unreleased MindGraph/Mnestic working trees on a temporary database; its manifest intentionally does
not claim a release binary or clean source state.

The recursive diagnostic task-success values were 0.000 for reference, 0.000 for mapped MindGraph,
and 0.333 for native MindGraph. They are single-world deterministic policy diagnostics. Their value
here is that scoring proceeded under the declared ceiling; they are not substrate rankings.

## Evidence artifacts

- `results/raw/budget-invariant-reference-smoke-20260827.manifest.json`
- `results/raw/budget-invariant-mindgraph-mapped-smoke-20260827.manifest.json`
- `results/raw/budget-invariant-mindgraph-native-smoke-20260827.manifest.json`
- Corresponding raw, evaluated, trace, and steering artifacts share each run-ID prefix.

## Next gate

Before another multi-model matrix, freeze the residual failure taxonomy on fresh worlds and
preregister the smallest retrieval, schema-adherence, and recursive-repair ablations. Then run one
cost-capped strong-model canary. Repeated representative calibration follows only if that canary is
valid and discriminative.
