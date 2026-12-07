# Budget sweep eff-controls-20261118

Model strong-model, metric answer_accuracy, 72 worlds in 6 history groups. Read budgets 300, 600, 1,200, 2,400 tokens; k policy fill (k 8, 16, 32, 64).

Truncation rule:

- transcript: whole messages, newest first, counted with count_tokens; a message that would pass min(checkpoint budget, B) is skipped and older ones are still tried (CognitiveAgentTrialExecutor._bounded_prior, the window check-efficiency uses).
- transcript-full: the whole history, 20x to 161x the budget; a ceiling over budget, never the best control.
- stateless and transcript-full run once; every other arm runs at each budget.

## Accuracy by read budget

Each cell is the mean over checkpoints, then mean tokens read per checkpoint. Stateless and the full transcript run once and repeat in every column.

| Arm | 300 | 600 | 1,200 | 2,400 |
|---|---:|---:|---:|---:|
| Keyword search (bm25-content) | 0.50 (266 tok) | 0.51 (502 tok) | 0.54 (985 tok) | 0.54 (1,961 tok) |
| Dense search (dense-content) | 0.44 (276 tok) | 0.41 (545 tok) | 0.45 (1,085 tok) | 0.49 (2,163 tok) |
| Transcript cut to the budget | 0.27 (293 tok) | 0.27 (594 tok) | 0.23 (1,191 tok) | 0.23 (2,392 tok) |
| Stateless (no memory) | 0.18 (0 tok) | 0.18 (0 tok) | 0.18 (0 tok) | 0.18 (0 tok) |
| Full transcript (ceiling, over budget) | 0.98 (48,277 tok) | 0.98 (48,277 tok) | 0.98 (48,277 tok) | 0.98 (48,277 tok) |

### bitemporal_belief_revision/easy/v2+background+alias+eff20k12 by read budget

| Arm | 300 | 600 | 1,200 | 2,400 |
|---|---:|---:|---:|---:|
| Keyword search (bm25-content) | 0.59 | 0.62 | 0.69 | 0.61 |
| Dense search (dense-content) | 0.55 | 0.55 | 0.54 | 0.60 |
| Transcript cut to the budget | 0.29 | 0.30 | 0.25 | 0.23 |
| Stateless (no memory) | 0.25 | 0.25 | 0.25 | 0.25 |
| Full transcript (ceiling, over budget) | 0.99 | 0.99 | 0.99 | 0.99 |

### bitemporal_belief_revision/hard/v2+background+alias+eff20k12 by read budget

| Arm | 300 | 600 | 1,200 | 2,400 |
|---|---:|---:|---:|---:|
| Keyword search (bm25-content) | 0.62 | 0.64 | 0.64 | 0.69 |
| Dense search (dense-content) | 0.56 | 0.52 | 0.58 | 0.59 |
| Transcript cut to the budget | 0.31 | 0.27 | 0.24 | 0.25 |
| Stateless (no memory) | 0.21 | 0.21 | 0.21 | 0.21 |
| Full transcript (ceiling, over budget) | 1.00 | 1.00 | 1.00 | 1.00 |

### bitemporal_belief_revision/medium/v2+background+alias+eff20k12 by read budget

| Arm | 300 | 600 | 1,200 | 2,400 |
|---|---:|---:|---:|---:|
| Keyword search (bm25-content) | 0.61 | 0.60 | 0.64 | 0.64 |
| Dense search (dense-content) | 0.55 | 0.53 | 0.58 | 0.68 |
| Transcript cut to the budget | 0.26 | 0.32 | 0.28 | 0.25 |
| Stateless (no memory) | 0.25 | 0.25 | 0.25 | 0.25 |
| Full transcript (ceiling, over budget) | 0.96 | 0.96 | 0.96 | 0.96 |

### decision_lineage/easy/v2+background+alias+eff20k12 by read budget

