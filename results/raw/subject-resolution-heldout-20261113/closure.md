# Closure review — subject-resolution held-out execution (prior review NOT_READY)

Reviewer: experiment-reviewer (read-only closure pass). Date: 2026-11-14.
Worktree: /Users/shuruheel/Code/mindgraph/.worktrees/cmb, HEAD 96b514d (fix) on base 2d82d78.
Fix diff: /private/tmp/subject-resolution-execution-20261114/controller/pre-closure.diff
status: COMPLETE

## Dispositions (appended as settled)

### D1 (HIGH, reservation headroom) — CLOSED (as a forecast)
- Inputs verified: the three cited rows in extraction-headroom.json hash-match the files on disk
  (natural-bank-20261112-nickname/...-00/-03/-06.jsonl). Repricing their qwen/haiku token counts at the frozen
  rates (qwen alibaba .325/1.95, haiku anthropic .1/.5 per M; these match the endpoint snapshots and manifest
  provider_rates) gives .56654435/.57696667/.5714574, matching the file. Scaled x25/61: .23219/.23646/.23420. Max .236462.
- Max next reservation: 60,000 x .325 + 65,536 x 1.95 = 147,295.2 -> 147,296 µ$ (gateway caps input at
  max_input_tokens=60000; subject_gateway.py:77-82). Haiku max 38,768 µ$. MAX_OUTPUT_TOKENS stays 65536 (manifest server_env).
