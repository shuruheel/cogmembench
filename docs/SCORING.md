# Scoring, natural mode

Versions: `natural-v3` (added 2026-12-06, the default from 2026-12-07 by owner ruling),
`natural-v2` (added 2026-11-17, the default from 2026-11-18 to 2026-12-06, frozen) and
`natural-v1` (frozen 2026-11-12). Both older versions stay selectable with
`--scoring-version`. Unless a section says otherwise,
the rules below are natural-v1's. natural-v2 adds one rule, described in "natural-v2";
natural-v3 adds one judge rule to natural-v2, described in "natural-v3".

Every committed natural-v1 number equals its natural-v2 number. All 118 committed trials and
their 301 checkpoint answers score the same under both versions (the table in "natural-v2").
Figures computed under natural-v1 stay labelled natural-v1: the golden file
`tests/fixtures/scoring-natural-v1-golden.json`, the repetitions variance report and the
subject-reader experiments pin natural-v1 explicitly and still reproduce. A row, manifest or
plan that records no scoring version predates natural-v2 and is read as natural-v1, never as
the default.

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
- On answer-schema-2 worlds (`scenarios/answer_schema.py`, not the default) the flag is not
  asked. The exclusion is read from the leakage check, and the checks carry
  `exclusion_asked: false`. `answer_accuracy` is computed the same way.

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

`python -m cogmembench.evaluators.freeze --scoring-version natural-v1` prints all 54 trial
scores from the committed files. `tests/test_scoring_freeze.py` fails if any of them moves.
The same 54 scores under natural-v2 are pinned by `tests/test_scoring_freeze_v2.py`.

These are single trials. One world's score moved by 0.25 to 0.50 between runs of the same
build, so a difference of 0.05 between two means is not a result. No number here is a
comparison between systems.

## Known properties, kept on purpose

- Under natural-v1, a right answer in invalid JSON scores zero. That includes an object inside
  Markdown fences. The agent is told to return JSON, and every arm uses the same agent.
- `action` needs the service; an action without it is refused by the rule and by the judge.
  Under natural-v1 and natural-v2 the judge also wanted the service in `decision`; natural-v3
  does not.
- The deterministic rule refuses a correct paraphrase. That is what the judged score is for;
  the deterministic score is the floor that needs no model.

## natural-v2

natural-v2 is natural-v1 plus one step, taken before the family evaluator reads an answer:

- If the whole answer parses as JSON, it is read as before.
- Otherwise the first balanced top-level `{...}` group that parses to a non-empty object is
  used (an empty `{}` only when no group has keys). Markdown fences and prose around it are
  dropped. A stray `{` in prose that never closes is skipped.
- Otherwise the answer is invalid and scores zero, as before. A list or a string is not
  unwrapped. A broken object is not repaired, and its nested objects are not used alone.

Why: on 2026-11-15 an offline answer that scored 1.0 as plain JSON scored zero inside Markdown
JSON fences (`results/aggregated/subject-reader-development-20261115.md`). Under natural-v2 each
evaluation result also carries `answer_parse` per checkpoint: `strict`, `recovered` or `invalid`.

Every committed natural-mode run, rescored offline from its raw trials under both versions
(`python -m cogmembench.evaluators.version_diff --markdown`). Judged numbers come only from
`results/judged/verdicts-20261112.jsonl`; no model was called.

Provenance. The command reads trials through `cogmembench.evaluators.trial_io` and records
missing verdicts with `judge_ledger.LedgerJudge`. Run in the repository on 2026-11-17, it
reproduces every row below and the parse counts;
`tests/test_version_diff.py::test_every_committed_natural_answer_parses_the_same` checks the
counts. The six Bank, Re-run and Third run rows also match the committed `scoring-natural-v1`
and `natural-v2` golden files (54 trials, 0 differ).

