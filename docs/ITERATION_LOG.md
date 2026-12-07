# Cognitive-v2 iteration disclosure log

Append-only. Record a new entry whenever observed outputs motivate a scenario, prompt, evaluator,
adapter, or analysis change. Never rewrite an older rationale after seeing publication results.

## 2026-07-16 — tool-policy smoke failures

Observed model families differed sharply in retrieval-tool use. This motivated explicit
agent-directed versus automatic-passive conditions, oracle capture, tool-policy metrics, and the
requirement for at least three materially different reasoning-model classes in calibration.

## 2026-07-16 — oracle pre-run contract failures

Pre-run gold checks exposed missing required-memory annotations and a provenance-target write bug
in the compatibility suite. The affected smoke protocol was versioned instead of mutated.

## 2026-07-17 — recursive repair weakness

The initial recursive family tested reuse but not amplification after a false premise. It was
extended with premise invalidation, a different corrected root cause/remediation on the same
service graph, superseding conclusion repair, budgeted repaired reuse, and stale-intrusion scoring.

## 2026-07-17 — plan-completion audit

The implementation audit found silent-zero risk in cost accounting and missing release/freeze
safeguards. Cost projection now reports unpriced components as unknown, and publication files now
require canaries, structural separation audits, and immutable hash freezes.

## 2026-08-27 — MindGraph cross-run retrieval starvation

Two identical deterministic MindGraph lite runs produced materially different treatment scores.
Trace and API inspection showed that the mapped adapter called MindGraph's unscoped global search,
requested at most 400 results, and filtered by benchmark namespace only afterward. Records from
earlier worlds could therefore exhaust the global result window before the current world's records
were considered.

The mapped cell now reads the agent-scoped remote record set and applies deterministic canonical
lexical ranking. Its capability note explicitly states that this does not measure MindGraph native
search quality. A fresh 60-world run and an immediate repeat against the populated server produced
identical evaluated records after excluding latency, with no invalid trials. Any future native
MindGraph retrieval cell must provide server-side namespace filtering and remain stratified from
this mapped baseline.

## 2026-08-27 — agent-scoped native MindGraph retrieval cell

The first P0 follow-up added a distinct `/search/agent` contract to the unreleased MindGraph
server and a `mindgraph-native-v2` benchmark cell. The route applies creator-agent membership
before the requested output limit while retaining MindGraph's native BM25/FTS ordering and normal
authorization admission. A Rust regression with 1,100 higher-ranking foreign-agent distractors
returned the lower-ranked target-agent record, and the benchmark portability audit passed.

On the 60-world deterministic lite suite, mapped and native cells were identical for active
(0.778), oracle (1.000), transcript (0.778), and stateless (0.000). Native retrieval raised
automatic-passive from 0.467 to 0.647, localized to decision lineage (0.400 to 0.940); recursive
automatic remained 0.000. These are integration-policy diagnostics, not representative-model
results. An accumulated-state repeat preserved artifact ordering and all task outcomes, while raw
BM25 scores shifted because index-wide IDF remains global. That score-calibration and performance
boundary is retained as follow-up work.

## 2026-08-27 — candidate-aware exact-scope FTS

The next P0 added a typed `candidates` option to Mnestic FTS and wired MindGraph exact scopes of at
most 20,000 nodes through every label, summary, and content leg in pure and hybrid retrieval.
Candidate filtering happens before score-map construction and top-k selection while global corpus
size, average document length, and document frequencies continue to determine BM25 scores. A
one-record candidate scope reduced instrumented base-row fetches from 51 to 1, and pure and hybrid
MindGraph regressions recovered the scoped target below 1,050 stronger foreign matches.

The isolated `mindgraph-native-v2-1.12.0-candidate-lite-20260827` run passed portability and
completed 360/360 valid trials. Its six condition task-success means exactly matched the preceding
native cell. Candidate-aware ranking changed retrieval order in 34 trials and changed seven
recursive automatic diagnostics—six improvements and one regression—without changing aggregate
task success. The run used a debug binary, so no cross-build latency claim is made. Posting scans
and BM25 statistics remain global, and the implementation is present only in uncommitted,
unreleased working trees.

## 2026-08-27 — cost-bounded representative-model pilot

A $5-ceiling development pilot added provider-locked, fallback-free routing and a conservative
per-run request guard, then exercised Qwen 3 32B, Gemini 2.5 Flash, and GPT-5.4 mini across a
stateless control and automatic-passive reference, mapped MindGraph, and native-search MindGraph
cells. All 36 trials and 300 requests completed validly. Provider-reported manifest costs summed to
$0.10563339; the independently observed OpenRouter account-window increase was $0.10201689.

