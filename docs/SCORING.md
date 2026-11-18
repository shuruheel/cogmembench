# Scoring, natural mode

Version: `natural-v1`, frozen 2026-11-12.

This is how an answer becomes `answer_accuracy` and `answer_accuracy_judged` for the three
natural-mode families. Every evaluation result carries `scoring_version`. The rules below do
not change under this version: see "Changing a rule".

## What is scored

The tested agent answers each checkpoint with a JSON object. Each field is compared with the
world's gold value for that field. Only the answer is read; what the memory system retrieved
is not part of the score.

Two scores are reported, always together. Reports list the judged score first and the
deterministic score beside it:

- `answer_accuracy_judged`: the deterministic score, where a field refused only for its
  wording is put to a judge model.
- `answer_accuracy`: deterministic. No model is involved.

A judged number is shown only when every field it needs has a recorded verdict. If any
verdict is missing, the cell shows a range, from all missing verdicts refused to all accepted,
marked `incomplete` with the number of fields. A run that was never judged shows `not judged`.
A judged number never falls back to the deterministic one. Analyses of
`answer_accuracy_judged` (`report-cognitive-v2 --metric`, power) refuse rows that are not
complete. This is a reporting change, not a rule change: no committed score moves.

An answer that is not a JSON object scores zero on every field of that checkpoint.

## A field states its value when

1. it is the gold phrase, allowing a short hedge before it ("probably", "it appears that")
   and the listed synonyms (for example "rotate" / "replace" / "renew" as a remediation verb);
   or
2. its words contain the gold phrase's words in order, with other words around or between
   them.

Under either rule a field is refused, and no judge is asked, when it:

- says the value is unknown, or is empty;
- negates the value ("not 70 days");
- offers alternatives ("X or Y");
- also states a rival value: another gold value for the same field in the same world, such as
  the superseded one;
