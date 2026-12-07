# Budget sweep eff-dl-bedrock-g01

Model strong-model, metric answer_accuracy, 12 worlds in 1 history groups. Read budgets 300, 600, 1,200, 2,400 tokens; k policy fill (k 8, 16, 32, 64).

Truncation rule:

- transcript: whole messages, newest first, counted with count_tokens; a message that would pass min(checkpoint budget, B) is skipped and older ones are still tried (CognitiveAgentTrialExecutor._bounded_prior, the window check-efficiency uses).
- transcript-full: the whole history, 20x to 161x the budget; a ceiling over budget, never the best control.
- stateless and transcript-full run once; every other arm runs at each budget.

## Accuracy by read budget

Each cell is the mean over checkpoints, then mean tokens read per checkpoint. Stateless and the full transcript run once and repeat in every column.

| Arm | 300 | 600 | 1,200 | 2,400 |
|---|---:|---:|---:|---:|
| Keyword search (bm25-content) | 0.20 (250 tok) | 0.21 (559 tok) | 0.22 (1,049 tok) | 0.25 (2,029 tok) |
| Dense search (dense-content) | 0.15 (299 tok) | 0.09 (591 tok) | 0.07 (1,198 tok) | 0.12 (2,390 tok) |
| Transcript cut to the budget | 0.19 (298 tok) | 0.19 (588 tok) | 0.14 (1,190 tok) | 0.22 (2,392 tok) |
| mg | 0.08 (247 tok) | 0.42 (506 tok) | 0.71 (1,006 tok) | 0.63 (2,001 tok) |
| Stateless (no memory) | 0.00 (0 tok) | 0.00 (0 tok) | 0.00 (0 tok) | 0.00 (0 tok) |
| Full transcript (ceiling, over budget) | 0.95 (48,288 tok) | 0.95 (48,288 tok) | 0.95 (48,288 tok) | 0.95 (48,288 tok) |

### decision_lineage/easy/v2+background+alias+eff20k12 by read budget

| Arm | 300 | 600 | 1,200 | 2,400 |
|---|---:|---:|---:|---:|
| Keyword search (bm25-content) | 0.25 | 0.20 | 0.20 | 0.20 |
| Dense search (dense-content) | 0.15 | 0.15 | 0.10 | 0.20 |
| Transcript cut to the budget | 0.20 | 0.20 | 0.05 | 0.25 |
| mg | 0.20 | 0.45 | 0.80 | 0.45 |
| Stateless (no memory) | 0.00 | 0.00 | 0.00 | 0.00 |
| Full transcript (ceiling, over budget) | 0.85 | 0.85 | 0.85 | 0.85 |

### decision_lineage/hard/v2+background+alias+eff20k12 by read budget

| Arm | 300 | 600 | 1,200 | 2,400 |
|---|---:|---:|---:|---:|
| Keyword search (bm25-content) | 0.14 | 0.25 | 0.25 | 0.39 |
| Dense search (dense-content) | 0.14 | 0.04 | 0.04 | 0.07 |
| Transcript cut to the budget | 0.21 | 0.21 | 0.21 | 0.21 |
| mg | 0.00 | 0.39 | 0.54 | 0.79 |
| Stateless (no memory) | 0.00 | 0.00 | 0.00 | 0.00 |
| Full transcript (ceiling, over budget) | 1.00 | 1.00 | 1.00 | 1.00 |

### decision_lineage/medium/v2+background+alias+eff20k12 by read budget

| Arm | 300 | 600 | 1,200 | 2,400 |
|---|---:|---:|---:|---:|
| Keyword search (bm25-content) | 0.21 | 0.17 | 0.21 | 0.17 |
| Dense search (dense-content) | 0.17 | 0.08 | 0.08 | 0.08 |
| Transcript cut to the budget | 0.17 | 0.17 | 0.17 | 0.21 |
| mg | 0.04 | 0.42 | 0.79 | 0.67 |
| Stateless (no memory) | 0.00 | 0.00 | 0.00 | 0.00 |
| Full transcript (ceiling, over budget) | 1.00 | 1.00 | 1.00 | 1.00 |

## Smallest budget reaching the ceiling

Ceiling: full transcript 0.95; threshold 0.9 x ceiling = 0.86.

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
| mg | 300 | bm25-content | 1 | -0.120 | [-0.120, -0.120] | 1.000 |
| mg | 600 | bm25-content | 1 | +0.214 | [+0.214, +0.214] | 1.000 |
| mg | 1,200 | bm25-content | 1 | +0.490 | [+0.490, +0.490] | 1.000 |
| mg | 2,400 | bm25-content | 1 | +0.381 | [+0.381, +0.381] | 1.000 |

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

