# Closure-review manifest: subject-resolution execution qualification (2026-11-14)

Written by the controller. The reviewer wrote only `closure.md`. No receipt was written or changed. `execution-qualification.json` still has `verdict: PENDING` (sha256 `7629b3b9…e4c5`, the same before and after), and the draft `manifest.json` still has `qualified: false`.

## Run

| Field | Value |
|---|---|
| Workflow run ID | `wf_bc183ed4-ae2` (task `wdk0picl9`) |
| Agents | exactly 1: "experiment-reviewer (closure)" (workflow-subagent, spawnDepth 1). The prompt banned subagents. The workflow usage reports agent_count 1 and no errors. |
| Model | `opus` → `claude-opus-5-5` (from the agent meta.json) |
| Effort | `high` (set explicitly in the agent() call) |
| Tool uses / tokens / duration | 12 of the 14-call cap / 100,813 subagent tokens / 276.7 s |
| Role sources | `~/.codex/agents/experiment-reviewer.toml` sha256 `43487b8ef92ecc87a214bc04c8e4dc21e458202f5a58e50d856effefc6826a25`; `~/.codex/skills/experiment-integrity/SKILL.md` sha256 `69c0ae7df5e5a8248812dbe06b88324863d8149741dfd84c1ce72452b8ae619e` (unchanged since the first review) |
| Reviewed report | `review.md` sha256 `47021e03d72971f8557127845d454594d3146907f56895e5e57fdcfcc23ed34c` (unchanged) |
| Closure report | `/private/tmp/subject-resolution-execution-20261114/closure.md` sha256 `4a332758a0e84221c04b8e7ff93952094d42550c23ef4572496e6d02f4532b8e` (110 lines, `status: COMPLETE`) |
| Verdict | **READY** for frozen execution under the approved $3 cap. This is a forecast, not a guarantee, and makes no efficacy claim. |

## Dispositions (summary; the full text with file:line evidence is in closure.md)

| ID | Status | Key evidence |
|---|---|---|
| D1 reservation headroom | CLOSED | Repricing the hash-bound raw rows reproduces .56654/.57697/.57146 per world; scaled by 25/61 the maximum is .236462. The largest single reservation is 147,296 µ$. Per world: .45 + .147296 = .597296 < .65. Total: 2.841888 < 3.00. A world can spend about $0.503 before the cap stops it, 2.13× the scaled maximum. |
| D2 retries | CLOSED | The protocol says zero retries; the old allowance is labelled historical; the manifest sets transport_retries=0. Leftover: the ledger docstring at subject_resolution.py:495 still mentions one retry. |
| L1 reader routing | CLOSED | Both copies of the reader routing have ignore flex/fast, only openai, and max_price .75/4.5. The validator allows `ignore` and checks that the copies match. |
| L2 sentinels | CLOSED | 3 hash-bound sentinels run through the gateway before generation; a failure is a permanent stop; Haiku is explicitly untested. |
| L3 answer bounds | CLOSED | All 72 requests are checked before the answer gateway starts; all-answer-bounds.json is written; the sealing review is still enforced. |
| L4 inventory | CLOSED | 82 files / 569 signatures. The archive has 34 SHA-named members covering every scratch entry; its hash 71f44857 matches the manifest. |
| Credential isolation / Cargo locks / no-bypass / inventory binding / candidate frozen | CLOSED | Covered in closure.md: all 18 manifest artifact hashes match the files on disk; candidate RS 1dfc90d / engine 99a87cd is unchanged. |

**New regression (LOW):** `subject_gateway.py:89-90` records the embedding sentinel under the `embedding` category instead of `sentinel`. The ledger's 3-sentinel limit (`subject_resolution.py:566`) therefore counts only the two chat sentinels. Cost is about 26 µ$ from the shared protected reserve, so the cap is not at risk.

**Forecast limitations:**
- The $0.45 per-world figure is a linear 61→25-write scaling of lower-bound telemetry. It forecasts cost and does not guarantee every world completes; the terminal cap stop still applies.
- Whether OpenRouter honours the ignore list is not verified offline. The sealing reviewer should read the served tier and cost in sentinel-2.json.
- The Haiku route is untested, and the sentinels do not use the exact extraction request shape.
- The 19 targeted tests and runtime_tree were reported by the owner and not re-run.

