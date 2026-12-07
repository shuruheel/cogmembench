# Budget sweep eff-dl-sm-g02

Model strong-model, metric answer_accuracy, 12 worlds in 1 history groups. Read budgets 300, 600, 1,200, 2,400 tokens; k policy fill (k 8, 16, 32, 64).

Truncation rule:

- transcript: whole messages, newest first, counted with count_tokens; a message that would pass min(checkpoint budget, B) is skipped and older ones are still tried (CognitiveAgentTrialExecutor._bounded_prior, the window check-efficiency uses).
- transcript-full: the whole history, 20x to 161x the budget; a ceiling over budget, never the best control.
- stateless and transcript-full run once; every other arm runs at each budget.

## Accuracy by read budget

Each cell is the mean over checkpoints, then mean tokens read per checkpoint. Stateless and the full transcript run once and repeat in every column.

| Arm | 300 | 600 | 1,200 | 2,400 |
|---|---:|---:|---:|---:|
| Keyword search (bm25-content) | 0.17 (280 tok) | 0.21 (574 tok) | 0.20 (1,063 tok) | 0.25 (2,048 tok) |
| Dense search (dense-content) | 0.14 (299 tok) | 0.07 (589 tok) | 0.10 (1,198 tok) | 0.09 (2,393 tok) |
| Transcript cut to the budget | 0.20 (297 tok) | 0.20 (587 tok) | 0.18 (1,185 tok) | 0.14 (2,385 tok) |
| sm | 0.23 (282 tok) | 0.20 (579 tok) | 0.21 (1,174 tok) | 0.27 (2,368 tok) |
| Stateless (no memory) | 0.00 (0 tok) | 0.00 (0 tok) | 0.00 (0 tok) | 0.00 (0 tok) |
| Full transcript (ceiling, over budget) | 0.97 (48,270 tok) | 0.97 (48,270 tok) | 0.97 (48,270 tok) | 0.97 (48,270 tok) |

### decision_lineage/easy/v2+background+alias+eff20k12 by read budget

| Arm | 300 | 600 | 1,200 | 2,400 |
|---|---:|---:|---:|---:|
| Keyword search (bm25-content) | 0.20 | 0.20 | 0.15 | 0.30 |
| Dense search (dense-content) | 0.10 | 0.05 | 0.10 | 0.15 |
| Transcript cut to the budget | 0.20 | 0.20 | 0.20 | 0.10 |
| sm | 0.35 | 0.25 | 0.15 | 0.30 |
| Stateless (no memory) | 0.00 | 0.00 | 0.00 | 0.00 |
| Full transcript (ceiling, over budget) | 0.90 | 0.90 | 0.90 | 0.90 |

### decision_lineage/hard/v2+background+alias+eff20k12 by read budget

| Arm | 300 | 600 | 1,200 | 2,400 |
|---|---:|---:|---:|---:|
| Keyword search (bm25-content) | 0.14 | 0.25 | 0.29 | 0.29 |
| Dense search (dense-content) | 0.14 | 0.04 | 0.11 | 0.04 |
| Transcript cut to the budget | 0.18 | 0.18 | 0.18 | 0.14 |
| sm | 0.18 | 0.18 | 0.18 | 0.25 |
| Stateless (no memory) | 0.00 | 0.00 | 0.00 | 0.00 |
| Full transcript (ceiling, over budget) | 1.00 | 1.00 | 1.00 | 1.00 |

### decision_lineage/medium/v2+background+alias+eff20k12 by read budget

| Arm | 300 | 600 | 1,200 | 2,400 |
|---|---:|---:|---:|---:|
| Keyword search (bm25-content) | 0.17 | 0.17 | 0.17 | 0.17 |
| Dense search (dense-content) | 0.17 | 0.12 | 0.08 | 0.08 |
| Transcript cut to the budget | 0.21 | 0.21 | 0.17 | 0.17 |
| sm | 0.17 | 0.17 | 0.29 | 0.25 |
| Stateless (no memory) | 0.00 | 0.00 | 0.00 | 0.00 |
| Full transcript (ceiling, over budget) | 1.00 | 1.00 | 1.00 | 1.00 |

## Smallest budget reaching the ceiling

