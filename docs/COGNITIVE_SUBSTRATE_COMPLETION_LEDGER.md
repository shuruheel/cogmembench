# Cognitive Substrate 2.0 completion ledger

Updated: 2026-08-31

The credential-free implementation is complete. The machine-readable source of truth is
[`configs/cognitive_v2_completion.json`](../configs/cognitive_v2_completion.json). “Implemented”
means code, configuration, documentation, or validation machinery exists; it does not silently
promote an unexecuted scientific gate to “passed.”

## Mechanical closeout

The final credential-free rehearsal generated a fresh 450-scenario publication-shaped suite:
150 worlds per core family, balanced across easy, medium, and hard tiers. Gold, generator,
counterfactual, and release validations passed. Against a separately seeded development suite,
the publication candidate had zero overlap in public hashes, causal content, causal worlds,
structural fingerprints, and realization-pattern identifiers. Shared lexical n-grams are reported
but do not substitute for structural separation.
The compact evidence and artifact hashes are retained in
`results/aggregated/cognitive-v2-publication-rehearsal-20260717.json`; the multi-megabyte temporary
scenario files are intentionally not treated as a frozen publication dataset.

The release workflow embeds a canary in every scenario and writes an adjacent hash manifest. The
freeze workflow now verifies and hashes both the dataset and that passing release manifest. The
built-in publication realization pack is deliberately labeled implementation-team-authored; it
does not masquerade as the independently authored pack required for the final human-validity case.

## Phase status

| Phase | Credential-free implementation | Remaining exit dependency |
| --- | --- | --- |
| A — specification | Complete | Owner approval of Gates 0–1 |
| B — harness/skeleton | Complete | Live Mem0, Zep, and Cognee execution |
| C — first slice | Complete; local MindGraph real-model development smoke exists | Repeated representative execution and independent external systems |
| D — generators/environment | Complete; mechanical Gate 2 passes | None |
| E — evaluators/metrics | Complete | Independent blinded annotations for Gate 3 |
| F — suites/baselines/adapters | Complete | Live external matrix, empirical calibration, independently authored realizations |
| G — pilot/freeze | Tooling complete; three-model development smoke and budget-invariant correction complete | Repeated snapshot-pinned pilot, annotations, vendor review, and frozen-pilot evidence |
| H — study/launch | Execution and analysis pipeline complete | Gate-ordered publication execution and launch |

## Irreducible deferrals

Credential- or endpoint-gated work:

- Live Mem0, Zep/Graphiti, and Cognee portability and full-protocol runs.
- Repeated provider-native-snapshot calibration and the multi-model frozen pilot. A
  provider-locked three-model, three-easy-world development smoke completed on 2026-08-27 but is
  not the repeated calibration or frozen pilot.
- Complete provider/server cost observations and empirical power inputs.
- The frozen held-out publication matrix and resulting fitted analyses.

External-human or publication acts, which are not responsibly automatable:

- Independent annotations and independently authored natural-language realizations.
- Named external protocol review and vendor configuration review.
- Owner signoff, the actual preregistration freeze, arXiv submission, and public launch.

Templates, blinded packets, scoring thresholds, review registry, immutable freeze machinery,
reproducibility instructions, and launch evidence requirements are implemented so these are
execution dependencies rather than missing engineering.

## Post-closeout evidence and correction queue

The current detailed evidence lives in the
[implementation status](COGNITIVE_SUBSTRATE_IMPLEMENTATION_STATUS.md). The 2026-08-27 pilot
completed 36/36 runner-valid trials and 300 provider-cost observations for $0.10563339. Subsequent
audit
found that adapter selection used a word-only token estimate while injected-context evaluation
used the benchmark's punctuation-aware fallback counter. Every persistent automatic recursive
pilot row therefore exceeded its declared 100-token checkpoint ceiling. The invariant is now
repaired: fresh reference, mapped, and native-search smoke runs completed 9/9 valid trials and
24/24 retrieval checkpoints with zero overruns. Gate 4 remains open for repeated representative,
snapshot-pinned observations; the earlier pilot rows remain invalid matched-budget evidence.

The recursive residual sequence subsequently completed on its fresh frozen worlds. Typed capture
passed only for mapped MindGraph, failed the intended cross-backend gate, and correctly stopped its
dependent C2/R1 branch. The schema-sentence canary stopped on a 12/12-valid control; aggregate paid
spend was $0.0632025. This is mechanism and stop-rule evidence, not a gate pass. See the
[2026-08-28 sequence report](../results/aggregated/recursive-frozen-sequence-20260828.md).

A separately preregistered C1b replacement subsequently passed the candidate-to-context gate on
fresh worlds. Replacement C2c then completed 18/18 valid rows with all public lifecycle, repair,
selection, and budget audits passing, but the typed-repair control matched revision-aware
supersession on every downstream repaired outcome. The frozen no-difference gate stopped C2c. R1
was not run because all revised targets were already top-eight candidates. The recursive P0
mechanism chain is therefore terminally closed, while representative-model efficacy remains
unestablished. See the
[2026-08-31 C2c report](../results/aggregated/recursive-revision-v4-20260831.md).
