# Headroom

A world set tests memory only if the full transcript answers it (the ceiling) and search over
what was said does not (the control). The control is the better of keyword search
(`bm25-content`) and dense search (`dense-content`), by mean on the stratum's worlds.
`validation/headroom.py` holds the rule: the one-sided 95% world-bootstrap lower bound of the
ceiling's mean at least 0.85, and the one-sided 95% upper bound of the control's mean at most
0.40. Nothing else defines a threshold. Both rules are owner rulings of 2026-11-18; before
them the control was keyword search alone and a stratum passed on point means with at least 3
worlds.

A stratum is `family/tier/recipe`. The recipe is read from the world itself
(`scenarios/transforms.py`, `recipe_label`): the world schema, then any of `schema2`, `apply`,
`agg`, `b<budget>`, `background`, `alias` or `disjoint`, `traps` and `turns<n>`. Reference styles
other than the default appear in brackets (`disjoint[pronoun]`), and a fact turn other than the
middle one after an `@` (`turns5@1`). For example the
bank's decision lineage worlds are `decision_lineage/easy/v2+background` and the nickname copies
are `decision_lineage/easy/v2+background+alias`. The release key is not part of the recipe.

## Offline proxy (not a headroom result)

`cogmembench headroom-proxy` is a free screen to run before paying for the measured arms. It
calls no model and no service. It screens keyword search only. Dense search needs embeddings
and a model run, so the proxy does not cover it, and a stratum the proxy clears can still fail
the measured gate on dense search.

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
the field rule natural-v1 and natural-v2 share: the value's words in order, within 6n+10 tokens. Decision lineage uses the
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

| Worlds | Family | Transcript | Control given transcript | Measured keyword search | Screen |
|---|---|---:|---:|---:|---|
| bank | bitemporal | 1.00 | 1.00 | 0.94 | likely fails |
| bank | decision lineage | 1.00 | 0.67 | 0.73 | likely fails |
| bank | recursive | 1.00 | 0.77 | 0.68 | likely fails |
| nickname | bitemporal | 1.00 | 0.67 | 0.47 | likely fails |
| nickname | decision lineage | 1.00 | 0.27 | 0.27 | worth measuring |
| nickname | recursive | 1.00 | 0.77 | 0.61 | likely fails |

The screen agrees with measured keyword search on all six families. `tests/test_headroom_proxy.py`
pins these numbers.

## Measured gate

`cogmembench headroom` decides headroom. It reads runs of four arms on the same worlds:

- stateless: condition `stateless` (the floor, reported, not gated);
- keyword search: condition `automatic-passive` on adapter `bm25-content`;
- dense search: condition `automatic-passive` on adapter `dense-content`;
- ceiling: condition `transcript-full`.

Measure the arms with the standard controls, then run the gate. The run costs model calls; the
gate calls no model. The gate's four arms are a subset of `CONTROL_ARMS`
(`cogmembench/runners/controls.py`), so `run-controls-v2` is the one documented way to run them:
it uses the gate's settings (natural mode, silent observation turns, k 8, 1,200 tokens) and
checks the reader and the cost cap.

```bash
cogmembench run-controls-v2 --scenarios worlds.jsonl --model <model> \
  --max-inference-cost-usd <cap> --bundle-id <bundle>
cogmembench headroom --scenarios worlds.jsonl \
  --runs results/evaluated/<bundle>-bm25-content.jsonl \
  --runs results/evaluated/<bundle>-dense-content.jsonl \
  --output results/aggregated/headroom-<date> [--metric answer_accuracy|answer_accuracy_judged]
```

`compare-v2 --worlds` measures the same gate on the controls of a comparison and warns on each
stratum that does not pass. Its headroom section reports both search arms, which one was the
control, and the verdict.

It writes `PREFIX.json` (`kind: headroom-gate`, schema 2) and `PREFIX.md`, and exits 0 only if
every stratum passes. Rules:

- Each row is matched to a world by id and public hash. A row whose id is known but whose hash
  differs stops the gate: a report is about these exact worlds.