The three-easy-world, one-repetition score pattern was mixed. GPT-5.4 mini scored 0.583 on reference
automatic, 0.606 on mapped MindGraph, and 0.278 on native MindGraph; Qwen scored 0.000, 0.194, and
0.000; Gemini scored 0.000 in all three. These values are smoke diagnostics, not comparative
efficacy evidence. Trace review found at least three separable failure classes: top-k context
selection, output-schema adherence, and recursive repaired-context/revision handling. Any repair
informed by these rows must be disclosed and evaluated on fresh worlds rather than retroactively
treated as preregistered.

## 2026-08-27 — recursive retrieval-budget accounting mismatch

Cross-checking the pilot evaluator rows against the declared 100-token recursive reuse ceiling
showed overruns in all nine persistent automatic cells: 147–248 tokens at initial reuse and
106–176 at repaired reuse. The same audit found overruns in all 40 mapped/native deterministic-lite
automatic recursive rows and in seven repaired active rows per adapter.

The retrieval adapters select records with a word-only regex count over their retrieval
representation, while the agent and evaluator count the injected rendering with the benchmark's
punctuation-aware fallback tokenizer. Rows remain structurally valid and then lose budget-dependent
scores, which confounds treatment failure with harness enforcement. No affected row is promoted as
matched-budget evidence. The repair must unify selection and post-render accounting, invalidate any
residual overrun, add adapter-wide regressions, and be evaluated on fresh worlds before further
paid calibration.

## 2026-08-27 — retrieval-budget invariant repair

The benchmark now uses its punctuation-aware fallback counter for reference, mapped-external,
canonical BM25, summary, vector, and hybrid selection, with one representation renderer shared by
adapter selection and agent-visible passive/active context. Active tool requests are capped by the
scenario checkpoint even when a model requests more. A residual post-render overrun raises
`RetrievalBudgetError`; the runner records the row as invalid instead of assigning a low score.

Adversarial tests confirm a nonconforming adapter fails closed. Fresh deterministic
automatic-passive smoke runs completed 3/3 valid trials on each of reference, mapped MindGraph, and
native-search MindGraph. Across all nine trials and 24 retrieval checkpoints there were zero
overruns; recursive initial/repaired contexts were 99/68, 99/68, and 96/96 tokens respectively
against the 100-token ceiling. The native smoke used dirty, unreleased working-tree code, and none
of these single-world deterministic scores is promoted as efficacy evidence. Earlier over-budget
rows remain invalid and are not retrospectively rescored.

## 2026-08-27 — recursive residual taxonomy and ablation freeze

Five fresh recursive worlds spanning easy, medium, and hard tiers passed schema/oracle and
counterfactual validation and had no public-hash or causal-world-ID overlap with the observed
seed-42 suites. Reference, mapped MindGraph, and native MindGraph produced 50/50 valid deterministic
diagnostic rows under the repaired retrieval ceiling. The mechanical oracle passed full recursive
success on every backend/world cell.

Trace review localized the ordinary-condition gap to conclusion lifecycle. Active capture omitted
the derive and repair answers as durable Conclusions; automatic capture retained both as generic
observations. Native BM25 recovered the initial semantic answer in all five automatic worlds, while
no ordinary backend exposed a first-class revised conclusion at repaired reuse. The failure report
now records frozen `recursive-residual-v1` details for capture, retrieval, interpretation, repair,
and schema adherence without changing the existing primary taxonomy.

Four paired micro-ablations were preregistered before implementation: typed conclusion promotion,
revision-aware supersession, candidate depth 8 versus 32 under the unchanged 100-token ceiling, and
one exact schema self-check sentence in a cost-capped strong-model canary. The inspected worlds are
excluded from later scoring; all ablations use a predeclared fresh seed and stop if nondiscriminative.

## 2026-08-28 — recursive frozen sequence executed and stopped

The seed-20260828 three-world recursive suite passed schema/oracle, initial/corrected
counterfactual, family-specific structural, and separation checks. C1 produced 18/18 valid paired
rows under the exact 100-token checkpoint ceiling. Typed Conclusion capture changed verified reuse
only for mapped MindGraph (0/3 to 3/3); reference remained 0/3 and native moved from 3/3 to 2/3.
The cross-backend gate stopped, so the dependent C2 supersession and R1 candidate-window cells were
not run.

