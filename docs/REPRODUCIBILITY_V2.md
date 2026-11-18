# Cognitive-v2 reproducibility package

Updated: 2026-08-27

The package is credential-free through deterministic and local-reference validation. Provider and
hosted-substrate executions require the separately documented credentials.

## Local validation

```bash
python3 -m pytest -q
ruff check .

cogmembench generate --scale calibration --seed 42 --generator-version cognitive-v2 \
  --output scenarios/fixtures/cognitive-v2-calibration-42.jsonl
cogmembench validate-cognitive-v2 --scenarios scenarios/fixtures/cognitive-v2-calibration-42.jsonl
cogmembench validate-generators-v2 --scenarios scenarios/fixtures/cognitive-v2-calibration-42.jsonl
cogmembench validate-counterfactuals-v2 --scenarios scenarios/fixtures/cognitive-v2-calibration-42.jsonl
cogmembench validate-evaluators-v2
```

## Deterministic treatment and analysis

```bash
cogmembench run-cognitive-v2 \
  --scenarios scenarios/fixtures/cognitive-v2-calibration-42.jsonl \
  --model deterministic-v1 --adapter reference --run-id local-v2
cogmembench analyze-cognitive-v2 --evaluated results/evaluated/local-v2.jsonl \
  --output results/aggregated/local-v2-analysis.json
cogmembench failures-cognitive-v2 --evaluated results/evaluated/local-v2.jsonl
cogmembench cost-cognitive-v2 --evaluated results/evaluated/local-v2.jsonl --profile lite
cogmembench power-cognitive-v2 --evaluated results/evaluated/local-v2.jsonl \
  --treatment automatic-passive --baseline transcript --minimum-effect 0.10 --assumed-sd 0.30
```

Deterministic scores test plumbing and gold consistency only. They are not model/substrate quality
evidence and cannot finalize power or difficulty.

The latest real-model development smoke is summarized in
[`representative-model-calibration-pilot-20260827.md`](../results/aggregated/representative-model-calibration-pilot-20260827.md).
Use `--model-config models-calibration-20260827.yaml` and a positive
`--max-inference-cost-usd` for its versioned routes. The retrieval-token invariant now passes fresh
reference/mapped/native credential-free correction smoke; see the
[validation report](../results/aggregated/retrieval-budget-invariant-validation-20260827.md).
The fresh-world recursive taxonomy and smallest ablations are frozen in
[`recursive-residual-v1-20260827.json`](../configs/preregistrations/recursive-residual-v1-20260827.json).
Their seed-20260828 execution is recorded in the
[frozen-sequence report](../results/aggregated/recursive-frozen-sequence-20260828.md). C1 stopped
across backends, so C2/R1 were not run; the independent cost-capped S1 canary stopped on a
schema-perfect control. Any replacement must use a superseding preregistration and fresh seed.

The replacement is now registered and executed as
[`recursive-selection-v2-20260828.json`](../configs/preregistrations/recursive-selection-v2-20260828.json)
on seed 20260829. Its [result report](../results/aggregated/recursive-selection-v2-20260829.md)
records a complete cross-backend mechanism pass. Replacement C2c is frozen in
[`recursive-revision-v4-20260828.json`](../configs/preregistrations/recursive-revision-v4-20260828.json)
and its seed-20260831 [result](../results/aggregated/recursive-revision-v4-20260831.md) records a
terminal stop: public supersession audits passed, but there was no paired downstream difference.
R1 was not run because all 9/9 intervention revised targets were already present in the unchanged
top-eight repaired-reuse candidate window. Do not rerun or reinterpret this chain without a new
observation, a superseding preregistration, and fresh worlds.

Natural-mode runs use the same command with `--operating-mode natural` plus the exact frozen,
vendor-reviewed `--retrieval-k` and `--retrieval-tokens`. Matched comparisons retain the default
`--operating-mode matched-budget`. Never pool the two labels.

## Independent annotation packet