| Arm | 300 | 600 | 1,200 | 2,400 |
|---|---:|---:|---:|---:|
| Keyword search (bm25-content) | 0.20 | 0.18 | 0.18 | 0.22 |
| Dense search (dense-content) | 0.10 | 0.09 | 0.07 | 0.17 |
| Transcript cut to the budget | 0.25 | 0.18 | 0.12 | 0.18 |
| Stateless (no memory) | 0.00 | 0.00 | 0.00 | 0.00 |
| Full transcript (ceiling, over budget) | 0.87 | 0.87 | 0.87 | 0.87 |

### decision_lineage/hard/v2+background+alias+eff20k12 by read budget

| Arm | 300 | 600 | 1,200 | 2,400 |
|---|---:|---:|---:|---:|
| Keyword search (bm25-content) | 0.13 | 0.21 | 0.21 | 0.33 |
| Dense search (dense-content) | 0.10 | 0.04 | 0.06 | 0.08 |
| Transcript cut to the budget | 0.19 | 0.18 | 0.19 | 0.19 |
| Stateless (no memory) | 0.00 | 0.00 | 0.00 | 0.00 |
| Full transcript (ceiling, over budget) | 1.00 | 1.00 | 1.00 | 1.00 |

### decision_lineage/medium/v2+background+alias+eff20k12 by read budget

| Arm | 300 | 600 | 1,200 | 2,400 |
|---|---:|---:|---:|---:|
| Keyword search (bm25-content) | 0.17 | 0.12 | 0.17 | 0.17 |
| Dense search (dense-content) | 0.12 | 0.04 | 0.10 | 0.07 |
| Transcript cut to the budget | 0.18 | 0.18 | 0.18 | 0.21 |
| Stateless (no memory) | 0.00 | 0.00 | 0.00 | 0.00 |
| Full transcript (ceiling, over budget) | 0.97 | 0.97 | 0.97 | 0.97 |

## Smallest budget reaching the ceiling

Ceiling: full transcript 0.98; threshold 0.9 x ceiling = 0.88.

| Arm | Smallest budget |
|---|---:|
| Keyword search (bm25-content) | not reached |
| Dense search (dense-content) | not reached |
| Transcript cut to the budget | not reached |

## Keyword search at or under 0.40

The headroom gate stays at k 8 and 1,200 tokens; the keyword line here is information only.

| Budget | bm25-content <= screen |
|---|---:|
| 300 | no |
| 600 | no |
| 1,200 | no |
| 2,400 | no |

## Cost per correct answer, amortised

E is one ingestion of the history; r is agent dollars per scored checkpoint. cpc(N) = (E + N r) / (N acc). As run, each trial ingests once and answers its own checkpoints; if shared, one ingestion serves every member of the history group. N* is the reads per ingestion past which the arm costs less per correct answer than the full transcript (E = 0). Metric answer_accuracy.

### Budget-free arms, Bitemporal

| Arm | Accuracy | E per history | Read $ per checkpoint | cpc, N = 1 | cpc as run | cpc if shared | cpc, N unbounded | N* vs full transcript |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| Stateless (no memory) | 0.238 | $0 (no memory) | $0.0002 | $0.0010 | $0.0010 (N 3) | $0.0010 (N 36) | $0.0010 | always |
| Full transcript (ceiling, over budget) | 0.985 | $0 (no memory) | $0.0064 | $0.0065 | $0.0065 (N 3) | $0.0065 (N 36) | $0.0065 | reference |

### Budget-free arms, Decision lineage

| Arm | Accuracy | E per history | Read $ per checkpoint | cpc, N = 1 | cpc as run | cpc if shared | cpc, N unbounded | N* vs full transcript |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| Stateless (no memory) | 0.000 | $0 (no memory) | $0.0006 | no correct answers | no correct answers (N 1) | no correct answers (N 12) | no correct answers | never |
| Full transcript (ceiling, over budget) | 0.946 | $0 (no memory) | $0.0103 | $0.0109 | $0.0109 (N 1) | $0.0109 (N 12) | $0.0109 | reference |

### 300 tokens, Bitemporal

