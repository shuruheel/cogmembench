# CogMemBench

Does an agent's memory system help it answer questions about what happened over many sessions,
compared with searching what was said? CogMemBench measures that on generated worlds whose
answers are known.

[![Python 3.10+](https://img.shields.io/badge/python-3.10%2B-blue.svg)](https://www.python.org/downloads/)
[![Code: Apache-2.0](https://img.shields.io/badge/code-Apache--2.0-green.svg)](LICENSE)
[![Data: CC BY 4.0](https://img.shields.io/badge/data-CC%20BY%204.0-green.svg)](DATA_LICENSE.md)

## How it works

- **Worlds.** Three generated families. Bitemporal belief revision: what was true at a time, and
  what was known then. Recursive investigation: a conclusion drawn across sessions, reused, then
  repaired after a premise changes. Decision lineage: what a decision rested on when it was made.
  With `--history-pressure tiered`, a world is 45 to 66 short sessions, with confusable
  background from sibling worlds.
- **Natural mode.** The memory system receives the session transcripts, as a deployed agent
  would give them, and is read through its own read path (`--operating-mode natural`). Nothing
  benchmark-specific is written into it.
- **Scoring.** `natural-v3` is the default from 2026-12-07 (owner ruling;
  [scoring](docs/SCORING.md)). It is the frozen `natural-v1` plus recovery of a JSON object
  inside Markdown fences or prose (`natural-v2`, the default from 2026-11-18) plus a judged
  decision-lineage `decision` compared with the remediation alone. All 301 committed answers
  score the same deterministically under all three. Under natural-v3 five committed MindGraph
  trials wait for a new `decision` verdict ([scoring](docs/SCORING.md), "natural-v3").
  `natural-v1` and `natural-v2` stay selectable with `--scoring-version`. Every report refuses rows scored under two
  versions. Each
  answer gets a deterministic score and a judged score. The judge (`openai/gpt-5.5`, prompt `v1`) agreed with
  20 of 20 hand-labelled pairs before use.
- **Controls on the same worlds.** No memory (floor), the full transcript (ceiling), and keyword
  search over the session text (`bm25-content`: Okapi BM25, eight best matches shown as plain
  text). A memory system has to beat keyword search to show it does more than find sentences.
- **Headroom gate.** A world set tests memory only if, in every stratum (family, difficulty tier
  and world recipe), the full transcript answers it and search over the session text does not.
  The control is the better of keyword search (`bm25-content`) and dense search
  (`dense-content`), both run on every world of the stratum. A stratum passes when the one-sided
  95% world-bootstrap lower bound of the full transcript's mean is at least 0.85 and the upper
  bound of the control's mean is at most 0.40 (owner rulings 2026-11-18;
  `cogmembench/validation/headroom_gate.py`, [headroom](docs/HEADROOM.md)).

## Confirmatory result on held-out worlds (2026-12-09)

The 2026-12-07 comparison below was exploratory: its three history groups were seen during
development. A registered test on four history groups nobody had seen, drawn from secret seeds
and committed before the run, **confirmed it**
([report](results/aggregated/efficiency-held-out-confirmatory-20261207.md),
[protocol](results/aggregated/efficiency-held-out-confirmatory-20261207-protocol.md)):

- **At 1,200 tokens on medium and hard decision-lineage audits, MindGraph leads Supermemory by
  +0.31** (0.53 against 0.22; 95% interval +0.11 to +0.52; group-level t-test, df 3,
  p = 0.016). It leads in all four groups and wins 24 of 32 worlds, losing 2.
- **The same limits hold.** At 300 tokens MindGraph trails (0.11 against 0.16), the whole
  transcript beats both (0.98), and MindGraph's ingestion cost about $16.6 and three hours per
  history.

## Exploratory comparison (2026-12-07)

MindGraph against Supermemory on the decision-lineage efficiency tier: three history groups, 36
worlds, read budgets of 300 to 2,400 tokens
([report](results/aggregated/efficiency-supermemory-20261207.md), with every trial row):

- **MindGraph loses at 300 tokens.** It scores 0.09, against Supermemory's 0.18 and keyword
  search's 0.19.
- **MindGraph leads from 600 tokens up.** It scores 0.66 against 0.24 at 1,200 tokens, ahead in
  all three groups.
- **Pasting the whole 48,000-token transcript beats both on accuracy** (0.94–0.96). Per
  question, MindGraph's read is cheaper, but it has its ingestion to pay back. That takes about
  90 to 500 reads per history at full reader prices, and thousands when the provider caches the
  repeated transcript, as it did in this run.
- **MindGraph's ingestion costs far more.** About $16 and three hours per history, against at
  least $0.26 and about 20 minutes for Supermemory.

Follow-up, exploratory (one group): with histories four times longer (192,239 tokens), the whole
transcript fell to 0.77–0.81. MindGraph reached 0.68 with about 3,500 tokens and led
Supermemory (0.14–0.19) from 600 tokens up. It still loses at 300 tokens, and its ingestion took
12 hours and $56 ([report](results/aggregated/efficiency-long-history-20261207.md)).

## Where it stands (2026-11-17)

Nine committed worlds (`scenarios/diagnostic/natural-bank-20261112`, three per family), one live
trial per world, deterministic `natural-v1`, 1,200-token read budget, tested agent
`openai/gpt-5.4-mini`:

| Arm | Bitemporal | Recursive | Decision lineage | All |
|---|---:|---:|---:|---:|
| No memory | 0.14 | 0.00 | 0.00 | 0.05 |
| Transcript cut to the read budget | 0.22 | 0.00 | 0.00 | 0.07 |
| Supermemory, profile plus search (2026-11-12) | 0.83 | 0.67 | 0.67 | 0.72 |
| Keyword search over session text | 0.94 | 0.68 | 0.73 | 0.79 |
| MindGraph, fourth run (2026-11-13) | 0.97 | 0.50 | 0.93 | 0.80 |
| MindGraph, source text by default (2026-11-15) | 1.00 | 0.51 | 0.87 | 0.79 |
| Full transcript | 1.00 | 0.84 | 1.00 | 0.95 |

What this does and does not show:

- These worlds fail the headroom gate (full transcript 0.95, keyword search 0.79). Every question
  names the identifier it is about, so they measure finding the right sentences, not memory.
- One trial per world: gaps under about 0.15 mean nothing. Each MindGraph run extracts the worlds
  again, so a change between runs mixes server changes with extraction variance (one bitemporal
  world scored 0.92, then 0.67 on the next run). The 2026-11-15 graphs scored 0.79 on live single
  trials and 0.716 when replayed with three agent trials per world.
- "Transcript cut to the read budget" keeps the most recent text. It is not a fair control; keyword
  search over the same text is.
- Asking under a nickname leaves decision lineage room under keyword search (0.27, upper bound
  0.33; full transcript 1.00). It passed the old keyword-only gate. Dense search has not run on
  those worlds, so under the current gate the stratum is not measured. On those three worlds MindGraph and Supermemory both score 0.33: neither
  follows the nickname to the incident's other sessions. Bitemporal still fails on the control
  (0.47 against 0.40 allowed). Recursive fails on both sides (full transcript 0.58).
- The 2026-11-14 held-out subject-resolution run supports no conclusion: its full-context reader
  scored zero with the required evidence in its context
  ([record](results/aggregated/subject-resolution-heldout-20261114.md)).
- MindGraph's authors build and maintain this benchmark and use it to improve MindGraph.

The full record, with predictions registered before each run and the cost of each:
[natural-bank-20261112.md](results/aggregated/natural-bank-20261112.md). Known threats:
[limitations](docs/LIMITATIONS.md).

## Features

In this repository:

- **Headroom gate.** A per-stratum report of whether the full transcript answers a world set and
  the better of keyword and dense search does not, and world recipes that keyword search cannot
  answer (`headroom`, `headroom-proxy`; the proxy screens keyword search only). Publication and challenge releases require a passing report
  ([headroom](docs/HEADROOM.md)).
- **Reader qualification.** Checks that the full-context reader answers from a full transcript
  before a natural run counts (`qualify-reader`, `check-transcript-oracle`;
  [reader qualification](docs/READER_QUALIFICATION.md)). A second reader profile,
  `strong-reader`, is in `configs/models-readers.yaml`.
- **Repetitions.** Repeats extraction per world under a cost guard, and compares two arms world
  by world (`run-campaign`, `analyze-paired-worlds`; [repetitions](docs/REPETITIONS.md)).
- **Judged score first.** Reports list the judged score first with the deterministic one beside
  it; a judged number with a missing verdict is shown as a range (`judge-cognitive-v2`,
  `validate-judge`).
- **Standard controls and comparison.** A dense-search control beside keyword search, results
  per read budget, capture latency and cost, and natural-mode adapters for more vendors
  (`run-controls-v2`, `compare-v2`). With `--worlds`, `compare-v2` also shows results per
  stratum, the headroom gate on its own controls, and each system minus the best control with a
  world-level interval.
- **Saved graphs.** A `mindgraph-natural` world's database can be kept with a manifest and read
  again without paying for extraction (`saved-graphs`, `replay-graph`;
  [saved graphs](docs/SAVED_GRAPHS.md)).
- **Open and held-out worlds.** The split is made on generator seeds. Public seeds stay open;
  held-out worlds come from drawn secret seeds and are committed only as hashes (`split-worlds`,
  `verify-held-out`; [held-out](docs/HELD_OUT.md)).
- **Leaderboard rows.** A row is ranked only with deterministic and judged scores, the controls
  on the same worlds with the same agent model and read budget, no invalid trials, repetitions,
  a reader-qualification record, cost and capture latency; open and held-out rows also need a
  passed headroom check (`leaderboard-row`, `leaderboard`; [leaderboard](docs/LEADERBOARD.md)).

## Run it locally, without credentials

Requires Python 3.10 or newer. Run from the repository root. The four `cogmembench` commands
take a few seconds.

```bash
python -m venv .venv && . .venv/bin/activate && pip install -e ".[dev]"

cogmembench generate --generator-version cognitive-v2 --scale smoke --seed 42 \
  --history-pressure tiered --output artifacts/local/smoke-42.jsonl
cogmembench validate-cognitive-v2 --scenarios artifacts/local/smoke-42.jsonl
cogmembench run-cognitive-v2 --scenarios artifacts/local/smoke-42.jsonl \
  --model deterministic-v1 --adapter bm25-content --operating-mode natural \
  --conditions stateless,transcript-full,automatic-passive \
  --run-id local-controls --results-root artifacts/local/results
cogmembench report-cognitive-v2 --run-id local-controls --results-root artifacts/local/results
```

`artifacts/` is ignored by git. The deterministic provider checks the plumbing: generation,
isolation, scoring and reports. Its scores are not evidence about any model or memory system.
Running MindGraph or Supermemory in natural mode needs their server or key and pays for
extraction (MindGraph: about $5 for the nine worlds above); see the
[running guide](docs/RUNNING.md).

## Adapters

| Adapter | What it is | Live runs |
| --- | --- | --- |
| `bm25-content` | Keyword-search control: Okapi BM25 over the text of each observed event | Nine bank worlds, 2026-11-12 |
| `mindgraph-natural` | MindGraph ingestion, extraction and `/retrieve/context`; automatic capture only | Bank runs 2026-11-12 to 2026-11-15 |
| `supermemory-natural` | Supermemory document ingestion, profile and search; automatic capture only | Nine bank worlds, once, 2026-11-12 |
| `dense-content` | Dense-search control: `text-embedding-3-small` over the same event text as `bm25-content` | None yet |
| `mem0-natural` | Mem0 Platform: session conversations added, read through its search; automatic capture only | None yet |
| `zep-natural` | Zep Cloud: session thread messages, read through its context block; automatic capture only | None yet |

The other adapters (`reference`, `flat`, `summary`, `vector`, `hybrid`, `mindgraph-v2`,
`mindgraph-native-v2`, `mem0-oss`, `zep-cloud`, `cognee`) belong to the record-store track: they
store the benchmark's canonical records rather than session transcripts. Live Mem0, Zep and Cognee
evidence does not exist on either track yet. Their table is in the [appendix](docs/appendix/README.md).
To add a system, see the [external adapter kit](docs/EXTERNAL_ADAPTER_KIT.md).

## Documents

| Document | What it covers |
| --- | --- |
| [SCORING](docs/SCORING.md) | How an answer becomes a score; `natural-v3` (default), `natural-v2` and the `natural-v1` freeze |
| [RUNNING](docs/RUNNING.md) | Commands, servers, keys and artifacts |
| [LIMITATIONS](docs/LIMITATIONS.md) | Known threats to every result above |
| [FAIRNESS](docs/FAIRNESS.md) | Isolation, reset, leakage and invalid-trial rules |
| [BACKLOG](docs/BACKLOG.md) | Ordered next work and its exit evidence |
| [ITERATION_LOG](docs/ITERATION_LOG.md) | Append-only log of output-informed changes |
| [SAVED_GRAPHS](docs/SAVED_GRAPHS.md) | Keeping and replaying MindGraph world databases |
| [HELD_OUT](docs/HELD_OUT.md) | Open and held-out seeds, commitments and reveal |
| [LEADERBOARD](docs/LEADERBOARD.md) | Row schema and the rules a row must pass |
| [Evidence record](results/aggregated/natural-bank-20261112.md) | Every natural-mode bank run, with predictions and cost |
| [Appendix](docs/appendix/README.md) | Earlier designs, the record-store track and the tranche documents |

## Governance and licensing

CogMemBench is created and maintained by MindGraph's authors and is used as a longitudinal
instrument for improving MindGraph. That is a real conflict of interest, not a claim of
independence. All systems receive byte-identical public streams, and MindGraph uses the same
adapter contract as every other system.

**Developed in the open.** From 2026-12-07 every change to CogMemBench is made in this
repository through a public pull request. The history before that date was written in the
maintainers' private workspace and imported here whole: every commit from the first one
(2026-07-15), with files outside the benchmark removed and nothing else changed. Pull request
numbers in those commit messages refer to the private workspace, not to this repository. Each
scoring version, gate rule and owner ruling can be traced to the commit that made it and dated
against the results it was made after. The only things kept private are API keys and the seeds
of held-out worlds until they are revealed; their sha256 commitments are committed when the
split is made ([held-out worlds](docs/HELD_OUT.md)).

Issues, external adapters, adversarial scenarios, evaluator challenges and independent
replications are welcome. Changes that affect benchmark meaning should include tests and an entry
in the append-only [iteration log](docs/ITERATION_LOG.md).

Benchmark software, generators, evaluators, configurations, and analysis code are licensed under
Apache-2.0. Generated scenarios and dataset artifacts are licensed under CC BY 4.0; see
[DATA_LICENSE.md](DATA_LICENSE.md).
