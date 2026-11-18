# CogMemBench execution backlog

Updated: 2026-08-31

This backlog starts from the implemented cognitive-v2 protocol and the current deterministic
MindGraph 1.12.0 lite baseline. Roadmap position is intent; an item changes status only when its
named artifact and gate evidence exist.

## P0 — next scientific evidence

| Item | State | Required evidence | Boundary |
| --- | --- | --- | --- |
| Reader qualification (2026-11-17) | Implemented, not run with a model | A model passes `qualify-reader` (four rungs, preregistered thresholds) under a cap, and natural runs then use `--reader-qualification require` | The full-context reader scored 0.000 on 45 subject-resolution answers (2026-11-15); until a record passes, natural scores cannot separate reader failure from memory failure |
| Answer schema 2 and strong reader (2026-11-17) | Implemented, not run with a model | `qualify-reader --answer-schema 1` and `--answer-schema 2` on `strong-reader` under a cap; L3 compared with L0 to L2 held | Schema 1 stays the default and committed worlds are unchanged; `strong-reader` shares the judge's model |
| Retrieval-token budget invariant | Implemented and validated | Shared exact-render counter; post-render invalidation; adapter/active-tool regressions; fresh reference/mapped/native correction smoke | 9/9 trials and 24/24 retrieval checkpoints valid with zero overruns; earlier affected rows remain invalid |
| Representative-model calibration | Pilot complete; clean canary pending | Provider-native snapshot pins; fresh easy/medium/hard worlds; repeated samples; calibration, failure, and cost reports | The 2026-08-27 pilot has three easy worlds and one repetition; router aliases are provider-pinned but not snapshot-pinned; its recursive cells remain invalid historical evidence |
| Native MindGraph retrieval cell | Implemented, iteration evidence | `/search/agent`; isolated `mindgraph-native-v2` manifest; 1,100-distractor regression; passing portability audit; repeated 60-world mapped/native run | Retrieval is native; journal, clocks, and overall evidence mode remain mapped |
| Candidate-aware scoped FTS | Implemented, unreleased iteration evidence | Mnestic candidate coercion/operator tests; pre-top-k filtering; exact-scope pure/hybrid 1,050-distractor regressions; 51-to-1 base-row-fetch work bound; passing native portability audit and 60-world run | Exact scopes up to 20,000 nodes use candidates; global BM25 statistics and posting scans remain global, so unrelated writes can still shift raw scores; broad scopes retain the prior path |
| Recursive-investigation diagnosis | P0 mechanism chain closed with terminal C2c stop | Preserve the frozen C1b pass and C2c null downstream result; do not run R1 unless a new observation establishes candidate absence and justifies a new preregistration | C2c passed 18/18 validity and all lifecycle/accuracy gates, but had zero paired downstream gains or stale-context reductions; all 9/9 intervention targets were already top-eight candidates, so R1 had no decision value |
| Complete usage accounting | Interface/vendor input required | Tested-agent tokens and prices plus MindGraph inference, embedding, storage, and hosting usage | Current cost report is a lower bound and cannot establish budget compliance |

