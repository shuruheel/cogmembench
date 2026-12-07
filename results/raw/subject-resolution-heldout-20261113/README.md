# Subject-resolution held-out execution — 2026-11-14

**Stopped at the first embedding connectivity check, before held-out generation. No efficacy result.**

The owner approved a $3.00 cap. Independent Workflow review first returned NOT_READY
for missing extraction reservation headroom, then READY after the documented cost
forecast and execution controls were corrected. The manifest was validated and
committed at `2ebe017` before dispatch. The frozen candidate remains Rust `1dfc90d`
with Mnestic `99a87cd`; production integration is separately tracked by PR #166.

The first of three registered sentinels attempted `openai/text-embedding-3-small`
through the metered gateway. The gateway raised `HTTPError`, returned HTTP 400 to
the driver, retained its 25-microdollar reservation, and wrote a terminal stop.
The frozen gateway did not retain the upstream status or error body, so the cause
and actual billed amount are unknown. Do not infer a provider schema defect from
the local 400 alone. No second request or retry was made.

- Conservative accounted charge: **$0.000025**; actual billing unknown.
- Held-out worlds generated/extracted: **0/0**.
- Answers: **0 of 72**. Scores and comparative efficacy: **not measured**.
- Separate saved-graph replay allowance: unchanged at **$0.92/$1.00 used**.

`terminal-status.json`, `spend.jsonl`, `provider-trace.jsonl`, and `execution.log`
preserve the failure. The terminal ledger cannot be resumed. A future attempt
requires a separately recorded protocol decision and provider qualification; it
must preserve this attempt and cannot silently reuse or reset its ledger.

Offline qualification remains valid: 59 harness/scoring tests, the actual candidate
fake-provider fixture, and the earlier Rust/read/render/storage checks passed.
The closure review establishes permission to attempt execution, not proof of a
working upstream embedding route or successful retrieval.

A read-only check of the provider documentation confirms the embedding endpoint
accepts a `provider` routing object; this alone cannot diagnose the failed request
([OpenRouter embedding API](https://openrouter.ai/docs/api/api-reference/embeddings/submit-an-embedding-request),
opened 2026-11-14). A local credential-format check found the expected key prefix,
no whitespace and no unexpanded variable reference; it did not establish validity.
The next diagnostic improvement should retain sanitized upstream status/error codes
without logging credentials. No further upstream request was sent to obtain them.
