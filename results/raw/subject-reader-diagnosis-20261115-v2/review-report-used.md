# Reader-diagnosis protocol review (pre-paid-call)

- Reviewer: experiment-reviewer role (~/.codex/agents/experiment-reviewer.toml + experiment-integrity skill), model opus / effort high (as instructed)
- HEAD observed: ceea49be594f0c6b67a6fc4dd1269aa313d9d667 (`git rev-parse HEAD`; matches required ceea49b)
- Mode: protocol-before-run, read-only. No builds, tests, provider calls or git mutations.
- Tool calls used: 15 (14 before the structured return, including this write; 15 with it)
- **Verdict: READY** (no BLOCKER, no MAJOR; four MINOR findings below)

## RUN GATE (not a code defect)

There is **no recorded owner approval** for this new spend. The bound is 45,728 microdollars (about $0.046) with a proposed cap of 100,000 (about $0.10). The protocol says so explicitly: "Permission is pending; preparing this document authorizes no calls" (reader-protocol.md:66-67). preflight.json records `paid_calls: 0` and claims no approval. The runner refuses to dispatch without a separate owner receipt bound to the manifest with `cap_microdollars == 100000` and `owner_authorized is True` (subject_reader_dev.py run(), approval checks after the `validator(...)` call). This READY verdict does not authorize any call. A fresh owner instruction is a precondition to running.

## Checklist

1. **Call bound, seed, order, pairs: OK.** SEED=67101 (subject_reader_diagnosis.py:17). STAGES direct, linked, distractors (:19), each run original then cutoff (:57-59). Messages differ only by the appended CUTOFF suffix (:59). Context hashes are equal within each pair, and the test asserts it (test_subject_reader_diagnosis.py:17-21). Frozen requests.json has 5, 6 and 25 sources (test:22-23, confirmed against the frozen file). manifest `calls=6` (diagnosis.py:99, :118).
2. **Stop rule is enforced in code: OK.** `stop_after` runs after each cutoff arm and stops when neither arm has `pass_positive` (diagnosis.py:162-171). That flag requires `valid and accuracy == 1.0` (:155). The runner breaks the loop on the hook (subject_reader_dev.py, `if stop_after ... break`). report() re-derives the rule and fails on continuation after a stop (:208-210) or an early stop (:211). Ledger ids must equal the frozen prefix (:188-192). There are no retries. A rerun raises FileExistsError, and the test asserts it (test:97-107).
3. **Oracle never reaches the payload: OK.** `requests_for` reads only `public_sources`, the public question, ANSWER_SYSTEM and hidden *selection* labels (`subject_sources`, alias) (diagnosis.py:34-66). It never reads `world.evaluator`. The late root-cause string ("...pool limit 128") is absent from requests.json (checked offline), and the test asserts this (test:26). Expected answers do appear as public source facts, which is the point of a positive control.
4. **Manipulations are disclosed: mostly OK.** Padding removal, nickname substitution, linking and the distractor bundle are disclosed (reader-protocol.md:30-40). The cutoff wording is disclosed (:25-27). Two gaps are listed in finding F1.
5. **Scorer unchanged; validity and dates consistent: OK.** The commit touches neither outcome_v2.py nor subject_runner.py (`git show --stat HEAD`). Their hashes are in the manifest runtime and match HEAD. The code checks `SCORING_VERSION == "natural-v1"` (diagnosis.py:87). Validity means finish_reason `stop`, five string FIELDS and the `later_evidence_excluded` key present (subject_reader_dev.py output_status). This matches reader-protocol.md:43-45. `answer_accuracy = lineage * (1 - leakage)` excludes `later_evidence_excluded` from both terms (outcome_v2.py:366, :433), so the cutoff arm's empty-list instruction cannot cost accuracy. No `audited_context_fields` exist in this world, so lineage covers exactly five fields. The latest source date is 2030-01-26, earlier than the stated 2030-01-31 cutoff, so the cutoff claim is true.
6. **Cost: OK.** Per-call bounds are 6544, 6711, 6782, 6948, 9288 and 9455, which sum to **45,728** (equal to the manifest total and preflight.json). Each is ceil(input_bound x 0.75 + 1024 x 4.5) with input_bound = body bytes + 1024 (diagnosis.py:69-80). For example, 2581 x 0.75 + 4608 = 6543.75, rounded up to 6544. The bounds differ per call, so the total is a sum, not a uniform reservation x 6. 45,728 is at most the 100,000 cap (:91, :131-134). Approval: see RUN GATE.
7. **Shared runner: OK, no behavioural regression.** The defaults keep the old path (`validator=validate, cap=CAP, stop_after=None`). Failure accounting, the stopped terminal record, raw response bytes (written before parse), no-redirect transport, the started.json/ledger `x` no-restart guard and the absence of retries are all unchanged. For a full run, terminal `calls` changed from a literal 45 to `settled_calls`, which equals 45, so the old report() check `== 45` still holds. Side effect: subject_reader_dev.py is part of the closed development run's hashed sources (`source_hashes`, :78-99). Re-validating that closed run at HEAD would therefore report drift (finding F4).
8. **Report wording: OK, with gaps.** The report kind is "one development world; diagnostic only", and the conclusion text is "No reader or retrieval qualification follows" (diagnosis.py:212-218). The report contains no efficacy or causal claim. The protocol hedges single-pair causality (reader-protocol.md:55-56). Some outcomes have no pre-registered interpretation (finding F2).
9. **Runtime hashes: OK.** The hashes are frozen in **manifest.json**, not preflight.json, which matches reader-protocol.md:28. All 101 package `.py` files match HEAD by sha256. The key sets are equal, with no extra or missing files. The protocol sha256 and the world/requests artifact hashes also match. preflight.json carries no hashes and no binding (finding F3).
10. **Control validity: OK, with one caveat.** In the direct stage, evidence, constraint and decision appear verbatim, and the outcome passes the resolved/recovered rule. **Action** ("load corrected forwarding table Tyxkakzks on database-5c0370") is not stated in any single source. The reader must combine "decision was to load ..." with "selected response was executed on database-5c0370" (see F1). No further control is required for a diagnostic run.

