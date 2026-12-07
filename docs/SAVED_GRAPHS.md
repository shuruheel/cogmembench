# Saved graphs

A `mindgraph-natural` run clears the graph before each world. Without a saved copy, a world's
graph is gone once the next world starts, and a retrieval change can only be measured by paying
for extraction again. A saved graph keeps the database with a manifest, so it can be read again.

## Where graphs are kept

The artifacts root is `$COGMEMBENCH_ARTIFACTS_DIR`, else `~/.local/share/cogmembench`. Pass
`--artifacts-dir` to override it. The root must be durable: a path inside a `scratchpad`
directory or under the system temporary directory (`/tmp`, `/var/tmp`, `$TMPDIR`) is refused.
Graphs kept in a cleared scratch directory have been lost before. If you point the root at
`<project>/artifacts`, git ignores it (`/artifacts/` in `.gitignore`), but a worktree's copy is
deleted with the worktree.

```
<root>/graphs/<world_id>/<artifact_id>/db/              the server's MINDGRAPH_DB_PATH
<root>/graphs/<world_id>/<artifact_id>/manifest.json    written last
<root>/graphs/<world_id>/<artifact_id>.partial/         an unfinished save; never listed or read
<root>/replay-work/<uuid>/                              replay working copies; removed on exit
<root>/graphs/<group_id>/<sweep>--<system>--prefix/     a budget sweep's shared history
<root>/.sweep-work/<sweep>/                             its servers' logs and member copies
```

Code never deletes an artifact. There is no remove command; delete with `rm -r`. Code removes
only its own failed partial copy, replay working copies and a shared-ingestion sweep's member
copies. A shared-history snapshot's world is the group: its manifest records the prefix hash
and every member's public hash (RUNNING.md, "Budget sweep: shared ingestion").

## The manifest

`manifest.json` (`schema: cogmembench-saved-graph-v1`) records:

- `world`: the world id (`scenario_id`) and its public hash;
- `run`: run id, trial id, condition, model, scoring version and the trial's answer accuracy;
- `executor` and `adapter`: the settings the trial read with;
- `server`: the server build sha, the binary sha256 when given, the server settings
  (`MINDGRAPH_*` keys only, never a key, token, secret, password or URL) and `/stats` at save
  time;
- `database`: the sha256 of the whole database, its size in bytes, its file count and the
  sha256 of each file;
- `capture`: how the copy was taken, and `created_at`.

The database hash is `tree-sha256-v1`: sha256 over the lines
`"<relative path>\0<sha256 of the file>\n"` for every file, sorted by path. Symlinks are refused.

## Save graphs during a run

```bash
cogmembench run-cognitive-v2 --adapter mindgraph-natural --operating-mode natural \
  --scenarios scenarios/diagnostic/natural-bank-20261112/scenarios.jsonl \
  --save-graphs --mindgraph-db-path "$MINDGRAPH_DB_PATH" \
  --server-build-sha "$MINDGRAPH_SERVER_SOURCE_SHA" \
  --server-binary-sha256 "$MINDGRAPH_SERVER_BINARY_SHA256"
```

- Only `mindgraph-natural` without `--ablation` is accepted.
- The graph is saved after each world's `automatic-passive` trial, before the next world clears
  it. The adapter has already waited for every extraction job; the hook also checks `GET /jobs`.
- The copy is kept only if no database file changed between the hashes taken before and after
  copying (up to three attempts; a file removed mid-copy counts as a change). Such a copy is
  crash-consistent: RocksDB replays its log on open. The manifest says `idle-copy-verified`
  only when `GET /jobs` also showed no running job; if a job was still running after the 60 s
  wait, or `/jobs` was unavailable, it says `unknown`.
- `server.env` holds the `MINDGRAPH_*` settings of the benchmark process (`env_source` says
  so), not settings read from the server.
- A copy that would leave less than `--min-free-gb` (default 1) free is refused.
- A failed save never invalidates the trial. The row gets `saved_graph: {"error": ...}` and
  the run manifest lists it under `saved_graphs.failed`.
