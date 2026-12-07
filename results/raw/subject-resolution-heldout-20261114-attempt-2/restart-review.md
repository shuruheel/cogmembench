# Experiment review: subject-resolution held-out attempt-2 (pre-generation restart)

Reviewer: experiment-reviewer (read-only). Date: 2026-11-14. Worktree: /Users/shuruheel/Code/mindgraph/.worktrees/cmb, HEAD 8d088b7.
Review type: protocol-before-run, delta only. Scope: attempt-addendum.md, the new manifest, the driver diff, the carry-forward ledger, and the credential-qualification receipts. The prior execution review (closure.md, READY) is reused for unchanged inputs. This review does not reopen it because no regression was found.

## Verdict

**READY.** There are no blocker or major findings. Four minor provenance gaps and several info notes follow. This verdict covers execution readiness and budget/guard conformance only. It makes no efficacy, model-comparison, or production claim.

## Hashes computed (sha256, this review)

Paths are relative to cogmembench/results/raw/.

Original run (subject-resolution-heldout-20261113). The tracked files have an empty `git diff HEAD`.
- manifest.json -> 8ab384df48c0da13e5e11465c8b4d4b65ffed91927f1bd752629043f9d8b47db (= terminal-status.manifest_sha256 = diagnostic manifest)
- spend.jsonl -> aea927c9d7fc2e22d5e38d167cb4ea9cd22c01bc15d6393799bdfbc1275d993c (= terminal-status.ledger_sha256 = diagnostic manifest)
- provider-trace.jsonl -> a5859dfa26ebd427bf9099ebd905268abf95c3f056bb0d425afef3c150c7d29d (= terminal-status.trace_sha256)
- terminal-status.json -> 1e8474ae0c047b317323cb7367775359e8ee4f8b13bb093796fa3f6295c2360a
- execution-driver.py -> e50b482f47630ae9ce7e6c5ca8a70613eeced2108299c468de7306ccee986778
- sentinels.json -> f54f72e8b68dd254a20edced143d024b9f45bc89609eaba1c595fcee0e331af0
- closure.md -> 4a332758a0e84221c04b8e7ff93952094d42550c23ef4572496e6d02f4532b8e (= execution-qualification.independent_review.sha256)
- execution-qualification.json -> fd11bdba8141e226ef52f47aeacd6c1d9d19b11ad2cdcdf3926f196314e421de
- review.md -> 47021e03d72971f8557127845d454594d3146907f56895e5e57fdcfcc23ed34c
- candidate.json -> dc46676cf39b529169a36c19ca71837f8cb15850895491215d0587b0d898a194

New run (subject-resolution-heldout-20261114-attempt-2):
- manifest.json -> a4b60cf10a775b5feeff41327cc1a2ddffc6b2f668d902f22df8f6d841354985
- attempt-addendum.md -> da9a612572041987f98df79651023c9787fee2505cb3403d24a1933a573e2396 (= manifest artifacts.attempt_addendum)
- execution-driver.py -> c775519b2bb0f762ce69ca977b398f15462ae81f09f19660b489661d7bd78402 (= manifest artifacts.execution_driver)
- sentinels.json -> f54f72e8b68dd254a20edced143d024b9f45bc89609eaba1c595fcee0e331af0 (byte-identical to the original)
- spend.jsonl -> 86602ce4d3327cb4551c5c081ff46a9fa7b44b86edad434f062a8d0ce4d2f584
- budget-carry-forward.json -> 11709587b0204cb8897d65fd02a19360e874596a6b7bfa271d79d59184d302b6
- credential-qualification/authentication-only-probe.py -> c7e51091af37868627215c86f58edc66cc6016be481d040e9f2b4cac83c68759 (= /private/tmp/.../qualify.py)
- credential-qualification/successful-probe.py -> 092b11f5c46ee963c0c91af082b3c5ea9aa587c48611aa8c16d4a2575cc8def4 (= /private/tmp/.../retry-after-owner-update-2/qualify.py)
- credential-qualification/authentication-only/authentication.json -> 07c7be54da939860cc61b5c6cf5c5c59e4792f231ae02a9c757748715301a849 (= /tmp copy)
- credential-qualification/authentication-only/format-check.json -> d46ca38dbc7370ebd38f98f55214a93906abbeb106cd2febdaa2d5bbbc100bf1 (= /tmp copy)
- credential-qualification/authentication-only/source-locations.json -> 6d8d9010db2bc3cc9be9449ec2b3cfeffd9de78466b07f2c5bc3a901a70ebb71 (= /tmp copy)
- credential-qualification/successful/authentication.json -> 1fcb4d3f786dcff1d059f66c9800ecb6f9fb0fdcb92075f01a3c23b9df6e9e84 (= /tmp copy)
- credential-qualification/successful/embedding.json -> 69f7b868f1ff45441be6dbba2de28ca15fb8ba8e0d7f6b8d069f543a2385f52c (= /tmp copy)
- credential-qualification/successful/reservation.json -> 956fa193c1055528e725f9a1ebd20b2ca6d493fbd47a88c5f7155784786eea86 (= /tmp copy)

