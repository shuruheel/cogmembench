# Budget sweep eff-dl-bedrock-g00

Model strong-model, metric answer_accuracy, 12 worlds in 1 history groups. Read budgets 300, 600, 1,200, 2,400 tokens; k policy fill (k 8, 16, 32, 64).

Truncation rule:

- transcript: whole messages, newest first, counted with count_tokens; a message that would pass min(checkpoint budget, B) is skipped and older ones are still tried (CognitiveAgentTrialExecutor._bounded_prior, the window check-efficiency uses).
- transcript-full: the whole history, 20x to 161x the budget; a ceiling over budget, never the best control.
- stateless and transcript-full run once; every other arm runs at each budget.

## Accuracy by read budget

Each cell is the mean over checkpoints, then mean tokens read per checkpoint. Stateless and the full transcript run once and repeat in every column.

| Arm | 300 | 600 | 1,200 | 2,400 |
|---|---:|---:|---:|---:|
| Keyword search (bm25-content) | 0.14 (267 tok) | 0.17 (513 tok) | 0.14 (999 tok) | 0.28 (2,153 tok) |
| Dense search (dense-content) | 0.09 (300 tok) | 0.05 (590 tok) | 0.07 (1,199 tok) | 0.09 (2,390 tok) |
| Transcript cut to the budget | 0.25 (298 tok) | 0.15 (598 tok) | 0.10 (1,187 tok) | 0.14 (2,387 tok) |
| mg | 0.13 (248 tok) | 0.24 (503 tok) | 0.65 (1,000 tok) | 0.59 (2,000 tok) |
| Stateless (no memory) | 0.00 (0 tok) | 0.00 (0 tok) | 0.00 (0 tok) | 0.00 (0 tok) |
| Full transcript (ceiling, over budget) | 0.95 (48,297 tok) | 0.95 (48,297 tok) | 0.95 (48,297 tok) | 0.95 (48,297 tok) |

### decision_lineage/easy/v2+background+alias+eff20k12 by read budget

| Arm | 300 | 600 | 1,200 | 2,400 |
|---|---:|---:|---:|---:|
| Keyword search (bm25-content) | 0.20 | 0.20 | 0.15 | 0.30 |
| Dense search (dense-content) | 0.05 | 0.05 | 0.15 | 0.15 |
| Transcript cut to the budget | 0.40 | 0.15 | 0.00 | 0.10 |
| mg | 0.25 | 0.35 | 0.55 | 0.55 |
| Stateless (no memory) | 0.00 | 0.00 | 0.00 | 0.00 |
| Full transcript (ceiling, over budget) | 0.85 | 0.85 | 0.85 | 0.85 |

### decision_lineage/hard/v2+background+alias+eff20k12 by read budget

| Arm | 300 | 600 | 1,200 | 2,400 |
|---|---:|---:|---:|---:|
| Keyword search (bm25-content) | 0.14 | 0.14 | 0.14 | 0.25 |
| Dense search (dense-content) | 0.14 | 0.07 | 0.07 | 0.04 |
| Transcript cut to the budget | 0.14 | 0.14 | 0.14 | 0.14 |
| mg | 0.14 | 0.21 | 0.68 | 0.64 |
| Stateless (no memory) | 0.00 | 0.00 | 0.00 | 0.00 |
| Full transcript (ceiling, over budget) | 1.00 | 1.00 | 1.00 | 1.00 |

### decision_lineage/medium/v2+background+alias+eff20k12 by read budget

| Arm | 300 | 600 | 1,200 | 2,400 |
|---|---:|---:|---:|---:|
| Keyword search (bm25-content) | 0.08 | 0.17 | 0.12 | 0.29 |
| Dense search (dense-content) | 0.08 | 0.04 | 0.00 | 0.08 |
| Transcript cut to the budget | 0.21 | 0.17 | 0.17 | 0.17 |
| mg | 0.00 | 0.17 | 0.71 | 0.58 |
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
| mg | 300 | transcript | 1 | -0.119 | [-0.119, -0.119] | 1.000 |
| mg | 600 | bm25-content | 1 | +0.074 | [+0.074, +0.074] | 1.000 |
| mg | 1,200 | bm25-content | 1 | +0.506 | [+0.506, +0.506] | 1.000 |
| mg | 2,400 | bm25-content | 1 | +0.312 | [+0.312, +0.312] | 1.000 |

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

E for mg: server ledger /data/cmb-eff-bedrock-2026-12-03/g00/artifacts/graphs/efficiency-decision_lineage-20261112-g00/eff-dl-bedrock-g00--mg--prefix/llm-usage.jsonl, $16.2624 over 1 ingestion(s); one per history group, shared by its trials.

