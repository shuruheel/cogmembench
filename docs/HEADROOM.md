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

## World transforms: subject references

All transforms are off by default. Without the new flags `generate` writes the same bytes as
before: the bank recipe below reproduces the nine committed bank worlds, and with
`--subject-references alias` the nine committed nickname worlds (`tests/test_world_transforms.py`).

```bash
cogmembench generate --generator-version cognitive-v2 --scale smoke --seed 20261112 \
  --v2-variants 7 --history-pressure tiered --subject-references disjoint \
  --output worlds.jsonl
```

`--subject-references` takes three values. All but `identifier` need `--generator-version
cognitive-v2 --history-pressure tiered`, so that every question names its subject.

- `identifier` (default): every session and question names the subject the same way.
- `alias`: `history.add_subject_alias`. The questions use a nickname; the first session about the
  subject says what it means. Every other session still carries the identifier.
- `disjoint`: `transforms.add_disjoint_references`. The first session about the subject (the
  bridge) keeps its text and gains one sentence that lists every name used for it. Each later
  session about the subject uses its own nickname, a role ("the Tuesday handover") or a pronoun,
  in turn; the questions use one more nickname. A pronoun ("it", or "this incident" in incident
  worlds) is used only when the event just before is about the subject; otherwise a nickname.
  `--reference-styles nickname,role,pronoun` narrows the styles. Handles are drawn in a fixed
  order from the world's id and skip any word that occurs anywhere in the world. No event is
  added, no time moves and the evaluator is unchanged. The world records the handles under
  `subject_references`. `--recursive-variant apply` is refused with `disjoint`.

`validation/world_transforms.reference_overlap_report` checks the claim. Per world it compares
the subject's own sessions after the bridge, pair by pair, on distinctive tokens: lower-case
`[a-z0-9]+` tokens minus a short stopword list minus tokens found in at least 10% of the
background sessions. Identifier tokens are the distinctive tokens of the subject and of every
handle; a pronoun's category word is not one. A world passes when no pair shares an identifier
token and no question shares one with any session but the bridge. Shared tokens that are not
identifiers (a service named in both evidence and decision) are reported, not failed. The
transform raises if its output does not pass. `headroom-proxy` reports the per-family summary
under `reference_overlap`.

On the 21 worlds of the bank recipe:

| References | Worlds passing | Pairs sharing an identifier |
|---|---:|---:|
| identifier (the nine bank worlds) | 0 of 9 | 96 of 96 |
| alias (the nine nickname worlds) | 0 of 9 | 96 of 96 |
| disjoint (all 21) | 21 of 21 | 0 of 282 |

The full transcript still states every gold field (transcript containment 1.00 in every
family). The proxy's search-given-transcript on the nine bank worlds under `disjoint`:

| Family | identifier | alias | disjoint |
|---|---:|---:|---:|
| bitemporal | 1.00 | 0.67 | 0.67 |
| decision lineage | 0.67 | 0.27 | 0.40 |
| recursive | 0.77 | 0.77 | 0.77 |

Token-disjoint references alone do not lower the screen below the nickname worlds. Keyword
search still finds the bitemporal correction and the recursive evidence by their other words.
The bitemporal lexical trap is below; longer sessions are the next transform. These are proxy
numbers, not measured results; no transformed world has been measured.

## World transforms: bitemporal lexical traps

`--lexical-traps` (needs `--generator-version cognitive-v2 --history-pressure tiered`) changes
bitemporal worlds only. The other families come out byte for byte the same.

```bash
cogmembench generate --generator-version cognitive-v2 --scale smoke --seed 20261112 \
  --v2-variants 7 --history-pressure tiered --subject-references disjoint --lexical-traps \
  --output worlds.jsonl
```

- The question asks for "{entity}'s {subject} for {scope}". The superseded report says exactly
  that. The generator's correction says it too, so keyword search ranks it 5th of 51.
- `transforms.apply_lexical_trap` rewrites the correction to drop the attribute and the scope:
  "Retroactive correction for {entity} from the {new source}: the entry in the {old source} was
  wrong. It has been {new value} since logical time 5; review decisions that depended on it."
  The correction still names the subject, the source it overrides and the new value; the old
  report states the scope. No event is added, no time moves and the evaluator is unchanged.
  The transform first checks that the correction is the text the generator writes for that
  world, and raises if not. It runs before subject references and refuses a world that already
  has them.
- Background donors come from `transforms.lexical_trap_donors`: same-template bitemporal worlds
  (same subject and scope, other entities), each trapped too. A donor is skipped when its text
  states one of the target's per-world gold answers (current value, superseded value, invalidated
  decision). One pool is built per target world.
- The world records `lexical_trap` (template `bitemporal-trap-v1`, the correction and superseded
  event ids, the attribute terms). The recipe label gains `traps`.

`validation/world_transforms.lexical_trap_report` ranks the observed events known at the
current-value question's as-of time by BM25, the same scorer, as-of rule and tie order as the
`bm25-content` control (a test checks the order against the adapter). It reports `old_rank`,
`correction_rank`, `correction_outside_top_k` (k = 8), `attribute_background_share` (share of
background donors whose text holds every attribute term) and `passed` (superseded report above
the correction). It is report-only. `headroom-proxy` writes it per world under `lexical_traps`
and per stratum under `lexical_trap_summary`.