All 21 artifact hashes in the new manifest match the files on disk. These include the binary, snapshot_binary, gateway, generator, harness, scorer, tokenizer, protocol, candidate, closure_report, review_report, and independent_review. Most are still bound at the original-run paths.

## Manifest delta (flattened JSON diff, original -> new)

Only these fields changed:
- run_directory, ledger_path, artifacts.execution_driver.{path,sha256}, artifacts.sentinels.path (same sha)
- artifacts.attempt_addendum added; budget_carry_forward added
- authorization_reference updated; qualified true -> false

These fields are unchanged: seeds [2026111301, 2026111302, 2026111303], settings, cap_microdollars 3000000, reserve_microdollars 1050000, candidate_sha 1dfc90d9..., protocol_sha 646a9ddc..., runtime_tree_sha256 110a8014..., provider_rates (models, rates, max_price, routing), reservation_bounds, server_env, execution_notes (transport_retries 0, concurrency 1, engine 99a87cd), and the binary hashes.

## Claim-by-claim verification

1. **Authorization and credential sequence: supported.**
   - Committed diagnostic (docs/evidence/subject-resolution-2026-11-14/.../embedding-diagnostic-2026-11-14, commit 8d088b7): one embedding POST returned 401 "User not found.", with a 25 µ$ reservation and combined 50 µ$.
   - authentication-only/authentication.json: GET /api/v1/key returned 401 with the same body_sha256 (6faf1b14...). This receipt directory has no reservation.json or embedding.json, which matches the probe exiting at line 28 before inference.
   - successful/authentication.json returned 200. successful/reservation.json records authorization "Owner: Try again now.", bound 25, previous 50, combined 75, no_retry true. successful/embedding.json records HTTP 200, OpenAI text-embedding-3-small, 1 row, 1536 dimensions, 5 prompt tokens, cost 1e-07 USD.
   - Secret material: none found. A regex scan for key, sk- and Bearer patterns found nothing. Errors pass through sanitized_error, which redacts the key. format-check.json contains only booleans, and source-locations.json contains only paths and mtimes.
   - The owner's chat messages are recorded as strings and cannot be independently verified (see Limits).