- Arithmetic: .45 + .147296 = .597296 < .65 subcap (subject_resolution.py:581-584: (3.00-1.05)//3 = 650,000 µ$).
  1.35 + 3 x .147296 + 1.05 = 2.841888 < 3.00. Correct.
- Practical stop threshold: a world can settle up to about $0.5027 before a worst-case qwen reservation trips the
  subcap. That is 2.13x the scaled telemetry maximum (.2365). The .45 planning figure sits 1.9x above it.
- Documented: protocol lines 389-398 (amended envelope; extrapolation, not measurement; terminal guard binding;
  65,536 kept), execution-cost-preflight.json `execution_headroom_revision` and .md. $1.85 is kept as history
  (protocol lines 27, 386, 392). The $0.10 contingency has been removed.
- Judgment: the forecast reasonably permits execution under the hard cap. The cap is enforced by the ledger
  either way (fail closed). Residual uncertainty is listed under Limitations.

### D2 (LOW, retry contradiction) — CLOSED
- protocol:365-366 ("zero transport retries ... retains the originally planned one-retry cost reserve"),
  :377-379 ("retained unused retry reserve; zero retries are permitted"), :404 ("72 responses (zero transport
  retries)"); line 370 is explicitly labelled "The original protocol allowed ...", so it reads as history. Manifest
  execution_notes.transport_retries=0, and the gateway stops on the first failure (subject_gateway.py:164-169).
- Residual nit (not blocking): the SpendLedger docstring (subject_resolution.py:495) and reserve_call(retry=)
  still describe one retry. No caller passes retry=True.

### L1 (MEDIUM, reader Flex routing) — CLOSED (config); served tier confirmed only by the sentinel record
- Both manifest copies (reader_provider_preferences and provider_rates["openai/gpt-5.4-mini"].provider_preferences)
  now have only:["openai"], ignore:["openai/flex","openai/fast"], max_price {.75, 4.5}, allow_fallbacks:false,
  require_parameters:true. The validator allows `ignore` (subject_runner.py:145), and :170 requires the two copies to
  be equal. The gateway injects the frozen object before the bound (subject_gateway.py:63-64, 77-79).
- Residual: whether OpenRouter honours endpoint tags in `ignore` cannot be checked offline. The driver records
  provider and usage for sentinel 2 (execution-driver.py:61) but does not gate on the served tier. The sealing
  reviewer should check sentinel-2.json before answers. The validator does not type-check `ignore` (nit).

### L2 (MEDIUM, untested request shapes) — CLOSED
- sentinels.json (hash-bound in the manifest) holds exactly 3 requests: embeddings (no provider; the gateway injects
  one), qwen JSON with max_tokens 128, and reader JSON with max_tokens 128 and no temperature. The driver sends them
  through the gateway on the shared ledger before any `generate` (execution-driver.py:56-62). A failure sets the
  gateway stop and a ledger "stop" row (subject_gateway.py:164-169). After that, reserve_call refuses everything
  (subject_resolution.py:562-563), and exclusive-create logs (driver:42) block a silent rerun. The manifest note
  states Haiku is untested.
- Note (LOW, not blocking): the embedding sentinel is categorised "embedding", not "sentinel"
  (subject_gateway.py:89-90), so the ledger's 3-call sentinel limit (subject_resolution.py:566) counts only the
  two chat sentinels. All three draw on the shared protected group (subject_resolution.py:579-581, 1.05M µ$).
  Estimated bound: about 26 + 720 + 1,630 µ$, which fits the 5,000 µ$ sentinel line. No cap risk.

### L3 (LOW, answer byte bound mid-loop) — CLOSED
- execution-driver.py:69-79 builds all answer bodies with the same answer_request (subject_runner.py:874-894,
  which already carries the provider object and _experiment keys). It uses the same byte formula as the gateway
  (json.dumps ensure_ascii=False + framing; subject_gateway.py:77-79) and compares against filtered/full limits. It
  writes all-answer-bounds.json (exclusive create) before starting the answer gateway. Sealing remains enforced
  (subject_runner.py:898-900, 920-928).

### L4 (LOW, inventory provenance) — CLOSED
- prior-inventory.json: 82 entries; hash = execution_notes.prior_inventory_sha256 710cd134.
  prior-causal-signatures.json: 569 signatures. The archive has 34 members whose names are content SHAs, and every
  name matches its content. The 34 scratch inventory entries have 33 unique hashes (7702815a… appears twice), and
  all of them are present in the archive. Manifest artifacts.prior_scratch_archive.sha256 (71f44857…) matches.
  No bound document still claims 48/423.

### Extra claims
| Claim | Disposition | Evidence |
|---|---|---|
| Only the gateway child gets the upstream credential | CLOSED | driver:9-18 (allowlisted env; key popped from stage env), gateway Popen env=gateway_env (:43) vs stage env=env (:35) |
| Cargo locks held; refuses if rustc/clang/timing process present; kills nothing | CLOSED (scope-limited) | driver:20-26 (flock LOCK_NB raises, which refuses); only its own gateway proc.terminate (:55). Covers mindgraph-rs debug/release and the mnestic timing target only; ps check runs once at start |
| No orchestration bypasses checked_manifest | CLOSED | driver:8 checked_manifest; stages run scripts/subject-resolution.py --manifest; gateway subcommand checks config against the manifest (subject_runner.py:1119-1135); stage-side gateway status check (:639-648) |
| Immutable inventory includes driver, sentinels, cost evidence | CLOSED (nit) | manifest artifacts execution_driver/sentinels/extraction_headroom/prior_scratch_archive; all 18 artifact hashes match disk. These keys are not in the `required` set (subject_runner.py:198-213). execution-cost-preflight.json/.md are not hash-bound (they are committed in 96b514d) |
| Frozen candidate unchanged | CLOSED | candidate.json: RS 1dfc90d, engine 99a87cd, binary b30ce604 = manifest binary hash = file on disk; fix diff touches only 4 non-candidate files |
| Draft manifest qualified:false / receipt PENDING | EXPECTED | manifest qualified:false; execution-qualification.json verdict PENDING |

## New regressions introduced by the fix diff
None blocking. LOW: embedding sentinel categorisation (see L2 note).

Action item (process, not a regression): the draft receipt execution-qualification.json carries the stale
protocol_sha 2c469a53… and runtime_tree 10a8e68f…. The current manifest has protocol_sha 646a9ddc… and
runtime_tree 110a8014…. checked_manifest (subject_runner.py:307-314) refuses to run until a receipt with the
current values is written, the manifest's independent_review hash is refreshed, and qualified is flipped. That
check fails closed.

## Retained forecast limitations
- The $0.45 per world figure is extrapolated from three 61-write nickname-bank worlds to 25-write
  subject-resolution worlds by linear write scaling. Per-write workload may differ. Telemetry is a lower bound: it
  excludes embeddings/dedup, and settlement uses max(token price, usage.cost), which includes cache-write premiums.
  Completing all three worlds is not guaranteed. A terminal subcap stop is still possible and would leave an
  incomplete ledger with no answers.
- The served reader tier (L1) and the Haiku route are not proven before extraction. The sentinels use tiny
  fixtures, not the server's exact extraction request shape.
- Not independently verified: the owner-reported 19 targeted tests, and the runtime_tree_sha256 110a8014
  computation, which the runner checks at run time.
- The raw run directory is untracked in git. Hash binding via the manifest is the only provenance until it is committed.

## No efficacy claim
This closure review covers execution readiness and cost and guard conformance only. It makes no claim about
subject-resolution efficacy.

## Verdict
READY. No demonstrated blocker remains for executing the frozen protocol under the approved $3.00 cap. This
assumes the receipt is rewritten with the current protocol and runtime hashes, and the post-extraction sealing
review still applies.

Tool calls used: 11 (+1 structured output)
