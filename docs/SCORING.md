# Scoring, natural mode

Version: `natural-v1`, frozen 2026-11-12.

This is how an answer becomes `answer_accuracy` and `answer_accuracy_judged` for the three
natural-mode families. Every evaluation result carries `scoring_version`. The rules below do
not change under this version: see "Changing a rule".

## What is scored

The tested agent answers each checkpoint with a JSON object. Each field is compared with the
world's gold value for that field. Only the answer is read; what the memory system retrieved
is not part of the score.

Two scores are reported, always together:

- `answer_accuracy`: deterministic. No model is involved.
- `answer_accuracy_judged`: the same score, where a field refused only for its wording is put
  to a judge model.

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

## Views by read budget

The comparison report (`compare-v2`) also breaks `answer_accuracy` down by each checkpoint's
read budget. Nothing is rescored; the view reads the natural-v1 per-checkpoint stated checks
already in each evaluation.

- Bitemporal: `evaluation.stated_checks[checkpoint]`. Recursive:
  `evaluation.checks.stated[checkpoint]`. A checkpoint's score is the mean of its field
  booleans, after the `basis` rule; a checkpoint with no fields scores 0.
- Decision lineage has one checkpoint (`audit`). It takes the trial's `answer_accuracy`.
- The budget is the trial's own `retrievals[checkpoint].budget_tokens`. A row without one is
  shown under "Budget unrecorded".
- A cell is the unweighted mean over checkpoints at that budget, then their count. Bitemporal's
  trial score counts `repair` twice, so its checkpoint means differ from the by-family table.
- The full transcript ignores the budget. It is grouped by the budget the checkpoint declares.
- On the committed bank, recursive `reuse` and `reuse_repaired` read at 100 tokens and every
  other checkpoint at 1,200: keyword search scores 0.42 over six 100-token checkpoints and 0.90
  over eighteen 1,200-token ones.
- Judged scores are not recorded per checkpoint. With `--metric answer_accuracy_judged`, only
  one-checkpoint rows are broken down; the others are counted as "not broken down".
