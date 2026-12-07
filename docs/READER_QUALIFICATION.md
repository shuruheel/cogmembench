# Reader qualification

A natural run asks a model to answer from what a memory system returns. If the same model
cannot answer when every fact is in its context, a low score says nothing about the memory
system. The reader qualification ladder checks that first.

## Why

On 2026-11-14 and 2026-11-15 the full-context reader scored 0.000 on all 45 subject-resolution
answers, with every fact in its context
(`results/aggregated/subject-reader-development-20261115.md`). That record recommends a minimal
direct-fact positive control first, then alias linking, then temporal and output instructions.
The ladder is those checks, in that order.

## The ladder (`reader-ladder-v2`)

Each rung has one small world per seed and one question. The default seeds are 90111, 90112
and 90113, so each rung has three worlds and the ladder makes 12 calls. These seeds are not
used by the bank (20261112), the held-out subject seeds (67101-67103) or 2026111301-03.

| Rung | What the reader is shown | Example question |
| --- | --- | --- |
| L0 direct fact | Four tenants, one rate limit each, in shuffled order | `what is the enterprise rate limit for tenant tenant-2665?` |
| L1 alias | L0, plus nicknames for two tenants | `what is the enterprise rate limit for "Dusk Quarry"?` |
| L2 as-of | The target's limit is set and later changed, both dated; three other tenants dated too | `as of 2030-01-24, what was the enterprise rate limit for tenant tenant-2408?` |
| L3 alias, as-of and lineage | A generated decision-lineage world with a subject alias | the world's audit question, under the alias |

L0 to L2 ask for JSON with keys `value` and `confidence`. Worlds 0 and 2 of L2 ask for a date
between the two settings; world 1 asks for a date after the change. Every other number the
world states is a rival: the other three tenants' limits on L0 and L1, and on L2 the other
tenants' limits plus the target's other setting.

Scoring is deterministic. No judge is called.

- L0 to L2: the existing stated-field rule. The answer must state the gold number. An answer
  that also states any rival scores 0, so listing every value in the context fails the rung.
- L3: the natural scorer's judged accuracy (`answer_accuracy_judged`) for decision lineage.
  A field goes to the judge only when the deterministic rule refused it for its wording; an
  answer that abstains, negates, hedges, names a rejected remediation or cites the later
  evidence is refused before the judge is reached, and leakage still zeroes the world. The
  record keeps the deterministic score beside the judged one (`deterministic_score`,
  `deterministic_mean`). A verdict left unjudged (no budget, a judge error) fails the rung:
  its world is scored at the lower bound and the rung is `complete: false`.

`--answer-schema 2` changes only the L3 question (see `scenarios/answer_schema.py`).

## Why v2

Ladder v1 (seeds 90101-90103) scored L3 with the deterministic `answer_accuracy`. Its one run,
`strong-model` on 2026-12-06 (`results/qualification/reader-90bd428948cc-20261206T202318Z.json`,
$0.0045), passed L0 to L2 at 1.00 and failed L3 at 0.67 (0.8, 0.4, 0.8). Every answer chose the
right remediation and none leaked the later evidence. The fields it lost were wording:
"cache hits … returning invalid payload checksum" against "… return …", "Rotate the gateway
certificate edge-8013" against "rotate gateway certificate edge-8013", "Restarted" against
"restart", and, twice, the service named under `decision` instead of `action` (the question
does not say where it belongs). v1 was measuring the deterministic rule's wording tolerance,
not whether the reader can read.

v2 scores L3 on the judged accuracy, the metric leaderboard rows rank by. The owner chose it
on 2026-12-06 after reading v1's three L3 answers, so v2 does not reuse those worlds: it draws
fresh seeds for every rung. The thresholds are v1's, unchanged. A v1 record does not match a
v2 run gate.

## Thresholds (preregistered 2026-11-17 for v1, kept for v2 on 2026-12-06 before any v2 run)

| Rung | Mean at least | And |
| --- | --- | --- |
| L0 | 0.90 | no world or repeat scores 0 |
| L1 | 0.90 | no world or repeat scores 0 |
| L2 | 0.90 | no world or repeat scores 0 |
| L3 | 0.80 | no world or repeat scores 0 |

