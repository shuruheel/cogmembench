# Review manifest: subject-resolution execution qualification (2026-11-14)

Written by the controller. The reviewer only wrote `review.md`. No receipt was written or changed. `execution-qualification.json` still says `PENDING` (sha256 `7629b3b9…e5aaf89543aa3b1a3cd8629985f47d37c10f41537`).

## Run

| Field | Value |
|---|---|
| Workflow run ID | `wf_c469c861-d0e` (task `wpj30d20n`) |
| Agents | exactly 1: `experiment-reviewer` (workflow-subagent, spawnDepth 1, no children) |
| Model | `opus` → `claude-opus-5-5` |
| Effort | `high` (set explicitly in the agent() call) |
| Tool uses / tokens / duration | 25 of the 30-call cap / 125,013 / 336 s |
| Role sources | `~/.codex/agents/experiment-reviewer.toml` sha256 `43487b8ef92ecc87a214bc04c8e4dc21e458202f5a58e50d856effefc6826a25`; `~/.codex/skills/experiment-integrity/SKILL.md` sha256 `69c0ae7df5e5a8248812dbe06b88324863d8149741dfd84c1ce72452b8ae619e` |
| Report | `/private/tmp/subject-resolution-execution-20261114/review.md` sha256 `47021e03d72971f8557127845d454594d3146907f56895e5e57fdcfcc23ed34c` |
| Verdict | **NOT_READY** |

## Findings (summary; the full text is in review.md)

Demonstrated defects:
1. HIGH: the $0.65 per-world extraction sub-cap cannot fit the $1.85 extraction estimate. Each qwen call reserves its full 65,536 output tokens (about $0.13–0.15 per reservation), so a world can spend only about $0.50–0.52, against an estimate of $0.617 per world. The run is likely to stop partway through world 1. (`subject_resolution.py:581-584`, `subject_gateway.py:105-108`, protocol lines 381-392)
2. LOW: the protocol contradicts itself on retries. Line 365 allows zero; lines 378 and 398 allow one.

Limits and missing evidence:
1. MEDIUM (plausible): `only:["openai"]` combined with the $0.75/$4.50 ceiling may still admit the OpenAI Flex endpoint.
2. MEDIUM: the injected `provider` object (including on `/v1/embeddings`) and the reader request without temperature have never been sent to a real provider. Run the 3 permitted tiny sentinels.
3. LOW: answer request sizes are checked one call at a time, partway through the loop. Check all 72 before the first answer.
4. LOW: the prior inventory is now 82 files / 569 signatures (not 48/423). 34 of those files are in temporary scratch folders.

A sealing review after extraction and before answers is still required.

## Runtime / protocol / diff identity

- Base: `789da525b9c7ae3de46b580375499983bd9bed4b`. Candidate: RS `1dfc90d949a92982e63ac80a838e6feac53068d6` / engine `99a87cd` (0.19.2). Binary identity `/private/tmp/subject-resolution-final-qualified/artifacts/identity.json` sha256 `b47d698b24af3d1a3c0b39c4c9fed3dc748af09da75963ce2c68afb97434e20c`.
- Protocol `docs/plans/subject-resolution-heldout-2026-11-13.md` sha256 `2c469a53f4f87ff0776ac1feb7d9a2226b8c229165bbe1bcb2f47c4ddf394025` (same before and after; matches `protocol_sha` in the receipt).
- `runtime_tree_sha256` according to the receipt: `10a8e68fa5021f8b3b92d1b7462f04d38c894ad0216cc82bf70ada23519cf246` (recorded as found; the controller did not recompute it).
- Diff before the review (`git diff 789da525`, uncommitted worktree): `controller/pre-review.diff` sha256 `0a074590c22e29a69789c8dfce140a6edb91e218a7ea19588e5ba15e17f009ae`.

### Concurrent changes during the review (not made by the controller or the reviewer)

- **12:00:18**: commit `2d82d7839201625227203cb985b445e212013b24` "Freeze approved held-out budget and provider routing" landed on `experiment/subject-resolution-run`. It contains the reviewed diff plus a new 5-line `cogmembench/docs/subject-resolution-runner.md`. The worktree is now clean apart from the untracked raw directory. The post-review `git diff 789da525` is `controller/post-review.diff`, sha256 `8e1a8f288605fe94f491b18141ae1bb9ed2a42370405dc992bcae91d06bfed09`. All three source files and the protocol hash the same before and after. The reviewer did not review the added runner doc.
- **12:02:23**: `manifest.json`, `prior-inventory.json` and `prior-causal-signatures.json` were rewritten. The reviewer read the rewritten state and reported that all 14 manifest artifact hashes matched the files on disk.

