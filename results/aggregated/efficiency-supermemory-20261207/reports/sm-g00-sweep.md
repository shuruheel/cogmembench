# Budget sweep eff-dl-sm-g00

Model strong-model, metric answer_accuracy, 12 worlds in 1 history groups. Read budgets 300, 600, 1,200, 2,400 tokens; k policy fill (k 8, 16, 32, 64).

Truncation rule:

- transcript: whole messages, newest first, counted with count_tokens; a message that would pass min(checkpoint budget, B) is skipped and older ones are still tried (CognitiveAgentTrialExecutor._bounded_prior, the window check-efficiency uses).
- transcript-full: the whole history, 20x to 161x the budget; a ceiling over budget, never the best control.
- stateless and transcript-full run once; every other arm runs at each budget.

## Accuracy by read budget

Each cell is the mean over checkpoints, then mean tokens read per checkpoint. Stateless and the full transcript run once and repeat in every column.

| Arm | 300 | 600 | 1,200 | 2,400 |
|---|---:|---:|---:|---:|
| Keyword search (bm25-content) | 0.17 (267 tok) | 0.11 (513 tok) | 0.14 (999 tok) | 0.23 (2,153 tok) |
| Dense search (dense-content) | 0.10 (300 tok) | 0.04 (590 tok) | 0.06 (1,199 tok) | 0.12 (2,390 tok) |
| Transcript cut to the budget | 0.17 (298 tok) | 0.17 (598 tok) | 0.10 (1,187 tok) | 0.15 (2,387 tok) |
| sm | 0.15 (292 tok) | 0.25 (585 tok) | 0.30 (1,176 tok) | 0.20 (2,382 tok) |
| Stateless (no memory) | 0.00 (0 tok) | 0.00 (0 tok) | 0.00 (0 tok) | 0.00 (0 tok) |
| Full transcript (ceiling, over budget) | 0.95 (48,297 tok) | 0.95 (48,297 tok) | 0.95 (48,297 tok) | 0.95 (48,297 tok) |

### decision_lineage/easy/v2+background+alias+eff20k12 by read budget

| Arm | 300 | 600 | 1,200 | 2,400 |
|---|---:|---:|---:|---:|
| Keyword search (bm25-content) | 0.20 | 0.10 | 0.20 | 0.25 |
| Dense search (dense-content) | 0.15 | 0.05 | 0.10 | 0.20 |
| Transcript cut to the budget | 0.20 | 0.20 | 0.00 | 0.15 |
| sm | 0.10 | 0.25 | 0.35 | 0.15 |
| Stateless (no memory) | 0.00 | 0.00 | 0.00 | 0.00 |
| Full transcript (ceiling, over budget) | 0.85 | 0.85 | 0.85 | 0.85 |

### decision_lineage/hard/v2+background+alias+eff20k12 by read budget

| Arm | 300 | 600 | 1,200 | 2,400 |
|---|---:|---:|---:|---:|
| Keyword search (bm25-content) | 0.14 | 0.11 | 0.14 | 0.29 |
| Dense search (dense-content) | 0.11 | 0.07 | 0.07 | 0.07 |
| Transcript cut to the budget | 0.14 | 0.14 | 0.14 | 0.14 |
| sm | 0.11 | 0.18 | 0.25 | 0.21 |
| Stateless (no memory) | 0.00 | 0.00 | 0.00 | 0.00 |
| Full transcript (ceiling, over budget) | 1.00 | 1.00 | 1.00 | 1.00 |

### decision_lineage/medium/v2+background+alias+eff20k12 by read budget

| Arm | 300 | 600 | 1,200 | 2,400 |
|---|---:|---:|---:|---:|
| Keyword search (bm25-content) | 0.17 | 0.12 | 0.08 | 0.17 |
| Dense search (dense-content) | 0.04 | 0.00 | 0.00 | 0.08 |
| Transcript cut to the budget | 0.17 | 0.17 | 0.17 | 0.17 |
| sm | 0.25 | 0.33 | 0.29 | 0.25 |
| Stateless (no memory) | 0.00 | 0.00 | 0.00 | 0.00 |
| Full transcript (ceiling, over budget) | 1.00 | 1.00 | 1.00 | 1.00 |

## Smallest budget reaching the ceiling

