# Subject resolution held-out run — 2026-11-14

**Completed; qualification failed. Verdict: `NOT_JUSTIFIED_BY_THIS_RUN`.** The
registered run supports no efficacy conclusion for or against subject resolution.
Resolution was unavailable in every resolution-bearing read, and the full-context
reader scored zero despite receiving the required evidence. The graph leg was not
distinguished from alias expansion; no claim. Production activation remains gated.

The updated credential passed authentication and a frozen embedding probe. The
unchanged experiment then completed all 75 writes and 72 registered answers. Six
writes completed with errors; completion does not mean error-free extraction.
Independent result review reproduced every score, request identity and gate and
returned **READY_FOR_REPORT**, not approval of efficacy or production activation.

## Frozen inputs and execution

- [Protocol](../../../docs/plans/subject-resolution-heldout-2026-11-13.md),
  [attempt addendum](../raw/subject-resolution-heldout-20261114-attempt-2/attempt-addendum.md),
  [manifest](../raw/subject-resolution-heldout-20261114-attempt-2/manifest.json).
- Experimental RS candidate: `1dfc90d949a92982e63ac80a838e6feac53068d6`;
  engine: `99a87cd80fd20f42ae1b7b343d28a14da000d14c` (Mnestic 0.19.2).
  The subsequently merged delivery candidate was not substituted into this run.
- Harness runtime SHA-256:
  `110a801437346909f4ea7980caedc94a743f1a5a498b39a0701a8bb030f011d9`.
  Scorer: worktree `natural-v1`. Reader: `openai/gpt-5.4-mini`, OpenAI provider,
  no fallback, 1,024 output-token maximum.
- Three registered seeds: `2026111301`, `2026111302`, `2026111303`; 25 writes/world.
  Six primary arms plus two negative controls, three reader repeats per world/arm:
  **72 answers, nine per arm, n=3 independent worlds**. L* is retrieval-only.
- Generator and seeds were committed before generation. This attempt began after
  the original attempt stopped on authentication before generating any world.
  Original failure artifacts and ledger remain preserved.
- Construction, overlap, index and mutant checks passed. Independent post-extraction
  sealing preceded answering. Every non-F context fits 1,200 tokens (maximum 1,183).
  F contains 4,013 / 4,020 / 4,018 context tokens; provider input also includes the
  question and system instruction. No input truncation or fallback was applied.

## Raw accuracy and validity

O = graph-disabled original read; L = alias/identifier lexical expansion;
G = graph subject leg; B = combined; K = keyword; F = full transcript.

| World | Raw reader accuracy | Validity and system status |
|---|---|---|
| 2026111301 | O/L/G/B/K/F each 0.000 | Resolution unavailable; L/G/B/L* text identical; 2 writes completed_with_errors; F ceiling failed; K repeat 1 output truncated, unparsed, scored 0 |
| 2026111302 | O/L/G/B/K/F each 0.000 | Resolution unavailable; L/G/B/L* text identical; 3 writes completed_with_errors; F ceiling failed |
| 2026111303 | O/L/G/B/K/F each 0.000 | Resolution unavailable; L/G/B/L* text identical; 1 write completed_with_errors; F ceiling failed; K repeat 0 output truncated, unparsed, scored 0 |

Every primary arm's equal-weight world mean is **0.000**. Paired B−L, G−L and B−G
are each 0.000 in each world. Both negative-control means are also zero. The
preregistered prior-only answer scores **0.4** in every world; discriminating B
accuracy is zero. These are reproduced raw outcomes, not evidence of equivalent
retrieval quality. There is no significance, confidence-interval or population claim.

All 72 rows remain included, with no rescoring, re-asking, exclusion or replacement.
Sealed scope/time/integrity-invalid counts are zero. The two truncated K outputs
are reader failures scored zero under the frozen protocol, not excluded invalid
cells. The `zero_scope_time_invalid_cells` gate does not describe output truncation.

## What failed

**Resolution:** all L/G/B/L* reads report `unavailable`, route `none`, with no recorded
cause. The candidate conflates permit unavailability, a 25 ms timeout and engine
error at this outcome; the run cannot choose among them. L/G/B/L* contexts are
byte-identical within each world, so their intended mechanisms were not compared.
B and L* required-source recall and complete-anchor coverage are both zero.
`Lstar_complete` and `graph_distinguished` fail in every world.

**Reader ceiling:** all nine F answers finished normally, parsed as the requested
JSON, and received the required source facts and naming bridges. Most fields say
`unknown`; the frozen scorer correctly awards zero. Answers frequently quote the
neutral nickname sentence saying it has no definition or associated facts. The
reader may have anchored on that sentence or failed the alias-to-identifier-to-fact
link; the causal explanation is untested. F=0 indicates construction/reader difficulty
(P4). The run has no working full-context ceiling and cannot attribute zero accuracy
to retrieval. No scorer/schema or transport failure was found in these F rows.

