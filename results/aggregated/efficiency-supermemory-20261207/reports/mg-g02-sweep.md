# Budget sweep eff-dl-bedrock-g02

Model strong-model, metric answer_accuracy, 12 worlds in 1 history groups. Read budgets 300, 600, 1,200, 2,400 tokens; k policy fill (k 8, 16, 32, 64).

Truncation rule:

- transcript: whole messages, newest first, counted with count_tokens; a message that would pass min(checkpoint budget, B) is skipped and older ones are still tried (CognitiveAgentTrialExecutor._bounded_prior, the window check-efficiency uses).
- transcript-full: the whole history, 20x to 161x the budget; a ceiling over budget, never the best control.
- stateless and transcript-full run once; every other arm runs at each budget.

## Accuracy by read budget

Each cell is the mean over checkpoints, then mean tokens read per checkpoint. Stateless and the full transcript run once and repeat in every column.

| Arm | 300 | 600 | 1,200 | 2,400 |
|---|---:|---:|---:|---:|
| Keyword search (bm25-content) | 0.17 (280 tok) | 0.22 (574 tok) | 0.22 (1,063 tok) | 0.27 (2,048 tok) |
| Dense search (dense-content) | 0.08 (299 tok) | 0.07 (589 tok) | 0.11 (1,198 tok) | 0.10 (2,393 tok) |
| Transcript cut to the budget | 0.20 (297 tok) | 0.18 (587 tok) | 0.20 (1,185 tok) | 0.15 (2,385 tok) |
| mg | 0.07 (251 tok) | 0.47 (509 tok) | 0.63 (1,006 tok) | 0.68 (2,022 tok) |
| Stateless (no memory) | 0.00 (0 tok) | 0.00 (0 tok) | 0.00 (0 tok) | 0.00 (0 tok) |
| Full transcript (ceiling, over budget) | 0.94 (48,270 tok) | 0.94 (48,270 tok) | 0.94 (48,270 tok) | 0.94 (48,270 tok) |

### decision_lineage/easy/v2+background+alias+eff20k12 by read budget

| Arm | 300 | 600 | 1,200 | 2,400 |
|---|---:|---:|---:|---:|
| Keyword search (bm25-content) | 0.25 | 0.20 | 0.20 | 0.35 |
| Dense search (dense-content) | 0.05 | 0.10 | 0.10 | 0.20 |
| Transcript cut to the budget | 0.20 | 0.15 | 0.20 | 0.05 |
| mg | 0.10 | 0.60 | 0.80 | 0.70 |
| Stateless (no memory) | 0.00 | 0.00 | 0.00 | 0.00 |
| Full transcript (ceiling, over budget) | 0.85 | 0.85 | 0.85 | 0.85 |

### decision_lineage/hard/v2+background+alias+eff20k12 by read budget

| Arm | 300 | 600 | 1,200 | 2,400 |
|---|---:|---:|---:|---:|
| Keyword search (bm25-content) | 0.14 | 0.29 | 0.29 | 0.29 |
| Dense search (dense-content) | 0.11 | 0.04 | 0.14 | 0.07 |
| Transcript cut to the budget | 0.18 | 0.18 | 0.18 | 0.18 |
| mg | 0.04 | 0.36 | 0.46 | 0.64 |
| Stateless (no memory) | 0.00 | 0.00 | 0.00 | 0.00 |
| Full transcript (ceiling, over budget) | 0.96 | 0.96 | 0.96 | 0.96 |

### decision_lineage/medium/v2+background+alias+eff20k12 by read budget

| Arm | 300 | 600 | 1,200 | 2,400 |
|---|---:|---:|---:|---:|
| Keyword search (bm25-content) | 0.12 | 0.17 | 0.17 | 0.17 |
| Dense search (dense-content) | 0.08 | 0.08 | 0.08 | 0.04 |
| Transcript cut to the budget | 0.21 | 0.21 | 0.21 | 0.21 |
| mg | 0.08 | 0.46 | 0.62 | 0.71 |
| Stateless (no memory) | 0.00 | 0.00 | 0.00 | 0.00 |
| Full transcript (ceiling, over budget) | 1.00 | 1.00 | 1.00 | 1.00 |

## Smallest budget reaching the ceiling

Ceiling: full transcript 0.94; threshold 0.9 x ceiling = 0.84.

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
| mg | 300 | transcript | 1 | -0.123 | [-0.123, -0.123] | 1.000 |
| mg | 600 | bm25-content | 1 | +0.254 | [+0.254, +0.254] | 1.000 |
| mg | 1,200 | bm25-content | 1 | +0.412 | [+0.412, +0.412] | 1.000 |
| mg | 2,400 | bm25-content | 1 | +0.416 | [+0.416, +0.416] | 1.000 |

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

