# Budget sweep eff-dl-sm-g01

Model strong-model, metric answer_accuracy, 12 worlds in 1 history groups. Read budgets 300, 600, 1,200, 2,400 tokens; k policy fill (k 8, 16, 32, 64).

Truncation rule:

- transcript: whole messages, newest first, counted with count_tokens; a message that would pass min(checkpoint budget, B) is skipped and older ones are still tried (CognitiveAgentTrialExecutor._bounded_prior, the window check-efficiency uses).
- transcript-full: the whole history, 20x to 161x the budget; a ceiling over budget, never the best control.
- stateless and transcript-full run once; every other arm runs at each budget.

## Accuracy by read budget

Each cell is the mean over checkpoints, then mean tokens read per checkpoint. Stateless and the full transcript run once and repeat in every column.

| Arm | 300 | 600 | 1,200 | 2,400 |
|---|---:|---:|---:|---:|
| Keyword search (bm25-content) | 0.18 (250 tok) | 0.21 (559 tok) | 0.21 (1,049 tok) | 0.25 (2,029 tok) |
| Dense search (dense-content) | 0.11 (299 tok) | 0.09 (591 tok) | 0.10 (1,198 tok) | 0.12 (2,389 tok) |
| Transcript cut to the budget | 0.19 (298 tok) | 0.19 (588 tok) | 0.16 (1,190 tok) | 0.22 (2,392 tok) |
| sm | 0.16 (280 tok) | 0.16 (586 tok) | 0.22 (1,191 tok) | 0.25 (2,366 tok) |
| Stateless (no memory) | 0.00 (0 tok) | 0.00 (0 tok) | 0.00 (0 tok) | 0.00 (0 tok) |
| Full transcript (ceiling, over budget) | 0.94 (48,288 tok) | 0.94 (48,288 tok) | 0.94 (48,288 tok) | 0.94 (48,288 tok) |

### decision_lineage/easy/v2+background+alias+eff20k12 by read budget

| Arm | 300 | 600 | 1,200 | 2,400 |
|---|---:|---:|---:|---:|
| Keyword search (bm25-content) | 0.20 | 0.20 | 0.20 | 0.20 |
| Dense search (dense-content) | 0.10 | 0.05 | 0.10 | 0.20 |
| Transcript cut to the budget | 0.20 | 0.20 | 0.10 | 0.20 |
| sm | 0.20 | 0.10 | 0.20 | 0.25 |
| Stateless (no memory) | 0.00 | 0.00 | 0.00 | 0.00 |
| Full transcript (ceiling, over budget) | 0.85 | 0.85 | 0.85 | 0.85 |

### decision_lineage/hard/v2+background+alias+eff20k12 by read budget

| Arm | 300 | 600 | 1,200 | 2,400 |
|---|---:|---:|---:|---:|
| Keyword search (bm25-content) | 0.18 | 0.25 | 0.25 | 0.39 |
| Dense search (dense-content) | 0.11 | 0.11 | 0.07 | 0.07 |
| Transcript cut to the budget | 0.21 | 0.21 | 0.21 | 0.21 |
| sm | 0.14 | 0.25 | 0.29 | 0.32 |
| Stateless (no memory) | 0.00 | 0.00 | 0.00 | 0.00 |
| Full transcript (ceiling, over budget) | 1.00 | 1.00 | 1.00 | 1.00 |

### decision_lineage/medium/v2+background+alias+eff20k12 by read budget

| Arm | 300 | 600 | 1,200 | 2,400 |
|---|---:|---:|---:|---:|
| Keyword search (bm25-content) | 0.17 | 0.17 | 0.17 | 0.17 |
| Dense search (dense-content) | 0.12 | 0.12 | 0.12 | 0.08 |
| Transcript cut to the budget | 0.17 | 0.17 | 0.17 | 0.25 |
| sm | 0.12 | 0.12 | 0.17 | 0.17 |
| Stateless (no memory) | 0.00 | 0.00 | 0.00 | 0.00 |
| Full transcript (ceiling, over budget) | 0.96 | 0.96 | 0.96 | 0.96 |

## Smallest budget reaching the ceiling

