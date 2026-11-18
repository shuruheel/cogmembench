# Leaderboard rows

A leaderboard row (`cogmembench-leaderboard-row-v1`) is ranked only when it has every field below.
A row that lacks one is rejected, and every reason is listed.

| Field | Rule |
|---|---|
| `system` | name, adapter, version, and `settings_sha256` of the adapter settings |
| `scoring_version` | a known version (today `natural-v1`) |
| `read_budget_tokens` | int > 0; rows of different budgets are never ranked together |
| `split` | `open`, `held-out` or `diagnostic`; held-out cites a commitment's sha256 |
| `worlds` | count, families, and `world_set_sha256` of the public hashes |
| `extractions_per_world`, `agent_trials` | ints ≥ 1, the minimum over worlds |
| `scores.judged` | complete, mean in [0, 1], judge model and prompt version |
| `scores.deterministic` | mean in [0, 1], and the mean per family |
| `controls` | `stateless`, `bm25-content`, `transcript-full`, each on the same world set, with as many trials as worlds |
| `headroom` | open and held-out rows: the headroom gate on the row's worlds, every stratum passed with at least 3 worlds; proxies refused |
| `reader_qualification` | record id, `passed: true`, sha256 of the record file |
| `cost` | per world, status `known` or `lower_bound` (`unknown` is rejected), source |
| `capture_latency` | p50 and p90 seconds (p90 ≥ p50), method, measured and censored counts; or `synchronous: true` |
| `evidence` | run ids and the path of the results record |

Means are over worlds: each world's trials are averaged first. A judged score is complete only
when every trial has a judged value. Otherwise the row shows the range, from "unjudged trials
keep their deterministic score" to "unjudged trials score 1".

```
cogmembench leaderboard-row --system-adapter mindgraph-natural --system-name MindGraph \
  --system-version <sha> --system-settings settings.json --rows run.jsonl controls.jsonl \
  --scenarios worlds/ --verdicts results/judged/verdicts.jsonl --split open \
  --headroom-report headroom.json --read-budget 1200 --reader-qualification-record rq.json \
  --cost-total-per-world 0.40 --cost-source "llm-usage.jsonl" \
  --capture-p50 2.1 --capture-p90 6.0 --capture-method "..." --capture-measured 120 \
  --evidence-record results/aggregated/<record>.md --output rows/<name>.json

cogmembench leaderboard --rows rows/ --commitments scenarios/held-out --output board
```

`leaderboard-row` writes the row even when it is invalid, prints the reasons and exits 1.
`--verdicts` reads recorded judge verdicts only and never calls a model. `leaderboard` writes
`board.json` and `board.md`, one table per split, scoring version and budget, sorted by judged
mean. Diagnostic rows sit under a line saying they are not a ranking.

The 2026-11-12 bank cannot produce an accepted row: it has one extraction and one agent trial per
world, no reader qualification record, no capture timing and no headroom gate. No leaderboard is
committed.