Ceiling: full transcript 0.97; threshold 0.9 x ceiling = 0.87.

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
| sm | 300 | transcript | 1 | +0.036 | [+0.036, +0.036] | 1.000 |
| sm | 600 | bm25-content | 1 | -0.007 | [-0.007, -0.007] | 1.000 |
| sm | 1,200 | bm25-content | 1 | +0.006 | [+0.006, +0.006] | 1.000 |
| sm | 2,400 | bm25-content | 1 | +0.016 | [+0.016, +0.016] | 1.000 |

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
| Stateless (no memory) | 0.000 | $0 (no memory) | $0.0005 | no correct answers | no correct answers (N 1) | no correct answers (N 12) | no correct answers | never |
| Full transcript (ceiling, over budget) | 0.967 | $0 (no memory) | $0.0092 | $0.0095 | $0.0095 (N 1) | $0.0095 (N 12) | $0.0095 | reference |

### 300 tokens, Decision lineage

| Arm | Accuracy | E per history | Read $ per checkpoint | cpc, N = 1 | cpc as run | cpc if shared | cpc, N unbounded | N* vs full transcript |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| Keyword search (bm25-content) | 0.170 | $0 (local) | $0.0007 | $0.0043 | $0.0043 (N 1) | $0.0043 (N 12) | $0.0043 | always |
| Dense search (dense-content) | 0.137 | $0.0012 | $0.0011 | $0.0164 | $0.0164 (N 1) | $0.0086 (N 12) | $0.0079 | 5.4 |
| sm | 0.232 | >= $0.2567 | $0.0011 | >= $1.1123 | >= $0.0971 (N 12) | >= $0.0971 (N 12) | $0.0048 | >= 235.6 |
| Transcript cut to the budget | 0.196 | $0 (no memory) | $0.0008 | $0.0043 | $0.0043 (N 1) | $0.0043 (N 12) | $0.0043 | always |

### 600 tokens, Decision lineage

| Arm | Accuracy | E per history | Read $ per checkpoint | cpc, N = 1 | cpc as run | cpc if shared | cpc, N unbounded | N* vs full transcript |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| Keyword search (bm25-content) | 0.206 | $0 (local) | $0.0010 | $0.0047 | $0.0047 (N 1) | $0.0047 (N 12) | $0.0047 | always |
| Dense search (dense-content) | 0.070 | $0.0012 | $0.0013 | $0.0349 | $0.0349 (N 1) | $0.0198 (N 12) | $0.0185 | never |
| sm | 0.198 | >= $0.2567 | $0.0014 | >= $1.3006 | >= $0.1147 (N 12) | >= $0.1147 (N 12) | $0.0069 | >= 511.5 |
| Transcript cut to the budget | 0.196 | $0 (no memory) | $0.0011 | $0.0055 | $0.0055 (N 1) | $0.0055 (N 12) | $0.0055 | always |

### 1,200 tokens, Decision lineage

| Arm | Accuracy | E per history | Read $ per checkpoint | cpc, N = 1 | cpc as run | cpc if shared | cpc, N unbounded | N* vs full transcript |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| Keyword search (bm25-content) | 0.201 | $0 (local) | $0.0014 | $0.0070 | $0.0070 (N 1) | $0.0070 (N 12) | $0.0070 | always |
| Dense search (dense-content) | 0.097 | $0.0012 | $0.0018 | $0.0304 | $0.0304 (N 1) | $0.0195 (N 12) | $0.0185 | never |
| sm | 0.207 | >= $0.2567 | $0.0018 | >= $1.2504 | >= $0.1124 (N 12) | >= $0.1124 (N 12) | $0.0089 | >= 2,166.5 |
| Transcript cut to the budget | 0.182 | $0 (no memory) | $0.0017 | $0.0092 | $0.0092 (N 1) | $0.0092 (N 12) | $0.0092 | always |

### 2,400 tokens, Decision lineage

| Arm | Accuracy | E per history | Read $ per checkpoint | cpc, N = 1 | cpc as run | cpc if shared | cpc, N unbounded | N* vs full transcript |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| Keyword search (bm25-content) | 0.251 | $0 (local) | $0.0022 | $0.0087 | $0.0087 (N 1) | $0.0087 (N 12) | $0.0087 | always |
| Dense search (dense-content) | 0.090 | $0.0012 | $0.0028 | $0.0437 | $0.0437 (N 1) | $0.0319 (N 12) | $0.0309 | never |
| sm | 0.267 | >= $0.2567 | $0.0017 | >= $0.9688 | >= $0.0865 (N 12) | >= $0.0865 (N 12) | $0.0063 | >= 301.9 |
| Transcript cut to the budget | 0.137 | $0 (no memory) | $0.0011 | $0.0078 | $0.0078 (N 1) | $0.0078 (N 12) | $0.0078 | always |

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
