# Headroom gate verdict: confirmatory held-out run (committed 2026-12-08, before any system score)

This is the gate step of [the confirmatory protocol](efficiency-held-out-confirmatory-20261207-protocol.md).
No MindGraph or Supermemory call had been made on the held-out worlds when it was committed.

## Verdict

The gate was measured on all 48 held-out worlds (four history groups) with the standard controls
at the gate's settings: natural mode, silent observation turns, k 8, 1,200 tokens, reader
`strong-model`, scoring `natural-v3`. There were 0 invalid trials. Report:
[`efficiency-held-out-confirmatory-20261207-gate.md`](efficiency-held-out-confirmatory-20261207-gate.md)
(JSON beside it).

| Stratum | Worlds | Full transcript, lower bound | Best search control, upper bound | Gate |
|---|---:|---:|---:|---|
| medium | 16 | 1.00 | 0.17 (keyword) | passes |
| hard | 16 | 0.96 | 0.21 (keyword) | passes |
| easy | 16 | 0.85 | 0.23 (keyword) | passes; diagnostic only |

**Applying the protocol's rule:** medium and hard both pass, so the primary endpoint uses all 32
medium and hard worlds, 8 per group. Easy passes too, but the protocol never promotes it. It
stays diagnostic.

## Disclosure: the first gate attempt was void

- **What failed.** The first attempt (2026-12-08, 20:49–21:05 UTC) ran `run-controls-v2` with
  `--max-inference-cost-usd 1.00`, the cap set from the command's own estimate of $0.32.
- **Why the estimate was wrong.** It priced only the keyword and dense runs. It left out the
  no-memory and full-transcript conditions that run inside them.
- **What the guard did.** It refuses a call whose conservative upper bound exceeds the remaining
  budget, and that bound is about $0.50 for a 48,000-token transcript. It refused 36 of the 48
  full-transcript calls, so every stratum came out "not measured".
- **What was decided, and when.**
  - Before the second attempt ran, and without reading the first attempt's control scores, the
    run log recorded (21:06:52 UTC) that attempt 1 was void.
  - It also recorded that the whole gate would run once more with a $5 cap and the same
    settings, and that attempt 2 would be used whatever it showed.
- **Where the first attempt is.** It is kept with the run's data and is not used.
- **The defect.** `run-controls-v2`'s estimate leaves out the no-memory and full-transcript
  conditions, so a cap set from it starves the full transcript. It is logged in
  [BACKLOG](../../docs/BACKLOG.md) and does not change this run.

## Order from here

The four groups now run one after another, as the protocol specifies: MindGraph, then
Supermemory, then Supermemory's 64-result replay. The primary test is computed once, after all
four.
