# Budget sweep long-dl-sm-g00

Model strong-model, metric answer_accuracy, 12 worlds in 1 history groups. Read budgets 300, 600, 1,200, 2,400, 4,800, 9,600 tokens; k policy fill (k 8, 16, 32, 64, 128, 256).

Truncation rule:

- transcript: whole messages, newest first, counted with count_tokens; a message that would pass min(checkpoint budget, B) is skipped and older ones are still tried (CognitiveAgentTrialExecutor._bounded_prior, the window check-efficiency uses).
- transcript-full: the whole history, 20x to 641x the budget; a ceiling over budget, never the best control.
- stateless and transcript-full run once; every other arm runs at each budget.

## Accuracy by read budget

Each cell is the mean over checkpoints, then mean tokens read per checkpoint. Stateless and the full transcript run once and repeat in every column.

| Arm | 300 | 600 | 1,200 | 2,400 | 4,800 | 9,600 |
|---|---:|---:|---:|---:|---:|---:|
| Keyword search (bm25-content) | 0.13 (264 tok) | 0.14 (551 tok) | 0.17 (1,089 tok) | 0.20 (2,063 tok) | 0.16 (4,015 tok) | 0.27 (8,259 tok) |
| Dense search (dense-content) | 0.14 (299 tok) | 0.06 (590 tok) | 0.12 (1,198 tok) | 0.09 (2,397 tok) | 0.07 (4,794 tok) | 0.08 (9,561 tok) |
| Transcript cut to the budget | 0.00 (299 tok) | 0.05 (590 tok) | 0.12 (1,195 tok) | 0.13 (2,392 tok) | 0.13 (4,786 tok) | 0.18 (9,594 tok) |
| sm | 0.13 (289 tok) | 0.16 (589 tok) | 0.14 (1,184 tok) | 0.16 (2,380 tok) | 0.18 (4,522 tok) | 0.19 (4,522 tok) |
| Stateless (no memory) | 0.00 (0 tok) | 0.00 (0 tok) | 0.00 (0 tok) | 0.00 (0 tok) | 0.00 (0 tok) | 0.00 (0 tok) |
| Full transcript (ceiling, over budget) | 0.77 (192,239 tok) | 0.77 (192,239 tok) | 0.77 (192,239 tok) | 0.77 (192,239 tok) | 0.77 (192,239 tok) | 0.77 (192,239 tok) |

### decision_lineage/easy/v2+background+alias+eff20k12 by read budget

| Arm | 300 | 600 | 1,200 | 2,400 | 4,800 | 9,600 |
|---|---:|---:|---:|---:|---:|---:|
| Keyword search (bm25-content) | 0.15 | 0.10 | 0.20 | 0.20 | 0.20 | 0.25 |
| Dense search (dense-content) | 0.15 | 0.10 | 0.20 | 0.15 | 0.05 | 0.10 |
| Transcript cut to the budget | 0.00 | 0.00 | 0.00 | 0.00 | 0.00 | 0.15 |
| sm | 0.15 | 0.20 | 0.15 | 0.15 | 0.20 | 0.20 |
| Stateless (no memory) | 0.00 | 0.00 | 0.00 | 0.00 | 0.00 | 0.00 |
| Full transcript (ceiling, over budget) | 0.70 | 0.70 | 0.70 | 0.70 | 0.70 | 0.70 |

### decision_lineage/hard/v2+background+alias+eff20k12 by read budget

| Arm | 300 | 600 | 1,200 | 2,400 | 4,800 | 9,600 |
|---|---:|---:|---:|---:|---:|---:|
| Keyword search (bm25-content) | 0.14 | 0.14 | 0.14 | 0.18 | 0.14 | 0.39 |
| Dense search (dense-content) | 0.11 | 0.04 | 0.07 | 0.04 | 0.07 | 0.07 |
| Transcript cut to the budget | 0.00 | 0.07 | 0.18 | 0.18 | 0.18 | 0.18 |
| sm | 0.11 | 0.14 | 0.14 | 0.21 | 0.18 | 0.21 |
| Stateless (no memory) | 0.00 | 0.00 | 0.00 | 0.00 | 0.00 | 0.00 |
| Full transcript (ceiling, over budget) | 0.89 | 0.89 | 0.89 | 0.89 | 0.89 | 0.89 |