```bash
cogmembench export-cognitive-v2-annotations \
  --scenarios scenarios/held_out/publication-v2.jsonl --sample-size 50 \
  --output reviews/blinded-packet.json --answer-key reviews/answer-key.json

cogmembench agreement-cognitive-v2 \
  --annotations reviews/completed-annotations.jsonl \
  --answer-key reviews/answer-key.json --kappa-threshold 0.8 \
  --gold-accuracy-threshold 0.9 --output reviews/agreement.json
```

The answer key must not be shared with annotators. A generated packet is infrastructure, not a
completed human-validity result.

## Answer-equivalence packet (judge labels)

Human labels for the answer judge (docs/SCORING.md, "Human labels"). No model is called at
any step.

```bash
cogmembench export-cognitive-v2-annotations --task-type answer-equivalence \
  --scenarios scenarios/diagnostic/natural-bank-20261112,scenarios/diagnostic/natural-bank-20261112-nickname \
  --trials results/raw/natural-bank-20261112 --verdicts results/judged \
  --output reviews/equivalence --answer-key private/equivalence-key.json

cogmembench agreement-cognitive-v2 --task-type answer-equivalence \
  --annotations reviews/labels-a.csv,reviews/labels-b.csv \
  --answer-key private/equivalence-key.json \
  --packet-manifest private/equivalence-key.manifest.json \
  --verdicts results/judged [--adjudications reviews/adjudications.csv] \
  --write-reference reviews/equivalence-reference.jsonl --output reviews/equivalence-agreement.json

cogmembench validate-judge --pairs reviews/equivalence-reference.jsonl --verdicts results/judged
```

- Export writes `packet-a` and `packet-b` as CSV and JSONL and `instructions.json` to
  `--output`. The manifest goes next to the answer key (`<key>.manifest.json`), because it
  names the source runs and strata. It records the seed (`labels.seed`), the per-stratum
  counts, the sha256 of each source file and of the preregistered thresholds, and whether
  `--target-pairs` overrode the preregistered target. Over the committed bank it selects 59
  pairs and records a shortfall of 241 against the target of 300.
- CSV files saved by Excel or Numbers as "CSV UTF-8" load as they are.
- Annotators fill `label` (`states` or `does_not_state`; yes/no and 1/0 also work), `unsure`
  and `note`. A blank label counts as missing, not as an error.
- Adjudications are CSV or JSONL with `task_id` and `label`.
- Agreement exits 0 only when every preregistered check passes. Edits to the `labels` or
  `acceptance` sections after export fail the check.
- To grow the set, export again over more trials with `--exclude-key` naming earlier answer
  keys. Pairs already labelled are left out.
- `--write-reference` writes resolved pairs in `judge_pairs.jsonl` shape for `validate-judge`.

## Release and freeze

```bash
cogmembench prepare-cognitive-v2-release \
  --scenarios scenarios/held_out/newly-generated.jsonl --split publication \
  --reference development=scenarios/fixtures/cognitive-v2-calibration-42.jsonl \
  --headroom-report results/aggregated/headroom-<date>.json \
  --output scenarios/held_out/publication-v2.jsonl

# Replace model snapshots and paths in a copy of the example first.
cogmembench freeze-cognitive-v2-protocol \
  --spec configs/cognitive_v2_freeze.example.json \
  --output configs/protocols/cognitive-v2-publication.json
cogmembench freeze-cognitive-v2-protocol \
  --verify configs/protocols/cognitive-v2-publication.json
```

Never freeze the checked-in example unchanged. Publication release creation, independent human
agreement, vendor review, cost-complete projection, and frozen-pilot power must all pass first.

## Required publication bundle

Include the protocol freeze and release manifest; exact scenario file; raw/evaluated rows; complete
observable traces; retry/invalid rows; adapter/capability/cost manifests; model snapshot IDs;
analysis JSON; annotation agreement report; vendor-review registry; environment/package lock; and
the append-only iteration log. Do not publish credentials, hidden chain-of-thought, or proprietary
provider internals.

Software is Apache-2.0; generated scenario and dataset artifacts are CC BY 4.0. Preserve the
applicable license and attribution when redistributing the publication bundle.
