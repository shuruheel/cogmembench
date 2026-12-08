# Reader replay on stored contexts: gate, written before the run

Written 2026-12-08T18:47:00Z, before any replay call. Owner approved about $2.

## Question and decisions

The long-history re-read (cogmembench #13) scored MindGraph 0.682 -> 0.588 at 4,800 tokens and
0.672 -> 0.769 at 9,600 with the read counts lifted (fill_budget), one reader trial per world.
Byte-identical 1,200-token reads moved 0.07 between runs. Are the two changes real?

- 4,800: if fill is at least 0.05 below capped and the sign-flip test gives p < 0.05, the
  window-heavy mix hurts and a mix search comes before any product change. If the difference is
  inside +/-0.05, the published drop was noise and no mix search is owed on this evidence.
  Anything else is inconclusive and is reported as that.
- 9,600: if fill is at least 0.05 above capped with p < 0.05, the cap's cost is real.
- 2,400: reported; no decision hangs on it.

## Design

- No server and no retrieval. Each stored trial's exact reader prompt (the messages of its
  cognitive_model_call trace event) is sent again, 5 times, to the same reader with the same
  request shape (openrouter, openai/gpt-5.4-mini, provider only openai, temperature omitted,
  max 1,024 output tokens). Scoring: evaluate_outcome_v2, natural-v3, answer_accuracy.
- Arms (12 worlds each): n1200 (capped 1,200; identical to the fill read), c2400, f2400,
  c3456 (the capped read that served both 4,800 and 9,600), f4800, f9600.
  360 calls, all in one job, order shuffled (seed 20261208) so arms share the same clock time.
- Baseline and candidate are scored in this job; no stored score is used in a comparison.
- Positive control before spending: scoring each stored answer through this script must
  reproduce its stored answer_accuracy for all 72 rows, or nothing is sent.

## Test

- Unit: the world. A world's score in an arm is the mean of its valid trials.
- Exact sign-flip test over the 12 world differences, two-sided. Three comparisons
  (f2400-c2400, f4800-c3456, f9600-c3456); p is reported uncorrected, with 0.017 as the
  Bonferroni line. Threshold for a decision: |difference| >= 0.05 and p < 0.05.
- Noise floor, reported beside the results: for each arm, the spread of the five 12-world means
  (one per trial index), which is what a one-trial run measures.

## Invalid rows, spend, data

- Invalid: a provider error after retries or an empty answer. Recorded, left out of the world
  mean. A world with fewer than 3 valid trials in either arm of a comparison leaves it (reported).
- Spend: estimate $1.35. The script stops sending at $1.95 recorded cost. No rerun after it ends.
- These 12 worlds are the ones the fill_budget constants were first tried on. This is
  development evidence, not confirmation. The whole transcript arm is not replayed.
