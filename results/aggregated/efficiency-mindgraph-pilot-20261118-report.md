# Budget sweep eff-mg-pilot-20261118b

Model strong-model, metric answer_accuracy, 12 worlds in 1 history groups. Read budgets 300, 600, 1,200, 2,400 tokens; k policy fill (k 8, 16, 32, 64).

Truncation rule:

- transcript: whole messages, newest first, counted with count_tokens; a message that would pass min(checkpoint budget, B) is skipped and older ones are still tried (CognitiveAgentTrialExecutor._bounded_prior, the window check-efficiency uses).
- transcript-full: the whole history, 20x to 161x the budget; a ceiling over budget, never the best control.
- stateless and transcript-full run once; every other arm runs at each budget.

## Accuracy by read budget

Each cell is the mean over checkpoints, then mean tokens read per checkpoint. Stateless and the full transcript run once and repeat in every column.

| Arm | 300 | 600 | 1,200 | 2,400 |
|---|---:|---:|---:|---:|
| Keyword search (bm25-content) | 0.20 (250 tok) | 0.21 (559 tok) | 0.21 (1,049 tok) | 0.25 (2,029 tok) |
| Dense search (dense-content) | 0.16 (299 tok) | 0.09 (591 tok) | 0.06 (1,198 tok) | 0.05 (2,390 tok) |
| Transcript cut to the budget | 0.23 (298 tok) | 0.19 (588 tok) | 0.19 (1,190 tok) | 0.27 (2,392 tok) |
| mg | 0.16 (247 tok) | 0.17 (498 tok) | 0.19 (1,034 tok) | 0.17 (2,170 tok) |
| Stateless (no memory) | 0.00 (0 tok) | 0.00 (0 tok) | 0.00 (0 tok) | 0.00 (0 tok) |
| Full transcript (ceiling, over budget) | 0.97 (48,288 tok) | 0.97 (48,288 tok) | 0.97 (48,288 tok) | 0.97 (48,288 tok) |

### decision_lineage/easy/v2+background+alias+eff20k12 by read budget

| Arm | 300 | 600 | 1,200 | 2,400 |
|---|---:|---:|---:|---:|
| Keyword search (bm25-content) | 0.25 | 0.20 | 0.20 | 0.20 |
| Dense search (dense-content) | 0.20 | 0.10 | 0.05 | 0.00 |
| Transcript cut to the budget | 0.30 | 0.20 | 0.20 | 0.35 |
| mg | 0.20 | 0.20 | 0.25 | 0.20 |
| Stateless (no memory) | 0.00 | 0.00 | 0.00 | 0.00 |
| Full transcript (ceiling, over budget) | 0.90 | 0.90 | 0.90 | 0.90 |

### decision_lineage/hard/v2+background+alias+eff20k12 by read budget

| Arm | 300 | 600 | 1,200 | 2,400 |
|---|---:|---:|---:|---:|
| Keyword search (bm25-content) | 0.14 | 0.25 | 0.25 | 0.39 |
| Dense search (dense-content) | 0.11 | 0.04 | 0.04 | 0.07 |
| Transcript cut to the budget | 0.21 | 0.21 | 0.21 | 0.21 |
| mg | 0.11 | 0.14 | 0.14 | 0.14 |
| Stateless (no memory) | 0.00 | 0.00 | 0.00 | 0.00 |
| Full transcript (ceiling, over budget) | 1.00 | 1.00 | 1.00 | 1.00 |

### decision_lineage/medium/v2+background+alias+eff20k12 by read budget

| Arm | 300 | 600 | 1,200 | 2,400 |
|---|---:|---:|---:|---:|
| Keyword search (bm25-content) | 0.21 | 0.17 | 0.17 | 0.17 |
| Dense search (dense-content) | 0.17 | 0.12 | 0.08 | 0.08 |
| Transcript cut to the budget | 0.17 | 0.17 | 0.17 | 0.25 |
| mg | 0.17 | 0.17 | 0.17 | 0.17 |
| Stateless (no memory) | 0.00 | 0.00 | 0.00 | 0.00 |
| Full transcript (ceiling, over budget) | 1.00 | 1.00 | 1.00 | 1.00 |

## Smallest budget reaching the ceiling