2. **Original ledger terminal and untouched: supported.** spend.jsonl ends with two stop rows (lines 3-4). Its hash matches terminal-status.json and the diagnostic manifest, and `git diff HEAD` on the original directory is empty. terminal-status.json records worlds_generated 0, worlds_extracted 0, and answers 0. The new directory contains no seed subdirectories, sentinel-*.json, gateway logs, or bounds files, so nothing was generated in either attempt. Caveat: the new manifest and addendum do not record the original terminal-artifact hashes themselves (finding M1).
3. **New directory, same unobserved seeds: supported.** run_directory and ledger_path point to the new directory. Seeds are identical, and checked_manifest enforces seeds == HELDOUT_SEEDS (subject_runner.py:93).
4. **Single $3 envelope with carry-forward: supported.** Arithmetic is below. The new spend.jsonl has exactly two rows: a config row {cap 3000000, reserve 1050000} and a reserve row {id call-0000, category embedding, world 2026111301, bound 75, retry false}. Units are microdollars (CAP_MICRODOLLARS = 3_000_000, subject_resolution.py:35). This row is not a dispatch: no provider-trace.jsonl exists in the new directory. SpendLedger accepts the config row because the dict-equality check passes (subject_resolution.py:519-524). totals() counts an unsettled reserve at its bound in group "answers_embeddings_sentinels" (:536-547), so the 75 is deducted from the 1,050,000 non-extraction subcap (:581). The next reserve ID is call-0001, because IDs count existing reserve rows (:585), so there is no collision. The gateway settles only IDs it allocated (subject_gateway.py:108, 146). The driver also refuses to start if the exact row is missing or a call-0000 settle row exists (execution-driver.py:10-12). Every gateway constructs SpendLedger(ledger_path, reserve) with the default cap 3,000,000 (subject_gateway.py:205), and checked_manifest pins ledger_path == run/spend.jsonl (subject_runner.py:258). The replay allowance is recorded as $0.92/$1.00 and is separate.
5. **Driver delta limited: supported.** `diff -u` shows exactly two changes: the root path (line 8) and the 4-line carry-forward guard (lines 9-12). The sentinel loop, the 72 pre-answer bound checks with exclusive-create all-answer-bounds.json, the gateway env isolation, and the stage order are byte-identical. sentinels.json is byte-identical. The gateway, harness, generator and scorer hashes are unchanged, and runtime_tree_sha256 is unchanged, so zero-retry and the post-extraction seal are unchanged.
6. **qualified:false pending: correct and not a blocker.** checked_manifest refuses qualified != True (subject_runner.py:91). The independent_review receipt binds only candidate_sha, runtime_tree_sha256 and protocol_sha (:307-314). All three are unchanged, so the receipt stays valid for unchanged inputs.
7. **Build-free window: supported.** The addendum (line 7) says "No builds. Wait for other native workloads to finish". The driver (lines 23-30) takes non-blocking flocks on the cargo locks and exits if rustc, clang or keyed_txtime_timing is running. It kills nothing. The ps check runs once, at start; this limitation was already noted in the prior closure.

Outcome selection: none. Authentication caused both stops, before any world was generated. The qualification probes used only the generic fixture "A small local fixture." No held-out context, answer, or score exists in either attempt. The addendum records the failures (lines 3, 5) and keeps the original terminal attempt.

## Budget arithmetic (microdollars, µ$)

- Cap: 3,000,000. Protected non-extraction reserve: 1,050,000. Extraction subcap: (3,000,000 - 1,050,000) // 3 = 650,000 per world. Total 3 x 650,000 + 1,050,000 = 3,000,000. The ledger enforces the cap structurally.
- Carry-forward: 25 (original stopped dispatch) + 25 (diagnostic 401) + 25 (successful qualification) = 75 in the non-extraction group. Remaining non-extraction headroom: 1,049,925. Total available for new work: 2,999,925 µ$ = $2.999925, which matches the addendum.
- Successful probe: reported cost 1e-07 USD = 0.1 µ$. Retained bound 25. Unused conservative surplus 24.9 µ$, which is not reassigned. Consistent with the addendum.
- Non-extraction requirement (checked_manifest formula, subject_runner.py:269-288): filtered answer 10,000 x 0.75 + 1,024 x 4.5 = 12,108 µ$; x63 = 762,804. Full answer 30,000 x 0.75 + 1,024 x 4.5 = 27,108 µ$; x9 = 243,972. Plus query embeddings 5,000, sentinels 5,000, and one-retry reserve 27,108. Total 1,043,884 <= 1,050,000, a margin of 6,116.
- With the carry-forward: 1,043,884 + 75 = 1,043,959. The margin is 6,041 and still non-negative. The 27,108 retry reserve is unusable (zero retries), so the practical margin is 33,149.
- Extraction forecast (prior closure D1): 0.45 + 0.147296 = 0.597296 <= 0.65 per world. 3 x 0.597296 + 1.05 = 2.841888. Adding the 75 µ$ additively gives 2.841963 < 3.00. Under the ledger the 75 actually sits inside the 1.05 reserve, so 2.841888 is already inclusive. Either way it fits.

## Findings

