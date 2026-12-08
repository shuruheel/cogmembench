# Budget sweep long-dl-mg-g00

Model strong-model, metric answer_accuracy, 12 worlds in 1 history groups. Read budgets 300, 600, 1,200, 2,400, 4,800, 9,600 tokens; k policy fill (k 8, 16, 32, 64, 128, 256).

Truncation rule:

- transcript: whole messages, newest first, counted with count_tokens; a message that would pass min(checkpoint budget, B) is skipped and older ones are still tried (CognitiveAgentTrialExecutor._bounded_prior, the window check-efficiency uses).
- transcript-full: the whole history, 20x to 641x the budget; a ceiling over budget, never the best control.
- stateless and transcript-full run once; every other arm runs at each budget.

## Accuracy by read budget

Each cell is the mean over checkpoints, then mean tokens read per checkpoint. Stateless and the full transcript run once and repeat in every column.

| Arm | 300 | 600 | 1,200 | 2,400 | 4,800 | 9,600 |
|---|---:|---:|---:|---:|---:|---:|
| Keyword search (bm25-content) | 0.12 (264 tok) | 0.14 (551 tok) | 0.17 (1,089 tok) | 0.17 (2,063 tok) | 0.17 (4,015 tok) | 0.28 (8,259 tok) |
| Dense search (dense-content) | 0.14 (299 tok) | 0.07 (590 tok) | 0.12 (1,198 tok) | 0.05 (2,397 tok) | 0.00 (4,793 tok) | 0.10 (9,561 tok) |
| Transcript cut to the budget | 0.01 (299 tok) | 0.13 (590 tok) | 0.13 (1,195 tok) | 0.07 (2,392 tok) | 0.15 (4,786 tok) | 0.20 (9,594 tok) |
| mg | 0.11 (246 tok) | 0.41 (507 tok) | 0.53 (1,008 tok) | 0.59 (2,006 tok) | 0.68 (3,456 tok) | 0.67 (3,456 tok) |
| Stateless (no memory) | 0.00 (0 tok) | 0.00 (0 tok) | 0.00 (0 tok) | 0.00 (0 tok) | 0.00 (0 tok) | 0.00 (0 tok) |
| Full transcript (ceiling, over budget) | 0.81 (192,239 tok) | 0.81 (192,239 tok) | 0.81 (192,239 tok) | 0.81 (192,239 tok) | 0.81 (192,239 tok) | 0.81 (192,239 tok) |

### decision_lineage/easy/v2+background+alias+eff20k12 by read budget

| Arm | 300 | 600 | 1,200 | 2,400 | 4,800 | 9,600 |
|---|---:|---:|---:|---:|---:|---:|
| Keyword search (bm25-content) | 0.15 | 0.20 | 0.20 | 0.20 | 0.20 | 0.35 |
| Dense search (dense-content) | 0.20 | 0.10 | 0.15 | 0.05 | 0.00 | 0.15 |
| Transcript cut to the budget | 0.00 | 0.15 | 0.00 | 0.00 | 0.05 | 0.20 |
| mg | 0.10 | 0.50 | 0.50 | 0.55 | 0.60 | 0.70 |
| Stateless (no memory) | 0.00 | 0.00 | 0.00 | 0.00 | 0.00 | 0.00 |
| Full transcript (ceiling, over budget) | 0.80 | 0.80 | 0.80 | 0.80 | 0.80 | 0.80 |

### decision_lineage/hard/v2+background+alias+eff20k12 by read budget

| Arm | 300 | 600 | 1,200 | 2,400 | 4,800 | 9,600 |
|---|---:|---:|---:|---:|---:|---:|
| Keyword search (bm25-content) | 0.07 | 0.11 | 0.14 | 0.14 | 0.14 | 0.32 |
| Dense search (dense-content) | 0.11 | 0.00 | 0.07 | 0.07 | 0.00 | 0.11 |
| Transcript cut to the budget | 0.00 | 0.07 | 0.18 | 0.07 | 0.18 | 0.18 |
| mg | 0.11 | 0.36 | 0.50 | 0.50 | 0.57 | 0.61 |
| Stateless (no memory) | 0.00 | 0.00 | 0.00 | 0.00 | 0.00 | 0.00 |
| Full transcript (ceiling, over budget) | 0.79 | 0.79 | 0.79 | 0.79 | 0.79 | 0.79 |