### decision_lineage/medium/v2+background+alias+eff20k12 by read budget

| Arm | 300 | 600 | 1,200 | 2,400 | 4,800 | 9,600 |
|---|---:|---:|---:|---:|---:|---:|
| Keyword search (bm25-content) | 0.08 | 0.17 | 0.17 | 0.21 | 0.12 | 0.17 |
| Dense search (dense-content) | 0.17 | 0.04 | 0.08 | 0.08 | 0.08 | 0.08 |
| Transcript cut to the budget | 0.00 | 0.08 | 0.17 | 0.21 | 0.21 | 0.21 |
| sm | 0.12 | 0.12 | 0.12 | 0.12 | 0.17 | 0.17 |
| Stateless (no memory) | 0.00 | 0.00 | 0.00 | 0.00 | 0.00 | 0.00 |
| Full transcript (ceiling, over budget) | 0.71 | 0.71 | 0.71 | 0.71 | 0.71 | 0.71 |

## Smallest budget reaching the ceiling

Ceiling: full transcript 0.77; threshold 0.9 x ceiling = 0.69.

| Arm | Smallest budget |
|---|---:|
| Keyword search (bm25-content) | not reached |
| Dense search (dense-content) | not reached |
| Transcript cut to the budget | not reached |
| sm | not reached |

## System minus the best budget-bound control

Differences are averaged per history group; the interval resamples groups within family and the p value flips group signs.

| System | Budget | Best control | Groups | Difference | 95% CI | p |
|---|---:|---:|---:|---:|---:|---:|
| sm | 300 | dense-content | 1 | -0.014 | [-0.014, -0.014] | 1.000 |
| sm | 600 | bm25-content | 1 | +0.019 | [+0.019, +0.019] | 1.000 |
| sm | 1,200 | bm25-content | 1 | -0.031 | [-0.031, -0.031] | 1.000 |
| sm | 2,400 | bm25-content | 1 | -0.033 | [-0.033, -0.033] | 1.000 |
| sm | 4,800 | bm25-content | 1 | +0.026 | [+0.026, +0.026] | 1.000 |
| sm | 9,600 | bm25-content | 1 | -0.076 | [-0.076, -0.076] | 1.000 |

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

### Budget-free arms, Decision lineage

| Arm | Accuracy | E per history | Read $ per checkpoint | cpc, N = 1 | cpc as run | cpc if shared | cpc, N unbounded | N* vs full transcript |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| Stateless (no memory) | 0.000 | $0 (no memory) | $0.0005 | no correct answers | no correct answers (N 1) | no correct answers (N 12) | no correct answers | never |
| Full transcript (ceiling, over budget) | 0.767 | $0 (no memory) | $0.0356 | $0.0464 | $0.0464 (N 1) | $0.0464 (N 12) | $0.0464 | reference |

### 300 tokens, Decision lineage

| Arm | Accuracy | E per history | Read $ per checkpoint | cpc, N = 1 | cpc as run | cpc if shared | cpc, N unbounded | N* vs full transcript |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| Keyword search (bm25-content) | 0.125 | $0 (local) | $0.0011 | $0.0086 | $0.0086 (N 1) | $0.0086 (N 12) | $0.0086 | always |
| Dense search (dense-content) | 0.141 | $0.0046 | $0.0012 | $0.0409 | $0.0409 (N 1) | $0.0112 (N 12) | $0.0085 | 0.9 |
| sm | 0.127 | >= $1.0224 | $0.0010 | >= $8.0346 | >= $0.6771 (N 12) | >= $0.6771 (N 12) | $0.0082 | >= 210.2 |
| Transcript cut to the budget | 0.000 | $0 (no memory) | $0.0007 | no correct answers | no correct answers (N 1) | no correct answers (N 12) | no correct answers | never |

### 600 tokens, Decision lineage

| Arm | Accuracy | E per history | Read $ per checkpoint | cpc, N = 1 | cpc as run | cpc if shared | cpc, N unbounded | N* vs full transcript |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| Keyword search (bm25-content) | 0.137 | $0 (local) | $0.0010 | $0.0072 | $0.0072 (N 1) | $0.0072 (N 12) | $0.0072 | always |
| Dense search (dense-content) | 0.059 | $0.0046 | $0.0014 | $0.1017 | $0.1017 (N 1) | $0.0306 (N 12) | $0.0241 | 3.5 |
| sm | 0.156 | >= $1.0224 | $0.0012 | >= $6.5637 | >= $0.5542 (N 12) | >= $0.5542 (N 12) | $0.0079 | >= 170.2 |
| Transcript cut to the budget | 0.052 | $0 (no memory) | $0.0010 | $0.0198 | $0.0198 (N 1) | $0.0198 (N 12) | $0.0198 | always |