| Arm | Accuracy | E per history | Read $ per checkpoint | cpc, N = 1 | cpc as run | cpc if shared | cpc, N unbounded | N* vs full transcript |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| Keyword search (bm25-content) | 0.605 | $0 (local) | $0.0005 | $0.0008 | $0.0008 (N 3) | $0.0008 (N 36) | $0.0008 | always |
| Dense search (dense-content) | 0.554 | $0.0011 | $0.0005 | $0.0029 | $0.0015 (N 3) | $0.0009 (N 36) | $0.0009 | 0.4 |
| Transcript cut to the budget | 0.287 | $0 (no memory) | $0.0005 | $0.0017 | $0.0017 (N 3) | $0.0017 (N 36) | $0.0017 | always |

### 300 tokens, Decision lineage

| Arm | Accuracy | E per history | Read $ per checkpoint | cpc, N = 1 | cpc as run | cpc if shared | cpc, N unbounded | N* vs full transcript |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| Keyword search (bm25-content) | 0.166 | $0 (local) | $0.0008 | $0.0049 | $0.0049 (N 1) | $0.0049 (N 12) | $0.0049 | always |
| Dense search (dense-content) | 0.107 | $0.0012 | $0.0011 | $0.0212 | $0.0212 (N 1) | $0.0113 (N 12) | $0.0104 | 21.0 |
| Transcript cut to the budget | 0.207 | $0 (no memory) | $0.0008 | $0.0041 | $0.0041 (N 1) | $0.0041 (N 12) | $0.0041 | always |

### 600 tokens, Bitemporal

| Arm | Accuracy | E per history | Read $ per checkpoint | cpc, N = 1 | cpc as run | cpc if shared | cpc, N unbounded | N* vs full transcript |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| Keyword search (bm25-content) | 0.619 | $0 (local) | $0.0007 | $0.0011 | $0.0011 (N 3) | $0.0011 (N 36) | $0.0011 | always |
| Dense search (dense-content) | 0.533 | $0.0011 | $0.0007 | $0.0035 | $0.0020 (N 3) | $0.0014 (N 36) | $0.0013 | 0.4 |
| Transcript cut to the budget | 0.298 | $0 (no memory) | $0.0008 | $0.0026 | $0.0026 (N 3) | $0.0026 (N 36) | $0.0026 | always |

### 600 tokens, Decision lineage

| Arm | Accuracy | E per history | Read $ per checkpoint | cpc, N = 1 | cpc as run | cpc if shared | cpc, N unbounded | N* vs full transcript |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| Keyword search (bm25-content) | 0.174 | $0 (local) | $0.0010 | $0.0060 | $0.0060 (N 1) | $0.0060 (N 12) | $0.0060 | always |
| Dense search (dense-content) | 0.052 | $0.0012 | $0.0013 | $0.0478 | $0.0478 (N 1) | $0.0276 (N 12) | $0.0258 | never |
| Transcript cut to the budget | 0.181 | $0 (no memory) | $0.0012 | $0.0065 | $0.0065 (N 1) | $0.0065 (N 12) | $0.0065 | always |

### 1,200 tokens, Bitemporal

| Arm | Accuracy | E per history | Read $ per checkpoint | cpc, N = 1 | cpc as run | cpc if shared | cpc, N unbounded | N* vs full transcript |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| Keyword search (bm25-content) | 0.657 | $0 (local) | $0.0011 | $0.0016 | $0.0016 (N 3) | $0.0016 (N 36) | $0.0016 | always |
| Dense search (dense-content) | 0.569 | $0.0011 | $0.0012 | $0.0041 | $0.0027 (N 3) | $0.0021 (N 36) | $0.0020 | 0.5 |
| Transcript cut to the budget | 0.253 | $0 (no memory) | $0.0013 | $0.0053 | $0.0053 (N 3) | $0.0053 (N 36) | $0.0053 | always |

### 1,200 tokens, Decision lineage