| ID | Severity | Finding | Evidence | Required action |
|---|---|---|---|---|
| M1 | minor | The new manifest and addendum do not bind the original attempt's terminal artifacts (manifest, spend.jsonl, provider-trace, terminal-status). The brief's claim that these hashes are "recorded in the new manifest/addendum" is inaccurate. They are bound in terminal-status.json, in the committed diagnostic manifest (8d088b7), and in git. | flattened manifest diff; attempt-addendum.md:5 (no hashes) | Recommended before or with qualification: add artifacts entries (e.g. prior_attempt_ledger aea927c9..., prior_attempt_terminal_status 1e8474ae...) so checked_manifest also fails closed if the prior ledger changes. Not required for safety. |
| M2 | minor | The credential-qualification receipts, the probe scripts, and budget-carry-forward.json are not hash-bound in manifest.artifacts. The manifest's budget_carry_forward object duplicates the JSON but does not bind the file. | manifest artifacts keys | Add their hashes to manifest.artifacts (the hashes above) when adding this review. |
| M3 | minor | The second-update authorization record (/private/tmp/subject-resolution-credential-qualification-20261114/retry-after-owner-update-2/authorization.json) exists only in /tmp. It was not copied into the repo receipts. | ls of /tmp vs repo credential-qualification/ | Copy it into credential-qualification/successful/ and hash-bind it. |
| M4 | minor | No generating script is retained for format-check.json and source-locations.json; both probe scripts write only authentication, reservation and embedding receipts. The contents are non-secret. | probe scripts lines 23-37 | Record how they were produced, or label them operator-observed. |
| I1 | info | The addendum says the driver "refuses a settlement that could erase it". The driver actually refuses to *start* if a settle row exists. A runtime settlement of call-0000 cannot happen because the gateway settles only its own allocated IDs (call-0001 onward). The effect is equivalent. | execution-driver.py:12; subject_resolution.py:585; subject_gateway.py:108,146 | None. Optional wording fix. |
| I2 | info | "authentication-only-probe.py" is the same script as the successful probe. It would have sent one embedding had authentication passed. It was auth-only by outcome: the 401 led to SystemExit before any reservation. The receipts are consistent. | probe :28; no reservation.json in authentication-only/ | None. |
| I3 | info | The original directory has an untracked 0-byte spend.jsonl.lock with mtime 12:14, equal to the ledger mtime. It is a SpendLedger side effect from the original run, not a modification. | ls -la; git status | Optionally commit or ignore it. |
| I4 | info | The checked_manifest reserve-sufficiency check does not include the carry-forward, but the runtime ledger does. The margin stays non-negative (6,041 µ$). | subject_runner.py:269-288 | None. |
| I5 | info | report/seal ledger consumers (subject_runner.py:740-746) report totals that include the 75 µ$ in the non-extraction group. This is correct and honest. No orphan-reservation check exists that the unsettled carry-forward row could trip. | grep of ledger consumers | None. Interpret report totals as including 75 µ$ of prior-attempt reservations. |

## Required before dispatch (process, not findings)
- The parent adds this report to the manifest artifacts, sets qualified:true, and keeps the independent_review receipt unchanged. The prior post-extraction sealing review requirement still applies; closure.md also asks that sentinel-2.json be checked for the served reader tier before answers.
- Start only in a build-free window. The driver refuses but does not wait.

## Limits (not verified or could not verify)
- The owner's chat authorizations ("Approve $3.00", "Key updated. Please continue.", "Try again now.") are verified only as strings recorded in artifacts, not against the conversation.
- Provider-side billing for the original stopped dispatch and the diagnostic is unknown. The analysis relies on the conservative 25 µ$ gateway bounds.
- I did not run checked_manifest, the driver, tests, or any build. I did not recompute runtime_tree_sha256 or the binary capability probe.
- I did not re-verify unchanged inputs covered by the prior READY closure (extraction forecast inputs, renderer audit, prior inventory). That review's arithmetic is re-derived above only for the budget.
- Whether the OpenRouter credential remains valid at dispatch time cannot be known offline. The first sentinel will fail closed if it is not.
- No efficacy or model-ranking conclusion is supported or implied.

Tool calls used: 11
