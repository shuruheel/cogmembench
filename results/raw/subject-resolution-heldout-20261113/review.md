# Experiment review — subject-resolution held-out execution qualification (protocol-before-run)

Reviewer: experiment-reviewer (independent, read-only). Date: 2026-11-14.
Worktree: /Users/shuruheel/Code/mindgraph/.worktrees/cmb, branch experiment/subject-resolution-run, base 789da525 + uncommitted diff
(/private/tmp/subject-resolution-execution-20261114/controller/pre-review.diff).

Scope: (1) $3.00 all-in cap, $1.05 protected reserve, $0.65 extraction per world, no automatic retry;
(2) nullable reader temperature, provider pinning + max_price applied before byte reservation;
(3) execution manifest, price bounds, prior inventory, import identities.
Out of scope: unchanged construction/architecture (closure-2/closure-3 PASSED). `qualified:false` and
execution-qualification `PENDING` are intentional future receipt fields.
Method: static reading + bounded offline arithmetic over supplied JSON. No tests, builds, network or provider calls.

## Findings (appended as confirmed)

Note: `manifest.json`, `prior-inventory.json` and `prior-causal-signatures.json` were rewritten at 12:02:23 while this
review was running. All findings refer to that later state. All 14 manifest artifact hashes match the files on disk,
`protocol_sha` matches its artifact, and `prior_inventory_sha256` = 710cd134… matches.

### DEMONSTRATED DEFECTS