Ceiling: full transcript 0.97; threshold 0.9 x ceiling = 0.87.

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
| mg | 300 | transcript | 1 | -0.069 | [-0.069, -0.069] | 1.000 |
| mg | 600 | bm25-content | 1 | -0.036 | [-0.036, -0.036] | 1.000 |
| mg | 1,200 | bm25-content | 1 | -0.019 | [-0.019, -0.019] | 1.000 |
| mg | 2,400 | transcript | 1 | -0.102 | [-0.102, -0.102] | 1.000 |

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
| Full transcript (ceiling, over budget) | 0.967 | $0 (no memory) | $0.0091 | $0.0094 | $0.0094 (N 1) | $0.0094 (N 12) | $0.0094 | reference |

### 300 tokens, Decision lineage

| Arm | Accuracy | E per history | Read $ per checkpoint | cpc, N = 1 | cpc as run | cpc if shared | cpc, N unbounded | N* vs full transcript |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| Keyword search (bm25-content) | 0.200 | $0 (local) | $0.0009 | $0.0044 | $0.0044 (N 1) | $0.0044 (N 12) | $0.0044 | always |
| Dense search (dense-content) | 0.158 | $0.0012 | $0.0011 | $0.0144 | $0.0144 (N 1) | $0.0077 (N 12) | $0.0071 | 3.1 |
| mg | 0.158 | unknown | $0.0008 | unknown | unknown (N 12) | unknown (N 12) | $0.0050 | unknown |
| Transcript cut to the budget | 0.227 | $0 (no memory) | $0.0008 | $0.0037 | $0.0037 (N 1) | $0.0037 (N 12) | $0.0037 | always |

### 600 tokens, Decision lineage

| Arm | Accuracy | E per history | Read $ per checkpoint | cpc, N = 1 | cpc as run | cpc if shared | cpc, N unbounded | N* vs full transcript |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| Keyword search (bm25-content) | 0.206 | $0 (local) | $0.0010 | $0.0048 | $0.0048 (N 1) | $0.0048 (N 12) | $0.0048 | always |
| Dense search (dense-content) | 0.087 | $0.0012 | $0.0014 | $0.0291 | $0.0291 (N 1) | $0.0169 (N 12) | $0.0158 | never |
| mg | 0.170 | unknown | $0.0012 | unknown | unknown (N 12) | unknown (N 12) | $0.0069 | unknown |
| Transcript cut to the budget | 0.194 | $0 (no memory) | $0.0012 | $0.0062 | $0.0062 (N 1) | $0.0062 (N 12) | $0.0062 | always |

### 1,200 tokens, Decision lineage

| Arm | Accuracy | E per history | Read $ per checkpoint | cpc, N = 1 | cpc as run | cpc if shared | cpc, N unbounded | N* vs full transcript |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| Keyword search (bm25-content) | 0.206 | $0 (local) | $0.0014 | $0.0070 | $0.0070 (N 1) | $0.0070 (N 12) | $0.0070 | always |
| Dense search (dense-content) | 0.056 | $0.0012 | $0.0019 | $0.0544 | $0.0544 (N 1) | $0.0356 (N 12) | $0.0339 | never |
| mg | 0.187 | unknown | $0.0017 | unknown | unknown (N 12) | unknown (N 12) | $0.0089 | unknown |
| Transcript cut to the budget | 0.194 | $0 (no memory) | $0.0009 | $0.0045 | $0.0045 (N 1) | $0.0045 (N 12) | $0.0045 | always |

### 2,400 tokens, Decision lineage

| Arm | Accuracy | E per history | Read $ per checkpoint | cpc, N = 1 | cpc as run | cpc if shared | cpc, N unbounded | N* vs full transcript |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| Keyword search (bm25-content) | 0.253 | $0 (local) | $0.0023 | $0.0089 | $0.0089 (N 1) | $0.0089 (N 12) | $0.0089 | always |
| Dense search (dense-content) | 0.052 | $0.0012 | $0.0029 | $0.0779 | $0.0779 (N 1) | $0.0574 (N 12) | $0.0555 | never |
| mg | 0.170 | unknown | $0.0024 | unknown | unknown (N 12) | unknown (N 12) | $0.0140 | unknown |
| Transcript cut to the budget | 0.271 | $0 (no memory) | $0.0018 | $0.0068 | $0.0068 (N 1) | $0.0068 (N 12) | $0.0068 | always |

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