### 1,200 tokens, Decision lineage

| Arm | Accuracy | E per history | Read $ per checkpoint | cpc, N = 1 | cpc as run | cpc if shared | cpc, N unbounded | N* vs full transcript |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| Keyword search (bm25-content) | 0.170 | $0 (local) | $0.0014 | $0.0082 | $0.0082 (N 1) | $0.0082 (N 12) | $0.0082 | always |
| Dense search (dense-content) | 0.118 | $0.0046 | $0.0018 | $0.0543 | $0.0543 (N 1) | $0.0188 (N 12) | $0.0155 | 1.3 |
| sm | 0.139 | >= $1.0224 | $0.0017 | >= $7.3527 | >= $0.6240 (N 12) | >= $0.6240 (N 12) | $0.0123 | >= 215.5 |
| Transcript cut to the budget | 0.115 | $0 (no memory) | $0.0009 | $0.0078 | $0.0078 (N 1) | $0.0078 (N 12) | $0.0078 | always |

### 2,400 tokens, Decision lineage

| Arm | Accuracy | E per history | Read $ per checkpoint | cpc, N = 1 | cpc as run | cpc if shared | cpc, N unbounded | N* vs full transcript |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| Keyword search (bm25-content) | 0.196 | $0 (local) | $0.0023 | $0.0116 | $0.0116 (N 1) | $0.0116 (N 12) | $0.0116 | always |
| Dense search (dense-content) | 0.090 | $0.0046 | $0.0027 | $0.0817 | $0.0817 (N 1) | $0.0348 (N 12) | $0.0305 | 3.2 |
| sm | 0.163 | >= $1.0224 | $0.0015 | >= $6.2779 | >= $0.5315 (N 12) | >= $0.5315 (N 12) | $0.0091 | >= 168.4 |
| Transcript cut to the budget | 0.129 | $0 (no memory) | $0.0019 | $0.0145 | $0.0145 (N 1) | $0.0145 (N 12) | $0.0145 | always |

### 4,800 tokens, Decision lineage

| Arm | Accuracy | E per history | Read $ per checkpoint | cpc, N = 1 | cpc as run | cpc if shared | cpc, N unbounded | N* vs full transcript |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| Keyword search (bm25-content) | 0.156 | $0 (local) | $0.0040 | $0.0255 | $0.0255 (N 1) | $0.0255 (N 12) | $0.0255 | always |
| Dense search (dense-content) | 0.068 | $0.0046 | $0.0047 | $0.1363 | $0.1363 (N 1) | $0.0747 (N 12) | $0.0691 | never |
| sm | 0.182 | >= $1.0224 | $0.0019 | >= $5.6359 | >= $0.4793 (N 12) | >= $0.4793 (N 12) | $0.0105 | >= 156.7 |
| Transcript cut to the budget | 0.129 | $0 (no memory) | $0.0018 | $0.0139 | $0.0139 (N 1) | $0.0139 (N 12) | $0.0139 | always |

### 9,600 tokens, Decision lineage

| Arm | Accuracy | E per history | Read $ per checkpoint | cpc, N = 1 | cpc as run | cpc if shared | cpc, N unbounded | N* vs full transcript |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| Keyword search (bm25-content) | 0.270 | $0 (local) | $0.0076 | $0.0283 | $0.0283 (N 1) | $0.0283 (N 12) | $0.0283 | always |
| Dense search (dense-content) | 0.085 | $0.0046 | $0.0086 | $0.1549 | $0.1549 (N 1) | $0.1054 (N 12) | $0.1009 | never |
| sm | 0.194 | >= $1.0224 | $0.0011 | >= $5.2851 | >= $0.4455 (N 12) | >= $0.4455 (N 12) | $0.0055 | >= 129.2 |
| Transcript cut to the budget | 0.179 | $0 (no memory) | $0.0024 | $0.0135 | $0.0135 (N 1) | $0.0135 (N 12) | $0.0135 | always |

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
