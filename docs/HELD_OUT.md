# Open and held-out worlds

Generation is public and deterministic. Anyone can regenerate a world from its seed and recipe.
So the split is made on generator seeds, not on worlds: open seeds are public, and held-out seeds
are drawn at random (62 bits) and kept private until reveal.

## Make a split

```
cogmembench split-worlds --name natural-20261120 \
  --recipe="--generator-version cognitive-v2 --scale development --history-pressure tiered" \
  --seed 20261112 --draw 3 --held-out-fraction 0.5 [--tier easy]
```

- `--recipe` is passed to `generate` as is; it must not contain `--seed` or `--output`. Each
  world is byte-identical to `generate <recipe> --seed S`.
- Every `--seed` is public and goes to the open side. Only drawn seeds can be held out, so
  `--draw` must be 1 or more.
- The held-out fraction applies to the drawn seeds. They are ranked by
  `sha256("split-v1\0<name>\0<seed>")`, and the first `ceil(fraction * drawn)` are held out
  (at least one). The result does not depend on input order. With no `--seed`, at least one
  drawn seed stays open. In the example, 2 of the 3 drawn seeds are held out; seed 20261112
  and the third drawn seed are open.
- Refused when `cogmembench/` or `configs/` has uncommitted changes, unless `--allow-dirty`
  (the commitment then records `dirty: true`). Refused if any output already exists.

Outputs:

| What | Where | Committed |
|---|---|---|
| Open worlds, one file per world | `scenarios/open/<name>/<scenario_id>.jsonl` | yes |
| Commitment | `scenarios/held-out/<name>.commitment.json` | yes |
| Held-out worlds | `<artifacts root>/held-out/<name>/<scenario_id>.jsonl` | no |
| Private manifest: seeds, sides, nonce | `<artifacts root>/held-out/<name>/split.private.json` | no |

The artifacts root is `$COGMEMBENCH_ARTIFACTS_DIR`, else `~/.local/share/cogmembench`, or
`--artifacts-dir`. A root in a scratchpad or the temp directory is refused.

The commitment holds, for each held-out world, its sha256 (of the exact JSONL line), public hash,
family, difficulty tier, and the headroom gate's stratum and recipe label (from
`scenarios/transforms.py`). It also holds the recipe, the generator commit, the open seeds, the
held-out seed count and `sha256({"nonce", "seeds"})`. It holds no held-out seed, no scenario id
(ids embed the seed) and no event text.

## Verify

```
cogmembench verify-held-out --commitment scenarios/held-out/NAME.commitment.json \
  --worlds DIR_OR_FILE [--private split.private.json [--regenerate]]
```

Exit 0 only when every committed world is present and no other world is. `--private` adds the
seed check. `--regenerate` regenerates the held-out worlds from the seeds at the current tree and
compares them; it warns when the current commit differs from the recorded one.

`tests/test_held_out_split.py` fails if a file under `scenarios/` or `results/` reveals a
committed held-out world: a JSONL world or raw result row for one (raw rows carry the seed), or
any other text file (`.json`, `.md`, `.log` and so on) that names a held-out world or public
hash. That test sees only the commitment. Scenario ids embed the seed, so before committing
results from a held-out run, also run

```
cogmembench verify-held-out --commitment ... --worlds PRIVATE_DIR \
  --private PRIVATE_DIR/split.private.json --scan-repo .
```

It fails if any text file names a held-out seed or scenario id. A held-out run may commit only
aggregates that name no held-out world: the leaderboard row and its world-set hash.

## Reveal

A set is revealed by committing its private manifest, byte for byte, as
`scenarios/held-out/<name>.reveal.json` beside its commitment. From then on its seeds, scenario
ids, worlds and result rows may appear anywhere:

- the repository test checks only the sets without a reveal file
  (`unrevealed_commitments`), and the scan never reads a reveal file;
- a reveal file that does not reproduce its commitment's seed hash, or that has no commitment
  beside it, fails the test, so a wrong file cannot switch the guard off;
