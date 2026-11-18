# Headroom

A world set tests memory only if the full transcript answers it (the ceiling) and keyword
search over what was said does not (the control). `validation/headroom.py` holds the thresholds:
ceiling at least 0.85, control at most 0.40.

## Offline proxy (not a headroom result)

`cogmembench headroom-proxy` is a free screen to run before paying for the measured arms. It
calls no model and no service.

```bash
cogmembench headroom-proxy --scenarios worlds.jsonl --output results/aggregated/proxy-<date> \
  [--retrieval-k 8] [--retrieval-tokens 1200] [--prior-answers gold|none]
```

It writes `PREFIX.json` (`kind: headroom-proxy`) and `PREFIX.md`. For each checkpoint it runs:

- the control: the runner's executor, `automatic-passive` on `bm25-content`, with the same
  k, budget (the world's read budget at recursive reuse), query, as-of time and silent
  observation turns as a measured run;
- the transcript: `transcript-full`, every message said before the checkpoint.

A stand-in provider answers each earlier checkpoint with its gold JSON (`gold`, the default)
or with nothing (`none`). The real control stores the agent's own answers, so `gold` is the
upper bound.

For each gold field it asks whether one retrieved item, or one message, states the value under
natural-v1's rule: the value's words in order, within 6n+10 tokens. Decision lineage uses the
scorer's references and also accepts its alternatives (the bare remediation for `decision`;
"resolved/fixed" with "recovered/healthy" for `outcome`). `knowledge_state`, `basis` and
`count` are labels the agent infers; they are listed but not counted.

Per family (and per stratum, once world recipes exist) it reports transcript containment,
control containment, control given transcript, and a screen:

- `transcript misses a stated answer`: transcript containment below 1.0;
- `likely fails on the control`: control given transcript above 0.40;
- `worth measuring`: otherwise.

The screen is a heuristic. Containment overstates accuracy where the context also holds the
superseded value. It understates accuracy where the agent can infer a value.

Results on the committed worlds, 2026-11-17 (k = 8, 1,200 tokens, gold prior answers):

| Worlds | Family | Transcript | Control given transcript | Measured control | Screen |
|---|---|---:|---:|---:|---|
| bank | bitemporal | 1.00 | 1.00 | 0.94 | likely fails |
| bank | decision lineage | 1.00 | 0.67 | 0.73 | likely fails |
| bank | recursive | 1.00 | 0.77 | 0.68 | likely fails |
| nickname | bitemporal | 1.00 | 0.67 | 0.47 | likely fails |
| nickname | decision lineage | 1.00 | 0.27 | 0.27 | worth measuring |
| nickname | recursive | 1.00 | 0.77 | 0.61 | likely fails |

The screen agrees with the measured control on all six families. `tests/test_headroom_proxy.py`
pins these numbers.
