# Full-context reader development qualification — 2026-11-15

**Completed: NOT_QUALIFIED.** All five case means are zero. Neither the fixed
explicit-linking instruction nor removing the neutral index note produced a working
full-context reader. All 45 responses finished normally and parsed; this is an
observed reader failure, not an output-limit or missing-response failure. Independent
result review returned **READY_FOR_REPORT** and reproduced every score and gate. No production or retrieval efficacy claim follows.

This follows the [resolution diagnosis](../../../docs/evidence/subject-resolution-diagnosis-2026-11-14/README.md):
the saved-checkpoint replay exceeded a 25 ms deadline with 30–40 ms resolver work
and zero queue wait. A disposable timeout intervention exposed output instructions
detected as subjects, plus nickname ambiguity between an incident and a Concept.
Those findings and this reader qualification are separate: no graph retrieval or
extraction was performed in the development reader run.

## Frozen design and identity

[Protocol](../../../docs/evidence/subject-resolution-diagnosis-2026-11-14/reader-qualification.md),
[manifest](../raw/subject-reader-development-20261114-v2/manifest.json), and
[exact requests](../raw/subject-reader-development-20261114-v2/requests.json).
Run ID `aaad22c3-88f3-488e-90f5-97ad22ea5e58`; code revision
`0e08c596f51426a78a8882ccd632e83897ab170c`; worktree scorer `natural-v1`.
Reader `openai/gpt-5.4-mini`, OpenAI provider only, no fallback, temperature omitted,
1,024 output-token cap. World and request hashes were frozen before dispatch.

Three declared development seeds, **67101 / 67102 / 67103**, five cases and three
repeats per world/case: **45 answers, nine per case, n=3 world units**. This is
post-hoc development informed by the failed held-out run, not independent confirmation.
The candidate prompt explicitly addresses alias linking and the neutral note; it
must not be described as a blind intervention. No new prompt/model selection was
made after observing these answers.

The original and explicit-linking full-context cases see all 25 public sessions.
Each other case removes exactly one specified source session and preserves the
remaining bytes/order. Full-context reader inputs are outside the retrieval
1,200-token budget. Context-only counts and provider input counts are distinct.
There is no private oracle in a request, ingestion, embedding, graph read, or extra
sentinel call. The prior closed held-out result was not rescored or modified.

## Results and validity

| Case | Mean natural-v1 accuracy | Valid responses | Interpretation |
|---|---:|---:|---|
| Full context, original prompt | 0.000 | 9/9 | No working baseline ceiling |
| Full context, explicit-linking prompt | 0.000 | 9/9 | Candidate failed |
| Full context without neutral note, original prompt | 0.000 | 9/9 | Removing the note did not repair the reader |
| Missing naming bridge, explicit-linking prompt | 0.000 | 9/9 | Required abstention passed, but uninformative with failed positives |
| Missing decision, explicit-linking prompt | 0.000 | 9/9 | Required decision/action abstention passed, but uninformative with failed positives |

Each case's mean is 0.000 separately in each of the three worlds. Each world's
linking-minus-original and no-neutral-minus-original differences are 0.000. The
preregistered prior-only answer scores **0.4** in every world; candidate
discriminating evidence/decision/action accuracy is zero. Reported accuracy is
the unchanged scorer's raw outcome. It does not establish equivalence of prompts
or retrieval mechanisms, nor a population effect.

All 45 cells are present, none excluded/replaced, and all finish with `stop`.
There are no truncated answers or provider refusals. The full-mean, each-world
and discriminating gates fail; candidate-output validity and negative-control
abstention pass. The latter is evaluated against the explicit-link instruction:
closed-world elimination is not an allowed substitute for the missing bridge.
No significance or confidence-interval claim is made.

## What the responses establish

The original and no-neutral cases return `unknown` for all five factual fields in
all nine responses each. The explicit-linking case returns `unknown` for constraint,
decision, action and outcome in all nine responses; its three non-unknown evidence
fields still fail the frozen evidence predicate. Thus zero accuracy is not explained
by a JSON parser rejecting otherwise correct answers.

