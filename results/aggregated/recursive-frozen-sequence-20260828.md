# Recursive residual frozen sequence — 2026-08-28

This report executes the four-cell sequence frozen in
[`recursive-residual-v1-20260827.json`](../../configs/preregistrations/recursive-residual-v1-20260827.json).
The unit is the paired scenario/world. Exact counts are development diagnostics; three worlds do
not support confidence intervals or efficacy claims.

## Frozen evaluation suite

- File: `scenarios/diagnostic/recursive-ablation-20260828.jsonl`
- SHA-256: `a4d9bb1021ea0d4ed29cd4b8ff6a6194673942537b5a4a74fe0b670b88b9415c`
- Shape: three recursive-investigation worlds, one each at easy, medium, and hard difficulty
- Validation: 3/3 schema/oracle and 6/6 initial/corrected counterfactual worlds passed; all
  recursive-family structural checks passed. The targeted suite intentionally omits the other two
  core families and is not represented as a complete three-family generator suite.
- Separation: zero public-hash and zero causal-world-ID overlap with the seed-42 and seed-20260827
  suites.

## C1 — typed conclusion capture: stop

All 18 admissible rows were valid and all rendered contexts stayed at or below the frozen
100-token checkpoint ceiling. Each intervention arm wrote exactly one public-ID Conclusion per
world, and the nine capture trace events all record `used_hidden_truth=false`.

| Backend | Semantic inclusion, control | Semantic inclusion, intervention | Paired verified-reuse gains | Losses | Gate |
| --- | ---: | ---: | ---: | ---: | --- |
| Reference | 0/3 | 0/3 | 0 | 0 | Stop |
| MindGraph mapped | 0/3 | 3/3 | 3 | 0 | Go locally |
| MindGraph native retrieval | 3/3 | 2/3 | 0 | 1 | Stop |

Typed promotion is causally useful in the mapped adapter, where it replaces an otherwise omitted
target. It is not sufficient in the reference ranker and is redundant-to-harmful in the native
cell, which already recovered the generic assistant observation in control. The preregistered
cross-backend C1 gate therefore does not pass.

## C2 and R1 — not run

C2 requires C1 to pass with typed capture enabled identically in both arms. R1 in turn requires
the C1/C2 intervention lifecycle in both arms. Because C1 stopped, executing either dependent cell
would violate the frozen sequence. No C2 or R1 result is claimed.

## S1 — exact schema sentence: stop, nondiscriminative control

S1 used the reference adapter to isolate the scaffold change. Both arms used
`openai/gpt-5.4-mini`, routed only to OpenAI through OpenRouter with fallbacks disabled, and the
same worlds, lifecycle policy, retrieval settings, and evaluator.

| Measure | Canonical control | Schema-sentence intervention |
| --- | ---: | ---: |
| Valid rows | 3/3 | 3/3 |
| Strict JSON objects with every requested key | 12/12 | 12/12 |
| Correct semantic fields | 19/36 | 18/36 |
| Maximum rendered checkpoint context | 100 tokens | 100 tokens |
| Provider-reported spend | $0.02932575 | $0.03387675 |

Aggregate spend was `$0.0632025` against the frozen `$1.00` cap. All 78 requests had
provider-reported cost observations and no request was refused. The control had no schema
violation for the intervention to repair, so the frozen stop rule applies. The one-sentence prompt
change is rejected as nondiscriminative on this canary; the 18-versus-19 semantic-field count also
provides no basis to prefer it.

## Execution exceptions retained as invalid evidence

The first reference launch used `deterministic` instead of the configured `deterministic-v1`
label, producing six HTTP 400 invalid rows. A simultaneous four-cell HTTP launch then caused three
adapter contract resets to contend on `/nodes/delete` and return HTTP 500; those cells were rerun
sequentially with new run IDs. All invalid artifacts remain on disk and were neither scored nor
overwritten. The isolated MindGraph server was stopped, and its temporary database was moved to
Trash for recoverability.

## Decision and next P0

Do not proceed to C2 or broaden retrieval `k`. The next engineering P0 is a superseding,
adapter-aware capture/retrieval design: preserve mapped typed promotion, make the reference ranker
eligible to retrieve typed Conclusions under the same 100-token renderer, and prevent typed
artifacts from displacing already-useful native observations. It requires a new preregistration and
fresh seed because changing ranking or selection after inspecting this result is post-hoc.

The next scientific-readiness P0 remains provider-native snapshot pinning plus an aggregate
campaign guard before a repeated easy/medium/hard calibration. S1 should not be repeated unchanged.