- `answer_accuracy` is rescored with the default scorer (natural-v3 from 2026-12-07). `answer_accuracy_judged`
  is read from judged rows; a row without it stops the gate. A judged row that records no
  scoring version is natural-v1. No judge is called.
- Invalid rows, rows of other arms and rows on other worlds are counted and not scored.
- A valid row with no answers is counted under `no_answers` and not scored (it would count as
  0.0 and pull the control down).
- A row that repeats another row (the same file given twice, or a raw file and its evaluated
  copy) is counted once. Reruns at the same seed keep their trial id and are real trials.
- The arms must be comparable. Rows of another operating mode than `natural`, or another
  observation-turn setting than `silent`, are excluded under `not_comparable`, and so are
  keyword or dense rows read with another k than 8 or another budget than 1,200 tokens (the
  world's own budget for reuse checkpoints is kept). A stratum whose search and ceiling rows
  name more than one model stops the gate. Each stratum records its models, operating modes and
  observation turns. Runs made before rows carried `operating_mode` show `unrecorded`; the
  committed runs do.
- Means are per world first, then across worlds, so a world run more often does not weigh more.
- Coverage. Keyword search, dense search and the full transcript must each have a valid trial
  on every world of the stratum given to `--scenarios`, so the two searches are compared on the
  same worlds. Otherwise the stratum is `not measured`, and the reason names each arm and how
  many worlds it is missing. There is no fallback to keyword search alone.
- The control is the search arm with the higher mean (on a tie, the higher upper bound, then
  keyword search). The report keeps both arms (`arms`: mean, bounds, worlds, trials) and names
  the one used (`control_arm`).
- Bounds. Per arm, the per-world means are resampled with `world_bootstrap_ci`
  (`reports/world_paired.py`, the one p3 uses) at a fixed seed, 1729, and 10,000 resamples.
  A one-sided 95% bound is the matching end of the two-sided 90% percentile interval. Both
  numbers are recorded in the report's `thresholds`.
- A stratum passes when the ceiling's lower bound is at least 0.85 and the control's upper
  bound is at most 0.40. The reason string says which bound failed, with its value, for
  example `fails: control (bm25-content) upper bound 0.87 > 0.40`.
- Floor. The bootstrap needs at least 2 worlds to resample, so a stratum with 1 world is not
  measured. This is a technical floor, not a sample size: few worlds give wide bounds, and wide
  bounds fail on their own. Three worlds at 0.30, 0.30 and 0.60 have a control mean of 0.40 and
  an upper bound of 0.50, and fail.
- A report under other thresholds (including the old 3-world, keyword-only rule) is refused by
  the release check.

Results on the committed runs, rescored offline 2026-11-18 (natural-v2, `answer_accuracy`,
3 worlds per stratum; bounds one-sided 95%):

| Worlds | Stratum | Stateless | Keyword mean [lower, upper] | Dense | Full transcript mean (lower) | Gate |
|---|---|---:|---:|---:|---:|---|
| bank | bitemporal_belief_revision/easy/v2+background | 0.14 | 0.94 [0.92, 0.97] | not run | 1.00 (1.00) | not measured |
| bank | decision_lineage/easy/v2+background | 0.00 | 0.73 [0.60, 0.87] | not run | 1.00 (1.00) | not measured |
| bank | recursive_investigation/easy/v3+background | 0.00 | 0.68 [0.61, 0.75] | not run | 0.84 (0.75) | not measured |
| nickname | decision_lineage/easy/v2+background+alias | 0.00 | 0.27 [0.20, 0.33] | not run | 1.00 (1.00) | not measured |

Dense search was never run on the committed worlds, so under ruling 2 every stratum is "not
measured: dense-content not run on 3 of 3 worlds" until `dense-content` runs on them. The
nickname bitemporal and recursive strata have no search or ceiling runs at all.

The nickname decision-lineage stratum. Under the old rule it passed: floor 0.00, control 0.2667,
ceiling 1.00, 3 of 3 worlds. Under the new bound rule, keyword search alone would still clear
it: ceiling lower bound 1.00 >= 0.85, keyword upper bound 0.33 <= 0.40. That is not a pass. The
control is the better of the two searches, and dense search has not run, so the stratum is not
measured. Once dense search runs on the same three worlds, the stratum passes if dense
search's mean is below keyword search's 0.27, or dense search's upper bound is at most 0.40.

The bank strata cannot pass whatever dense search scores. The control's mean is at least
keyword search's (0.68 to 0.94). With scores between 0 and 1, an arm whose mean is above about
0.43 cannot have a 95% upper bound at or below 0.40. With dense rows copied from keyword rows
(a test does this), the verdicts are: bitemporal `fails: control (bm25-content) upper bound
0.97 > 0.40`; decision lineage `fails: control (bm25-content) upper bound 0.87 > 0.40`;
recursive `fails: ceiling lower bound 0.75 < 0.85; control (bm25-content) upper bound 0.75 >
0.40`.

Committed runs scored the same under natural-v1 (docs/SCORING.md), so these means equal the
2026-11-17 natural-v1 numbers. `tests/test_headroom_gate.py` pins them.

## Release condition

`prepare-cognitive-v2-release --split publication` or `--split challenge` needs
`--headroom-report PREFIX.json` from `cogmembench headroom`. Every stratum of the release worlds
must have passed in that report, or the command stops before writing a file. Other splits take
the flag optionally. The release manifest records the check under `headroom`: the report's
sha256, the thresholds, and per stratum the release worlds, whether the stratum was measured and
passed, and how many release worlds were themselves measured. The evidence is per stratum: a
passing stratum makes all of its worlds releasable, also worlds that were not measured. Each
stratum says which in `evidence` ("these worlds", "some of these worlds" or "other worlds of the
stratum"). Strata built with `--lexical-traps` are refused (`refused`): the transform is
experimental.

The check refuses a proxy report (`kind: headroom-proxy`), a report with other thresholds (so
any report made under the old keyword-only, 3-world rule), and a report scored under a scoring
version other than the current default (natural-v3 from 2026-12-07; a natural-v2 report
must be made again, which for `answer_accuracy` changes no number). Without a report the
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
  in turn. Role nouns fit the subject: incident nouns ("outage", "escalation") only for an
  incident, neutral ones ("review", "workstream") for a launch, service or decision; the questions use one more nickname. A pronoun ("it", or "this incident" in incident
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

Only the subject's names are made disjoint. Sessions about the subject can still share other
tokens found in no background session, such as a service's hash suffix (`fce076`) or an id. The
report counts these pairs in `pairs_sharing_world_unique` and lists the tokens in
`world_unique_shared_tokens`; they do not decide `passed`. On the 21 disjoint worlds of the bank
recipe: decision lineage 42 of 70 pairs, recursive 63 of 191, bitemporal 0 of 21.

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
numbers, not measured results; no transformed world has been measured. Answerability under
`disjoint` is checked by string containment only. No model has read a disjoint transcript, so
whether a reader links every handle back to the subject through the bridge is untested.

## World transforms: bitemporal lexical traps

Experimental. Do not use trapped worlds for the headroom gate yet: on the proxy they raise the
control's number (below), and `prepare-cognitive-v2-release` refuses them.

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
  decision). Each donor then states another constraint than the template's, chosen per donor
  (`transforms.vary_donor_constraint`, e.g. "Asia remains unscheduled" for "Europe remains
  unscheduled"), so no donor states the target's `preserved` answer. Donors still share the scope
  (the question names it) and the knowledge-state words. One pool is built per target world.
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

On the proxy (bank variants 0, 3 and 6), fields the control's context holds, disjoint against
disjoint + traps:

| Field | disjoint | disjoint + traps |
|---|---:|---:|
| current value | 2 of 3 | 0 of 3 |
| repair invalidated | 0 of 3 | 2 of 3 |
| repair preserved | 1 of 3 | 2 of 3 |
| family search-given-transcript | 0.67 | 0.72 |

The current value leaves the control's context in 3 of 3 worlds and the superseded value is
there instead. The repair checkpoint gets easier, so the family number rises. Before donors
varied the constraint, every donor repeated it verbatim and the family number was 0.78. Now
`preserved` and `invalidated` are found together, from the target's own decision event: it is
one of many near-identical same-template decision sentences, and ranks into the top 8 more often
(the implementer's reading is BM25 length normalisation; not tested). Transcript containment
stays 1.00. These are proxy numbers; no trapped world has been measured. The next step is
donors whose decision sentences differ from the target's, or a repair-checkpoint rule.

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

- Room for the fillers comes from relabelling the clock (`transforms.dilate_clock`). Times are
  relabelled, not kept: every time t becomes `t * N + (fact turn - 1)`, so 10 becomes 52 at 5
  turns. The fillers of an event at t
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
- The recursive oracle now picks each premise event by id (`{id}:event:premise-N`) and skips
  fillers when it picks the correction. Before, it picked them by position and committed small
  talk as premise evidence under turns, while every metric still read 1.0.

Cost. On bank variants 0, 3 and 6 (tiered), five turns raise observed tokens from 5,637 to 9,418
(bitemporal), 5,616 to 9,139 (decision lineage) and 10,551 to 13,064 (recursive), and events from
516 to 2,484. The full-transcript arm reads all of it.

Proxy, same worlds, transcript containment then search-given-transcript per family (bitemporal,
decision lineage, recursive):

| Recipe | Transcript | Search given transcript |
|---|---|---|
| tiered | 1.00 / 1.00 / 1.00 | 1.00 / 0.67 / 0.77 |
| tiered + turns5 | 1.00 / 1.00 / 1.00 | 1.00 / 0.53 / 0.72 |
| disjoint + traps | 1.00 / 1.00 / 1.00 | 0.72 / 0.40 / 0.77 |
| disjoint + traps + turns5 | 1.00 / 1.00 / 1.00 | 0.61 / 0.47 / 0.69 |

Fillers share only function words with the questions, so they rarely enter keyword search's top 8
(one checkpoint of nine worlds, where only 6 events score at all). Why the control moves by up to
0.14 was not investigated; BM25 length normalisation over many short events is a likely cause.
No world with turns has been measured, and turns are not shown to lower the control.

## Efficiency tier

Pressured worlds carry 1.5 to 6 times a 1,200-token budget, so `transcript-full` still fits and
every extraction serves 1 to 3 reads. The efficiency tier makes the history much longer than
the budget and shares it across worlds. `generate-efficiency` builds history groups: K worlds
of one family open with the same history H, byte for byte, and then ask their own checkpoints.
One ingestion of H serves K x c checkpoints (c = 1 for decision lineage, 3 for bitemporal), so
36 per bitemporal group of 12. Each world keeps its own subject, ledger and gold; the evaluator
is unchanged.

- Layout: `[M1][F1][M2][F2]...[MK][FK][tail]`. Mj is member j's observed events, moved later on
  the clock (`transforms.shift_clock`), ids kept, sessions prefixed `mNN-`. Fj and the tail are
  donor events from `background_donors` (seed + 1,000,003), sharing no name with any member,
  ids `{group_id}:background:NNNN`. The tail holds at least `ratio_budget` tokens.
- H holds at least `ratio x ratio_budget` tokens: 20 x 2,400 = 48,000 by default, about 1,530
  events. That is 160 times a 300-token budget. A world is about 650 KB of JSON, so efficiency
  worlds are generated, never committed.
- Checkpoints move to after H and keep their distance from the member's last event. A probe
  that asks about the present moves with them; a time-travel probe keeps its time.
- Members: 3 x K generated worlds per group. A candidate that shares an entity with the group,
  or whose entity words meet the group's nicknames, is skipped. Nicknames and handles avoid every
  word the group already uses (`avoid=` on `add_subject_alias` and `add_disjoint_references`;
  empty by default, so default generation is unchanged). Alias groups fit up to 24 members (one
  nickname first word each). Disjoint groups fit 8 decision-lineage members (three nicknames
  each) and 11 bitemporal members; ask for more and generation stops with a clear error.
- A transcript window keeps scanning back for messages that fit its leftover tokens, so a short
  member event far back can slip in. Later checkpoints also replay the earlier questions and
  answers, which change the leftover. The composer adds tail filler one event at a time (at
  most 200) until no window at budget/8, /4, /2 and /1 holds a member's event, at any
  checkpoint, with answers of 0 to 1,024 tokens after each earlier question.
- The recipe label gains `eff<ratio>k<K>`, e.g. `v2+background+alias+eff20k12`. In the overlap
  validator, other members' events count as background.

`check-efficiency` checks every world: H holds `ratio x ratio_budget` tokens, and `ratio x B` at
each checked budget B, and matches its hash; no window at a swept budget holds the member's
events at any checkpoint (same answer lengths as the composer); the whole transcript states
every scored field; gold ceiling, leakage and generator validity pass; members share no name;
disjoint references pass the overlap validator. Two things are warnings, not failures: a
leftover no checked answer length produces that would still reach a member event, and a
template share above 0.40 (a group of a few worlds can hold one template by chance). The proxy
reads at the k `run-budget-sweep` uses (`--k-policy`, `--retrieval-k`). Gold fields that a window states are reported,
not failed: filler from the same templates states the same values about other subjects
("minimize user impact" is every decision world's constraint).

Proxy on the default set (3 groups x 12 per family, alias references, seed 20261112, k = 8 at
300 tokens and growing with the budget: 16, 32, 64). Search given transcript, pooled over the
three groups; transcript containment 1.00 in every cell:

| Family | 300 | 600 | 1,200 | 2,400 |
|---|---:|---:|---:|---:|
| decision lineage | 0.24 | 0.37 | 0.34 | 0.42 |
| bitemporal | 0.70 | 0.73 | 0.78 | 0.78 |

Every check passed on all 72 worlds (history 48,169 to 48,297 tokens; at least 6,028 tokens
between a member's last event and its questions), with no warning; rerun 2026-11-17 with the
checkpoint-aware window check. Decision lineage, pooled, stays under the 0.40 screen line up to
1,200 tokens. The group is the unit the sweep clusters on, and per group it is not: one of
three groups (g02) is above 0.40 at 600 and 1,200 tokens (0.44, 0.42), and g01 and g02 are
above it at 2,400 (0.42, 0.44). Per group, decision lineage runs from 0.17 to 0.32 at 300
tokens and from 0.22 to 0.44 at 600 to 2,400. Bitemporal is above it at every budget, as the prototype predicted: the
recency window alone states every field of 27 of 108 bitemporal checkpoints at 2,400 tokens,
from other subjects with the same values. The check took 94 seconds on a laptop. Refused:
identifier references (keyword search scores 1.00 at every budget), `recursive_investigation`
(interleaved checkpoints and a fixed 100-token reuse budget), lexical traps and session turns.
Not measured with a model.

## Recommended next measured run

1. `dense-content` on the three nickname decision-lineage worlds, the only stratum keyword
   search leaves room in. Without it no committed stratum is measured.
2. The nine bank worlds under `--subject-references disjoint`, four arms (stateless,
   `bm25-content`, `dense-content`, transcript-full) with `--operating-mode natural` on one
   model, then `cogmembench headroom`. Leave out `--lexical-traps` until the repair checkpoint
   stops rising.
3. If the transcript ceiling holds, the same with `--session-turns 5`.

All need model spend and an owner go-ahead. With 3 worlds per stratum the bounds are wide: a
control whose worlds score 0.30, 0.30 and 0.60 (mean 0.40) fails at an upper bound of 0.50. More worlds per
stratum narrow them.