**Fail-closed precondition (not a blocker for the verdict):** the receipt still carries stale `protocol_sha 2c469a53…` and `runtime_tree 10a8e68f…`. Before `checked_manifest` (`subject_runner.py:307-314`) will pass, the receipt must be reassembled with protocol `646a9ddc…`, the verified runtime-tree hash and the `independent_review` hash. The raw directory is untracked in git, so the manifest hashes are its only provenance.

## Identity

- HEAD `96b514d2fa589169a2d8cda8064369e562f43551` ("Account for extraction reservation headroom and pin the standard reader") on top of base `2d82d78`. The owner's fixes are committed there; the only uncommitted path is the untracked raw directory.
- Fix diff `git diff 2d82d78`: `controller/pre-closure.diff` sha256 `0e7b9ba1f4f20ae3b01c2b0ff2aaac94f48fce7b1162be8bd277df29368352ee`. It was recomputed after the review and is identical.
- Protocol `docs/plans/subject-resolution-heldout-2026-11-13.md` sha256 `646a9ddcae7cc6cb3e61e25bfb7d5bf7b4a21a1b5fa8f57d836f01ff40ff0d65` (the receipt still records the earlier `2c469a53…`).
- Candidate: RS `1dfc90d949a92982e63ac80a838e6feac53068d6` / engine `99a87cd` (0.19.2), unchanged.

## Current artifact hashes (sha256; identical in the pre- and post-closure snapshots, `controller/{pre,post}-closure-hashes.txt`)

| Artifact | sha256 |
|---|---|
| experiments/subject_gateway.py | `57f8d4c7bd0e5bb0793508b607472b30a6482c233cb9e5e4d1f96df8ae012a20` |
| experiments/subject_resolution.py | `4bb3ae2576c67ba3f3f384c2594e3a4126759700aba1f10e8a9e9b4d3202b714` |
| experiments/subject_runner.py | `976b2aff4341ba42b3353378566c8fda160d9b57d12b37993d10971d1d058579` |
| qualification/execution-cost-preflight.json | `f33962eab090fdee34dc2e80b13be3446778d766161f3f8dd43334980b1381f7` |
| qualification/execution-cost-preflight.md | `88a988eea511d30e0c341f1356c44b498b5a50b9308bfca22066b4d2f284799a` |
| manifest.json | `9932b66b1fc6d92990968c0acb0a1fb251bce6314fec7cd03c1abfc369799202` |
| execution-qualification.json | `7629b3b90bb466ef8e467b66296f89e07844f5911ed90a7063005e64eaefe4c5` |
| execution-driver.py | `e50b482f47630ae9ce7e6c5ca8a70613eeced2108299c468de7306ccee986778` |
| sentinels.json | `f54f72e8b68dd254a20edced143d024b9f45bc89609eaba1c595fcee0e331af0` |
| extraction-headroom.json | `3d21b8029024ba02df4e40c33cf619cfde6886e98536cb7d819d4bb9cdc80a7f` |
| prior-inventory.json | `710cd1349ca1c1de4b35cd21ccb084f063f554673a5337d91e67ff56933c872f` |
| prior-causal-signatures.json | `f8287d0a28928684368ffdec92e93b55eca6ebd5bcf115a977d743f85a2aaebf` |
| prior-scratch-scenarios.tar.gz | `71f4485766645b8649c4110b9cb0fc4d662d07e07f123b6176f0e6038067b566` |
| candidate.json | `dc46676cf39b529169a36c19ca71837f8cb15850895491215d0587b0d898a194` |
| development.json | `f6fa0c97d4c39443f665729cd35cd8d8754f969eccab178e1a2851acd5b71d3a` |
| anthropic--claude-haiku-5.5-endpoints.json | `7c65a4bc199b40edd0a7553a6a842481aecec40c73c37c10d6bcbc25bd74cf2b` |
| openai--gpt-5.4-mini-endpoints.json | `7efce264137bffdb3d30f9ae5aaf89543aa3b1a3cd8629985f47d37c10f41537` |
| openai--text-embedding-3-small-endpoints.json | `938af7bae650b580b8a3985b3251bb6178135914286407dc4ba41f5aa4b51f36` |
| qwen--qwen3.6-plus-endpoints.json | `3262028310a9a60db1071e1b0558e82cdd14cbd372a5192aad2a814c75a85f85` |

No held-out worlds were generated, no paid calls were made, and no builds or tests were run by the controller or the reviewer.