With three worlds, 0.90 means every world. A reader passes when all four rungs pass. All rungs
run even after one fails, because the pattern of failures is the diagnosis. Changing a
threshold or a world needs a new ladder version.

## Running it

A dry run builds the ladder, counts the tokens of the exact requests the reader would be
sent, and prints the estimate. It reads no key and calls nothing:

```bash
cogmembench qualify-reader --model strong-model
```

For `strong-model` the dry run reports 12 calls, an expected cost of $0.018 and an upper
bound of $0.21 (`configs/models.yaml` prices). The expected cost
assumes 300 output tokens per call. The upper bound uses the runner's cost-guard formula:
request bytes plus 4,096 input tokens and the full output cap per call, times two.

The dry run also prints `judge_estimate`: at most one judge call per audited L3 field (15 on
the default ladder), a point estimate from `configs/judge.yaml` ($0.057) and a bound with a
2,048-byte field and the judge's full output cap ($0.68). Most runs need far fewer calls: a
field the deterministic rule accepts is never judged.

Only a person with a key, who has decided to spend, runs the reader:

```bash
cogmembench qualify-reader --model strong-model --execute --max-cost-usd 0.25 \
  --judge-budget-usd 0.25
```

`--execute` with a real model is refused (exit 2) without `--max-cost-usd`, when the cap is
below the estimate's upper bound, without a `--judge-budget-usd` above 0, or when the profile
has no `input_cost_per_million` or `output_cost_per_million`. Judging stops cleanly when the
next call's bound would cross the judge budget; what is left unjudged fails L3. Verdicts are
appended to `<directory>/verdicts/<record id>.jsonl`, and the record's `judge` block carries
the spend, the calls, the unjudged pairs and the verdict file's sha256. The provider is built by the runner, so routing, pinning and the
cost guard are the same as in a run. Exit code 0 means a dry run or a pass, 1 a failed
ladder.

The deterministic provider runs the ladder offline and fails every rung. It is a fixed script,
not a reader; use it only to check the plumbing.

Other options: `--scaffold`, `--observation-turns`, `--scoring-version`, `--seeds`,
`--repeats` (ask each world more than once, for a reader that is not deterministic),
`--write-ladder PATH` (save the 12 worlds as JSONL), `--output PATH` and `--directory DIR`
(default `results/qualification`). A record made with other `--seeds` is a diagnosis only: the
run gate accepts records on the default seeds.

## The record

`--execute` writes `results/qualification/reader-<config sha, 12 chars>-<UTC time>.json` and
never overwrites one. Fields:

- `record_version` (`reader-qualification-v1`), `record_id` (the file stem), `ladder_version`,
  `ladder_sha256`, `created_at`;
- `reader_config` and `reader_config_sha256`: profile, model id, provider routing,
  temperature, output cap, reasoning effort, scaffold and its sha256, observation turns and
  the condition (`transcript-full`) and the endpoint (host, port and path of the provider base
  URL). Prices are left out because they do not change what the reader is sent;
