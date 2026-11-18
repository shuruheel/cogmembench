# Headroom gate — measured

Metric `answer_accuracy`, scoring `natural-v2`. The control of a stratum is the better of keyword search (bm25-content) and dense search (dense-content), by mean on the stratum's worlds. A stratum passes when the one-sided 95% lower bound of the full transcript's mean is at least 0.85 and the one-sided 95% upper bound of the control's mean is at most 0.40. Bounds come from a world bootstrap (10000 resamples, seed 1729). Every gating arm must run on every world of the stratum, and the bootstrap needs at least 2 worlds.

Arms:

- stateless: condition stateless (floor; reported, not gated)
- keyword-control: condition automatic-passive on adapter bm25-content
- dense-control: condition automatic-passive on adapter dense-content
- transcript-full: condition transcript-full (ceiling)

| Family | Tier | Recipe | Worlds | Stateless | Keyword | Dense | Control | Control upper | Full transcript | Ceiling lower | Headroom | Gate |
|---|---|---|---:|---:|---:|---:|---|---:|---:|---:|---:|---|
| bitemporal_belief_revision | easy | v2+background+alias+eff20k12 | 12/12 | 0.19 | 0.61 | 0.48 | bm25-content | 0.71 | 0.99 | 0.98 | 0.38 | fails: control (bm25-content) upper bound 0.71 > 0.40 |
| bitemporal_belief_revision | hard | v2+background+alias+eff20k12 | 12/12 | 0.16 | 0.58 | 0.52 | bm25-content | 0.67 | 1.00 | 1.00 | 0.42 | fails: control (bm25-content) upper bound 0.67 > 0.40 |
| bitemporal_belief_revision | medium | v2+background+alias+eff20k12 | 12/12 | 0.19 | 0.56 | 0.50 | bm25-content | 0.65 | 0.97 | 0.94 | 0.41 | fails: control (bm25-content) upper bound 0.65 > 0.40 |
| decision_lineage | easy | v2+background+alias+eff20k12 | 12/12 | 0.00 | 0.18 | 0.07 | bm25-content | 0.20 | 0.87 | 0.82 | 0.68 | fails: ceiling lower bound 0.82 < 0.85 |
| decision_lineage | hard | v2+background+alias+eff20k12 | 12/12 | 0.00 | 0.21 | 0.06 | bm25-content | 0.32 | 1.00 | 1.00 | 0.79 | passes: ceiling lower bound 1.00 >= 0.85, control (bm25-content) upper bound 0.32 <= 0.40 |
| decision_lineage | medium | v2+background+alias+eff20k12 | 12/12 | 0.00 | 0.17 | 0.10 | bm25-content | 0.17 | 0.97 | 0.94 | 0.81 | passes: ceiling lower bound 0.94 >= 0.85, control (bm25-content) upper bound 0.17 <= 0.40 |

Settings of the gating rows (controls and full transcript):

- bitemporal_belief_revision/easy/v2+background+alias+eff20k12: models openrouter/strong-model; observation_turns silent; operating_modes natural
- bitemporal_belief_revision/hard/v2+background+alias+eff20k12: models openrouter/strong-model; observation_turns silent; operating_modes natural
- bitemporal_belief_revision/medium/v2+background+alias+eff20k12: models openrouter/strong-model; observation_turns silent; operating_modes natural
- decision_lineage/easy/v2+background+alias+eff20k12: models openrouter/strong-model; observation_turns silent; operating_modes natural
- decision_lineage/hard/v2+background+alias+eff20k12: models openrouter/strong-model; observation_turns silent; operating_modes natural
- decision_lineage/medium/v2+background+alias+eff20k12: models openrouter/strong-model; observation_turns silent; operating_modes natural

Rows count only in operating mode natural (or unrecorded), observation turns silent, and for the controls k 32 and read budget 1200 tokens.

Excluded rows: 0 invalid, 0 valid without answers, 0 with other settings, 0 duplicates, 72 from other arms, 0 on other worlds.

Result: not every stratum passes.