| History pressure and call economy (2026-11-10) | Implemented, mechanically validated | `--history-pressure tiered` worlds pass gold-ceiling and generator validity at pressure 1.5–6.1; silent observation turns; `answer_accuracy`; string audit flag | No real-model run yet on pressured worlds; the deterministic provider's scores on them are not evidence |
| Natural-mode MindGraph adapter (2026-11-10) | Implemented, not yet run live | `mindgraph-natural`: `/ingest/session` + `/retrieve/context`, capture-only contract, capability-absent rows, write-side `layers` setting; fake-server tests; live check of `/clear` and empty reads | A live pass needs extraction spend and an owner go-ahead; first run is a one-world canary |
| Natural-mode Supermemory adapter (2026-11-11) | Implemented against the public API docs; fake-transport tests only; **no live call has been made** | `supermemory-natural`: v5 `POST /ns/{namespace}/document` + `/search`, one namespace per trial, status polling, as-of metadata filter with a client-side date check, capture-only contract, capability-absent rows | First live step is `validate-adapter-v2 --adapter supermemory-natural --portability-audit` with an owner or admin key; it shows whether search results carry the session date and whether the filter covers memories. A run needs ingestion spend and an owner go-ahead |
| Recursive history pressure (2026-11-11) | Implemented, mechanically validated | `--history-pressure tiered` now covers recursive worlds: sibling incidents before the derive checkpoint, two background events before each reuse checkpoint, incident named in every event; gold-ceiling and generator validity pass on 15 development worlds; default generation byte-identical | One real-model canary (2026-11-11, `natural-pressure-canary-20261111.md`): full transcript 0.88, matched transcript 0.19. Added after it and not yet run with a model: background between the correction and the repair checkpoint, and the `basis` values stated in the reuse questions. Open: the stated-answer rule rejects correct causes worded differently from the gold phrase |
| Decision-lineage tiers (2026-11-10) | Fixed for pressured worlds | Assumption and risk stated, varied by world and scored under `--history-pressure tiered` | Default generation unchanged to keep committed fixtures reproducible |
| Recursive apply variant and aggregation (2026-11-17) | Implemented, mechanically validated, not run with a model | `--recursive-variant apply` and `--aggregation-checkpoints`: identifier answers, stale-conclusion trap on `bm25-content`, transcript oracle passes plain, background and nickname worlds | One aggregate kind in one family; the trap is shown for keyword search only |
| Decision-lineage aggregate (deferred) | Not built | "Which incidents used this remediation" across lineage worlds, gold from the hidden ledger | Needs new events that would move existing gold or take gold from background donors |
| Judged-first reporting and judge budget (2026-11-17) | Implemented; offline tests only, no judge call made | Steering tables list `answer_accuracy_judged` first with the deterministic score beside it; missing verdicts show a range marked `incomplete`; `judge-cognitive-v2 --budget-usd` and `run-cognitive-v2 --judge-budget-usd` estimate, cap, stop cleanly and record unjudged pairs | All 59 pairs of the committed 54 trials have recorded verdicts; new runs need judge spend or show ranges |
| Headroom gate as a release condition (2026-11-17) | Implemented; measured only on committed runs | `cogmembench headroom` rescores runs of stateless, `bm25-content` and transcript-full by stratum (family, tier, recipe); `--split publication|challenge` needs a passing report; see HEADROOM.md | Only nickname decision lineage passes (control 0.27, ceiling 1.00, 3 worlds). No transformed world has been measured; that needs model spend and an owner go-ahead. Three worlds per stratum is a small sample; the world-level CI is not computed yet |
| Token-disjoint subject references (2026-11-17) | Implemented; proxy only | `generate --subject-references disjoint`; `reference_overlap_report` passes 21 of 21 bank-recipe worlds, 0 of 18 committed bank and nickname worlds | Not measured. Proxy search-given-transcript 0.67 / 0.40 / 0.77, no lower than the nickname worlds. Refused with `--recursive-variant apply` until the transcript oracle can verify that combination |
| Bitemporal lexical traps (2026-11-17) | Experimental; release refuses trapped worlds | `generate --lexical-traps`; `lexical_trap_report`: superseded report first in 7 of 7 worlds, correction outside the top 8 in 7 of 7 with alias or disjoint references (3 of 7 alone) | Not measured. Donors now state per-donor constraints (0.78 before). Proxy bitemporal search-given-transcript 0.72 under disjoint + traps, still above 0.67 for disjoint alone: the target's own decision ranks higher among same-template decisions, so the repair checkpoint gets easier. Next: donors whose decision sentences differ, or a repair-gap rule, before a measured run |
| Multi-turn sessions (2026-11-17) | Implemented; proxy only | `generate --session-turns N`: each user or assistant event becomes N turns, fact in the middle, clock relabelled `t * N + (fact turn - 1)`; gold ceiling, leakage, overlap, history pressure and generator validity pass on 27 worlds with every option (9 per family) | Not measured. Proxy search-given-transcript with disjoint + traps + turns5: 0.72 / 0.47 / 0.69 against 0.78 / 0.40 / 0.77 without turns. Fillers are generic small talk |
| Headroom gate and search-resistant worlds (2026-11-17) | Implemented and mechanically validated | Offline proxy, measured gate as a release condition, disjoint references, lexical traps and session turns; see HEADROOM.md | No measured gate on transformed worlds. Next: three-arm run on the nine bank worlds under disjoint references and traps, then with `--session-turns 5`. Needs an owner go-ahead for model spend |
| Natural-mode Mem0 and Zep adapters (2026-11-17) | Implemented against the public API docs; fake-transport tests only; **no live call has been made** | `mem0-natural`: v3 add + search, one Mem0 user per trial, event polling, `created_at` filter plus a client-side date check. `zep-natural`: v4 threads + graph context, one Zep user per trial, task polling, a `created_at` fence plus client-side checks, valid-time filter. Both capture-only with capability-absent rows | First live step is `validate-adapter-v2 --adapter mem0-natural --portability-audit --live` (or `zep-natural`); it shows whether results carry the dates and ids the as-of checks need. A run needs ingestion spend and an owner go-ahead |

