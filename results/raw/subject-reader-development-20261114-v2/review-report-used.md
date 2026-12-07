# Closure review: subject reader runner + timing artifacts

Started: 2026-11-15T02:04:22Z
Reviewed commit: 0e08c596f51426a78a8882ccd632e83897ab170c
Diff base: c65c80d9a87517ae04517094838de632666b7678
HEAD at start: 0e08c596f51426a78a8882ccd632e83897ab170c
Reviewer: read-only contract reviewer (no edits, no network, no paid calls)

## Scope / SHAs

- Worktree HEAD = 0e08c596f51426a78a8882ccd632e83897ab170c (resolves; equals reviewed commit). Base c65c80d9a87517ae04517094838de632666b7678 resolves.
- `git status --porcelain` is empty for cogmembench/cogmembench, cogmembench/tests, both reader-dev roots and the evidence dir, so working-tree bytes = committed bytes for every scoped file.
- Reviewed: cogmembench/cogmembench/experiments/subject_reader_dev.py (640 lines @0e08c59), cogmembench/tests/test_subject_reader_dev.py (313 lines), v2 root manifest/requests/worlds, protocol reader-qualification.md diff, evidence README diff, timing extracts.

## Runner closure (Task A), verified at 0e08c59

| Finding | Status | Evidence (subject_reader_dev.py @0e08c59 unless noted) |
|---|---|---|
| F1 replay / binding | CLOSED (residual: no out-of-root consumed registry) | manifest gets `run_id=uuid4` + `run_directory=root.resolve()` :166-167; validate requires dir match + UUID form :195-196; each receipt must match manifest_sha256, run_id, run_directory :348-354; distinct path+hash :343-347; copies `authorization-used.json`, `review-used.json`, `review-report-used.md` written before ledger/dispatch :379-381; test_receipts_cannot_be_reused_for_new_directory (test :183-189). |
| F2 asserts | CLOSED | `require()` raises QualificationError :53-59; no bare `assert` in runner; subprocess `-O` test (test :192-218) passes. |
| F3 report fields | CLOSED | per-row context_tokens, provider_usage, settled_microdollars :566-568; accounting=reconcile :592; prior_only_floor :593-599; paired_world_differences :600-608; means/world_means :587-589. |
| F4 stop accounting | CLOSED | BaseException handler with failing_id, reason, redacted message, http_status, reconcile totals :448-470; read-only `reconcile` with torn-final-row handling :280-312; CLI `reconcile` :633-634; no restart (started.json `x` :370-378). |
| F5 tests | CLOSED | 24 tests; re-run here: `24 passed in 3.62s`; `ruff check` on both files: All checks passed. |
| F6 raw failures | CLOSED | 200 bytes saved before parse :425-429; HTTPError body + status + headers :418-424. |
| F7 transitive scorer | PARTIAL (minor) | adds equivalence, schema, environments/*.py :78-98. Not hashed: package `__init__.py` files (cogmembench/, evaluators/, scenarios/, telemetry/, experiments/) and `substrate/flat.py`, `substrate/mindgraph_natural.py` imported at module load by subject_runner.py:50-51. |
| F8 response shape | CLOSED | validate_shape :315-335 (error object, model/provider, single dict choice, message dict, finish_reason str, != "error", content type); output_status uses `.get` :475-495. |
| F9 sent bytes | CLOSED | `sent_sha256=digest(data)` of exact bytes sent :392-401; report re-derives :536-540. |

Freeze verification (computed here, offline):
- runtime: all 9 entries in v2 manifest equal sha256(`git show 0e08c59:<path>`) - True x9 (incl. subject_reader_dev.py 14ec79e6...).
- protocol_sha256 82f122c6... = sha256(reader-qualification.md @0e08c59): True.
- artifacts: 3 worlds + requests.json hashes match; each is byte-identical to the c65c80d v1 root; v1 manifest `artifacts` == v2 `artifacts`; v1 root unchanged at 0e08c59 (only README added).
- Bound recomputed from requests.json bodies (bytes+1024 input, 1024 output, $0.75/$4.5 per M, ceil): total 1,067,379; per-call 23,241..24,225; 45 rows, 45 ids, 0 mismatches in input_bound/bound/body_sha256; <= 1,250,000 cap. All bodies keys {max_tokens,messages,model,provider}, single model/provider.
- No approval/review/started/spend artifacts in either root, tracked or untracked.

## Timing artifact check (Task B: experiment-review F1)

Method: for each extract at 0e08c59, read the referenced raw `server.log` under /private/tmp/subject-resolution-diagnosis-20261114/<run>/<seed>/, check its sha256 against `complete_local_log_sha256`, strip ANSI (`\x1b\[[0-9;]*[A-Za-z]`; raw logs do contain ESC sequences), select lines with `op="subject_resolution"` and `queue_wait_ms=`, compare to the committed `lines` list for equality.

| Run | Lines (per seed) | Raw log sha256 match | Extract == re-derived | queue_wait_ms | execution_ms range / median | Extract sha256 @0e08c59 |
|---|---|---|---|---|---|---|
| replay | 27 (9/9/9) | 3/3 | identical | {0} | 30-40 / 36 | 206359b5398d236aa081f6b2027ad452a5f5ad16329de2d3364d841a5a5fa45a |
| timeout250 | 27 (9/9/9) | 3/3 | identical | {0} | 30-44 / 34 | cace9505b88f4c848d1836a8e8710a057e3c533169122647c0452bfd712ebf40 |
| mention-probes | 9 (3/3/3) | 3/3 | identical | {0} | 28-37 / 31 | 2436db158775e4a40bfaeef6ccc44211f8ca55547716c80a913857c75c28cf57 |

- Field/units: `execution_ms` and `queue_wait_ms` from `mindgraph::async_graph` "database pool task complete" DEBUG lines, integer milliseconds. The ranges match README table rows :30-34 (30-40 median 36; 30-44; 28-37). The c65c80d extracts held 0 lines per seed; now fixed.
- Selection is complete for this op: the raw logs contain exactly 27/27/9 `subject_resolution` pool lines. Other ops (edges_*, unnamed, open, drain_engine_warnings) are excluded on purpose and are not part of the claim.
- README @0e08c59: D2 now says "The source-based explanation is..." and adds "the attribution to these paths is an inference from the pinned source" (:58-65). Selected-set reference changed :219 -> :220. Binary offsets: "`entire_text_section_diff_offsets` are relative to the `__text` section, whose file offset is 2,624; its `file_offset` is absolute" (:105-106). I did not re-check the value 2,624 against the binary.
- Attribution: provenance.md (written at c65c80d) calls the post-review edits unattributed. triage.md now attributes them, and the execution-event logs, to the parent session. No contradiction in the artifacts; this is the parent's own statement.

## Findings (material residual only; none blocks)

1. **minor - scorer identity still not fully transitive (F7 partial).** subject_reader_dev.py:78-98 hashes 9 files. Importing `outcome_v2` executes the unhashed `evaluators/__init__.py`, which imports cognitive_v2, decision_lineage_v2, deterministic, development_v2 and recursive_v2. `subject_runner.py:50-51` loads the unhashed `substrate/flat.py`, `substrate/mindgraph_natural.py` and `substrate/__init__.py` (121 lines) at import, and the package `__init__.py` files are unhashed too. Trigger: a working-tree edit to any of these between approval and `report` goes undetected by `validate()`. `score_answer` (subject_runner.py:857-866) calls only hashed `evaluate_outcome_v2`, so the risk is limited to import-time side effects. Smallest fix without re-freezing: the parent records `git rev-parse HEAD` = 0e08c59 and an empty `git status --porcelain -- cogmembench/cogmembench` at run time and again at report time. If code is touched anyway, hash every `*.py` under the package at the next freeze.
2. **minor - the review report may alias the owner approval file.** :343-347 makes approval and review distinct by path and hash. `report_path` is only hash-checked (:362-365) and copied (:381), and nothing requires it to differ from the approval or to mention this run_id. Trigger: `report_path` = approval.json with its hash passes, so `review-report-used.md` becomes a copy of the authorization. This is a process control only, because the parent transcribes receipts. Fix (process): point `report_path` at this closure review.md and confirm its hash differs from both receipts.
3. **informational - single use within a directory depends on run-local markers.** `started.json` uses mode `x` (:370), and there is no consumed-receipt registry outside the root. Only deliberate deletion of started.json, spend.jsonl and the copied receipts would let the same receipts run again in the same directory. A new directory gets a fresh UUID and is refused (:348-354). Fix (process): after dispatch starts, record the started.json hash in the parent's process record.
4. **informational - edge gaps in terminal receipts, all fail-closed.** An exception between started.json (:370) and the `try` (:388), such as a failed receipt copy, leaves started.json with no ledger and no terminal. Nothing is spent, and the root is permanently blocked. A `reconcile` raise inside the handler (:456; only on non-final ledger corruption) would skip terminal.json, but the durable ledger stays readable. No spend risk.

No spending, cap, sent-bytes or no-retry defect remains. Worst-case dispatch is 1,067,379 µ$, recomputed from requests.json bodies. It sits under the 1,250,000 µ$ cap, which is checked per call before reservation (:391) and after settlement (:445).

## Triage disagreements

- Contract F7: triage says "Accepted ... transitive scorer identity". Only partly: the import-time modules in Finding 1 are still unhashed. Severity stays minor.
- Contract F1: triage says the receipts are "distinct". Approval vs review is enforced; the report copy is not checked against the approval (Finding 2). Minor, process-level.
- No other disagreement. Triage F4's clarification is correct: the old ledger did retain reservations; what it lacked was reconciliation. I confirmed experiment F1, F3 and F6 above.

## Coverage limits

- Source review at 0e08c59 plus offline checks only: hash recomputation, bound recomputation, the 24 mocked tests (re-run: 24 passed in 3.62s, provider keys unset) and `ruff check` on the two files (passed, using the ruff on PATH with the repo config). No live transport, price drift, timeout or OpenRouter billing behavior was exercised.
- Did not re-review the 45-case protocol design, the whole-binary intervention or diagnosis causality; reused from experiment-review.
- Searched for approval/review/started/spend artifacts only in both reader-dev roots and /private/tmp/subject-resolution-diagnosis-20261114; none found. Nothing here is an approval or a READY receipt for the owner; owner cost approval is still required and is not inferred.
- Did not verify the 2,624-byte `__text` file offset against the binary.

## Verdicts

- RUNNER: **READY**. Execution readiness is conditional on the owner's actual explicit approval of the stated cost (bound 1,067,379 µ$, cap 1,250,000 µ$) for run `aaad22c3-88f3-488e-90f5-97ad22ea5e58` in the v2 root, with receipts bound to the manifest sha256, run_id and run_directory.
- TIMING_ARTIFACT: **CLOSED**.

Finished: report finalized by the closure reviewer (tool calls: 15 including this write; StructuredOutput is 16).
