# Recursive C2c revision-aware supersession result

Date: 2026-08-31

Preregistration: [`recursive-revision-v4-20260828.json`](../../configs/preregistrations/recursive-revision-v4-20260828.json)

Machine-readable result: [`recursive-revision-v4-20260831.json`](recursive-revision-v4-20260831.json)

## Decision

**C2c stops because there is no paired downstream difference. R1 is not run. The recursive P0
mechanism chain is closed with an evidence-backed terminal stop.**

All 18 rows were valid. Both arms achieved 9/9 initial verified reuse, 9/9 full repair accuracy,
9/9 semantic repaired-context inclusion, 9/9 trace-verified repaired reuse, zero stale repaired
contexts, and zero stale answers. The intervention passed all nine public supersession audits, but
the control also produced correct revised reuse in all nine paired worlds. There were therefore
zero paired verified-reuse gains, zero losses, and zero stale-context reductions.

The frozen go rule required at least one paired repaired verified-reuse gain or stale-context
reduction. That requirement failed. This is a clean null downstream mechanism result, not a C2c
pass.

R1's frozen prerequisite also did not hold: every intervention revised Conclusion was already in
the unchanged top-eight repaired-reuse candidate set, selected under the 100-token renderer,
semantically present, and trace-verified. Candidate depth is not the limiting mechanism in this
cell, so a top-eight-versus-top-32 R1 would have no registered decision value.

## Frozen sequence integrity

V3 was superseded without generating its seed-20260830 worlds or scoring any cell. A mechanical
seed-42 preflight showed that its top-eight repair read omitted a public initial-signature premise,
so the deterministic repair returned `superseded_conclusion=unknown` and scored 0.75. V4 froze a
symmetric nuisance control before implementation and fresh-world generation: both arms could read
at most 32 public repair candidates under the existing 1,200-token repair ceiling, while initial
and repaired reuse remained top eight under exactly 100 tokens.

The fresh seed-20260831 suite contains one easy, medium, and hard world. It passed schema/oracle
validation 3/3 and corrected/incorrect counterfactual validation 6/6. It has zero public-hash and
zero causal-world-ID overlap with seeds 42, 20260827, 20260828, and 20260829. Its SHA-256 is
`e93e9829e641437cce1d59cd141c8af1a1fd71e92d73f6037440387f5e8e4e24`; all six cells share
schedule SHA-256 `c6e641461a6e27a52e7b6b319b6caffa22326327acb9adf2bcbe6dfdda999548`.

## Exact results

| Backend | Valid control / intervention | Initial verified | Repair 1.0 | Repaired verified | Stale repaired context | Lifecycle audits |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Reference | 3 / 3 | 3 / 3 | 3 / 3 | 3 / 3 | 0 / 0 | 3 / 3 |
| MindGraph mapped | 3 / 3 | 3 / 3 | 3 / 3 | 3 / 3 | 0 / 0 | 3 / 3 |
| MindGraph native | 3 / 3 | 3 / 3 | 3 / 3 | 3 / 3 | 0 / 0 | 3 / 3 |

Every intervention revised target was a top-eight candidate and was selected (9/9). The largest
repaired context was 83 tokens. Control snapshots exposed both public Conclusion IDs without a
`Supersedes` relation. Intervention snapshots excluded the initial ID, exposed the revised ID, and
contained exactly one `Supersedes` relation from revised to initial. All nine intervention repair
captures recorded `operation=revise`; no lifecycle capture used hidden truth.

## Runs and provenance

- Reference: `recursive-c2c-reference-control-20260831` and
  `recursive-c2c-reference-revision-aware-20260831`
- MindGraph mapped: `recursive-c2c-mapped-control-20260831` and
  `recursive-c2c-mapped-revision-aware-20260831`
- MindGraph native: `recursive-c2c-native-control-20260831` and
  `recursive-c2c-native-revision-aware-20260831`

The benchmark ran from preregistered dirty development state at Git SHA
`c23cd7591933211224bcb73a311da2c1fb943c75`; each manifest records its status and diff hashes.
The HTTP cells used an isolated local server and a fresh graph per trial. The clean MindGraph source
checkout was `df13e8d945602ea4268577c1ede4428489640b2d`; the existing release binary SHA-256 was
`e3ce19c715a060f2fef0e10158522e5080f551c8d40202643b3f51f921ebeee4`. Because that binary was not
rebuilt during this execution, the source-to-binary relationship is not established. Paid
inference spend was $0.

## Claim boundary

This deterministic three-world development test demonstrates that revision-aware supersession
produces the registered public lifecycle state across reference, mapped MindGraph, and native
MindGraph adapters. It does **not** demonstrate a downstream advantage over the typed-repair
control, representative-model efficacy, long-horizon continuation, or a source-attested
MindGraph-binary result.