## P1 — external validity and protocol gates

| Item | State | Required evidence | Boundary |
| --- | --- | --- | --- |
| Mem0, Zep, and Cognee live cells | Endpoint/credential-gated | Passing live portability audit and matched cognitive-v2 runs with exact versions and manifests | Fake-service contract tests are not live-system evidence |
| Independent annotation | Human-gated | Blinded packets, preregistered agreement threshold, completed agreement report | Mechanical evaluator checks cannot replace semantic review |
| Independent realizations and protocol review | Human-gated | Independently authored holdouts, named reviewer registry entries, response record | Team-authored holdouts do not establish independence |
| Pilot power and ablations | Bank variance measured; pilot blocked on calibrated observations | Variance estimates on worlds that pass the headroom gate, all applicable single-feature ablations | Bank figures (extraction SD 0.12, agent SD 0.04, world x system SD 0.21; `docs/REPETITIONS.md`) come from nine worlds that fail the headroom gate; `run-campaign` (cost guard, repeated extraction) and `analyze-paired-worlds` exist. Development intervals are diagnostic only |
| Held-out set (2026-11-17) | Tooling ready (`split-worlds`, `verify-held-out`); no set drawn | Where the private copy (`split.private.json`) is kept, then a drawn set and its committed hash | The commitment is unverifiable without the private copy |

## P2 — publication execution

| Item | State | Required evidence | Boundary |
| --- | --- | --- | --- |
| Owner freeze and release candidate | Blocked on P0/P1 | Signed gate review, passing canary/separation audit, immutable protocol lock with complete external-file verification | A lock created while dependencies are unavailable is incomplete |
| Held-out multi-model study | Blocked on freeze | Fresh post-freeze worlds, pinned endpoints, repetitions, complete missingness and cost disclosure | No post-hoc protocol changes enter the frozen analysis |
| Vendor review and release | External coordination required | Review window, response log, approved paper/repository artifacts | No approval, review, submission, or launch is claimed before it occurs |

## Recommended sequence

1. Secure provider-native model snapshots where available, add an aggregate campaign guard, and run
   fresh repeated easy/medium/hard calibration across reference, mapped MindGraph, and native
   MindGraph cells.
2. In parallel with calibration, obtain independent annotations, realizations, and protocol review.
3. Freeze only after those gates pass; then generate and execute the publication holdout once.

Evidence details remain in the
[implementation status](COGNITIVE_SUBSTRATE_IMPLEMENTATION_STATUS.md),
[completion ledger](COGNITIVE_SUBSTRATE_COMPLETION_LEDGER.md), and
[cognitive-v2 protocol](COGNITIVE_V2_PROTOCOL.md).

The current representative-model pilot evidence is summarized in the
[2026-08-27 calibration report](../results/aggregated/representative-model-calibration-pilot-20260827.md).
The completed budget repair is documented in the
[2026-08-27 invariant validation](../results/aggregated/retrieval-budget-invariant-validation-20260827.md).
The frozen recursive diagnosis and exact stop/go rules are in the
[2026-08-27 residual-failure report](../results/aggregated/recursive-failure-taxonomy-preregistration-20260827.md).
The completed sequence and exact stopped branches are in the
[2026-08-28 frozen-sequence report](../results/aggregated/recursive-frozen-sequence-20260828.md).
The passing replacement selection mechanism is in the
[2026-08-29 C1b report](../results/aggregated/recursive-selection-v2-20260829.md).
The terminal supersession result and R1 decision are in the
[2026-08-31 C2c report](../results/aggregated/recursive-revision-v4-20260831.md).