**Extraction:** 69 jobs completed normally and six completed_with_errors (2/3/1).
The sealing review found five provider content-filter chunk failures, three on
target-evidence sources. All jobs reached terminal state; checkpoints were sealed
with those losses retained. The earlier progress check counted failed/cancelled jobs
and missed partial failures; this report corrects that count. F uses the public
transcript, so extraction losses do not explain the full-context failure.

**Output limits:** `2026111301-K-1` and `2026111303-K-0` reached 1,024 output tokens
(`length` / `max_output_tokens`) while emitting transcript text, leaving unparsed
JSON. Both keep their zero scores. The other 70 answers finished with `stop`.

## Predictions and acceptance gates

| Prediction | Outcome |
|---|---|
| P1: L ≤0.60 | Numerically passes; uninformative with universal zero accuracy |
| P2: B−L ≥0.15 and wins in two worlds | Fails: zero difference in all worlds |
| P3: G and B ≥0.70; B within 0.05 of G | Accuracy floor fails; difference clause passes vacuously |
| P4: F ≥0.95 | Fails: F=0; construction/reader difficulty |
| P5: O and K ≤0.50 | Passes vacuously; no demonstrated shortcut resistance |
| P6: mutant abstention and identity safeguards | Abstention is uninformative; no observed identity violation |

Failed gates: `B_minus_L`, `two_world_wins`, `B_floor`, `discriminating`,
`full_context`, `Lstar_complete`, `graph_distinguished`.
Numerical passes of `B_minus_G`, `pressure`, `contrasts` and `mechanisms` provide
no supporting efficacy evidence: the reader abstains and the resolver is unavailable.
`identity` and `zero_scope_time_invalid_cells` record observed integrity checks;
they do not establish mechanism quality.

## Costs and provenance limits

| Accounting item | USD |
|---|---:|
| New settled ledger charges, 794 dispatches | 1.069710 |
| Conservative carry-forward reservation | 0.000075 |
| Total conservatively accounted | **1.069785** |
| Owner-approved cumulative hard cap | **3.000000** |

The carry-forward bounds the original failure, diagnostic failure and successful
qualification probe. Prior failed-call actual billing remains unknown; the successful
probe reported $0.0000001. These are conservative ledger amounts, not an invoice.
There was no fresh $3 allowance. Each world's extraction charge
($0.289696 / $0.298058 / $0.306691) stayed below $0.65; non-extraction accounting
($0.175340) stayed within the protected $1.05. All 794 new dispatches settled,
with zero transport retries and no in-flight requests. Extra extraction calls are
distinct accounted requests; their specific attribution to JSON re-asks is inferred,
not directly established by the trace. The old replay allowance remains $0.92/$1.

Generated public/oracle hashes were recorded in local construction/overlap receipts
before extraction, **not precommitted in the manifest**. This is a disclosed provenance
deviation. The generator/seeds were committed before generation and reviewed hashes
match the sealed artifacts. No retrospective manifest change was made. The ledger
was closed after review with one append-only terminal row to prohibit further spend;
this is completion bookkeeping, not an additional experiment failure.

The run used preserved qualified binaries without a rebuild. No controlled latency
or resource-performance comparison was conducted. Database checkpoints and
working stores remain local; the committed text artifacts retain hashes, raw provider
responses, contexts, answers, traces and review evidence. No vendor ranking or
production deployment follows from this run; feature flags remain off by default.

## Evidence and next work

- [Raw result](../raw/subject-resolution-heldout-20261114-attempt-2/result.json)
  and [terminal accounting receipt](../raw/subject-resolution-heldout-20261114-attempt-2/terminal-status.json).
- [Independent result review](../raw/subject-resolution-heldout-20261114-attempt-2/result-review.md),
  [Workflow provenance](../raw/subject-resolution-heldout-20261114-attempt-2/result-review-manifest.md),
  and [finding dispositions](../raw/subject-resolution-heldout-20261114-attempt-2/result-triage.md).
- [Independent sealing review](../raw/subject-resolution-heldout-20261114-attempt-2/sealing-review.md)
  and [sealing dispositions](../raw/subject-resolution-heldout-20261114-attempt-2/sealing-triage.md).

Next, diagnose `unavailable` against saved checkpoints without inference, distinguishing
the permit, timeout and engine-error paths. Separately qualify a full-context reader
on development worlds before another confirmation attempt. These three worlds have
now been observed: changes require a labelled exploratory phase and fresh preregistered
confirmation, with a stated cost and owner authorization before new paid calls.
Do not tune, rescore or extend this registered run.