Ceiling: full transcript 0.95; threshold 0.9 x ceiling = 0.86.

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
| sm | 300 | bm25-content | 1 | -0.017 | [-0.017, -0.017] | 1.000 |
| sm | 600 | transcript | 1 | +0.084 | [+0.084, +0.084] | 1.000 |
| sm | 1,200 | bm25-content | 1 | +0.155 | [+0.155, +0.155] | 1.000 |
| sm | 2,400 | bm25-content | 1 | -0.029 | [-0.029, -0.029] | 1.000 |

## Keyword search at or under 0.40

The headroom gate stays at k 8 and 1,200 tokens; the keyword line here is information only.

| Budget | bm25-content <= screen |
|---|---:|
| 300 | yes |
| 600 | yes |
| 1,200 | yes |
| 2,400 | yes |

## Cost per correct answer, amortised

E is one ingestion of the history; r is agent dollars per scored checkpoint. cpc(N) = (E + N r) / (N acc). As run, each trial ingests once and answers its own checkpoints, unless the sweep shared ingestion: then one ingestion served the group's reads at each budget. If shared, one ingestion serves every member of the history group. N* is the reads per ingestion past which the arm costs less per correct answer than the full transcript (E = 0). Metric answer_accuracy.

### Budget-free arms, Decision lineage

| Arm | Accuracy | E per history | Read $ per checkpoint | cpc, N = 1 | cpc as run | cpc if shared | cpc, N unbounded | N* vs full transcript |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| Stateless (no memory) | 0.000 | $0 (no memory) | $0.0006 | no correct answers | no correct answers (N 1) | no correct answers (N 12) | no correct answers | never |
| Full transcript (ceiling, over budget) | 0.950 | $0 (no memory) | $0.0091 | $0.0096 | $0.0096 (N 1) | $0.0096 (N 12) | $0.0096 | reference |

### 300 tokens, Decision lineage

| Arm | Accuracy | E per history | Read $ per checkpoint | cpc, N = 1 | cpc as run | cpc if shared | cpc, N unbounded | N* vs full transcript |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| Keyword search (bm25-content) | 0.170 | $0 (local) | $0.0009 | $0.0055 | $0.0055 (N 1) | $0.0055 (N 12) | $0.0055 | always |
| Dense search (dense-content) | 0.100 | $0.0012 | $0.0011 | $0.0230 | $0.0230 (N 1) | $0.0124 (N 12) | $0.0114 | never |
| sm | 0.152 | >= $0.2568 | $0.0012 | >= $1.6931 | >= $0.1482 (N 12) | >= $0.1482 (N 12) | $0.0078 | >= 944.7 |
| Transcript cut to the budget | 0.170 | $0 (no memory) | $0.0008 | $0.0048 | $0.0048 (N 1) | $0.0048 (N 12) | $0.0048 | always |

### 600 tokens, Decision lineage

| Arm | Accuracy | E per history | Read $ per checkpoint | cpc, N = 1 | cpc as run | cpc if shared | cpc, N unbounded | N* vs full transcript |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| Keyword search (bm25-content) | 0.111 | $0 (local) | $0.0011 | $0.0101 | $0.0101 (N 1) | $0.0101 (N 12) | $0.0101 | never |
| Dense search (dense-content) | 0.040 | $0.0012 | $0.0013 | $0.0609 | $0.0609 (N 1) | $0.0348 (N 12) | $0.0324 | never |
| sm | 0.254 | >= $0.2568 | $0.0014 | >= $1.0166 | >= $0.0896 (N 12) | >= $0.0896 (N 12) | $0.0053 | >= 239.6 |
| Transcript cut to the budget | 0.170 | $0 (no memory) | $0.0012 | $0.0073 | $0.0073 (N 1) | $0.0073 (N 12) | $0.0073 | always |

### 1,200 tokens, Decision lineage

| Arm | Accuracy | E per history | Read $ per checkpoint | cpc, N = 1 | cpc as run | cpc if shared | cpc, N unbounded | N* vs full transcript |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| Keyword search (bm25-content) | 0.142 | $0 (local) | $0.0015 | $0.0109 | $0.0109 (N 1) | $0.0109 (N 12) | $0.0109 | never |
| Dense search (dense-content) | 0.057 | $0.0012 | $0.0018 | $0.0521 | $0.0521 (N 1) | $0.0336 (N 12) | $0.0319 | never |
| sm | 0.297 | >= $0.2568 | $0.0018 | >= $0.8703 | >= $0.0782 (N 12) | >= $0.0782 (N 12) | $0.0062 | >= 257.2 |
| Transcript cut to the budget | 0.103 | $0 (no memory) | $0.0010 | $0.0093 | $0.0093 (N 1) | $0.0093 (N 12) | $0.0093 | always |