| Arm | Accuracy | E per history | Read $ per checkpoint | cpc, N = 1 | cpc as run | cpc if shared | cpc, N unbounded | N* vs full transcript |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| Keyword search (bm25-content) | 0.188 | $0 (local) | $0.0015 | $0.0078 | $0.0078 (N 1) | $0.0078 (N 12) | $0.0078 | always |
| Dense search (dense-content) | 0.074 | $0.0012 | $0.0019 | $0.0405 | $0.0405 (N 1) | $0.0263 (N 12) | $0.0250 | never |
| Transcript cut to the budget | 0.163 | $0 (no memory) | $0.0012 | $0.0075 | $0.0075 (N 1) | $0.0075 (N 12) | $0.0075 | always |

### 2,400 tokens, Bitemporal

| Arm | Accuracy | E per history | Read $ per checkpoint | cpc, N = 1 | cpc as run | cpc if shared | cpc, N unbounded | N* vs full transcript |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| Keyword search (bm25-content) | 0.644 | $0 (local) | $0.0019 | $0.0030 | $0.0030 (N 3) | $0.0030 (N 36) | $0.0030 | always |
| Dense search (dense-content) | 0.623 | $0.0011 | $0.0021 | $0.0052 | $0.0040 (N 3) | $0.0034 (N 36) | $0.0033 | 0.6 |
| Transcript cut to the budget | 0.247 | $0 (no memory) | $0.0013 | $0.0052 | $0.0052 (N 3) | $0.0052 (N 36) | $0.0052 | always |

### 2,400 tokens, Decision lineage

| Arm | Accuracy | E per history | Read $ per checkpoint | cpc, N = 1 | cpc as run | cpc if shared | cpc, N unbounded | N* vs full transcript |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| Keyword search (bm25-content) | 0.239 | $0 (local) | $0.0024 | $0.0098 | $0.0098 (N 1) | $0.0098 (N 12) | $0.0098 | always |
| Dense search (dense-content) | 0.106 | $0.0012 | $0.0028 | $0.0371 | $0.0371 (N 1) | $0.0272 (N 12) | $0.0263 | never |
| Transcript cut to the budget | 0.194 | $0 (no memory) | $0.0016 | $0.0080 | $0.0080 (N 1) | $0.0080 (N 12) | $0.0080 | always |

## Warnings

- at 300, 600, 1200, 2400: bitemporal_belief_revision mixes 3 recipe strata; its by_family cells are split by stratum, never averaged together
- at 300, 600, 1200, 2400: decision_lineage mixes 3 recipe strata; its by_family cells are split by stratum, never averaged together
- at 300, 600, 1200, 2400: headroom gate: stratum bitemporal_belief_revision/easy/v2+background+alias+eff20k12 not measured: bm25-content not run on 12 of 12 worlds; dense-content not run on 12 of 12 worlds; system-minus-control differences there cannot separate memory from search
- at 300, 600, 1200, 2400: headroom gate: stratum bitemporal_belief_revision/hard/v2+background+alias+eff20k12 not measured: bm25-content not run on 12 of 12 worlds; dense-content not run on 12 of 12 worlds; system-minus-control differences there cannot separate memory from search
- at 300, 600, 1200, 2400: headroom gate: stratum bitemporal_belief_revision/medium/v2+background+alias+eff20k12 not measured: bm25-content not run on 12 of 12 worlds; dense-content not run on 12 of 12 worlds; system-minus-control differences there cannot separate memory from search
- at 300, 600, 1200, 2400: headroom gate: stratum decision_lineage/easy/v2+background+alias+eff20k12 not measured: bm25-content not run on 12 of 12 worlds; dense-content not run on 12 of 12 worlds; system-minus-control differences there cannot separate memory from search
- at 300, 600, 1200, 2400: headroom gate: stratum decision_lineage/hard/v2+background+alias+eff20k12 not measured: bm25-content not run on 12 of 12 worlds; dense-content not run on 12 of 12 worlds; system-minus-control differences there cannot separate memory from search
- at 300, 600, 1200, 2400: headroom gate: stratum decision_lineage/medium/v2+background+alias+eff20k12 not measured: bm25-content not run on 12 of 12 worlds; dense-content not run on 12 of 12 worlds; system-minus-control differences there cannot separate memory from search
- at 600: dense-content: no valid trial on 7 world(s); its means leave them out