### decision_lineage/medium/v2+background+alias+eff20k12 by read budget

| Arm | 300 | 600 | 1,200 | 2,400 | 4,800 | 9,600 |
|---|---:|---:|---:|---:|---:|---:|
| Keyword search (bm25-content) | 0.12 | 0.12 | 0.17 | 0.17 | 0.17 | 0.17 |
| Dense search (dense-content) | 0.12 | 0.12 | 0.12 | 0.04 | 0.00 | 0.04 |
| Transcript cut to the budget | 0.04 | 0.17 | 0.21 | 0.12 | 0.21 | 0.21 |
| mg | 0.12 | 0.38 | 0.58 | 0.71 | 0.88 | 0.71 |
| Stateless (no memory) | 0.00 | 0.00 | 0.00 | 0.00 | 0.00 | 0.00 |
| Full transcript (ceiling, over budget) | 0.83 | 0.83 | 0.83 | 0.83 | 0.83 | 0.83 |

## Smallest budget reaching the ceiling

Ceiling: full transcript 0.81; threshold 0.9 x ceiling = 0.73.

| Arm | Smallest budget |
|---|---:|
| Keyword search (bm25-content) | not reached |
| Dense search (dense-content) | not reached |
| Transcript cut to the budget | not reached |
| mg | not reached |

## System minus the best budget-bound control

Differences are averaged per history group; the interval resamples groups within family and the p value flips group signs.

| System | Budget | Best control | Groups | Difference | 95% CI | p |
|---|---:|---:|---:|---:|---:|---:|
| mg | 300 | dense-content | 1 | -0.033 | [-0.033, -0.033] | 1.000 |
| mg | 600 | bm25-content | 1 | +0.267 | [+0.267, +0.267] | 1.000 |
| mg | 1,200 | bm25-content | 1 | +0.358 | [+0.358, +0.358] | 1.000 |
| mg | 2,400 | bm25-content | 1 | +0.416 | [+0.416, +0.416] | 1.000 |
| mg | 4,800 | bm25-content | 1 | +0.512 | [+0.512, +0.512] | 1.000 |
| mg | 9,600 | bm25-content | 1 | +0.392 | [+0.392, +0.392] | 1.000 |

## Keyword search at or under 0.40

The headroom gate stays at k 8 and 1,200 tokens; the keyword line here is information only.

| Budget | bm25-content <= screen |
|---|---:|
| 300 | yes |
| 600 | yes |
| 1,200 | yes |
| 2,400 | yes |
| 4,800 | yes |
| 9,600 | yes |

## Cost per correct answer, amortised

E is one ingestion of the history; r is agent dollars per scored checkpoint. cpc(N) = (E + N r) / (N acc). As run, each trial ingests once and answers its own checkpoints, unless the sweep shared ingestion: then one ingestion served the group's reads at each budget. If shared, one ingestion serves every member of the history group. N* is the reads per ingestion past which the arm costs less per correct answer than the full transcript (E = 0). Metric answer_accuracy.

E for mg: server ledger /mnt/HC_Volume_107580393/benchmark-artifacts/cmb-long-2026-12-07/mg/artifacts/graphs/efficiency-decision_lineage-20261207-g00/long-dl-mg-g00--mg--prefix/llm-usage.jsonl, $56.4877 over 1 ingestion(s); one per history group, shared by its trials.

### Budget-free arms, Decision lineage

| Arm | Accuracy | E per history | Read $ per checkpoint | cpc, N = 1 | cpc as run | cpc if shared | cpc, N unbounded | N* vs full transcript |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| Stateless (no memory) | 0.000 | $0 (no memory) | $0.0006 | no correct answers | no correct answers (N 1) | no correct answers (N 12) | no correct answers | never |
| Full transcript (ceiling, over budget) | 0.806 | $0 (no memory) | $0.0355 | $0.0441 | $0.0441 (N 1) | $0.0441 (N 12) | $0.0441 | reference |

### 300 tokens, Decision lineage