## Findings

- **F1 (MINOR): two inference and selection disclosures are missing.**
  - Evidence: reader-protocol.md:30-33 calls the direct stage "direct facts", but its action field needs a two-source composition (requests.json direct-original content). Target sources are chosen with hidden generator labels `hidden_world.subject_sources` (diagnosis.py:36, :42-46), which the protocol does not state.
  - Required change: add one sentence each.
    - The direct-stage action field requires combining the decision and execution sources.
    - Source selection uses the generator's subject and role labels, which equals resolving the public bridge.
  - Pre-register that a direct failure confined to the action field is a composition miss, not a "basic reader" failure.
- **F2 (MINOR): some outcome interpretations are not pre-registered.**
  - Evidence: reader-protocol.md:52-58 covers a direct failure, a first failure at linked, a failure only at distractors, and improvement with the cutoff. It does not cover two outcomes:
    - All three stages pass. Padding removal and length, which every stage changes relative to the failed full-length run, are then the untested residual.
    - The original arm passes and the cutoff arm fails.
  - Required change: add one line for each of these two outcomes, labelled as development observations.
- **F3 (MINOR): stopped-run reporting and preflight binding.**
  - Evidence: reader-protocol.md:72 says "Retain ... per-call scores and accounting, including stopped runs". However, report() requires `terminal.status == "complete"` (diagnosis.py:177), so a transport-stopped run yields no per-call scores. preflight.json:1-8 is prose ("28 passed", "Ruff passed") with no HEAD or manifest sha256.
  - Required change: change the protocol wording to "raw artifacts and accounting retained for stopped runs; scoring requires a complete prefix", or score settled rows on stopped runs. Add `head` and `manifest_sha256` fields to preflight.json.
- **F4 (MINOR): the shared-runner edit invalidates the HEAD-side re-validation of the closed development run.**
  - Evidence: `source_hashes` includes subject_reader_dev.py itself (subject_reader_dev.py:88), and HEAD changed that file. reader-protocol.md:6 says prior experiments "remain unchanged".
  - Required change: add a note that the closed development run is verifiable at its own commit (fda0475), not at HEAD.

## Not verified

- "28 mocked tests pass" and "Ruff passes" (preflight.json): the reviewer may not re-run them.
- How the live provider and model behave against `validate_shape` (exact model string or provider), beyond the prior run's evidence.
- Full content of the 20 non-target distractor sources after the first-sentence cut. Only the beginning was inspected.