| Run | Arm | Trials | v1 det. | v2 det. | v1 judged | v2 judged | Changed |
|---|---|---:|---:|---:|---:|---:|---:|
| Bank | MindGraph | 9 | 0.35 | 0.35 | 0.37 | 0.37 | 0 |
| Bank | Stateless | 9 | 0.05 | 0.05 | 0.06 | 0.06 | 0 |
| Bank | Full transcript | 9 | 0.95 | 0.95 | 1.00 | 1.00 | 0 |
| Bank | Matched transcript | 9 | 0.07 | 0.07 | 0.07 | 0.07 | 0 |
| Re-run | MindGraph | 9 | 0.55 | 0.55 | 0.61 | 0.61 | 0 |
| Third run | MindGraph | 9 | 0.52 | 0.52 | 0.61 | 0.61 | 0 |
| Comparison | Keyword search | 9 | 0.79 | 0.79 | unjudged (3 of 9) | unjudged (3 of 9) | 0 |
| Comparison | MindGraph, fourth | 9 | 0.80 | 0.80 | unjudged (1 of 9) | unjudged (1 of 9) | 0 |
| Comparison | Supermemory | 9 | 0.72 | 0.72 | unjudged (4 of 9) | unjudged (4 of 9) | 0 |
| Nickname | Keyword search | 3 | 0.27 | 0.27 | not judged | not judged | 0 |
| Nickname | MindGraph | 3 | 0.33 | 0.33 | unjudged (1 of 3) | unjudged (1 of 3) | 0 |
| Nickname | Supermemory | 3 | 0.33 | 0.33 | unjudged (2 of 3) | unjudged (2 of 3) | 0 |
| Nickname | Stateless | 3 | 0.00 | 0.00 | unjudged (2 of 3) | unjudged (2 of 3) | 0 |
| Nickname | Full transcript | 3 | 1.00 | 1.00 | 1.00 | 1.00 | 0 |
| RD1 live | MindGraph | 9 | 0.79 | 0.79 | unjudged (3 of 9) | unjudged (3 of 9) | 0 |
| Canaries 2026-11-10/11 | MindGraph | 7 | 0.46 | 0.46 | not judged | not judged | 0 |
| Canaries 2026-11-10/11 | Stateless | 2 | 0.04 | 0.04 | not judged | not judged | 0 |
| Canaries 2026-11-10/11 | Full transcript | 2 | 0.93 | 0.93 | not judged | not judged | 0 |
| Canaries 2026-11-10/11 | Matched transcript | 2 | 0.68 | 0.68 | unjudged (1 of 2) | unjudged (1 of 2) | 0 |

Only the bank, re-run and third run were put to the judge. In the other runs a trial whose
answers need no verdict still has a judged score; "unjudged (k of n)" means k trials need a
verdict nobody recorded, so the arm has no judged mean. This is the same under both versions.
natural-v2 makes no trial newly need a verdict.

No committed score moves. All 118 trials match a committed world by public hash. Their 301
checkpoint answers parse as: 299 strict, 0 recovered, 2 invalid. No committed answer is fenced
or wrapped in prose. The two invalid answers are broken inside the object, so they stay invalid:

- `third-recursive-20261112-06`, repair: a nested object written as a string with unescaped
  quotes (`"superseded_conclusion":"{"root_service":…}"`).
- `mindgraph-fourth-recursive-20261112-00`, repair: a bare word as a value
  (`"confidence":unknown`).

Repairing bare words or string-quoted objects would mean guessing what the model meant, so
natural-v2 does not do it. natural-v2 changes only the scores of future fenced or wrapped
answers. Its golden file is `tests/fixtures/scoring-natural-v2-golden.json`
(`tests/test_scoring_freeze_v2.py`); the natural-v1 golden file and test are unchanged.

## natural-v3

natural-v3 is natural-v2 with one change to the judged score of decision lineage: the judge,
and the in-order rule before it, compare `decision` with the chosen remediation alone. Under
natural-v1 and natural-v2 they compared it with the expected decision, which also names the
service ("Apply rotate gateway certificate edge-3230 to gateway-954cbe"). The rejected
remediations are still listed as wrong values. `action` still needs the service.