### 2,400 tokens, Decision lineage

| Arm | Accuracy | E per history | Read $ per checkpoint | cpc, N = 1 | cpc as run | cpc if shared | cpc, N unbounded | N* vs full transcript |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| Keyword search (bm25-content) | 0.234 | $0 (local) | $0.0024 | $0.0101 | $0.0101 (N 1) | $0.0101 (N 12) | $0.0101 | never |
| Dense search (dense-content) | 0.118 | $0.0012 | $0.0028 | $0.0331 | $0.0331 (N 1) | $0.0241 (N 12) | $0.0233 | never |
| sm | 0.205 | >= $0.2568 | $0.0020 | >= $1.2637 | >= $0.1141 (N 12) | >= $0.1141 (N 12) | $0.0095 | >= 46,203.3 |
| Transcript cut to the budget | 0.153 | $0 (no memory) | $0.0018 | $0.0116 | $0.0116 (N 1) | $0.0116 (N 12) | $0.0116 | never |

## Warnings

- at 300, 600, 1200, 2400: decision_lineage mixes 3 recipe strata; its by_family cells are split by stratum, never averaged together
- at 300: headroom gate: stratum decision_lineage/easy/v2+background+alias+eff20k12 not measured: bm25-content not run at the gate's settings (k 8, 1200 tokens) on 4 of 4 worlds; 4 rows used other settings (4 read_budget); dense-content not run at the gate's settings (k 8, 1200 tokens) on 4 of 4 worlds; 4 rows used other settings (4 read_budget); system-minus-control differences there cannot separate memory from search
- at 300: headroom gate: stratum decision_lineage/hard/v2+background+alias+eff20k12 not measured: bm25-content not run at the gate's settings (k 8, 1200 tokens) on 4 of 4 worlds; 4 rows used other settings (4 read_budget); dense-content not run at the gate's settings (k 8, 1200 tokens) on 4 of 4 worlds; 4 rows used other settings (4 read_budget); system-minus-control differences there cannot separate memory from search
- at 300: headroom gate: stratum decision_lineage/medium/v2+background+alias+eff20k12 not measured: bm25-content not run at the gate's settings (k 8, 1200 tokens) on 4 of 4 worlds; 4 rows used other settings (4 read_budget); dense-content not run at the gate's settings (k 8, 1200 tokens) on 4 of 4 worlds; 4 rows used other settings (4 read_budget); system-minus-control differences there cannot separate memory from search
- at 600, 1200, 2400: headroom gate: stratum decision_lineage/easy/v2+background+alias+eff20k12 not measured: bm25-content not run at the gate's settings (k 8, 1200 tokens) on 4 of 4 worlds; 4 rows used other settings (4 retrieval_k); dense-content not run at the gate's settings (k 8, 1200 tokens) on 4 of 4 worlds; 4 rows used other settings (4 retrieval_k); system-minus-control differences there cannot separate memory from search
- at 600, 1200, 2400: headroom gate: stratum decision_lineage/hard/v2+background+alias+eff20k12 not measured: bm25-content not run at the gate's settings (k 8, 1200 tokens) on 4 of 4 worlds; 4 rows used other settings (4 retrieval_k); dense-content not run at the gate's settings (k 8, 1200 tokens) on 4 of 4 worlds; 4 rows used other settings (4 retrieval_k); system-minus-control differences there cannot separate memory from search
- at 600, 1200, 2400: headroom gate: stratum decision_lineage/medium/v2+background+alias+eff20k12 not measured: bm25-content not run at the gate's settings (k 8, 1200 tokens) on 4 of 4 worlds; 4 rows used other settings (4 retrieval_k); dense-content not run at the gate's settings (k 8, 1200 tokens) on 4 of 4 worlds; 4 rows used other settings (4 retrieval_k); system-minus-control differences there cannot separate memory from search
- stratum decision_lineage/easy/v2+background+alias+eff20k12 has 1 history group(s); intervals over fewer than 3 groups are not reliable
- stratum decision_lineage/hard/v2+background+alias+eff20k12 has 1 history group(s); intervals over fewer than 3 groups are not reliable
- stratum decision_lineage/medium/v2+background+alias+eff20k12 has 1 history group(s); intervals over fewer than 3 groups are not reliable