Correction ranks on the seven bitemporal worlds of the bank recipe (seed 20261112):

| Recipe | Correction ranks | Outside top 8 |
|---|---|---:|
| identifier | 5, 8, 15, 5, 8, 15, 5 | 2 of 7 |
| disjoint | 8, 20, 14, 8, 14, 14, 11 | 5 of 7 |
| identifier + traps | 18, 2, 4, 17, 2, 65, 2 | 3 of 7 |
| alias + traps | 32, 58, 124, 36, 62, 132, 30 | 7 of 7 |
| disjoint + traps | 32, 58, 66, 36, 62, 70, 30 | 7 of 7 |

The superseded report ranks first in every trapped world with references. Background share of the
attribute terms is 1.00 with traps and 0.20 without. The trap alone does not work: the entity
token is rare and the question still carries it. Use it with `--subject-references`.

On the proxy (bank variants 0, 3 and 6, disjoint + traps) the current value leaves the control's
context in 3 of 3 worlds and the superseded value is there instead (disjoint alone: 1 of 3 left).
The family's search-given-transcript does not fall, though: 0.78 against 0.67 for disjoint
alone. Same-template background makes the repair checkpoint easier. Every donor repeats the
template's constraint verbatim ("Europe remains unscheduled"), and the target's decision is one
of many near-identical decision sentences, where its shorter handle wins on BM25 length
normalisation (invalidated decision found in 2 of 3 worlds, against 0 of 3). Transcript
containment stays 1.00. These are proxy numbers; no trapped world has been measured.

## World transforms: session turns

`--session-turns N` (needs `--generator-version cognitive-v2`; default 1 = off) renders every
user or assistant event as N turns of one session. The original event keeps its id, text, role
and phase at the middle turn (3 of 5). The other turns are small talk ("Got it.", "Of course.").
Roles alternate outward from the fact's role. System events (the holdout preface) and checkpoints
stay single events. Background sessions get turns too, so session length does not mark the
target's sessions.

```bash
cogmembench generate --generator-version cognitive-v2 --scale smoke --seed 20261112 \
  --v2-variants 7 --history-pressure tiered --subject-references disjoint --lexical-traps \
  --session-turns 5 --output worlds.jsonl
```

- Room for the fillers comes from relabelling the clock (`transforms.dilate_clock`): every time
  t becomes `t * N + (fact turn - 1)`, so 10 becomes 52 at 5 turns. The fillers of an event at t
  take the report times `t * N` to `t * N + N - 1`. The map is strictly increasing, so every
  as-of and valid-time comparison keeps its answer. It covers event and report times, the
  "logical time", "valid time" and "at time" phrases in text, and the hidden ledger, probe and
  decision times. Gold values do not change; the evaluator is unchanged.
- It fails closed. A "time N" phrase after any other word, or a hidden time field outside the
  allowlist (`CLOCK_KEYS`), raises `ValueError`. Build records (`background_history`,
  `subject_alias`, `subject_references`, `lexical_trap`) keep their old numbers;
  `session_turns.clock` records the map.
- Filler lines carry no digits, no clock word and no word the generators use other than
  function words. A test checks them against the vocabulary of every bank-recipe world.
- A self-check compares, per checkpoint, the original events reported by its known-at time
  before and after. Any difference raises `ValueError`.
- The world records `session_turns` (`turns`, `fact_turn`, `clock`, `filler_events`,
  `observed_tokens`). The recipe label gains `turns<N>`, e.g.
  `v2+background+disjoint+traps+turns5`.
- Turns run last: lexical trap, then references, then turns.
- The decision-lineage oracle now retrieves one tick before `decision_time` (11 for every
  generated world, as before) instead of at a fixed 11, so it works on a relabelled clock.

Cost. On bank variants 0, 3 and 6 (tiered), five turns raise observed tokens from 5,637 to 9,418
(bitemporal), 5,616 to 9,139 (decision lineage) and 10,551 to 13,064 (recursive), and events from
516 to 2,484. The full-transcript arm reads all of it.

Proxy, same worlds, transcript containment then search-given-transcript per family (bitemporal,
decision lineage, recursive):

| Recipe | Transcript | Search given transcript |
|---|---|---|
| tiered | 1.00 / 1.00 / 1.00 | 1.00 / 0.67 / 0.77 |
| tiered + turns5 | 1.00 / 1.00 / 1.00 | 1.00 / 0.53 / 0.72 |
| disjoint + traps | 1.00 / 1.00 / 1.00 | 0.78 / 0.40 / 0.77 |
| disjoint + traps + turns5 | 1.00 / 1.00 / 1.00 | 0.72 / 0.47 / 0.69 |

Fillers share only function words with the questions, so they rarely enter keyword search's top 8
(one checkpoint of nine worlds, where only 6 events score at all). Why the control moves by up to
0.14 was not investigated; BM25 length normalisation over many short events is a likely cause.
No world with turns has been measured.

## Recommended next measured run

1. The nine bank worlds under `--subject-references disjoint --lexical-traps`, three arms
   (stateless, `bm25-content`, transcript-full), then `cogmembench headroom`.
2. If the transcript ceiling holds, the same with `--session-turns 5`.

Both need model spend and an owner go-ahead.