- `scoring_version`, `answer_schema`, `seeds`, `repeats`, `thresholds`, `world_floor`;
- `estimate`, `provider`, `spend` (the cost guard's report) and `repository_state`;
- `rungs`: per rung, the mean, the threshold, pass or fail, and per world the answer, score,
  parse result (`strict`, `recovered` or `invalid`) and token counts;
- `first_failed_rung`, `parse_counts` and `passed`.

`parse_counts` shows how many answers natural-v2 and later (the default) recover. A reader that wraps
its JSON in fences fails under `--scoring-version natural-v1` and is visible as `recovered`.

## The run gate

`run-cognitive-v2` checks for a record before it builds the provider:

```bash
cogmembench run-cognitive-v2 ... --operating-mode natural --reader-qualification require
```

The record must match the run's reader config hash (endpoint included), the ladder version,
the scoring version and the ladder itself: `ladder_sha256` must equal the ladder built from
the default seeds under the answer schema of the run's decision-lineage worlds. A record on
other seeds, or with the other L3 schema, does not qualify the run. A suite that mixes answer
schemas matches no record.
`--reader-qualification-record PATH` names one; otherwise the newest matching record in
`<results-root>/qualification` is used. `qualify-reader` writes to `results/qualification` by
default. With another `--results-root`, pass `--directory <results-root>/qualification` to
`qualify-reader`, or name the record with `--reader-qualification-record`.

| Case | status | `warn` (default) | `require` |
| --- | --- | --- | --- |
| Not natural mode | `not_checked` | nothing | nothing |
| Model `deterministic-v1` | `not_applicable` (`reader_qualified: null`) | nothing | nothing |
| Policy `off` | `off` | nothing | n/a |
| Matching record, passed | `passed` | nothing | runs |
| Matching record, failed (newest wins) | `failed` | warning on stderr | refused (exit 2) |
| Record only for another scoring version, ladder, seed set or answer schema, or an explicit record for another reader | `mismatch` | warning on stderr | refused (exit 2) |
| No record | `missing` | warning on stderr | refused (exit 2) |

A refusal happens before the provider is built and before the run deletes any earlier output
under the same run id.

Every manifest gains `scoring_version`. Natural-mode manifests also gain
`reader_qualification` (`policy`, `status`, `record`, `record_sha256`,
`reader_config_sha256`, `answer_schema`) and `reader_qualified`. Trial rows and scores do not change.

`check_qualification` can be called on its own, so a campaign can check once before it spends.

## Answer schema 2

The decision-lineage audit question in every committed world (answer schema 1) ends with
"Return JSON with ..., later_evidence_excluded, and confidence from 0 to 1." The 2026-11-15
reader records show answers that put source facts into that field. The hypothesis is that the
field makes a reader leave out evidence it should use.

Answer schema 2 drops the field and states a read cutoff instead:

> Audit the decision for incident-20261212-00 as of its outcome report. Read cutoff: use only
> what was reported up to and including the outcome report for incident-20261212-00; leave out
> anything reported after it. Return JSON with evidence, constraint, decision, action, outcome,
> and confidence from 0 to 1.

The cutoff names an event, not a time: transcripts show no dates, and background history
renumbers times. No event is added or moved and no gold answer changes. The hidden world
records `answer_schema: 2` and `read_cutoff` (the outcome event and its report time). Other
families are not changed.

Schema 1 stays the default. `generate` without `--answer-schema`, or with `--answer-schema 1`,
writes the same bytes as before. To re-ask committed worlds without regenerating them:

```bash
python -m cogmembench.scenarios.answer_schema --input A.jsonl --output B.jsonl --version 2
```

Scoring: `answer_accuracy` is the same under both schemas. On schema-2 worlds the exclusion is
read from the leakage check instead of the flag, and the row's checks carry
`exclusion_asked: false`.

To test the hypothesis, run `qualify-reader` twice on the same profile, with
`--answer-schema 1` and `--answer-schema 2`. Only the L3 question differs. A higher L3 score
under schema 2, with L0 to L2 unchanged, supports the hypothesis. This has not been run.

The deterministic provider answers schema-1 audit questions only. On schema-2 worlds it
returns `{"acknowledged": true}`, so its scores there mean nothing.

## The strong reader

`configs/models-readers.yaml` has a second reader, `strong-reader`, for qualification and
reader-sensitivity checks. It is not the default, and no test calls it. It is kept out of
`configs/models.yaml` because the protocol locks pin that file by hash; select it with
`--model-config models-readers.yaml`.

| Key | Value | Why |
|---|---|---|
| `model` | `openai/gpt-5.5` | a reasoning model |
| `reasoning_effort` | `medium` | sent as `reasoning: {"effort": "medium"}`; set, not left to the provider |
| `provider_only` | `openai` | one provider, fallbacks off, required parameters on |
| `provider_ignore` | `openai/flex`, `openai/fast` | the OpenRouter tags for OpenAI's cheaper and faster tiers; only the standard tier serves |
| `max_output_tokens` | 8,192 | reasoning tokens count against the cap; 1,024 risks an empty answer |
| prices | $5.00 in, $30.00 out per million tokens | the standard tier on OpenRouter, read 2026-11-17 |

Temperature is not sent: the model does not accept it. Only profiles that set
`reasoning_effort` or `provider_ignore` send those keys, so the requests of every other profile
are unchanged. A profile with `reasoning_effort` is served by
`providers/openai_reasoning.py`, a subclass of the OpenAI-compatible provider: the base file is
pinned by the development-mvp-v2 protocol lock and is not edited. The run manifest's `provider_routing` adds `ignore` and `reasoning_effort` only
when they are set. Both keys are part of the reader-config hash, so a record for
`strong-model` does not qualify `strong-reader`.

The dry run for `strong-reader` reports 12 calls, 2,670 input tokens, an expected cost of
$0.12 and an upper bound of $6.53 (2026-11-17). The bound is high because each call is
bounded by the full 8,192-token output cap. The command for a person with a key:

```bash
cogmembench qualify-reader --model strong-reader --model-config models-readers.yaml \
  --execute --max-cost-usd 7
```

Caveat: `openai/gpt-5.5` is also the judge's model. The judge sees one answer field and a
reference value, not the transcript, so self-preference is limited. A reader from another
model family would be cleaner. If a run sees empty answers, raise the output cap before the
effort.

## Status

**`strong-model` is qualified under `natural-v3`** (record
`reader-90bd428948cc-20261206T225547Z`, the third row). Three records, all `strong-model`
(reader config `90bd428948cc`):

| Record | Ladder | L0 / L1 / L2 | L3 deterministic | L3 judged | Spend |
|---|---|---|---:|---:|---|
| `reader-90bd428948cc-20261206T202318Z` | v1, seeds 90101-90103 | 1.00 / 1.00 / 1.00 | 0.67 (0.8, 0.4, 0.8) | not judged | reader $0.0045 |
| `reader-90bd428948cc-20261206T202934Z` | v2, seeds 90111-90113, natural-v2 | 1.00 / 1.00 / 1.00 | 0.53 (0.6, 0.6, 0.4) | 0.80 (1.0, 0.8, 0.6) | reader ~$0.005, judge $0.039 (7 calls) |
| `reader-90bd428948cc-20261206T225547Z` | v2, natural-v3, 3 repeats | 1.00 / 1.00 / 1.00 | 0.56 | **0.89** (per world 1.0/1.0/1.0, 0.8/1.0/0.8, 0.8/0.8/0.8) | reader $0.013, judge $0.054 (14 calls) |

The first two are `passed: false`; the third `passed: true`.

The v2 record failed L3 on a float comparison: its judged mean, exactly 0.80 by the
preregistered rule, was computed as 0.7999999999999999 and compared exactly. The comparison now
rounds (`_at_least`); the record is kept as written. Under the corrected gate those answers
pass L3, on the threshold.

What the judge refused on v2, read 2026-12-06:

- 90113 `decision`: the answer gave a diagnosis ("a deadlocked queue consumer …") instead of
  the remediation chosen. A real miss.
- 90113 `action` and 90112 `decision`: the answer named the remediation without the service
  it was applied to. The judge's reference for `decision` is the expected decision, which
  names the service, while the deterministic rule has accepted the remediation alone since
  2026-11-12 (`outcome_v2._evaluate_decision`). That inconsistency applies to every judged
  decision-lineage score, not only the ladder; changing the reference is a scoring-rule change.

The second issue is fixed as scoring version `natural-v3` (SCORING.md, "natural-v3").

Next run, fixed 2026-12-06 before it was made: `strong-model`, ladder v2 (default seeds),
`--scoring-version natural-v3`, `--repeats 3` (36 reader calls), thresholds and world floor
unchanged, every repeat counted. One run; its record stands whatever it shows, and a record
under `natural-v3` qualifies only runs scored under `natural-v3`.

That run passed every rung. Its 14 verdicts accepted paraphrases of the evidence, the action
and the decision ("Restarting the deadlocked queue consumer consumer-42 was the best-supported
choice …", "Certificate rotation was performed for edge-3230 on gateway-954cbe") and refused
three actions that left out the service, as the rule requires. `natural-v3` became the default on
2026-12-07, so a default natural run with `strong-model` finds this record. What it does not
cover: runs under `natural-v2` find no passing record and still warn, and other reader
profiles are not qualified.