Several answers place source facts into `later_evidence_excluded`, including a
no-neutral response that lists payload statements while leaving every factual field
unknown. The question requests that field but does not state an explicit read cutoff.
Whether that wording or the date wrappers caused the reader to exclude answerable
evidence is an **untested hypothesis**. Alias indirection, conservative abstention instructions, default reasoning effort
(all responses report zero reasoning tokens), and reader limitations remain competing
hypotheses. The
observations do establish that removing the neutral note alone was insufficient,
and that this fixed explicit-linking prompt did not qualify the reader.

The reviewer verified that the naming bridge and all target facts were present.
An offline oracle-shaped answer scores 1.0 in all three worlds. The same answer
inside Markdown JSON fences scores zero, an unrelated scorer limitation: no answer
in this run used fences. No scorer rule was changed.

No additional inference, replacement scoring, prompt search, new model or replacement world
was used to rescue the result. A future development check should first establish
that the reader can answer a minimal direct-fact positive control, then isolate
alias linking and temporal/output instructions. Those checks have not been run.

## Accounting and execution

| Item | USD |
|---|---:|
| Provider-reported charges in the 45 usage records | 0.0750294 |
| Conservative settled ledger total | **0.166978** |
| Frozen maximum reservation for all 45 calls | 1.067379 |
| Authorized cap for this development phase | **1.250000** |

The ledger prices all tokens at the pinned ceilings and takes the larger of that
amount and each reported charge, rounding upward. Provider prompt-cache discounts
explain the lower reported total; these usage fields are not an independently
verified billing invoice. Aggregate usage: **205,770 input tokens**, **2,807 output
tokens**, including **136,192 cached input tokens**. Repeats share cached prompt prefixes;
they are not additional independent world samples. All 45 reservations settled;
retained bounds and in-flight calls are zero. No retries or redirects occurred.
The ledger is terminal after the fixed schedule.

The owner said “Please continue” after the disclosed $1.25 cap and 45-call plan;
the assistant explicitly stated it would proceed under that cap. The receipt records
that continuation and context, rather than inventing a literal “Approve $1.25 cap”
quote. The earlier held-out run remains separately accounted at $1.069785; combined
conservative accounting for those two completed phases is **$1.236763**. The separate
aborted November 13 attempt retains a $0.000025 reserve, making **$1.236788**
including that attempt. The old saved-graph replay allowance remains
$0.92/$1.00 used. No native builds, deployment, tag publication or default activation.

## Review and retained evidence

The independent [result review](../../../docs/evidence/subject-resolution-diagnosis-2026-11-14/review/result/result-review.md)
recomputed all 45 scores, masks, input/output hashes, gates and accounting offline.
Its [provenance and findings triage](../../../docs/evidence/subject-resolution-diagnosis-2026-11-14/review/result/triage.md)
record the Workflow pass and limitations. READY_FOR_REPORT approves the faithful
failure report; it does not qualify the reader.

- [Raw result](../raw/subject-reader-development-20261114-v2/result.json),
  [terminal accounting](../raw/subject-reader-development-20261114-v2/terminal.json),
  [ledger](../raw/subject-reader-development-20261114-v2/spend.jsonl), and
  [raw answers](../raw/subject-reader-development-20261114-v2/answers).
- [Execution process record](../../../docs/evidence/subject-resolution-diagnosis-2026-11-14/reader-execution-process.json)
  binds the clean code revision, all package Python source hashes before execution
  and before reporting, and the one-time start marker hash. Receipt and review/report
  paths and hashes are distinct. These are process records, not cryptographic
  authentication of their human authors; deliberate deletion of local run markers
  remains outside the runner's cooperative no-restart guard.
- [Protocol and runner reviews](../../../docs/evidence/subject-resolution-diagnosis-2026-11-14/review/triage.md)
  preceded execution. The focused closure returned READY and verified timing
  extracts. Its temporary report was lost during cleanup and was
  [recovered from the durable Workflow transcript/journal](../../../docs/evidence/subject-resolution-diagnosis-2026-11-14/review/closure/recovery.json)
  before dispatch. Byte identity to the lost final report file is not claimed;
  the completed verdict and recorded report sections are preserved.
- All request/response bodies, raw HTTP response bytes, metadata, hashes, failures,
  costs and frozen development inputs are retained. 24 offline runner tests passed
  before dispatch, including authorization, optimized Python, interruption and cost
  guards. Those tests establish harness behavior; they do not establish reader quality.

The reader remains **unqualified for the next retrieval confirmation**. A failed
positive control must be repaired and independently qualified on development inputs
before interpreting another held-out retrieval comparison.
