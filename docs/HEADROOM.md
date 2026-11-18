# Headroom

A world set tests memory only if the full transcript answers it (the ceiling) and keyword
search over what was said does not (the control). `validation/headroom.py` holds the thresholds:
ceiling at least 0.85, control at most 0.40, and at least 3 measured worlds per stratum. Nothing
else defines a threshold.

A stratum is `family/tier/recipe`. The recipe is read from the world itself
(`scenarios/transforms.py`, `recipe_label`): the world schema, then any of `schema2`, `apply`,
`agg`, `b<budget>`, `background`, `alias` or `disjoint`, `traps` and `turns<n>`. For example the
bank's decision lineage worlds are `decision_lineage/easy/v2+background` and the nickname copies
are `decision_lineage/easy/v2+background+alias`. The release key is not part of the recipe.

## Offline proxy (not a headroom result)

`cogmembench headroom-proxy` is a free screen to run before paying for the measured arms. It
calls no model and no service.

```bash
cogmembench headroom-proxy --scenarios worlds.jsonl --output results/aggregated/proxy-<date> \
  [--retrieval-k 8] [--retrieval-tokens 1200] [--prior-answers gold|none]
```

It writes `PREFIX.json` (`kind: headroom-proxy`) and `PREFIX.md`. For each checkpoint it runs:

- the control: the runner's executor, `automatic-passive` on `bm25-content`, with the same
  k, budget (the world's read budget at recursive reuse), query, as-of time and silent
  observation turns as a measured run;
- the transcript: `transcript-full`, every message said before the checkpoint.

A stand-in provider answers each earlier checkpoint with its gold JSON (`gold`, the default)
or with nothing (`none`). The real control stores the agent's own answers, so `gold` is the
upper bound.

For each gold field it asks whether one retrieved item, or one message, states the value under
natural-v1's rule: the value's words in order, within 6n+10 tokens. Decision lineage uses the
scorer's references and also accepts its alternatives (the bare remediation for `decision`;
"resolved/fixed" with "recovered/healthy" for `outcome`). `knowledge_state`, `basis` and
`count` are labels the agent infers; they are listed but not counted.

Per family and per stratum (family, tier, recipe) it reports transcript containment,
control containment, control given transcript, and a screen:

- `transcript misses a stated answer`: transcript containment below 1.0;
- `likely fails on the control`: control given transcript above 0.40;
- `worth measuring`: otherwise.

The screen is a heuristic. Containment overstates accuracy where the context also holds the
superseded value. It understates accuracy where the agent can infer a value.

Results on the committed worlds, 2026-11-17 (k = 8, 1,200 tokens, gold prior answers):

| Worlds | Family | Transcript | Control given transcript | Measured control | Screen |
|---|---|---:|---:|---:|---|
| bank | bitemporal | 1.00 | 1.00 | 0.94 | likely fails |
| bank | decision lineage | 1.00 | 0.67 | 0.73 | likely fails |
| bank | recursive | 1.00 | 0.77 | 0.68 | likely fails |
| nickname | bitemporal | 1.00 | 0.67 | 0.47 | likely fails |
| nickname | decision lineage | 1.00 | 0.27 | 0.27 | worth measuring |
| nickname | recursive | 1.00 | 0.77 | 0.61 | likely fails |

The screen agrees with the measured control on all six families. `tests/test_headroom_proxy.py`
pins these numbers.

## Measured gate

`cogmembench headroom` decides headroom. It reads runs of three arms on the same worlds:

- stateless: condition `stateless` (the floor, reported, not gated);
- control: condition `automatic-passive` on adapter `bm25-content`;
- ceiling: condition `transcript-full`.

Measure the arms, then run the gate. The run costs model calls; the gate calls no model.

```bash
cogmembench run-cognitive-v2 --scenarios worlds.jsonl --model <model> \
  --adapter bm25-content --operating-mode natural \
  --conditions stateless,transcript-full,automatic-passive --run-id <run>
cogmembench headroom --scenarios worlds.jsonl --runs results/evaluated/<run>.jsonl \
  --output results/aggregated/headroom-<date> [--metric answer_accuracy|answer_accuracy_judged]
```

It writes `PREFIX.json` (`kind: headroom-gate`) and `PREFIX.md`, and exits 0 only if every
stratum passes. Rules:

- Each row is matched to a world by id and public hash. A row whose id is known but whose hash
  differs stops the gate: a report is about these exact worlds.
- `answer_accuracy` is rescored with the current scorer (natural-v1). `answer_accuracy_judged`
  is read from judged rows; a row without it stops the gate. No judge is called.
- Invalid rows, rows of other arms and rows on other worlds are counted and not scored. Dense
  search (`dense-content`) is shown beside the control and does not decide the gate.
- A stratum passes when ceiling >= 0.85, control <= 0.40, and every world of the stratum given
  to `--scenarios` has a valid control and a valid ceiling trial, at least 3 of them.

Results on the committed runs, 2026-11-17 (natural-v1, `answer_accuracy`):

| Worlds | Stratum | Stateless | Keyword search | Full transcript | Gate |
|---|---|---:|---:|---:|---|
| bank | bitemporal_belief_revision/easy/v2+background | 0.14 | 0.94 | 1.00 | fails on the control |
| bank | decision_lineage/easy/v2+background | 0.00 | 0.73 | 1.00 | fails on the control |
| bank | recursive_investigation/easy/v3+background | 0.00 | 0.68 | 0.84 | fails on both |
| nickname | decision_lineage/easy/v2+background+alias | 0.00 | 0.27 | 1.00 | passes |

Three worlds per stratum. The nickname bitemporal and recursive strata have no control runs, so
they are not measured. `tests/test_headroom_gate.py` pins these numbers.

## Release condition

`prepare-cognitive-v2-release --split publication` or `--split challenge` needs
`--headroom-report PREFIX.json` from `cogmembench headroom`. Every stratum of the release worlds
must have passed in that report, or the command stops before writing a file. Other splits take
the flag optionally. The release manifest records the check under `headroom`: the report's
sha256, the thresholds, and per stratum the release worlds, whether the stratum was measured and
passed, and how many release worlds were themselves measured.

The check refuses a proxy report (`kind: headroom-proxy`), a report with other thresholds, and a
report scored under a scoring version other than the current default. Without a report the
manifest records `{"status": "unchecked", "releasable": false}`.
