# CogMemBench execution backlog

Updated: 2026-11-17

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
| Headroom gate as a release condition (2026-11-17) | Implemented; measured only on committed runs | `cogmembench headroom` rescores runs of stateless, `bm25-content`, `dense-content` and transcript-full by stratum (family, tier, recipe); `--split publication|challenge` needs a passing report; see HEADROOM.md | Rulings 2026-11-18: the control is the better of `bm25-content` and `dense-content`, and a stratum passes on one-sided 95% world-bootstrap bounds (seed 1729, 10,000 resamples, floor of 2 worlds). Dense search has never run on the committed worlds, so no committed stratum is measured; nickname decision lineage (keyword 0.27, upper bound 0.33, ceiling lower bound 1.00) waits on a `dense-content` run. No transformed world has been measured; that needs model spend and an owner go-ahead |
| Token-disjoint subject references (2026-11-17) | Implemented; proxy only | `generate --subject-references disjoint`; `reference_overlap_report` passes 21 of 21 bank-recipe worlds, 0 of 18 committed bank and nickname worlds | Not measured. Proxy search-given-transcript 0.67 / 0.40 / 0.77, no lower than the nickname worlds. Refused with `--recursive-variant apply` until the transcript oracle can verify that combination |
| Bitemporal lexical traps (2026-11-17) | Experimental; release refuses trapped worlds | `generate --lexical-traps`; `lexical_trap_report`: superseded report first in 7 of 7 worlds, correction outside the top 8 in 7 of 7 with alias or disjoint references (3 of 7 alone) | Not measured. Donors now state per-donor constraints (0.78 before). Proxy bitemporal search-given-transcript 0.72 under disjoint + traps, still above 0.67 for disjoint alone: the target's own decision ranks higher among same-template decisions, so the repair checkpoint gets easier. Next: donors whose decision sentences differ, or a repair-gap rule, before a measured run |
| Multi-turn sessions (2026-11-17) | Implemented; proxy only | `generate --session-turns N`: each user or assistant event becomes N turns, fact in the middle, clock relabelled `t * N + (fact turn - 1)`; gold ceiling, leakage, overlap, history pressure and generator validity pass on 27 worlds with every option (9 per family) | Not measured. Proxy search-given-transcript with disjoint + traps + turns5: 0.72 / 0.47 / 0.69 against 0.78 / 0.40 / 0.77 without turns. Fillers are generic small talk |
| Efficiency tier generation (2026-11-17) | Implemented; proxy only | `generate-efficiency`: groups of K worlds sharing one 48,000-token history; `check-efficiency` passes ratio, window, oracle and group checks on 72 worlds (3 groups x 12 per family) | Not measured. Proxy search-given-transcript at 300 / 600 / 1,200 / 2,400 tokens: decision lineage 0.24 / 0.37 / 0.34 / 0.42, bitemporal 0.70 / 0.73 / 0.78 / 0.78. Disjoint groups fit 8 decision-lineage members. A run needs model and ingestion spend and an owner go-ahead |
| Efficiency check, every checkpoint (2026-11-17, p7 review) | Implemented; offline | The window check and the composer's tail top-up test every checkpoint, with earlier questions and answers of 0 to 1,024 tokens in the prior; the ratio holds at every checked budget; template concentration is a warning; the proxy reads at the sweep's k (`k_for_budget`, `--k-policy`, `--retrieval-k`). Default generation byte-identical; the 72 default worlds pass with no warning | Per group, decision lineage is above the 0.40 screen line in one of three groups at 600 and 1,200 tokens (0.44, 0.42) and in two at 2,400; pooled it stays under up to 1,200. A leftover no checked answer length produces can still reach a short member event; it is reported, not failed |
| Budget sweep (2026-11-17) | Implemented; free deterministic sweep run offline only | `run-budget-sweep`: controls at 300 / 600 / 1,200 / 2,400 tokens on efficiency worlds (budget above `ratio_budget` refused), named systems per budget, `compare-v2 --sweep` accuracy by budget with group clustering. Guard: required cap over runner runs (at the printed cap every run, including stateless plus transcript-full, now runs); named systems get `max_extraction_tokens` or `max_ingest_tokens` from their share and an agent cap of their own part; `--usage-log` charges measured extraction | **Owner-gated (paid).** Estimate per call: (500 prompt tokens + min(B, H) read tokens) x input price + 150 x output price; H for transcript-full, 0 for stateless; dense adds the embedding of every event per budget; a named system adds one ingestion per world and budget (MindGraph: sessions x family rate + $0.01 sentinel per run; Supermemory: $0.005 per 1,000 history tokens, a lower bound). Default tier on `strong-model`: controls $9.06, required cap $10.44; MindGraph +$4,268, Supermemory >= $70.55. Needs `--context-window-tokens` (no priced model states one). Run named systems only after shared group ingestion lands |
| Cost per correct answer, amortised (2026-11-17) | Implemented; offline tests only | `compare-v2 --amortise` and the sweep report: cost per correct answer with one ingestion E amortised over the reads it serves, break-even reads against transcript-full; `--usage-ledger ARM=PATH` sets E from a server log. Default compare-v2 output pinned to a golden from before p7 | **Owner-gated (paid)**: E from a real ingestion needs a campaign or sweep with a named system. The campaign estimate is p3's: sessions x runs x family rate + sentinel + agent calls x rate per call |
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

