# Recursive C1b conclusion-aware selection — 2026-08-29

This report executes the replacement C1b frozen in
[`recursive-selection-v2-20260828.json`](../../configs/preregistrations/recursive-selection-v2-20260828.json).
It supersedes the stopped C1 mechanism only for future execution; it does not rewrite the earlier
seed-20260828 result.

## Exact control

Both arms used deterministic-v1, automatic-passive capture, `typed-conclusion-capture`, top-eight
adapter ranking, canonical-v1, the existing renderer/token counter, and the scenario-declared
100-token reuse ceiling. The control passed that ceiling directly to the adapter.

The intervention asked the same adapter for at most its original top eight candidates without
applying the token ceiling yet. At initial reuse only, it stable-partitioned visible typed
Conclusions first, removed a later generic candidate only when its stripped content was
byte-identical to a retained Conclusion, and greedily rendered the unchanged representation under
the exact 100-token ceiling. It neither requested `k>8` nor consulted evaluator expectations.

## Fresh suite

- File: `scenarios/diagnostic/recursive-selection-20260829.jsonl`
- SHA-256: `f8a9c190ae9df03f0b0f93c3220a4f88b7e669815ea36125de5d5ac48648d9ed`
- Shape: three recursive worlds, one each at easy/medium/hard difficulty and three structural
  templates
- Validation: 3/3 schema/oracle and all 6 initial/corrected counterfactual worlds passed. The
  targeted three-world file is below the full-suite five-world/family threshold and intentionally
  omits the other core families; it is not represented as a complete generator suite.
- Separation: zero public-hash and causal-world-ID overlap with seeds 42, 20260827, and 20260828.

## Result: go

All 18 paired rows were valid. Every intervention typed Conclusion appeared inside the unchanged
top-eight candidate set (9/9), and every intervention context contained the semantic Conclusion and
produced trace-verified reuse (9/9). Contexts used 68–71 tokens against the 100-token ceiling. Nine
byte-identical generic assistant duplicates were removed. All nine lifecycle-capture events record
`used_hidden_truth=false`.

| Backend | Verified reuse, control | Verified reuse, intervention | Paired gains | Paired losses |
| --- | ---: | ---: | ---: | ---: |
| Reference | 0/3 | 3/3 | 3 | 0 |
| MindGraph mapped | 3/3 | 3/3 | 0 | 0 |
| MindGraph native retrieval | 0/3 | 3/3 | 3 | 0 |

The same counts hold for semantic Conclusion inclusion. C1b therefore passes every frozen go
condition: candidate presence, complete validity, exact budget compliance, full intervention reuse,
reference gains, native recovery, and no mapped/native loss.

The native cells used an isolated existing release server binary with SHA-256
`e3ce19c715a060f2fef0e10158522e5080f551c8d40202643b3f51f921ebeee4`. The checkout was clean at
`df13e8d945602ea4268577c1ede4428489640b2d`, but the binary was not rebuilt during this run, so its
source relationship is not established. This is adapter iteration evidence, not release or latency
evidence. The server was stopped and its database moved to Trash.

## Interpretation and next gate

The failure was candidate-to-context selection, not candidate-window depth, on these worlds: all
nine targets were already inside top eight. Typed lifecycle artifacts need type-aware selection
before exact rendering; merely persisting them is insufficient.

The next P0 is a superseding C2 revision-aware test on a new seed. Both arms should use the passing
C1b selection identically. The control stores the repaired Conclusion without closing/linking the
initial artifact; the intervention revises the initial artifact and persists an auditable
Supersedes relation. It must gate repaired verified reuse and zero stale intrusion before any R1
candidate-depth test is reconsidered.

These three deterministic development worlds support a mechanism decision only. They do not show
language-model, substrate, long-horizon-agent, or product efficacy.