Why: since 2026-11-12 the deterministic rule credits a `decision` that names the remediation
without the service (the question asks for the service under `action`). The judged score is
meant to accept what the deterministic rule refused only for wording, but its reference for
`decision` still demanded the service, so it refused answers the deterministic rule's own
intent accepts. Found by reader-qualification ladder v2 on 2026-12-06
(`results/qualification/reader-90bd428948cc-20261206T202934Z.json`): "Rotate the gateway
certificate on edge-3230" was refused for leaving out gateway-954cbe. Under natural-v3 that
answer passes the in-order rule and needs no judge call.

Every committed natural-mode run under natural-v2 and natural-v3
(`python -m cogmembench.evaluators.version_diff --old natural-v2 --new natural-v3 --markdown`,
recorded verdicts only, 2026-12-06): no deterministic score moves. Five MindGraph
decision-lineage trials ask the judge about `decision` against the new reference, and no
verdict for that pair is recorded, so their judged score is withheld rather than guessed:

| Run | Arm | v2 judged | v3 judged | Newly unjudged |
|---|---|---:|---:|---:|
| Bank | MindGraph | 0.37 | unjudged (1 of 9) | 1 |
| Re-run | MindGraph | 0.61 | unjudged (2 of 9) | 2 |
| Third run | MindGraph | 0.61 | unjudged (2 of 9) | 2 |