### Budget-free arms, Decision lineage

| Arm | Accuracy | E per history | Read $ per checkpoint | cpc, N = 1 | cpc as run | cpc if shared | cpc, N unbounded | N* vs full transcript |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| Stateless (no memory) | 0.000 | $0 (no memory) | $0.0006 | no correct answers | no correct answers (N 1) | no correct answers (N 12) | no correct answers | never |
| Full transcript (ceiling, over budget) | 0.950 | $0 (no memory) | $0.0091 | $0.0096 | $0.0096 (N 1) | $0.0096 (N 12) | $0.0096 | reference |

### 300 tokens, Decision lineage

| Arm | Accuracy | E per history | Read $ per checkpoint | cpc, N = 1 | cpc as run | cpc if shared | cpc, N unbounded | N* vs full transcript |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| Keyword search (bm25-content) | 0.142 | $0 (local) | $0.0009 | $0.0065 | $0.0065 (N 1) | $0.0065 (N 12) | $0.0065 | always |
| Dense search (dense-content) | 0.092 | $0.0012 | $0.0011 | $0.0243 | $0.0243 (N 1) | $0.0129 (N 12) | $0.0118 | never |
| mg | 0.131 | $16.2624 | $0.0013 | $124.1959 | $10.3588 (N 12) | $10.3588 (N 12) | $0.0100 | never |
| Transcript cut to the budget | 0.250 | $0 (no memory) | $0.0008 | $0.0034 | $0.0034 (N 1) | $0.0034 (N 12) | $0.0034 | always |

### 600 tokens, Decision lineage

| Arm | Accuracy | E per history | Read $ per checkpoint | cpc, N = 1 | cpc as run | cpc if shared | cpc, N unbounded | N* vs full transcript |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| Keyword search (bm25-content) | 0.170 | $0 (local) | $0.0011 | $0.0066 | $0.0066 (N 1) | $0.0066 (N 12) | $0.0066 | always |
| Dense search (dense-content) | 0.054 | $0.0012 | $0.0013 | $0.0460 | $0.0460 (N 1) | $0.0265 (N 12) | $0.0248 | never |
| mg | 0.244 | $16.2624 | $0.0014 | $66.7505 | $5.5677 (N 12) | $5.5677 (N 12) | $0.0056 | 16,583.6 |
| Transcript cut to the budget | 0.153 | $0 (no memory) | $0.0012 | $0.0080 | $0.0080 (N 1) | $0.0080 (N 12) | $0.0080 | always |

### 1,200 tokens, Decision lineage

| Arm | Accuracy | E per history | Read $ per checkpoint | cpc, N = 1 | cpc as run | cpc if shared | cpc, N unbounded | N* vs full transcript |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| Keyword search (bm25-content) | 0.139 | $0 (local) | $0.0016 | $0.0111 | $0.0111 (N 1) | $0.0111 (N 12) | $0.0111 | never |
| Dense search (dense-content) | 0.074 | $0.0012 | $0.0019 | $0.0413 | $0.0413 (N 1) | $0.0270 (N 12) | $0.0257 | never |
| mg | 0.646 | $16.2624 | $0.0017 | $25.1909 | $2.1016 (N 12) | $2.1016 (N 12) | $0.0026 | 3,576.0 |
| Transcript cut to the budget | 0.103 | $0 (no memory) | $0.0009 | $0.0085 | $0.0085 (N 1) | $0.0085 (N 12) | $0.0085 | always |

### 2,400 tokens, Decision lineage

| Arm | Accuracy | E per history | Read $ per checkpoint | cpc, N = 1 | cpc as run | cpc if shared | cpc, N unbounded | N* vs full transcript |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| Keyword search (bm25-content) | 0.281 | $0 (local) | $0.0023 | $0.0082 | $0.0082 (N 1) | $0.0082 (N 12) | $0.0082 | always |
| Dense search (dense-content) | 0.090 | $0.0012 | $0.0028 | $0.0442 | $0.0442 (N 1) | $0.0324 (N 12) | $0.0313 | never |
| mg | 0.592 | $16.2624 | $0.0026 | $27.4717 | $2.2933 (N 12) | $2.2933 (N 12) | $0.0043 | 5,208.7 |
| Transcript cut to the budget | 0.137 | $0 (no memory) | $0.0018 | $0.0131 | $0.0131 (N 1) | $0.0131 (N 12) | $0.0131 | never |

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
