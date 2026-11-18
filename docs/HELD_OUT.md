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

No held-out set has been made yet. Where the private manifest is kept long term is an owner
decision.