**D1 — HIGH — A per-world extraction sub-cap of $0.65 cannot cover the $1.85 estimate under the gateway's per-call worst-case reservation**
- Evidence: subject_resolution.py:581-584 (`subcap = (cap - reserve)//3`; stop if `settled + next bound > subcap`);
  subject_gateway.py:66-108 (bound = (request bytes + 1024) at the input rate + the request's `max_tokens` at the output rate);
  manifest `server_env.MINDGRAPH_LLM_MAX_OUTPUT_TOKENS=65536`, sent per pass (mindgraph-rs extraction/pipeline.rs:28-33);
  qwen rates .325/1.95; execution-cost-preflight.json `extraction_estimate_usd 1.85`, `extraction_subcap_per_world_usd 0.65`;
  protocol lines 381-392 ("$0.10 extraction contingency").
- Arithmetic: one qwen/alibaba pass reserves 65,536 x 1.95 = 127,796 µ$ for output, plus 3.6k-19.5k µ$ for input, so
  131k-147k µ$ in total. A haiku pass reserves up to 38,768 µ$. Before each qwen pass, a world can have settled at most
  650,000 - ~131k-147k ≈ **$0.50-0.52**. The estimate is 1.85/3 = **$0.617 per world**. If the estimate holds, the first
  world reaches the sub-cap stop before extraction completes. The stop is "stop all paid work", which leaves no
  answerable world and wastes about $0.5-1.5. The $0.10 total contingency is smaller than a single qwen reservation.
  Lowering the output cap does not close the gap on its own: at 16,384 tokens about $0.60 is usable per world, and at
  8,192 about $0.615. Both are still below $0.617.
- Consequence: the cap itself is safe because the ledger fails closed. Under its own estimate, however, the approved
  envelope cannot produce a complete run. The protocol's revised-estimate rule (lines 385-387) counts the estimate but
  not the headroom a reservation needs.
- Smallest fix (before freezing): add the headroom term to the cost preflight, i.e. per world
  `estimate/3 + max single extraction reservation (147,296 µ$)`. Then do one of two things. (a) Ask the owner for a cap
  of about **$3.35** (1.85 + 3 x 0.1473 + 1.05). (b) Show from a measured ledger, using the current qwen/haiku mix,
  that one world's extraction costs no more than about $0.50. Optionally also reduce the extraction output cap if prior
  per-pass maxima justify it. That is an amendment of a frozen server setting and has to be recorded as one.

**D2 — LOW — The protocol contradicts itself on retries**
- Evidence: protocol line 365 says "zero transport retries" and manifest `execution_notes.transport_retries: 0`.
  Line 378 still says "including … the one allowed transport retry", and line 398 says "Stop after the fixed 72
  responses and at most one run-wide transport retry". The ledger docstring (subject_resolution.py:495) and
  `reserve_call(..., retry=)` still allow one retry, although no caller uses it.
- Consequence: the stop rule is ambiguous to a reader or a sealing reviewer. The code is not ambiguous: the gateway
  stops on the first failure (subject_gateway.py:164-169).
- Smallest fix: edit lines 378 and 398 so they say the retry is reserved but zero retries are permitted.

### LIMITS / MISSING EVIDENCE (not demonstrated defects)

**L1 — MEDIUM (plausible) — Pinning the reader to `"only": ["openai"]` may still route to the OpenAI Flex tier**
- Evidence: openai--gpt-5.4-mini-endpoints.json lists three OpenAI endpoints for the model. `openai/flex` costs
  0.375/2.25, `openai` (standard) 0.75/4.5 and `openai/fast` 1.5/9. `max_price` {0.75, 4.5} excludes only `fast`.
- Consequence: if OpenRouter's base slug matches its variants, its price-weighted routing would favour Flex. This
  cannot be confirmed offline. The cost bound still holds because Flex is cheaper. Two problems remain: the reader tier
  would differ from the stated "standard" reader and from the prior replay, and Flex has higher latency and
  "resource unavailable" rates. With zero retries, a single Flex 429 during the answer phase stops the run after all
  extraction spend.
- Smallest fix: pin the standard variant explicitly, e.g. allow an `ignore: ["openai/flex","openai/fast"]` key in the
  validator (subject_runner.py:76-86) and in both manifest copies. Alternatively, confirm the served endpoint with one
  sentinel and record it.

**L2 — MEDIUM — New upstream request shapes have not been exercised upstream**
- Evidence: subject_gateway.py:63-64 now adds a `provider` object, including `max_price` and `require_parameters`, to
  every chat and **/v1/embeddings** request. The reader now omits `temperature` and uses `require_parameters:true`.
  The previous run never sent these fields, so "schemas established by the previous run" does not cover them.
  Omitting temperature does look necessary: no gpt-5.4-mini endpoint lists `temperature` among its supported
  parameters, so sending it with `require_parameters:true` would leave no eligible endpoint.
- Consequence: a 4xx on first use is fail-closed, but if it first happens partway through extraction (for example on
  the first embedding), extraction money is spent with no result.
- Smallest fix: use the permitted ≤3 sentinels (reserve 5,000 µ$) before any held-out extraction: (1) an embeddings
  call with the injected provider, (2) qwen/alibaba with `max_price`, (3) the reader with the pinned route and no
  temperature. Record the endpoint that served each one. haiku/anthropic would remain untested and should be listed as
  such.

**L3 — LOW — The answer byte bound is checked per call, mid-loop, not before the first answer**
- Evidence: subject_runner.py:958-964. On the development seeds, filtered contexts are 6,668-6,733 JSON-escaped bytes
  plus a 143-byte system prompt, the question, about 400 bytes of keys/provider and 1,024 bytes of framing. That is
  about 8.5k against the 10,000 bound, roughly 15% headroom. Full-context requests are 24.1-24.4k + 1,024 against
  30,000.
- Consequence: if one held-out world is larger, the run raises PreflightError after earlier answers and all extraction
  have been paid for.
- Smallest fix: build and check all 72 request bodies before the first dispatch, or make it a mandatory item in the
  sealing review.

**L4 — LOW — The prior inventory differs from the description and depends on ephemeral paths**
- Evidence: the current prior-inventory.json has **82 files** and prior-causal-signatures.json has **569 unique**
  signatures (151 world_id, 138 root_signal, 151 root_service, 129 correct_remediation). The brief said 48/423. All
  48 scenario files in both checkouts are included (verified by enumeration). The other 34 are under
  `/private/tmp/claude-501/.../scratchpad/`, which exist now but are ephemeral. Generated worlds under results/raw are
  not inventoried.
- Consequence: the exclusion check is reproducible from the signatures file, but the inventory's source files cannot
  be re-verified once tmp is cleaned.
- Smallest fix: update the receipt counts to 82/569, and copy or hash-archive the 34 scratch files, or label them
  non-reproducible.

**Note (no action needed):** the haiku and qwen endpoints price cache writes (0.125 and 0.40625 per million) above the
prompt rate, and `max_price` does not cover cache writes. Settlement takes `max(token price, usage.cost)`
(subject_gateway.py:137-145), and the byte-based input bound is several times the token count, so the cap is not at risk.

### Verified (supports readiness on these points)
- The provider object, including `max_price`, is injected before the byte bound is computed (subject_gateway.py:63-80).
  The runner (subject_runner.py:959-961) and the gateway count the same body.
- `max_price` equals the snapshot primary-endpoint price for all four models. Tiered overrides apply only at ≥100k
  (haiku) or ≥256k (qwen) prompt tokens, which the 60,000 input bound never reaches.
- Reserve arithmetic reproduces exactly: 63 x 12,108 + 9 x 27,108 + 5,000 + 5,000 + 27,108 = 1,043,884 ≤ 1,050,000
  < 3,000,000. The validator's integer-microdollar and nullable-temperature checks match the manifest.
- Candidate identity: manifest `binary`/`snapshot_binary` hashes = identity.json = candidate.json (RS 1dfc90d, engine
  99a87cd). Delivery head 4cc5fd2 is recorded only as a note.
- Not independently verifiable (implementer-reported): 59 Python tests, the actual-binary fake-provider pass, and
  `runtime_tree_sha256` 10a8e68f… (the runner checks it at run time).

## Verdict

**NOT_READY.** The guards are fail-closed and the $3.00 cap cannot be exceeded. However, D1 shows that the approved
envelope cannot complete extraction at its own $1.85 estimate, because each per-world sub-cap must also hold back
one worst-case reservation of about $0.13-0.15. Resolve D1 by owner approval of about $3.35, or by measured evidence
that one world costs no more than about $0.50. Then fix D2, run the L2 sentinels (which also settle L1), refresh the
receipt counts (L4), and re-hash the manifest. A sealing review after extraction and before any answer remains
required regardless (subject_runner.py:898-900).