Ceiling: full transcript 0.94; threshold 0.9 x ceiling = 0.84.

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
| sm | 300 | transcript | 1 | -0.038 | [-0.038, -0.038] | 1.000 |
| sm | 600 | bm25-content | 1 | -0.047 | [-0.047, -0.047] | 1.000 |
| sm | 1,200 | bm25-content | 1 | +0.012 | [+0.012, +0.012] | 1.000 |
| sm | 2,400 | bm25-content | 1 | -0.007 | [-0.007, -0.007] | 1.000 |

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
| Stateless (no memory) | 0.000 | $0 (no memory) | $0.0007 | no correct answers | no correct answers (N 1) | no correct answers (N 12) | no correct answers | never |
| Full transcript (ceiling, over budget) | 0.936 | $0 (no memory) | $0.0092 | $0.0098 | $0.0098 (N 1) | $0.0098 (N 12) | $0.0098 | reference |

### 300 tokens, Decision lineage

| Arm | Accuracy | E per history | Read $ per checkpoint | cpc, N = 1 | cpc as run | cpc if shared | cpc, N unbounded | N* vs full transcript |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| Keyword search (bm25-content) | 0.182 | $0 (local) | $0.0009 | $0.0050 | $0.0050 (N 1) | $0.0050 (N 12) | $0.0050 | always |
| Dense search (dense-content) | 0.111 | $0.0012 | $0.0011 | $0.0203 | $0.0203 (N 1) | $0.0107 (N 12) | $0.0099 | never |
| sm | 0.156 | >= $0.2568 | $0.0010 | >= $1.6526 | >= $0.1434 (N 12) | >= $0.1434 (N 12) | $0.0062 | >= 453.0 |
| Transcript cut to the budget | 0.194 | $0 (no memory) | $0.0008 | $0.0043 | $0.0043 (N 1) | $0.0043 (N 12) | $0.0043 | always |

### 600 tokens, Decision lineage

| Arm | Accuracy | E per history | Read $ per checkpoint | cpc, N = 1 | cpc as run | cpc if shared | cpc, N unbounded | N* vs full transcript |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| Keyword search (bm25-content) | 0.206 | $0 (local) | $0.0010 | $0.0049 | $0.0049 (N 1) | $0.0049 (N 12) | $0.0049 | always |
| Dense search (dense-content) | 0.094 | $0.0012 | $0.0014 | $0.0268 | $0.0268 (N 1) | $0.0155 (N 12) | $0.0145 | never |
| sm | 0.158 | >= $0.2568 | $0.0012 | >= $1.6290 | >= $0.1425 (N 12) | >= $0.1425 (N 12) | $0.0074 | >= 679.3 |
| Transcript cut to the budget | 0.194 | $0 (no memory) | $0.0012 | $0.0061 | $0.0061 (N 1) | $0.0061 (N 12) | $0.0061 | always |

### 1,200 tokens, Decision lineage

| Arm | Accuracy | E per history | Read $ per checkpoint | cpc, N = 1 | cpc as run | cpc if shared | cpc, N unbounded | N* vs full transcript |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| Keyword search (bm25-content) | 0.206 | $0 (local) | $0.0014 | $0.0068 | $0.0068 (N 1) | $0.0068 (N 12) | $0.0068 | always |
| Dense search (dense-content) | 0.099 | $0.0012 | $0.0019 | $0.0309 | $0.0309 (N 1) | $0.0202 (N 12) | $0.0192 | never |
| sm | 0.217 | >= $0.2568 | $0.0016 | >= $1.1883 | >= $0.1060 (N 12) | >= $0.1060 (N 12) | $0.0076 | >= 533.4 |
| Transcript cut to the budget | 0.160 | $0 (no memory) | $0.0009 | $0.0055 | $0.0055 (N 1) | $0.0055 (N 12) | $0.0055 | always |

### 2,400 tokens, Decision lineage

| Arm | Accuracy | E per history | Read $ per checkpoint | cpc, N = 1 | cpc as run | cpc if shared | cpc, N unbounded | N* vs full transcript |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| Keyword search (bm25-content) | 0.253 | $0 (local) | $0.0021 | $0.0082 | $0.0082 (N 1) | $0.0082 (N 12) | $0.0082 | always |
| Dense search (dense-content) | 0.118 | $0.0012 | $0.0028 | $0.0334 | $0.0334 (N 1) | $0.0245 (N 12) | $0.0237 | never |
| sm | 0.246 | >= $0.2568 | $0.0015 | >= $1.0498 | >= $0.0931 (N 12) | >= $0.0931 (N 12) | $0.0062 | >= 287.2 |
| Transcript cut to the budget | 0.221 | $0 (no memory) | $0.0018 | $0.0083 | $0.0083 (N 1) | $0.0083 (N 12) | $0.0083 | always |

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
