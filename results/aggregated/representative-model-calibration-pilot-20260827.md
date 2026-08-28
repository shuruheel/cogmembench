# Representative-model calibration pilot — 2026-08-27

## Status

This is **development smoke evidence**, not a completed representative-model calibration or a
publication result. The pilot used one seeded easy world from each cognitive-v2 family and one
repetition. Provider routing was locked and fallback-free, but the OpenRouter model aliases were
not provider-native snapshot pins. A post-run audit found systematic recursive read-budget
overruns; those cells are defect-localization evidence, not matched-budget comparisons.

## Design

- Scenario artifact: `scenarios/fixtures/cognitive-v2-smoke-42.jsonl`
- Reproduction model catalog: `configs/models-calibration-20260827.yaml`
- Seed/repetition: 42
- Models: Qwen 3 32B through DeepInfra, Gemini 2.5 Flash through Google AI Studio, and GPT-5.4 mini
  through OpenAI
- Conditions: one stateless control per model plus `automatic-passive` on the reference adapter,
  mapped MindGraph journal retrieval, and MindGraph native BM25/FTS retrieval
- MindGraph runtime: isolated in-memory debug server with wiki autocompile and bibliographic
  enrichment disabled
- MindGraph serving source: `eb16799668f41960d9d3ded706442a87a40d9fa5`
- MindGraph binary SHA-256:
  `4dbb2081414f32cd7efa6b8b4abc38af28e4b022babccbd7e367390dedb4b5af`
- Retrieval budget: eight items and 1,200 matched context tokens

Stateless was not rerun per adapter because it has no substrate. The mapped and native cells used
the same scenarios, seed, condition, model route, and budgets; their intended difference was the
retrieval implementation.

## Task-success means

Each cell contains only three trials, so the values below are descriptive and have no useful
uncertainty estimate.

| Model alias | Provider model | Stateless | Reference automatic | MindGraph mapped automatic | MindGraph native automatic |
| --- | --- | ---: | ---: | ---: | ---: |
| `open-model` | `qwen/qwen3-32b` | 0.028 | 0.000 | 0.194 | 0.000 |
| `google-model` | `google/gemini-2.5-flash` | 0.000 | 0.000 | 0.000 | 0.000 |
| `strong-model` | `openai/gpt-5.4-mini` | 0.000 | 0.583 | 0.606 | 0.278 |

For the strong model, the three-family automatic profile was:

| Family | Reference | MindGraph mapped | MindGraph native |
| --- | ---: | ---: | ---: |
| Bitemporal belief revision | 0.750 | 0.917 | 0.833 |
| Decision lineage | 1.000 | 0.900 | 0.000 |
| Recursive investigation | 0.000 | 0.000 | 0.000 |

The apparent mapped-versus-reference difference is one world per family and is not an efficacy
claim. The native regression is also not a stable estimate.

## Cost and validity

The runner marked all 36 trials structurally valid, and all 300 completed inference requests
carried provider-reported costs; none were refused by the guard. The later budget audit means the
nine persistent automatic recursive rows are not valid matched-budget evidence.

| Model alias | Requests | Manifest cost (USD) |
| --- | ---: | ---: |
| `open-model` | 100 | 0.01615144 |
| `google-model` | 100 | 0.04284020 |
| `strong-model` | 100 | 0.04664175 |
| **Total** | **300** | **0.10563339** |

The OpenRouter account usage increased by $0.10201689 across the captured account window. Because
that window and the run-manifest boundary were not synchronized exactly, this report conservatively
uses the larger $0.10563339 manifest sum. Both are far below the user-authorized $5 ceiling.

The runner now records provider/model routing and response costs and refuses a request before its
conservative catalog-price bound would cross the per-run cap. This protects paid development runs;
it does not replace a separately frozen aggregate publication budget.

## Failure localization

- The strong-model native decision-lineage trial omitted the decisive evidence from the top-eight
  context and reproduced an incorrect certificate identifier from a retrieved assistant artifact.
  That is evidence for a retrieval/context-selection failure in this world, followed by answer
  contamination.
- Several otherwise semantically plausible answers failed strict output contracts. One recurring
  example supplied descriptive text for `later_evidence_excluded` where the evaluator requires a
  boolean. This is model/schema-following failure, not evidence that memory was absent.
- Recursive investigation remained zero across every model and backend. Every persistent
  automatic cell exceeded the declared 100-token checkpoint ceiling: initial reuse injected
  147–248 tokens and repaired reuse injected 106–176. Retrieval selection used a word-only regex
  while evaluation counted the exact rendered context with the punctuation-aware benchmark
  counter. This is a harness budget-invariant defect; ranking and revision interpretation cannot
  be cleanly assessed from these recursive rows.
- Gemini's zero scores across stateless, reference, mapped, and native cells show that this small
  setup is not discriminative for that route. It should not be interpreted as a substrate ranking.

## Gate decision and next P0

Representative-model calibration remains open. Before a larger repeated run:

1. Use the benchmark token counter on the exact injected representation, invalidate any residual
   over-budget row, and pass adapter-wide recursive budget regressions.
2. On fresh clean smoke worlds, freeze a trace-based failure taxonomy for retrieval/ranking,
   schema adherence, and recursive repair.
3. Preregister the corresponding single-feature development ablations and any prompt/schema repair;
   do not rescore these observed rows as if the repair had been prespecified.
4. Run fresh easy/medium/hard worlds with repeated provider samples, provider-native snapshots where
   available, and an aggregate campaign budget guard.

Step 1 was completed after this pilot: a fresh credential-free reference/mapped/native correction
smoke produced zero overruns across 24 retrieval checkpoints. See the
[budget-invariant validation](retrieval-budget-invariant-validation-20260827.md). The correction does
not change this report's historical validity boundary; steps 2–4 remain open.

Run-level manifests and evaluated rows are retained under `results/raw/` and `results/evaluated/`
with the `calibration-*20260827` prefix.