| Arm | Accuracy | E per history | Read $ per checkpoint | cpc, N = 1 | cpc as run | cpc if shared | cpc, N unbounded | N* vs full transcript |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| Keyword search (bm25-content) | 0.115 | $0 (local) | $0.0010 | $0.0089 | $0.0089 (N 1) | $0.0089 (N 12) | $0.0089 | always |
| Dense search (dense-content) | 0.144 | $0.0046 | $0.0011 | $0.0396 | $0.0396 (N 1) | $0.0105 (N 12) | $0.0078 | 0.9 |
| mg | 0.111 | $56.4877 | $0.0012 | $510.2216 | $42.5281 (N 12) | $42.5281 (N 12) | $0.0105 | 15,199.5 |
| Transcript cut to the budget | 0.014 | $0 (no memory) | $0.0007 | $0.0523 | $0.0523 (N 1) | $0.0523 (N 12) | $0.0523 | never |

### 600 tokens, Decision lineage

| Arm | Accuracy | E per history | Read $ per checkpoint | cpc, N = 1 | cpc as run | cpc if shared | cpc, N unbounded | N* vs full transcript |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| Keyword search (bm25-content) | 0.144 | $0 (local) | $0.0010 | $0.0071 | $0.0071 (N 1) | $0.0071 (N 12) | $0.0071 | always |
| Dense search (dense-content) | 0.075 | $0.0046 | $0.0013 | $0.0786 | $0.0786 (N 1) | $0.0226 (N 12) | $0.0175 | 2.3 |
| mg | 0.411 | $56.4877 | $0.0013 | $137.5384 | $11.4645 (N 12) | $11.4645 (N 12) | $0.0032 | 3,364.7 |
| Transcript cut to the budget | 0.129 | $0 (no memory) | $0.0010 | $0.0079 | $0.0079 (N 1) | $0.0079 (N 12) | $0.0079 | always |

### 1,200 tokens, Decision lineage

| Arm | Accuracy | E per history | Read $ per checkpoint | cpc, N = 1 | cpc as run | cpc if shared | cpc, N unbounded | N* vs full transcript |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| Keyword search (bm25-content) | 0.170 | $0 (local) | $0.0014 | $0.0082 | $0.0082 (N 1) | $0.0082 (N 12) | $0.0082 | always |
| Dense search (dense-content) | 0.115 | $0.0046 | $0.0019 | $0.0564 | $0.0564 (N 1) | $0.0200 (N 12) | $0.0166 | 1.4 |
| mg | 0.528 | $56.4877 | $0.0017 | $107.0324 | $8.9222 (N 12) | $8.9222 (N 12) | $0.0031 | 2,613.9 |
| Transcript cut to the budget | 0.129 | $0 (no memory) | $0.0009 | $0.0070 | $0.0070 (N 1) | $0.0070 (N 12) | $0.0070 | always |

### 2,400 tokens, Decision lineage

| Arm | Accuracy | E per history | Read $ per checkpoint | cpc, N = 1 | cpc as run | cpc if shared | cpc, N unbounded | N* vs full transcript |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| Keyword search (bm25-content) | 0.170 | $0 (local) | $0.0022 | $0.0131 | $0.0131 (N 1) | $0.0131 (N 12) | $0.0131 | always |
| Dense search (dense-content) | 0.054 | $0.0046 | $0.0029 | $0.1371 | $0.1371 (N 1) | $0.0597 (N 12) | $0.0527 | never |
| mg | 0.586 | $56.4877 | $0.0025 | $96.3813 | $8.0357 (N 12) | $8.0357 (N 12) | $0.0043 | 2,420.7 |
| Transcript cut to the budget | 0.065 | $0 (no memory) | $0.0018 | $0.0281 | $0.0281 (N 1) | $0.0281 (N 12) | $0.0281 | always |

### 4,800 tokens, Decision lineage

| Arm | Accuracy | E per history | Read $ per checkpoint | cpc, N = 1 | cpc as run | cpc if shared | cpc, N unbounded | N* vs full transcript |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| Keyword search (bm25-content) | 0.170 | $0 (local) | $0.0037 | $0.0219 | $0.0219 (N 1) | $0.0219 (N 12) | $0.0219 | always |
| Dense search (dense-content) | 0.000 | $0.0046 | $0.0047 | no correct answers | no correct answers (N 1) | no correct answers (N 12) | no correct answers | never |
| mg | 0.682 | $56.4877 | $0.0037 | $82.8146 | $6.9062 (N 12) | $6.9062 (N 12) | $0.0055 | 2,145.4 |
| Transcript cut to the budget | 0.146 | $0 (no memory) | $0.0017 | $0.0118 | $0.0118 (N 1) | $0.0118 (N 12) | $0.0118 | always |