The independent S1 strong-model canary completed 6/6 valid rows and 24/24 schema-valid checkpoint
responses. Its canonical control therefore had no violation to repair, triggering the frozen
nondiscriminative stop. The intervention scored 18/36 semantic fields versus 19/36 control.
Provider-reported aggregate spend was $0.0632025 against the $1 cap, with 78/78 cost observations
and no refusals. See the
[frozen-sequence report](../results/aggregated/recursive-frozen-sequence-20260828.md).

## 2026-08-29 — replacement C1b selection gate passes

Before implementation or world generation, `recursive-selection-v2-20260828` froze a top-eight,
type-aware candidate-to-context treatment. On three fresh separated seed-20260829 worlds, all 18
rows were valid. The intervention exposed the typed Conclusion in 9/9 top-eight candidate sets,
rendered 68–71 tokens, and achieved 9/9 semantic inclusion and trace-verified reuse. Reference
improved 0/3 to 3/3, mapped held 3/3 with no loss, and native improved 0/3 to 3/3. Nine exact generic
assistant duplicates were removed; no hidden expected value was used.

This passes C1b as a development mechanism gate. It does not revive the old C2 result or establish
efficacy. A replacement C2 must be frozen on a new seed with conclusion-aware selection identical
in both arms. See the
[C1b report](../results/aggregated/recursive-selection-v2-20260829.md).

## 2026-08-31 — replacement C2c lifecycle passes but downstream gate stops

The first frozen replacement, `recursive-revision-v3-20260828`, remained unexecuted after a
seed-42 mechanical preflight showed that its top-eight repair read omitted a public
initial-signature premise. No seed-20260830 world was generated and no V3 cell was scored. The
superseding V4 preregistration froze a symmetric top-32 public repair read under the existing
1,200-token repair ceiling while keeping both reuse checkpoints top eight and exactly 100 tokens.

On three fresh separated seed-20260831 worlds, all 18 reference, mapped, and native rows were
valid. Both arms achieved 9/9 initial verified reuse, 9/9 full repair accuracy, and 9/9 repaired
verified reuse with zero stale context or answer intrusion. The intervention passed all nine
public lifecycle audits: the current snapshot excluded the initial Conclusion, exposed the revised
Conclusion, and carried exactly one public `Supersedes` edge; traces recorded nine public revise
operations and no hidden-truth use.

The registered downstream-difference gate nevertheless stopped: control matched intervention on
every repaired outcome, yielding zero paired gains, losses, or stale-context reductions. All nine
intervention revised targets were already in the unchanged top-eight candidate set, so the frozen
R1 rule forbids a candidate-depth run. The recursive P0 mechanism chain is closed at this terminal
null downstream result. See the
[C2c report](../results/aggregated/recursive-revision-v4-20260831.md).

## 2026-11-17 — seven extension packages integrated

The reader (p2), recursive apply (p1b), judged scoring (p4), repetitions (p3), search-resistant
worlds and headroom gate (p1), comparison and controls (p5) and runnable leaderboard (p6)
packages were merged in that order onto shared contracts (`trial_io` for loading, matching by
public hash and rescoring; `artifacts` for durable paths; one default-generation test). Default
generation stays byte-identical and natural-v1 scores are unchanged (`test_scoring_freeze.py` and
its golden pass unchanged). No paid call was made.