E for mg: server ledger /data/cmb-eff-g01-2026-12-07/mg/artifacts/graphs/efficiency-decision_lineage-20261112-g01/eff-dl-bedrock-g01--mg--prefix/llm-usage.jsonl, $16.3594 over 1 ingestion(s); one per history group, shared by its trials.

### Budget-free arms, Decision lineage

| Arm | Accuracy | E per history | Read $ per checkpoint | cpc, N = 1 | cpc as run | cpc if shared | cpc, N unbounded | N* vs full transcript |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| Stateless (no memory) | 0.000 | $0 (no memory) | $0.0007 | no correct answers | no correct answers (N 1) | no correct answers (N 12) | no correct answers | never |
| Full transcript (ceiling, over budget) | 0.950 | $0 (no memory) | $0.0091 | $0.0096 | $0.0096 (N 1) | $0.0096 (N 12) | $0.0096 | reference |

### 300 tokens, Decision lineage

| Arm | Accuracy | E per history | Read $ per checkpoint | cpc, N = 1 | cpc as run | cpc if shared | cpc, N unbounded | N* vs full transcript |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| Keyword search (bm25-content) | 0.200 | $0 (local) | $0.0009 | $0.0044 | $0.0044 (N 1) | $0.0044 (N 12) | $0.0044 | always |
| Dense search (dense-content) | 0.153 | $0.0012 | $0.0010 | $0.0143 | $0.0143 (N 1) | $0.0074 (N 12) | $0.0068 | 2.7 |
| mg | 0.081 | $16.3594 | $0.0013 | $203.0979 | $16.9397 (N 12) | $16.9397 (N 12) | $0.0162 | never |
| Transcript cut to the budget | 0.194 | $0 (no memory) | $0.0008 | $0.0043 | $0.0043 (N 1) | $0.0043 (N 12) | $0.0043 | always |

### 600 tokens, Decision lineage

| Arm | Accuracy | E per history | Read $ per checkpoint | cpc, N = 1 | cpc as run | cpc if shared | cpc, N unbounded | N* vs full transcript |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| Keyword search (bm25-content) | 0.206 | $0 (local) | $0.0010 | $0.0049 | $0.0049 (N 1) | $0.0049 (N 12) | $0.0049 | always |
| Dense search (dense-content) | 0.090 | $0.0012 | $0.0014 | $0.0283 | $0.0283 (N 1) | $0.0165 (N 12) | $0.0154 | never |
| mg | 0.420 | $16.3594 | $0.0013 | $38.9687 | $3.2502 (N 12) | $3.2502 (N 12) | $0.0031 | 5,965.6 |
| Transcript cut to the budget | 0.194 | $0 (no memory) | $0.0012 | $0.0061 | $0.0061 (N 1) | $0.0061 (N 12) | $0.0061 | always |

### 1,200 tokens, Decision lineage

| Arm | Accuracy | E per history | Read $ per checkpoint | cpc, N = 1 | cpc as run | cpc if shared | cpc, N unbounded | N* vs full transcript |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| Keyword search (bm25-content) | 0.219 | $0 (local) | $0.0014 | $0.0065 | $0.0065 (N 1) | $0.0065 (N 12) | $0.0065 | always |
| Dense search (dense-content) | 0.073 | $0.0012 | $0.0018 | $0.0407 | $0.0407 (N 1) | $0.0261 (N 12) | $0.0248 | never |
| mg | 0.709 | $16.3594 | $0.0017 | $23.0721 | $1.9249 (N 12) | $1.9249 (N 12) | $0.0024 | 3,206.6 |
| Transcript cut to the budget | 0.144 | $0 (no memory) | $0.0010 | $0.0067 | $0.0067 (N 1) | $0.0067 (N 12) | $0.0067 | always |

### 2,400 tokens, Decision lineage

| Arm | Accuracy | E per history | Read $ per checkpoint | cpc, N = 1 | cpc as run | cpc if shared | cpc, N unbounded | N* vs full transcript |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| Keyword search (bm25-content) | 0.253 | $0 (local) | $0.0020 | $0.0079 | $0.0079 (N 1) | $0.0079 (N 12) | $0.0079 | always |
| Dense search (dense-content) | 0.118 | $0.0012 | $0.0029 | $0.0341 | $0.0341 (N 1) | $0.0252 (N 12) | $0.0244 | never |
| mg | 0.634 | $16.3594 | $0.0025 | $25.8022 | $2.1538 (N 12) | $2.1538 (N 12) | $0.0039 | 4,543.2 |
| Transcript cut to the budget | 0.224 | $0 (no memory) | $0.0018 | $0.0082 | $0.0082 (N 1) | $0.0082 (N 12) | $0.0082 | always |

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