E for mg: server ledger /data/cmb-eff-bedrock-2026-12-03/g02/artifacts/graphs/efficiency-decision_lineage-20261112-g02/eff-dl-bedrock-g02--mg--prefix/llm-usage.jsonl, $16.2992 over 1 ingestion(s); one per history group, shared by its trials.

### Budget-free arms, Decision lineage

| Arm | Accuracy | E per history | Read $ per checkpoint | cpc, N = 1 | cpc as run | cpc if shared | cpc, N unbounded | N* vs full transcript |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| Stateless (no memory) | 0.000 | $0 (no memory) | $0.0006 | no correct answers | no correct answers (N 1) | no correct answers (N 12) | no correct answers | never |
| Full transcript (ceiling, over budget) | 0.938 | $0 (no memory) | $0.0092 | $0.0098 | $0.0098 (N 1) | $0.0098 (N 12) | $0.0098 | reference |

### 300 tokens, Decision lineage

| Arm | Accuracy | E per history | Read $ per checkpoint | cpc, N = 1 | cpc as run | cpc if shared | cpc, N unbounded | N* vs full transcript |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| Keyword search (bm25-content) | 0.173 | $0 (local) | $0.0007 | $0.0042 | $0.0042 (N 1) | $0.0042 (N 12) | $0.0042 | always |
| Dense search (dense-content) | 0.080 | $0.0012 | $0.0011 | $0.0282 | $0.0282 (N 1) | $0.0150 (N 12) | $0.0138 | never |
| mg | 0.073 | $16.2992 | $0.0012 | $223.2445 | $18.6190 (N 12) | $18.6190 (N 12) | $0.0167 | never |
| Transcript cut to the budget | 0.196 | $0 (no memory) | $0.0008 | $0.0042 | $0.0042 (N 1) | $0.0042 (N 12) | $0.0042 | always |

### 600 tokens, Decision lineage

| Arm | Accuracy | E per history | Read $ per checkpoint | cpc, N = 1 | cpc as run | cpc if shared | cpc, N unbounded | N* vs full transcript |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| Keyword search (bm25-content) | 0.217 | $0 (local) | $0.0010 | $0.0045 | $0.0045 (N 1) | $0.0045 (N 12) | $0.0045 | always |
| Dense search (dense-content) | 0.073 | $0.0012 | $0.0013 | $0.0333 | $0.0333 (N 1) | $0.0188 (N 12) | $0.0175 | never |
| mg | 0.472 | $16.2992 | $0.0014 | $34.5478 | $2.8816 (N 12) | $2.8816 (N 12) | $0.0029 | 5,028.9 |
| Transcript cut to the budget | 0.179 | $0 (no memory) | $0.0011 | $0.0061 | $0.0061 (N 1) | $0.0061 (N 12) | $0.0061 | always |

### 1,200 tokens, Decision lineage

| Arm | Accuracy | E per history | Read $ per checkpoint | cpc, N = 1 | cpc as run | cpc if shared | cpc, N unbounded | N* vs full transcript |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| Keyword search (bm25-content) | 0.217 | $0 (local) | $0.0014 | $0.0065 | $0.0065 (N 1) | $0.0065 (N 12) | $0.0065 | always |
| Dense search (dense-content) | 0.109 | $0.0012 | $0.0018 | $0.0275 | $0.0275 (N 1) | $0.0177 (N 12) | $0.0169 | never |
| mg | 0.630 | $16.2992 | $0.0016 | $25.8841 | $2.1594 (N 12) | $2.1594 (N 12) | $0.0026 | 3,597.3 |
| Transcript cut to the budget | 0.196 | $0 (no memory) | $0.0017 | $0.0085 | $0.0085 (N 1) | $0.0085 (N 12) | $0.0085 | always |

### 2,400 tokens, Decision lineage

| Arm | Accuracy | E per history | Read $ per checkpoint | cpc, N = 1 | cpc as run | cpc if shared | cpc, N unbounded | N* vs full transcript |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| Keyword search (bm25-content) | 0.267 | $0 (local) | $0.0021 | $0.0078 | $0.0078 (N 1) | $0.0078 (N 12) | $0.0078 | always |
| Dense search (dense-content) | 0.104 | $0.0012 | $0.0028 | $0.0377 | $0.0377 (N 1) | $0.0276 (N 12) | $0.0267 | never |
| mg | 0.684 | $16.2992 | $0.0025 | $23.8423 | $1.9902 (N 12) | $1.9902 (N 12) | $0.0037 | 3,909.6 |
| Transcript cut to the budget | 0.146 | $0 (no memory) | $0.0010 | $0.0071 | $0.0071 (N 1) | $0.0071 (N 12) | $0.0071 | always |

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