A review of the integrated branch found places where the shared contracts were not yet used,
and these were fixed before this entry: the paired analysis keyed worlds by id alone, so a bank
and a nickname world sharing an id could be paired (it now refuses one id with two hashes);
leaderboard tables mixed world sets and judges, and a row's headroom could pass on worlds the
gate never measured (tables are now keyed by world set and judge, and each stratum must be
measured on the row's own worlds); `compare-v2` had no headroom section and averaged mixed
recipes (with `--worlds` it now measures the gate on its own controls, splits mixed families by
stratum and reports system minus the best control with a world CI and sign-flip p); the
`run-controls-v2` cap applied to each run, so spend could reach twice the cap (it is now the
bundle total); `replay-graph` always scored under natural-v1 (it now uses the saved run's
version). The judged-cell semantics of the leaderboard still differ from `compare-v2`; that is
a BACKLOG row.

Offline suite after the fixes: 1,187 passed, 8 skipped (live adapters and opt-in integration
only); `test_scoring_freeze.py` and `test_default_generation.py`: 14 passed.

## 2026-11-17 — efficiency tier, budget sweep and amortised cost (p7), after review

p7 added the efficiency tier (`generate-efficiency`, `check-efficiency`), the budget sweep
(`run-budget-sweep`, `compare-v2 --sweep`) and cost per correct answer (`--amortise`). A review
found guard and check gaps, fixed before this entry. The sweep's required cap was computed over
cells while the stop check uses runner runs, so at the printed cap the sweep stopped before the
budget-free run (stateless plus transcript-full), the ceiling the other arms are read against;
with a 3,000-token prompt overhead the cap was $0.05 against $0.0511 needed. Named-system
extraction had no runtime cap and was charged its estimate; it now gets the campaign's limits
and, with `--usage-log`, the ledger's spend. A budget above the worlds' `ratio_budget` was not
refused. The context-window refusal never fired (no model states a window); a paid sweep now
needs one. The window check covered only the first checkpoint; at later ones the earlier
questions and answers change the leftover, and a reviewer simulation found 2 of 384 windows
holding the member's own event at ratio budget 50. The check now covers every checkpoint with
answers of 0 to 1,024 tokens; the same simulation finds 0. Default efficiency generation is
byte-identical. `check-efficiency` and the sweep now share one k.

No paid call was made. The paid sweep and campaign stay owner-gated.


## 2026-11-18 — owner rulings: natural-v2 default, better-of-two control, bound-based gate

Three owner rulings, applied offline. No model was called.

Scoring. natural-v2 is the default scoring version. All 301 committed answers already scored the
same under natural-v1 and natural-v2, so no committed number moves. natural-v1 stays selectable
and frozen: its golden test now pins natural-v1 explicitly and the golden file is unchanged.
Figures computed under natural-v1 (the repetitions variance report, the subject-reader
experiments) pin natural-v1 and still reproduce. A row, manifest or campaign plan that records no
scoring version is read as natural-v1, never as the default; campaign plan hashes leave
natural-v1 out, so existing plans keep their hash.

Headroom gate control. The control of a stratum is now the better of keyword search
(`bm25-content`) and dense search (`dense-content`), by mean on the stratum's worlds. Both must
run on every world; otherwise the stratum is not measured. Before, dense search was shown and
did not decide.

Headroom gate rule. `MIN_WORLDS = 3` with point means is replaced by one-sided 95%
world-bootstrap bounds (seed 1729, 10,000 resamples): ceiling lower bound at least 0.85, control
upper bound at most 0.40, and a floor of 2 worlds so the bootstrap can resample.

The committed runs under the new rules (natural-v2, `answer_accuracy`, 3 worlds per stratum):

| Stratum | Keyword mean [lower, upper] | Dense | Ceiling mean (lower) | Gate |
|---|---:|---:|---:|---|
| bank bitemporal | 0.94 [0.92, 0.97] | not run | 1.00 (1.00) | not measured |
| bank decision lineage | 0.73 [0.60, 0.87] | not run | 1.00 (1.00) | not measured |
| bank recursive | 0.68 [0.61, 0.75] | not run | 0.84 (0.75) | not measured |
| nickname decision lineage | 0.27 [0.20, 0.33] | not run | 1.00 (1.00) | not measured |

Under the old rule nickname decision lineage passed (floor 0.00, control 0.2667, ceiling 1.00,
3 of 3 worlds). On keyword search alone the bound rule would pass it too (ceiling lower bound
1.00, keyword upper bound 0.33). Dense search was never run on those worlds, so it is not
measured until `dense-content` runs. The bank strata cannot pass whatever dense search scores:
the control's mean is at least keyword search's 0.68 to 0.94.

Offline suite: 1,253 passed, 8 skipped. Freeze tests (natural-v1 and natural-v2) and default
generation: 19 passed.

## 2026-12-07 — owner ruling: natural-v3 is the default

Scoring. `natural-v3` (2026-12-06: a judged decision-lineage `decision` is compared with the
remediation alone) is the default. No committed deterministic score moves; five committed
MindGraph decision-lineage trials have no recorded verdict for their new `decision` pair, so
their judged score is withheld under the default. `strong-model` is qualified under natural-v3
(`reader-90bd428948cc-20261206T225547Z`), so default natural runs with it find a passing record.

Tests that describe the committed verdict record (59 pairs, all recorded; the label export's
candidates) now pin natural-v2, the version it was judged under. `judge-cognitive-v2 --trials`
and `export-cognitive-v2-annotations` take `--scoring-version` for that. The flip exposed one
bug: `freeze.committed_scores("natural-v1")` scored the frozen golden under the default; it now
passes natural-v1. Headroom reports made under natural-v2 (the 2026-11-18 efficiency gate) are
refused by the release check until made again under natural-v3; `answer_accuracy` is the same
under both, so the numbers will not move.

Offline suite: 1,364 passed, 8 skipped.