## Reviewed artifact hashes (sha256)

| Artifact | Before review | After review |
|---|---|---|
| experiments/subject_gateway.py | `57f8d4c7bd0e5bb0793508b607472b30a6482c233cb9e5e4d1f96df8ae012a20` | unchanged |
| experiments/subject_resolution.py | `4bb3ae2576c67ba3f3f384c2594e3a4126759700aba1f10e8a9e9b4d3202b714` | unchanged |
| experiments/subject_runner.py | `13595ca0fe3ba9eb70998a9737a75189e71d451cf6a49fea1cfb34114519e205` | unchanged |
| manifest.json | `216491a22d249368c436aaa9a7185d366f96732a48c425b30bd35479feaf364f` | `df399a5a18a91d962cc2fca77585380e2d65fc24b3fab59bc506df1847e42835` |
| prior-inventory.json | `05fe8bf2cf2914e311f5b257c76f31f048e964a74c4444af95c7b4cc4a11902b` | `710cd1349ca1c1de4b35cd21ccb084f063f554673a5337d91e67ff56933c872f` |
| prior-causal-signatures.json | `5710003c12e21d8251e0dcfaef3119a924a290e8d4470dfc17e814ae7855c4da` | `f8287d0a28928684368ffdec92e93b55eca6ebd5bcf115a977d743f85a2aaebf` |
| candidate.json | `dc46676cf39b529169a36c19ca71837f8cb15850895491215d0587b0d898a194` | unchanged |
| development.json | `f6fa0c97d4c39443f665729cd35cd8d8754f969eccab178e1a2851acd5b71d3a` | unchanged |
| anthropic--claude-haiku-5.5-endpoints.json | `7c65a4bc199b40edd0a7553a6a842481aecec40c73c37c10d6bcbc25bd74cf2b` | unchanged |
| openai--gpt-5.4-mini-endpoints.json | `7efce264137bffdb3d30f9ae5aaf89543aa3b1a3cd8629985f47d37c10f41537` | unchanged |
| openai--text-embedding-3-small-endpoints.json | `938af7bae650b580b8a3985b3251bb6178135914286407dc4ba41f5aa4b51f36` | unchanged |
| qwen--qwen3.6-plus-endpoints.json | `3262028310a9a60db1071e1b0558e82cdd14cbd372a5192aad2a814c75a85f85` | unchanged |
| execution-cost-preflight.json | `0cffb843eaef3bd958eeb8a08d1c8ead05d1c0b1cbdfe90e3b81d15be540cce2` | (committed in 2d82d78) |
| execution-cost-preflight.md | `9cdf5144051cf18baa759c1a02d5285bf045850c32f7bc85af862769d6826a38` | (committed in 2d82d78) |
| wrappers/audit.json | `83fc6410f8b36790697e59a7b6032120f0f768c6e617c61592da8008844f1e2e` | unchanged |
| closure-2-experiment.md | `6075bb6ce761dd33b7bfb4ba2fc3ffc8e2661fcbdfae7ca40e36b3c401f6fd98` | — |
| closure-3-contract.md | `8c738c5cb2f4aab3ff5988de1303b564d5497e35a2fe0f870eadd39f9a13027c` | — |
| qualification-receipt.json | `697900ef9584395b80790781c15a01698e40f3dc4646bee0c9b96b21eaf9f0d7` | — |
| implementation-qualification.md | `d130b434bf2806689f9f8c4efaf9b17f89825868809e4d59cea2923715c10824` | — |

Tests (unchanged): test_subject_gateway `c5d477220c0413b60e4df4cafc1dd643fc370c221ac9d2060173f4e2fdfc88a2`, test_subject_resolution_harness `0cea72bfd10e05d30f8c17063566c6dd88e51ddbbec2c6efa8fa722e60d095bb`, test_subject_runner `4c0438662951ffa5f4d631cd577d28feb762456450749a59937abce4912f1f23`.

Spend during the review: $0 to providers. No held-out seeds were generated. The replay allowance was not touched.
