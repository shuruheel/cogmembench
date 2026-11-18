# Comparison

- Worlds: 2
- Metric: answer_accuracy
- Scoring version: natural-v1
- Standard controls: complete
- Warning: worlds not given (--worlds): recipe strata and the headroom gate are not checked; a family mixing recipes (classic and apply recursive worlds) is one cell

## By family

| Arm | Decision lineage | All | Worlds |
|---|---|---|---|
| Stateless | 0.00 | 0.00 | 2 |
| Keyword search over session text (bm25-content) | 0.50 | 0.50 | 2 |
| Dense search over session text (dense-content, unknown) | 0.50 | 0.50 | 2 |
| Full transcript | 1.00 | 1.00 | 2 |
| supermemory-natural | 0.90 | 0.90 | 2 |

## Headroom gate

Not checked: worlds not given. Give --worlds to measure it on these controls.

## System minus the best control

World-level: 95% bootstrap interval resampling worlds within family; sign-flip p.

| System | Best control | Difference | 95% CI | Sign-flip p | Worlds |
|---|---|---|---|---|---|
| supermemory-natural | Full transcript | -0.100 | [-0.100, -0.100] | 0.500 | 2 |

## By read budget

Each cell is the mean score over checkpoints read at that budget, then the number of checkpoints.

| Arm | 1200 tokens |
|---|---|
| Stateless | 0.00 (2) |
| Keyword search over session text (bm25-content) | 0.50 (2) |
| Dense search over session text (dense-content, unknown) | 0.50 (2) |
| Full transcript | 1.00 (2) |
| supermemory-natural | 0.90 (2) |

- The full transcript ignores the read budget; it is grouped by the budget the checkpoint declares.
- Bitemporal checkpoints are unweighted here. Its trial score counts repair twice, so these means differ from the by-family table.

## Capture and cost

| Arm | Ready p50 (s) | Ready p90 (s) | Measured / censored | Read wait per world (s) | Memory $ per world | Agent $ per world (est.) |
|---|---|---|---|---|---|---|
| Stateless | n/a | n/a | n/a | n/a | n/a | $0.0010 |
| Keyword search over session text (bm25-content) | not recorded | not recorded | not recorded | not recorded | local | $0.0020 |
| Dense search over session text (dense-content, unknown) | not recorded | not recorded | not recorded | not recorded | unknown | $0.0020 |
| Full transcript | n/a | n/a | n/a | n/a | n/a | $0.0300 |
| supermemory-natural | not recorded | not recorded | not recorded | not recorded | >= $0.0200 | $0.0020 |

- Ready is the time from the ingest call to the first poll that saw the memory readable, observed by the client. Measured submissions were seen pending at least once; censored ones were already ready at the first poll, so their time is only an upper bound and is left out of p50 and p90. The Supermemory, Mem0 and Zep adapters poll the oldest pending submission until it is ready, so later ones are usually censored and their measured values are mostly the first submission of each wait. MindGraph polls every pending job on each pass.
- `immediate`: the adapter ingests synchronously. `n/a`: the arm has no memory. `not recorded`: the rows predate capture timing.
- Memory cost follows configs/capture_prices.json. `unknown` means no price is known; `>= $x` is a lower bound; `local` runs in process.
- Agent cost is estimated from the token counts and the list prices in configs/models.yaml. It is not billed spend.