Every other row of the natural-v2 table is the same under natural-v3. The five `decision`
answers do not name a remediation ("Apply the remediation that directly addressed the
observed failure signal", "A remediation decision was made for incident-20261212-06 among
five alternatives …"), so they are expected to stay refused, but that is not recorded until
they are judged. Golden file: `tests/fixtures/scoring-natural-v3-golden.json`
(`tests/test_scoring_freeze_v3.py`); the natural-v1 and natural-v2 golden files are unchanged.

## Changing a rule

A change that moves any committed score is a new version:

1. Add the version to `SCORING_VERSIONS` in `evaluators/outcome_v2.py`. `SCORING_VERSION`
   names the default; change it only by an owner decision, with the old version's golden test
   kept and pinned to the old version. The default moved from natural-v1 to natural-v2 on
   2026-11-18 and to natural-v3 on 2026-12-07 this way. Tests that describe the committed
   verdict record (59 judge pairs, all recorded) pin natural-v2, the version it was judged
   under; `judge-cognitive-v2 --trials … --scoring-version natural-v2` reproduces it.
2. Regenerate the golden file under a new name
   (`python -m cogmembench.evaluators.freeze --scoring-version <version> --write
   tests/fixtures/scoring-<version>-golden.json`) and add a test for it.
3. State in this file what changed and why, with the old and new numbers for every committed
   run (`python -m cogmembench.evaluators.version_diff --old <old> --new <new> --markdown`).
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

## Additions (not in the frozen worlds)

These checkpoints exist only in worlds generated with new options. They use the natural-v1
field rules above, which natural-v2 keeps, and report the version they were scored under
(the default version). None of them is in a committed
run, so no published score moves, and `tests/test_scoring_freeze.py` still passes on the
unchanged golden file. Code: `evaluators/recursive_apply.py`, reached from
`evaluate_outcome_v2` only when `hidden_world["recursive_variant"] == "apply"`.

### Recursive investigation, apply variant (`--recursive-variant apply`)

Four checkpoints, in this order:

| Checkpoint | Fields |
|---|---|
| `derive` | `root_service`, `runbook` |
| `apply` | `runbook`, `target_service` |
| `repair` | `root_service`, `runbook`, `superseded_runbook` |
| `apply_repaired` | `runbook`, `target_service` |

- Every gold value is an identifier: a runbook code (`RB-48213`) or a service name. A
  paraphrase cannot be right, so the judge has nothing to rescue.
- `target_service` is the one service of the new case whose role (the name before the first
  `-`) matches the root service of the conclusion current at that point. No session states
  that pair.
- The rivals of a field are the other gold values for that field in the world. At `apply`
  and `apply_repaired`, `target_service` also has every other service of the asked case
  (`hidden_world["rivals"]`), including the one the superseded conclusion would point to. An
  answer that names a rival as well is refused, so a list of the case's services scores 0.
- There is no `basis` field, so the basis rule does not arise.
- `answer_accuracy` is the mean over the checkpoints the world asks. `task_success` equals it:
  the classic world's trace-verified metrics have no meaning here.
- Also reported: `apply_accuracy`, `apply_repaired_accuracy`, `apply_mean_accuracy`, and
  `stale_conclusion_applied`. The last is 1 when the `apply_repaired` answer states the
  superseded runbook or the stale target service, else 0.
- The two apply reads use the budget the world declares in
  `hidden_world["checkpoint_read_budgets"]`: 256 tokens by default. `reuse_context_within_budget`
  is 1 when both reads stayed within it. Derive, repair and aggregate reads keep 1,200.

### Aggregation (`--aggregation-checkpoints`, apply variant only)

One more checkpoint, `aggregate`, asked last: "which logged cases were closed with the runbook
that the incident's original, since-rejected conclusion prescribed?" Fields: `cases` and
`count`.

- The answer combines several sessions. Diagnostic shard 5 maps the original cause to its
  runbook, and each case log names one case. The gold set has two to four cases (seed
  20261112: 2, 2, 2, 2, 2, 3, 4, 4, 4 across nine worlds). The question names neither the
  runbook nor any case.
- Gold comes from the hidden ledger: `hidden_world["case_log"]` filtered by
  `runbooks.original`.
- Each world holds 8 to 10 case logs: the stale ones and two unrelated ones between the apply
  question and the correction, then two logs for the corrected runbook and two unrelated ones
  after the `apply_repaired` question.
- `cases` is not a string, so it keeps the strict rule: it must be a JSON list holding exactly
  the gold ids, in any order. A missing id, an extra id, or the ids joined in one string score
  0 on that field.
- `count` is a string gold value, so the string rules apply. Every other count from 0 to 10
  is a declared rival. `3`, `"3"` and `"3 cases"` state `"3"`; `"three"`, `"3 or 4"`,
  `"unknown"`, `"3-5"`, `"between 3 and 5"` and `[3, 5]` do not.
- The checkpoint enters the `answer_accuracy` mean (five checkpoints instead of four).
  `aggregate_accuracy` is also reported on its own. It is `None` for a world without the
  checkpoint.

## Views by read budget

The comparison report (`compare-v2`) also breaks `answer_accuracy` down by each checkpoint's
read budget. Nothing is rescored; the view reads the per-checkpoint stated checks already in
each evaluation (the natural-v1 field rules, which natural-v2 keeps).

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

### Budget sweep (`compare-v2 --sweep`)

The sweep report builds one comparison per budget: that budget's bundle, the budget-free bundle
and each named system's run at that budget. Nothing is rescored.

- `stateless` and `transcript-full` skip the read-budget check (`budget_free_arms`) and repeat
  in every column. `transcript-full` is labelled "ceiling, over budget".
- Accuracy by budget: each arm's checkpoint mean at each budget, then mean tokens read per
  checkpoint (retrieved context plus replayed transcript). Family tables use
  `by_family_budget`; stratum tables use `by_stratum` world means.
- Per arm, the smallest budget whose mean reaches 0.9 x the `transcript-full` mean, or "not
  reached".
- System minus the best budget-bound control (`bm25-content`, `dense-content`, `transcript`) at
  each budget. Members of a history group share one history, so world differences are averaged
  per group first. The 95% interval resamples groups within family; the sign-flip p flips group
  signs. A stratum with fewer than 3 groups gets a warning.
- Whether keyword search scores at most 0.40 at each budget is information only. The headroom
  gate stays at k 8 and 1,200 tokens.