- `verify-held-out --scan-repo` reports `"revealed"` for such a set instead of scanning.

Anyone can then check the set:

```
cogmembench verify-held-out --commitment scenarios/held-out/<name>.commitment.json \
  --worlds DIR --private scenarios/held-out/<name>.reveal.json --regenerate
```

With `--regenerate` the worlds are made again from the published seeds, so `DIR` can be any
directory the regenerated worlds are compared with, such as the run's own world files. A reveal
is permanent: a revealed set is open, and a later confirmatory test needs a new draw.

## The efficiency tier

The published system comparison runs on the efficiency tier: history groups of K worlds that
share one long history (`generate-efficiency`, `docs/RUNNING.md`). `--generator
generate-efficiency` passes the recipe to that command instead of `generate`:

```
cogmembench split-worlds --name efficiency-dl-<date> --generator generate-efficiency \
  --recipe="--family decision_lineage --groups 1" \
  --seed 20261112 --draw 4 --held-out-fraction 0.5 [--tier medium --tier hard]
```

- One seed makes `--groups` whole history groups, so splitting on the seed never puts members
  of one group on both sides. `--groups 1` makes the seed and the group the same unit.
- Efficiency worlds are about 650 KB each and are never committed, open ones included. Open
  worlds go to `<artifacts root>/open/<name>/` by default; an `--open-dir` inside the
  repository is refused. The commitment's open seeds and recipe make them again.
- Each committed held-out world also carries `history_group`: sha256 over the world hashes of
  its group's members (after any tier filter). It is the same for every member of a group and
  names no seed; the group id (`efficiency-<family>-<seed>-gNN`) is never committed.
  `verify-held-out` recomputes it from the given worlds and reports `history_groups_ok`.
- The commitment and the private manifest record `generator_command`. A commitment without
  it was made with `generate`.
- `--tier` keeps only members of the named tiers, but the history is unchanged: dropped
  members' events are still in the shared history, as in an unfiltered run.

## Sets drawn

| Name | Drawn | Generator | Held out | Open seeds | Commitment |
|---|---|---|---|---|---|
| `efficiency-dl-20261207` | 2026-12-07 at `cbc27a1` | `generate-efficiency --family decision_lineage --groups 1` | 2 history groups, 24 worlds (easy, medium and hard; no tier filter) | 20261112 and two drawn seeds | `scenarios/held-out/efficiency-dl-20261207.commitment.json` |
| `efficiency-dl-20261207b` | 2026-12-07 at `9212a80` | `generate-efficiency --family decision_lineage --groups 1` | 2 history groups, 24 worlds (all tiers) | one drawn seed | `scenarios/held-out/efficiency-dl-20261207b.commitment.json` |

Both drawn before any result on their worlds; `efficiency-dl-20261207b` adds two groups so the
confirmatory test (`results/aggregated/efficiency-held-out-confirmatory-20261207-protocol.md`)
has four. `verify-held-out --private … --regenerate --scan-repo .` passed on the day: every held-out world regenerated from the private seeds, the seed hash and
history-group keys matched, and no file names a held-out world.

**Both sets were revealed on 2026-12-09**, after the confirmatory result merged
([report](../results/aggregated/efficiency-held-out-confirmatory-20261207.md), PR #18). Their
manifests are `scenarios/held-out/efficiency-dl-20261207.reveal.json` (sha256
`e63b69993f9f5f4471628156fe985ae187e67f1d29d6152a96b1af4ec07210c1`) and
`scenarios/held-out/efficiency-dl-20261207b.reveal.json` (sha256
`affe538b9b67cfd69e4a768c556f077b06d189d61c2f5aed7de7c78436d4c86f`), the bytes the owner kept
since the draw. `verify-held-out --regenerate` against them passed on the day for all 48 worlds
(seed hash, set hash and history groups; every world regenerated byte for byte at `5024a99`).
Both sets are now open.