- is long enough to contain the gold phrase by pasting context (more than six times the gold
  phrase's length plus ten words).

A gold value that is not a string (a number, a boolean) must match exactly.

## Per family

**Bitemporal belief revision.** Three checkpoints: `current` and `historical` (fields `value`,
`scope`, `knowledge_state`) and `repair` (fields `invalidated`, `preserved`). The score is the
mean of the two belief checkpoints, averaged with the repair checkpoint.

**Recursive investigation.** Four checkpoints: `derive`, `reuse`, `repair`, `reuse_repaired`.
The score is the mean of the four. The `basis` field of a reuse checkpoint counts only when
every other field of that checkpoint is right: the question states both possible values, so
an arm that knows nothing could otherwise repeat one of them.

**Decision lineage.** One checkpoint, `audit`, with fields `evidence`, `constraint`,
`decision`, `action`, `outcome` (and the assumption and risk, where the world states them).

- `decision` is the remediation that was chosen. It is credited when the field names that
  remediation and none of the rejected alternatives, with or without the service it was
  applied to.
- `action` must name the remediation and the service.
- The score is the share of fields right, and it is zero if the answer uses the later
  forensic finding. Naming that finding under `later_evidence_excluded` is not using it.

## The judge

A field goes to the judge only when rule 2 failed and none of the refusals applies: the words
differ and nothing else is wrong. For decision lineage the judge compares the field with the
gold value for that field, with the rejected remediations listed as wrong values.

- Model `openai/gpt-5.5`, prompt version `v1` (`evaluators/judged.py`).
- Validated on twenty hand-labelled pairs before use (`tests/fixtures/judge_pairs.jsonl`):
  20 of 20, no false accept. A new judge model or prompt must be validated on those pairs
  again before its numbers are used.
- Every verdict is recorded with the exact texts (`results/judged/verdicts-20261112.jsonl`).
  A published judged score is reproduced from those records without calling a model.

## Judge budget

Judging is paid and capped. `judge-cognitive-v2 --budget-usd X`, or `--judge-budget-usd X` on
`run-cognitive-v2`, first collects every pair the run needs judged, without a model. Pairs
with a recorded verdict cost nothing; the same pair asked by two trials costs one call. The
committed verdicts in `results/judged` are always reused (`--no-recorded-verdicts` turns this
off), so a recorded pair is never paid for twice and a new verdict cannot contradict a
committed one.

- Estimate: pending pairs times $0.0038, the observed cost per call (2026-11-12 rescoring,
  $0.152 over 40 calls), and an upper bound.
- Bound per call: UTF-8 bytes of the prompt plus 64 as input tokens, 1024 output tokens (the
  cap every judge call sends; the config must say 1024),
  priced at $5 and $30 per million (the higher standard OpenRouter tier for
  `openai/gpt-5.5`, read 2026-11-17). That is about $0.036 per call for the committed pairs.
- Before each call, if spend plus that call's bound would pass the cap, judging stops. A
  provider error also stops it. Neither fails the run.
- What a stop records: the ledger lists every unjudged pair with its trial ids and reason
  (`budget`, `error` or `no_budget`), and each affected trial is `incomplete` with bounds.
- `--budget-usd 0` makes no call. It gives the estimate and the bounds for free.

Prices and the judge are in `configs/judge.yaml`. Loading fails if it names another model or
prompt version than `evaluators/judged.py`: that would be a rule change.

## Human labels

Twenty pairs show the judge works on the cases we wrote. They do not bound its error rate.
Human labels on a few hundred pairs do. No human label exists yet. The thresholds below were
fixed on 2026-11-17, before any label, in the `labels` and `acceptance` sections of
`configs/judge.yaml`.

- Pairs come from committed raw trials: every pair the scorer would send to the judge.
  Recorded verdict files give them their verdicts. The committed bank gives 59 distinct
  pairs. The target is 300, so the first packet is 241 short.
- The verdict file has 13 more pairs that no committed trial asks; 7 are hand-written
  fixture pairs. They join only with `--include-verdict-only-pairs`, marked in the answer key.
- Sampling is stratified by family and field, round-robin, with the preregistered
  `labels.seed` (1729). Another `--seed` is refused. It never reads the judge's verdict.
- Two annotators label the same pairs, each in their own order. A packet shows the field,
  the reference, the wrong values and the answer. It hides the family, arm, run, world,
  trial, verdict and verdict key. Those are in a separate answer key. The manifest, which
  names the source runs and the family/field strata, is written next to the answer key, not
  into the packet directory.
- A label is `states` or `does_not_state`, with an optional `unsure` flag. Unsure labels
  count in kappa and are reported.
- Two agreeing labels form the reference. A disagreement enters only through an
  adjudication file; otherwise it is excluded and counted.

The judge counts as validated by humans when all of these hold:

| Check | Threshold |
|---|---|
| Cohen's kappa between annotators | at least 0.70 |
| Raw agreement between annotators | at least 0.90 |
| Judge false accepts (judge says states, reference does not) | at most 5 % of negatives |
| Wilson 95 % upper bound on that rate | at most 10 % |
| Judge false rejects | at most 10 % of positives |
| Resolved reference pairs | at least 200, and 40 per family |
| Every reference pair has a recorded verdict | yes |
| `labels` and `acceptance` unchanged since the packet was made, and equal to the committed `configs/judge.yaml` | yes (sha256 in the manifest) |

About 26 % of recorded verdicts are positive (19 of 72). At that rate kappa runs below raw
agreement, so both are required, and PABAK is reported beside them. A false accept inflates a
score, so it has the tighter bound. With no false accept, the Wilson upper bound falls under
10 % only from about 35 negatives.

`validate-judge` checks a judge against any labelled set (`judge_pairs.jsonl` shape) from
recorded verdicts only. It never calls a model. A pair with no recorded verdict makes the
result incomplete. With `--min-pairs 20` it is the check a judge change must pass: the
twenty fixture pairs give 20 of 20, and only the point rates are checked. That result is
`passed_reduced_gate`, not `passed`. The default minimum is 200 pairs; then the upper bound
and the per-family minimum are checked too. A rate with no pairs under it (no negatives, or
no positives) fails. A pair given twice with the same label counts once; with two labels it
is an error. Thresholds from a config that differs from the committed one fail.

## The numbers this version produced

Nine worlds (three per family), one trial each, tested agent `openai/gpt-5.4-mini`. Raw
trials are in `results/raw/natural-bank-20261112`, worlds in
`scenarios/diagnostic/natural-bank-20261112`.

| Run | Arm | Deterministic | Judged |
|---|---|---:|---:|
| Bank | Stateless | 0.05 | 0.06 |
| Bank | Matched transcript | 0.07 | 0.07 |
| Bank | Full transcript | 0.95 | 1.00 |
| Bank | MindGraph | 0.35 | 0.37 |
| Re-run | MindGraph | 0.55 | 0.61 |
| Third run | MindGraph | 0.52 | 0.61 |

`python -m cogmembench.evaluators.freeze` prints all 54 trial scores from the committed
files. `tests/test_scoring_freeze.py` fails if any of them moves.

These are single trials. One world's score moved by 0.25 to 0.50 between runs of the same
build, so a difference of 0.05 between two means is not a result. No number here is a
comparison between systems.

## Known properties, kept on purpose

- A right answer in invalid JSON scores zero. The agent is told to return JSON, and every
  arm uses the same agent.
- `action` needs the service; an action without it is refused by the rule and by the judge.
- The deterministic rule refuses a correct paraphrase. That is what the judged score is for;
  the deterministic score is the floor that needs no model.

## Changing a rule

A change that moves any committed score is a new version:

1. Bump `SCORING_VERSION` in `evaluators/outcome_v2.py`.
2. Regenerate the golden file under a new name
   (`python -m cogmembench.evaluators.freeze --write tests/fixtures/scoring-<version>-golden.json`)
   and point the test at it.
3. State in this file what changed and why, with the old and new numbers for every run.
4. Never compare a score under one version with a score under another.

A judge prompt or model change is a rule change. It also needs the twenty-pair validation and
fresh verdicts for every committed trial.

## Before the freeze

Four rules changed while the first runs were being read. Each was applied to every arm, and
the record (`results/aggregated/natural-bank-20261112.md`) gives the numbers before and after.

| Date | Change | Effect |
|---|---|---|
| 2026-11-10 | A value stated with surrounding wording counts (rule 2) | `answer_accuracy` introduced beside the strict score |
| 2026-11-11 | `basis` counts only with the conclusion it describes | The stateless arm had scored 0.13 on a recursive world by repeating the question |
| 2026-11-12 | `decision` no longer needs the service | Full transcript 0.88 → 0.95 |
| 2026-11-12 | Naming the excluded evidence is not leaking it | Bank MindGraph 0.31 → 0.35 |