## Integration of 2026-11-17 (seven packages, merge order)

Merged on `cmbx/integrate` after the shared contracts (`trial_io`, `artifacts`,
`test_default_generation`). Default generation is byte-identical and natural-v1 scores are
unchanged. No package made a paid call; every live path needs a flag, a cap and a key.

| Package | What landed | Owner-gated or open |
| --- | --- | --- |
| p2 reader | Scoring-version contract (`natural-v1` default, `natural-v2` opt-in, mixed versions refused everywhere); `qualify-reader` ladder and record; answer schema 2; `strong-reader` in `configs/models-readers.yaml` | Live qualification run (paid). (natural-v2 became the default 2026-11-18 by owner ruling; `--trials` without `--run-id` now judges under the rows' own version.) |
| p1b recursive | `--recursive-variant apply` and aggregation checkpoints; transcript oracle refuses unsupported references; failures report marks apply worlds unsupported | Any model run on apply worlds (paid) |
| p4 judged | Judged-first columns (`judged_columns`), judge budget, `judge_ledger.LedgerJudge`, `validate-judge` | Human labels for judge agreement on new answer shapes; any live judging (paid). `freeze._UnjudgedRecorder` still stands in for `LedgerJudge(assume=False)` |
| p3 repetitions | `run-campaign` with cost guard and repeated extraction; `world_paired` (world bootstrap CI, sign-flip test, variance components); bank variance record, marked provisional in JSON and MD; paired analysis refuses one world id with two public hashes | A campaign on worlds that pass the gate (paid). `analyze-paired-worlds --verdicts` for judged metrics |
| p1 worlds | Measured headroom gate per stratum (family, tier, recipe) with `MIN_WORLDS = 3` and an informational world CI per stratum; offline proxy; disjoint references, lexical traps (experimental, refused for release), multi-turn sessions | The measured gate on transformed worlds (paid). (Ruled 2026-11-18: the gate uses one-sided 95% bounds, floor 2 worlds, and the better of bm25 and dense as the control.) |
| p5 comparison | `run-controls-v2` (cap is the bundle total, split by run estimate); `compare-v2` with per-budget views, capture and cost, and with `--worlds` strata, the headroom gate on its own controls (or a checked `--headroom-report`) and system minus best control with world CI and sign-flip p; `dense-content`, `mem0-natural`, `zep-natural` | Dense controls with a real model, Mem0 or Zep live validation (paid). `compare-v2` judged columns through `judged_cell`/`format_judged` |
| p6 runnable | Saved graphs and `replay-graph` (scored under the saved run's version); held-out split tooling; leaderboard rows and board (tables keyed by world set and judge; headroom must be measured on the row's own worlds; mixed-recipe families split by stratum when worlds are given) | Where the held-out private copy is kept; drawing a held-out set; syncing the public repository |

Follow-ups left on purpose:

| Item | Why it is open | Exit evidence |
| --- | --- | --- |
| Leaderboard on shared judged and pooling code | The leaderboard still pools world-weighted means and reads verdicts through `CachedVerdicts` (a missing verdict gives a judged range). `compare-v2` and steering use trial-level `judged_columns`. Rebuilding rows on `build_comparison_report` changes the row's numbers, so it is a schema change, not a refactor | Rows built from `build_comparison_report`, judged cells from `judged_columns`, verdicts through `LedgerJudge(assume=False)` with missing verdicts counted; a test that board and `compare-v2` agree on one set of trials |
| Leaderboard headroom measured in place | A row's headroom comes from a gate report that must have measured the row's own worlds (checked). Running `headroom_gate` on the row's own control rows inside `leaderboard-row` is not built | `leaderboard-row` computes headroom from its control rows when no report is given |
| `freeze.committed_scores` through `trial_io` | Frozen path; `test_trial_io` checks that `trial_io` reproduces it exactly. Rewiring it gains nothing and risks the golden | Only if the frozen path is ever reopened |
| Campaign flag name | `--allow-unpriced-adapter` (alias `--allow-unknown-cost`) now needs an ingest-token cap; the alias can be dropped | Alias removed after one release |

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