- Without `--save-graphs`, rows and the run manifest are unchanged.

## Import, list and verify

```bash
# A database from a server that has exited (moves it; --copy keeps the source)
cogmembench saved-graphs import --db /path/to/db --scenarios suite.jsonl \
  --world <world_id> --run-manifest results/raw/<run_id>.manifest.json --server-binary target/release/mindgraph-server
cogmembench saved-graphs list
cogmembench saved-graphs verify --all
# Also start a server on a copy and compare node and edge counts with the manifest
cogmembench saved-graphs verify <artifact_id> --open --server-binary target/release/mindgraph-server
```

`verify` exits 1 and names each changed, added or missing file when a hash differs.

## Replay a saved graph

`replay-graph` scores the tested agent again on a saved graph. Nothing is ingested and
`/clear` is never called; the transport refuses both. It generalizes `scripts/rd1-replay.py`,
which stays as the script the 2026-11-15 record cites. Trials are scored under the scoring
version the graph's run used (the manifest's `run.scoring_version`; natural-v1 when the
manifest records none; the default, natural-v3, for a bare database), so replay arms are comparable with that run's rows. `--scoring-version` overrides
it; the output records both `scoring_version` and `captured_scoring_version`.

```bash
cogmembench replay-graph --artifact <artifact_id> --scenarios suite.jsonl \
  --server-binary target/release/mindgraph-server --arms-preset rd1 --trials 3 \
  --output results/replays/<name>.json
```

- With `--server-binary`, the artifact is verified, copied to `replay-work/` (an APFS clone on
  macOS, which uses no extra disk), and a server is started on the copy. After the replay the
  artifact is verified again (`unchanged_after`) and the copy is removed unless
  `--keep-work-dir`.
- With `--base-url`, you started the server on your own copy. It must be a loopback address
  (other hosts are refused). Nothing ties that server to the artifact, so the output records
  `served_graph_verified: false`.
- `--db` replays a bare database saved before this command existed, with the RD1 settings.
- The scenario must match the manifest's world id and public hash.
- Arms: `--arms-preset as-run` (default) or `rd1` (chunk limit omitted, 0 and 5), or one or
  more `--arm NAME='{"chunk_limit": 10}'`. `--settings` overrides the saved settings for all
  arms.
- An arm may also say how the tested agent reads, in the same object:
  `--arm agent='{"condition": "automatic-active"}'` replays with the read-agent cell
  (COGNITIVE_V2_PROTOCOL.md, "Diagnostic cell"); `"read_budget_multiplier": 3` scales the
  read budget of a passive or active arm; `"read_tools": ["memory_search"]` limits the tools.
  Each trial records its `condition` and, for a read-agent arm, each checkpoint's moves and
  model calls. A real model is needed for a read-agent arm to mean anything; the
  deterministic one makes one search with the question and answers.
- A working-set arm: `--arm set='{"working_set": true}' --server-env MINDGRAPH_WORKING_SET=on`.
  Each read is sent with `effort: "minimal"` and the token the previous read of the world
  returned: the session's earlier hits rank the candidates of its later reads, and the
  first read of a world is the ordinary read (the server refuses the read when the flag
  is off). Every item of such a read records the server's counts for it
  (`metadata.working_set`: turn, entered, kept, left, the walk's report), and every
  MindGraph read records the time its server requests took (`metadata.read_ms`).

Cost: the default model is `deterministic-v1`, which makes no agent call. A real model needs
`--max-agent-usd`. The replay server starts with every `*_KEY`, `*_TOKEN`, `*_SECRET` and
`*_PASSWORD` variable removed from its environment. A key reaches it only through `--server-env KEY=VALUE`, and the
command then warns that server-side embedding calls are billed: the server embeds each query,
and the RD1 replay made 876 embedding calls.

The saved graph also holds what the live run wrote after each checkpoint, including the live
agent's own answers. Replay reads use each checkpoint's `as_of`, as in every bank replay.
