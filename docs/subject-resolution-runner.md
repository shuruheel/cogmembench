# Subject-resolution E0 runner

This runner implements the [registered experiment](../../docs/plans/subject-resolution-heldout-2026-11-13.md).
It is a local, opt-in candidate. A passing offline qualification does not enable the
feature in production or establish retrieval efficacy. O is the ordinary read of
the same B0/D6 write checkpoint used by every arm; it is not an unchanged-production-write baseline.

## Candidate settings

| Setting | Behavior |
|---|---|
| `MINDGRAPH_SUBJECT_RESOLUTION=lexical` | Exact, provenance-backed subject resolution and sparse query expansion. Unset/off preserves ordinary reads. Dense embeddings and intent analysis use the original question. |
| `MINDGRAPH_SUBJECT_NAME_CAPTURE=on` | Experimental write prerequisite: capture anchored names/retractions and attach uniquely proven aliases using scoped identity guards. Off by default. |
| Cargo feature `subject-experiment` | Enables the local graph/all-aliases variants and loopback embedding gateway. |
| `MINDGRAPH_SUBJECT_EXPERIMENT=graph`, `both`, `all-aliases` | G, B, and L* respectively. Unset/off supplies L when resolution is on. |
| `MINDGRAPH_EXPERIMENT_EMBEDDING_BASE_URL` | Feature-gated loopback provider gateway; the server receives a disposable local token. |

Capture retains the first current canonical witness across ordinary mentions. A new
explicit naming statement retains its own source for scoped admission. More than
64 eligible assertions still causes abstention. Legacy aliases/identifier properties
without a current naming witness are not silently promoted to identity. Restore or
identity changes require explicit write revalidation; reads never repair the store.

## Offline qualification

Use the isolated candidate checkout, an idle host, and at least 8 GiB free before the
build batch. Build serially with `-j 2`, `CARGO_INCREMENTAL=0`, the shared target, and
`--config 'profile.dev.package.mnestic.opt-level=2'`. The named latency result is for
this profile, not an unoptimized engine or an unspecified production deployment.

Build the `mindgraph-server` binary and `subject_snapshot` example with feature
`subject-experiment`. Run these fixtures with the same profile:

- `--test subject_resolution -- --test-threads=1` for the storage/resolution fixtures.
- `--test subject_resolution qualified_resolution_latency -- --ignored --test-threads=1 --nocapture`
  for the frozen 101-target/303-assertion Project-filter workload (p95 ≤10 ms; max ≤25 ms).
- `--lib subject_resolution_candidate_http -- --ignored --test-threads=1` for the
  process-flag HTTP fixture. It is deliberately excluded from parallel unit-test runs.
- `--lib subject_resolution_requires_complete` for full-anchor rendering/suppression.
- `--example subject_snapshot` for real-store provenance masking and FTS/HNSW deletion.

From this benchmark checkout, run the subject harness tests, `test_mindgraph_natural.py`
and `test_scoring_freeze.py`. Set `SUBJECT_CANDIDATE_BINARY` only for
`test_subject_candidate_http.py`: that test starts the actual local server and a fake
provider gateway. It never contacts an upstream provider. Synthetic ledger prices
are zero and are not a benchmark spend record.

`python3 scripts/subject-resolution.py development --directory <new-directory>`
creates audits for development seeds 67101–67103 only. The standalone snapshot tool
supports `export DB`, `fts-audit DB TERMS.json`, `mask DB DOCUMENT_UIDS.json`, and
`render-fixture INPUT.json`. Masking requires a disposable clone marker; never point
it at the frozen checkpoint. Export/index inspection opens the database, so hash a
checkpoint only after its initial export; all subsequent inspection uses clones.

## Sealed execution

The owner approved a **$3.00 all-in cap** on 2026-11-14. Execution reserves
$1.05 for answers/embeddings/sentinels and permits at most $0.65 extraction per
world. The reader omits temperature (`null`) and pins a provider without fallback.
Each model has a routing price ceiling applied before its request is reserved.

All stages except development require `--manifest`. A manifest with `qualified:false`
or missing artifacts is refused. Prepare the manifest described by the protocol;
do not manufacture a READY review to get past the guard. It binds:

- The candidate and standalone binary hashes; harness, generator, incident generator,
  tokenizer, scorer, gateway, protocol, development audit and prior causal signatures.
- A real-renderer capacity audit bound to the standalone binary and generator:
  all five target sources must be admitted on each development seed within 1,200
  exact tokens at the fixed 2,000-token server estimate. Generation repeats this
  construction gate before extraction. Every primary/contrast server read uses
  the same initial estimate, exact recount and at most one proportional retry.
- Actual import paths, the SHA-256 of the full benchmark Python module tree, and an
  independent qualification receipt covering that tree, candidate SHA and protocol hash.
- One absolute `run_directory` and `ledger_path=<run_directory>/spend.jsonl`.
- Registered seeds/settings, frozen models/rates/input-output bounds and the reserved
  upper bound for 72 answers, query embeddings, ≤3 sentinels and the optional retry.
  Rates must be nonnegative. Wiki output bounds must also fit the frozen provider cap.
- Provider keys by environment-variable **name**, never their values. The run manifest
  includes only non-secret server settings. No inherited provider credentials reach the server.

For each registered seed, `generate`, `extract`, `read --arm <arm>`, and `mechanism`
use `--directory <run_directory>/<seed> --seed <seed>`. Generation requires the frozen
qualification receipt and checks disjointness with prior and already generated worlds.
There is no resume/re-extraction or overwrite mode.

Start `gateway` with `--directory <run_directory> --gateway-config <config>`.
The gateway config must match the frozen ledger, reserve and rates. Use phase
`extraction` and the current world for writes, then `read` for read arms. Only the
single-flight loopback gateway holds the upstream key. Each call reserves its worst
case before dispatch. Write embeddings charge extraction; the same query vector is
cached per world for read arms. Refusal, transport failure or a subcap stop survives
process restart and stops further paid work. No automatic transport retry is taken.

Checkpoint exports include per-key naming completeness, active counts and stale
unretired counts (lower bounds when capped). These diagnose write-time invalidation;
reads do not repair witnesses. Required capture failures remain failed job receipts.

Extract once. Completed and failed job receipts, usage, actual ledger totals, index
separation audit and the checkpoint hash are retained. Failed system writes are
measured outcomes; they are not re-extracted. A gateway refusal is a harness invalidity
and stops the run. Clone the checkpoint for O/L/G/B/L* and both fixed masks. K and F
use raw sources. A masked clone is independently re-exported and checked for residual
naming/remediation evidence. Every context is saved before leak validation, including
failed contexts. The final text gets one scaled retry if over 1,200 tokens; it is never
truncated. L* produces no answers.

Before `answer`, the independent sealing reviewer writes `sealing-review.json` with
READY, the candidate SHA, every context-file hash, public/mechanism-file hashes,
private world-file hashes, and explicit scope/time/invalid counts. Answering reads
only public questions and sealed contexts, in the fixed 72-cell order. It uses an
`answer` gateway bound to the same global ledger. The report stage separately loads
the frozen private oracle, validates row/request/response/context identities, scores
with `natural-v1`, and applies every numerical, contrast and mechanism/coverage gate.
A passing result is `INVESTIGATION_JUSTIFIED_ONLY`; it is not rollout approval.

Any failed seal or missing answer prevents an efficacy verdict. Preserve artifacts
and the terminal reason. Do not regenerate held-out worlds, change masks, tune ranking,
substitute providers, or consume the separate saved-graph replay allowance.
