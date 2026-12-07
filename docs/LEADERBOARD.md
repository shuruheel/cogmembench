# Leaderboard rows

A leaderboard row (`cogmembench-leaderboard-row-v1`) is ranked only when it has every field below.
A row that lacks one is rejected, and every reason is listed.

| Field | Rule |
|---|---|
| `system` | name, adapter, version, and `settings_sha256` of the adapter settings |
| `scoring_version` | a known version (`natural-v1`, `natural-v2` or `natural-v3`): `--scoring-version` (default `natural-v3`) when `--scenarios` rescores the trials, else the one version every trial was evaluated under; mixed or missing versions are rejected |
| `read_budget_tokens` | int > 0; rows of different budgets are never ranked together |
| `agent_model`, `conditions` | one agent model across the system trials; per arm, the agent models, applied ablations and the read budgets the trials recorded. Every control uses the same model, no arm has an applied ablation, and every recorded budget equals `read_budget_tokens` (the world-set `reuse` budgets are not compared) |
| `invalid_trials` | 0 for the system and each control; invalid trials are counted, never dropped |
| `split` | `open`, `held-out` or `diagnostic`; held-out cites a commitment's sha256 |
| `worlds` | count, families, and `world_set_sha256` of the public hashes |
| `extractions_per_world`, `agent_trials` | ints ≥ 1, the minimum over worlds |
| `scores.judged` | complete, mean in [0, 1], judge model and prompt version: those of `--verdicts`, else the judge recorded in the rows, else `--judge-model` with `--judge-prompt-version`; never a default |
| `scores.deterministic` | mean in [0, 1], and the mean per family |
| `controls` | the standard controls of `run-controls-v2` (`stateless`, `bm25-content`, `dense-content`, `transcript-full`), each on the same world set, with as many trials as worlds |
| `headroom` | open and held-out rows only (a diagnostic row needs none): the headroom gate on the row's worlds, every stratum passed (control: the better of keyword and dense search; one-sided 95% bootstrap bounds; at least 2 worlds, the bootstrap's floor); proxies refused. `--headroom-report` takes a `cogmembench headroom` report and, with `--scenarios`, checks it on the system's worlds through the release check. The release check alone passes a stratum on other worlds of it; a row needs more: each stratum must have been measured on the row's own worlds (`evidence: "these worlds"`), the 2-world floor counts measured worlds, and `world_set_sha256` is the hash of the row's worlds the gate measured. A hand-written headroom field is refused |
| `reader_qualification` | record id, `passed: true`, sha256 of the record file |
| `cost` | per world, status `known` or `lower_bound` (`unknown` is rejected), source |
| `capture_latency` | p50 and p90 seconds (p90 ≥ p50), method, measured and censored counts; or `synchronous: true` |
| `evidence` | run ids and the path of the results record |

Raw rows are matched to worlds by id and public hash; a known id with another hash is refused.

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
`board.json` and `board.md`, one table per split, scoring version, budget, world set (`worlds.world_set_sha256`; for held-out, the commitment's set) and judge (model and prompt version), sorted by judged
mean. Diagnostic rows sit under a line saying they are not a ranking.

The 2026-11-12 bank cannot produce an accepted row: it has no reader qualification record, no
capture timing and no headroom gate. One extraction and one agent trial per world are accepted;
the board then prints that one extraction per world cannot separate server changes from
extraction variance. No leaderboard is committed.

`leaderboard-row` does not yet check the operating mode or the scaffold: trial rows do not record
them, only the run manifests do.