### 9,600 tokens, Decision lineage

| Arm | Accuracy | E per history | Read $ per checkpoint | cpc, N = 1 | cpc as run | cpc if shared | cpc, N unbounded | N* vs full transcript |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| Keyword search (bm25-content) | 0.279 | $0 (local) | $0.0079 | $0.0282 | $0.0282 (N 1) | $0.0282 (N 12) | $0.0282 | always |
| Dense search (dense-content) | 0.100 | $0.0046 | $0.0086 | $0.1324 | $0.1324 (N 1) | $0.0902 (N 12) | $0.0863 | never |
| mg | 0.672 | $56.4877 | $0.0010 | $84.0823 | $7.0082 (N 12) | $7.0082 (N 12) | $0.0015 | 1,974.0 |
| Transcript cut to the budget | 0.196 | $0 (no memory) | $0.0023 | $0.0119 | $0.0119 (N 1) | $0.0119 (N 12) | $0.0119 | always |

## Warnings

- at 300, 600, 1200, 2400, 4800, 9600: decision_lineage mixes 3 recipe strata; its by_family cells are split by stratum, never averaged together
- at 300: headroom gate: stratum decision_lineage/easy/v2+background+alias+eff20k12 not measured: bm25-content not run at the gate's settings (k 8, 1200 tokens) on 4 of 4 worlds; 4 rows used other settings (4 read_budget); dense-content not run at the gate's settings (k 8, 1200 tokens) on 4 of 4 worlds; 4 rows used other settings (4 read_budget); system-minus-control differences there cannot separate memory from search
- at 300: headroom gate: stratum decision_lineage/hard/v2+background+alias+eff20k12 not measured: bm25-content not run at the gate's settings (k 8, 1200 tokens) on 4 of 4 worlds; 4 rows used other settings (4 read_budget); dense-content not run at the gate's settings (k 8, 1200 tokens) on 4 of 4 worlds; 4 rows used other settings (4 read_budget); system-minus-control differences there cannot separate memory from search
- at 300: headroom gate: stratum decision_lineage/medium/v2+background+alias+eff20k12 not measured: bm25-content not run at the gate's settings (k 8, 1200 tokens) on 4 of 4 worlds; 4 rows used other settings (4 read_budget); dense-content not run at the gate's settings (k 8, 1200 tokens) on 4 of 4 worlds; 4 rows used other settings (4 read_budget); system-minus-control differences there cannot separate memory from search
- at 600, 1200, 2400, 4800, 9600: headroom gate: stratum decision_lineage/easy/v2+background+alias+eff20k12 not measured: bm25-content not run at the gate's settings (k 8, 1200 tokens) on 4 of 4 worlds; 4 rows used other settings (4 retrieval_k); dense-content not run at the gate's settings (k 8, 1200 tokens) on 4 of 4 worlds; 4 rows used other settings (4 retrieval_k); system-minus-control differences there cannot separate memory from search
- at 600, 1200, 2400, 4800, 9600: headroom gate: stratum decision_lineage/hard/v2+background+alias+eff20k12 not measured: bm25-content not run at the gate's settings (k 8, 1200 tokens) on 4 of 4 worlds; 4 rows used other settings (4 retrieval_k); dense-content not run at the gate's settings (k 8, 1200 tokens) on 4 of 4 worlds; 4 rows used other settings (4 retrieval_k); system-minus-control differences there cannot separate memory from search
- at 600, 1200, 2400, 4800, 9600: headroom gate: stratum decision_lineage/medium/v2+background+alias+eff20k12 not measured: bm25-content not run at the gate's settings (k 8, 1200 tokens) on 4 of 4 worlds; 4 rows used other settings (4 retrieval_k); dense-content not run at the gate's settings (k 8, 1200 tokens) on 4 of 4 worlds; 4 rows used other settings (4 retrieval_k); system-minus-control differences there cannot separate memory from search
- stratum decision_lineage/easy/v2+background+alias+eff20k12 has 1 history group(s); intervals over fewer than 3 groups are not reliable
- stratum decision_lineage/hard/v2+background+alias+eff20k12 has 1 history group(s); intervals over fewer than 3 groups are not reliable
- stratum decision_lineage/medium/v2+background+alias+eff20k12 has 1 history group(s); intervals over fewer than 3 groups are not reliable
