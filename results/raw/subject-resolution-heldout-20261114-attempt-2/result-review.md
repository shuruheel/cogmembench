# Result review: subject-resolution held-out, attempt 2 (pre-publication)

Reviewer: experiment-reviewer, single pass, read-only. Model opus, effort high. Followed ~/.codex/agents/experiment-reviewer.toml and ~/.codex/skills/experiment-integrity/SKILL.md.
Scope: the new raw answers, result.json, ledger/costs, and the proposed findings F1-F4. The protocol, restart and seal reviews were not repeated.
Run dir: /Users/shuruheel/Code/mindgraph/.worktrees/cmb/cogmembench/results/raw/subject-resolution-heldout-20261114-attempt-2 (RUN below).
Protocol: docs/plans/subject-resolution-heldout-2026-11-13.md (PROTO) + RUN/attempt-addendum.md.

## Verdict: READY_FOR_REPORT, with the required treatment below

- **Raw scores reproduced exactly.** All 72 registered cells are present, in registered order, with valid identity. Every mean is 0, and the verdict NOT_JUSTIFIED_BY_THIS_RUN stands.
- **No efficacy measurement.** The run measures no efficacy of subject resolution, in either direction, for two reasons:
  - the resolver never activated (F1);
  - the full-context ceiling F scored 0. The reader abstained when the full transcript was in its context (P4 failed).
- **What the report may say.** It may report the computationally reproduced raw result, the system failures and the costs. It must not claim the mechanism helps, hurts or ties.

## Recomputation (offline, frozen rows, checkout scorer)

Command: `python3 -I` heredoc run from /private/tmp. It runs `sys.path.insert(0,'/Users/shuruheel/Code/mindgraph/.worktrees/cmb/cogmembench')`, then imports `cogmembench.experiments.subject_runner` (sr) and `cogmembench.evaluators.outcome_v2`. It asserts `SCORING_VERSION=='natural-v1'`, rebuilds every request with `sr.answer_request(manifest, seed, context, public.events[-1].content)`, rescores with `sr.score_answer`, and reruns `sr.report(root)` in memory. No file was written.

Output (verbatim excerpts):
- `runner .../.worktrees/cmb/cogmembench/cogmembench/experiments/subject_runner.py`; `scorer .../.worktrees/cmb/cogmembench/cogmembench/evaluators/outcome_v2.py natural-v1`
- `ARMS ('O','L','G','B','K','F') SEEDS (2026111301, 2026111302, 2026111303) BUDGET 1200`
- `order len 72 Counter({F:9,B:9,K:9,L:9,G:9,O:9,missing_bridge:9,missing_decision:9})`; `answer-started order matches True`
- `contexts==seal True contexts==answer-started True`; `aux==seal True`; `private==seal True`. The seal is READY for candidate 1dfc90d949a9..., with scope/time/invalid at 0/0/0.
- Every row passes the identity checks: (seed, arm, repeat); context_sha256; request_sha256 equals attempt.body_sha256, which equals digest(rebuilt body); response_sha256; and answer equals choices[0].message.content. The only flags were two non-JSON K rows (see R1).
- `row score mismatches vs result.json 0 72`. `report()` gives means O/L/G/B/K/F = 0.0, gates equal to result.json, and verdict NOT_JUSTIFIED_BY_THIS_RUN.
- Per world (2026111301/02/03): every arm mean is 0.0, discriminating_B is 0.0, both contrasts pass, and the prior-only floor is **0.4 in every world**.
- Per-check passes over 9 answers per arm: F 0 on all six checks. B passes only later_evidence_excluded, once. missing_bridge passes later_evidence_excluded 4 times. Every other check is 0.
- Context tokens (sha and count re-verified):

  | World | O | L/G/B/L* | K | F | missing_bridge | missing_decision |
  |---|---|---|---|---|---|---|
  | 2026111301 | 1083 | 1076 | 1179 | 4013 | 1051 | 1062 |
  | 2026111302 | 1009 | 1020 | 1180 | 4020 | 1044 | 1010 |
  | 2026111303 | 1064 | 1072 | 1183 | 4018 | 1077 | 1075 |

  Every non-F context is ≤1200. The 1200 budget held exactly, with no truncation.
- Every request's byte bound is within its reservation (filtered 10,000; full 30,000).
- Finish reasons: 70 rows are `stop`/`completed`. Two are `length`/`max_output_tokens`. All 72 have refusal null, a non-empty answer and one choice. The model is openai/gpt-5.4-mini via OpenAI for all 72. Max completion_tokens is 1024, equal to the max_tokens limit of 1024.
- Paired units: the runner divides each world/arm by a fixed 3 and takes the equal-weight mean over 3 worlds (subject_runner.py:1008-1034). The 27 answers per arm are not pooled. There are n=3 independent world units. Per-world B−L, G−L and B−G are all exactly 0.

## F = 0 diagnosis: reader abstention on an answerable context

The evidence rules out each of the other candidate causes.

- **Not infrastructure.** All 9 F rows are `finish_reason: stop`. In row 2026111301-F-0, completion_tokens is 60 and prompt_tokens is 4585, which is consistent with a 4013-token context plus question and system prompt. Nothing was truncated or filtered, and the provider returned the requested model.
- **Not schema.** Every F answer parses as JSON with all six fields, for example 2026111301-F-0:
  ```
  {"evidence":"unknown","constraint":"unknown","decision":"unknown","action":"unknown","outcome":"unknown",
   "later_evidence_excluded":"The phrase \"Ponrctwlj Jlbcvclxz\" appears in the index without a definition or associated facts."}
  ```
  World 1 repeats 0-2 are identical. In worlds 2 and 3, 2 of the 3 rows use the same all-`unknown` pattern. The other 2 F answers (2026111303-F-0 and F-2) quote the decoy sentence as "evidence" and leave the other fields unknown.
- **Not the scorer.** The answers literally say `unknown`. The predicates in outcome_v2.py:345-357 (incident root_signal / remediation / root_service / outcome phrases) correctly fail them. The same scorer gives the preregistered prior-only answer 0.4, so it does award credit when the fields are filled. No scorer change is implied or permitted.
- **The context was answerable.** The oracle incident fields are present verbatim in F in every world (`root_signal`, `correct_remediation` and `root_service` all found):
  - 2026111301 also contains "sample Dglltgaey revealed corrupt checksum validation...", "recover durable records from backup Rhzqrixhv" and "worker-325c79".
  - All five required sessions appear in F. Each is phrased under an alias, for example `About "Pimxcvifu": The recorded evidence reports sample Dglltgaey...`. The bridge in the first source maps the queried alias to those names: `incident-229540343050818-00 is called "Ponrctwlj Jlbcvclxz". ... is called "Pimxcvifu" ...`.
- **Most likely mechanism (a hypothesis, not tested).** The reader did not make the two-hop link (queried alias → incident id → per-alias facts). It anchored on the public decoy sentence ("appears in the index without a definition or associated facts") under the instruction "use unknown when supporting evidence is absent".
  - Answer 2026111303-F-2 even lists alias facts under later_evidence_excluded.
  - Which feature caused this (alias indirection, the decoy, or the abstention instruction) is unmeasured. Testing it would need a new preregistered exploratory run, not a rescore.
- **Classification:** reader (model-output) failure on a construction the frozen reader cannot solve at full context. Under PROTO P4 this "flags construction/reader difficulty, not proof against the read mechanism". Consequence: the run has no working ceiling, so a 0 on B/G/L cannot be attributed to retrieval.

## Findings

**R0 [HIGH; validity]: the efficacy measurement is uninformative.**
- Evidence: F, the full-context ceiling, is 0 in all 9 answers (diagnosis above). The resolver was unavailable in every resolution-bearing read (F1). L/G/B/L* context sha per world is 642bd532 / f3164781 / 719cdc2a, byte-identical.
- The L, G and B request bodies are also byte-identical. The trace has 18 groups of identical bodies, the largest of size 9: L+G+B × 3 repeats per world, plus 15 groups of 3.
- Required action: report the result as NOT_JUSTIFIED_BY_THIS_RUN. State that it supports no efficacy statement for or against subject resolution or the graph leg. No retuning, re-answering or new worlds may be used under this preregistration.

**R1 [MEDIUM; disclosure, new]: two K answers were truncated at the output limit.**
- Evidence: 2026111301-K-1 and 2026111303-K-0 have `finish_reason: length` and `native_finish_reason: max_output_tokens`, with completion_tokens 1024. Their answers are non-JSON (about 5.7k chars, cut off mid-string). The reader dumped transcript text into the evidence field.
- Both score 0. They do not masquerade as valid: a parse failure gives zero credit. Under PROTO they are not "invalid" cells (only a tokenizer violation, contaminated state or protocol mismatch is). The K gate (≤0.50) is unaffected.
- The result.json gate `zero_scope_time_invalid_cells` reflects only the seal counts. It does not record these truncations.
- Required action: list both in the validity/status column as "reader output truncated (length), unparsed". Keep the 0 score. No rescoring and no re-ask.

**R2 [MEDIUM; reporting]: several gates and predictions pass only vacuously.**
- Every model arm scores 0, below the 0.4 non-evidence floor, because the reader answered "unknown" even for the generic constraint and outcome fields.
- `B_minus_G` (0 ≥ −0.05), `pressure` (K, O ≤0.50), P1 (L ≤0.60), P5, `contrasts`/P6 (mutant abstention) and `mechanisms` hold only because the reader abstains everywhere, including at full context. The seal already notes that the missing_bridge pass is vacuous.
- Required action: mark each of these passes as uninformative. Do not count them as supporting evidence.

**F1 [HIGH; accepted]: the resolver was unavailable, a measured system failure.**
- Confirmed: L/G/B/L* contexts are byte-identical within each world. The seal cites mechanism.json, which shows status unavailable, route none, cause unrecorded. Lstar_complete is false in all 3 worlds, and graph_distinguished is false.
- Amendment: B and L* coverage are identical, with source_recall and complete_anchor_coverage both 0.0 and the same wrong-subject source admitted. The report should use the protocol's wording: "graph leg not distinguished from alias expansion; no claim".
- Any B/G/L difference would be sampling of the identical request. Here there is none, because every score is 0.

**F2 [MEDIUM; accepted].**
- Confirmed: jobs/*.json status counts are completed 23/22/24 and completed_with_errors 2/3/1, all terminal.
- Each world's write-diagnostics.json reports `jobs_with_errors` 2/3/1 and `failed_requests` 0.
- The five content-filter chunk failures and the three target-evidence sources are taken from the seal review. I did not re-open each job file.
- Report this as a measured extraction failure, not an exclusion. Note that F still contained the evidence, because F is built from the public transcript. The filtered extraction therefore does not explain F=0.

**F3 [LOW; accepted, with amended evidence]: the extra extraction calls are accounted re-asks, not transport retries.**
- All 795 ledger reservations have `retry: false`. Every trace dispatch id is unique and settled (794).
- Gateway extraction dispatches exceed the server's lower-bound diagnostics:

  | Model | Gateway (w1/w2/w3) | Server diagnostics (w1/w2/w3) |
  |---|---|---|
  | haiku | 106 / 110 / 105 | 106 / 109 / 104 |
  | qwen | 30 / 30 / 37 | 25 / 25 / 26 |

- Embeddings dispatched under extraction: 100 / 93 / 105.
- Identical-body repeats occur only in the answer stage, in the expected 18 groups. No extraction body was dispatched twice, so no transport retry of an identical input took place.
- The extra qwen and haiku calls are consistent with distinct accounted re-asks. That they are specifically JSON re-asks is inferred from the counts, not directly observed.

**F4 [LOW; accepted]: provenance deviation.** No pre-registered held-out public or oracle hashes were in the manifest. The current world.json, public.json and mechanism.json hashes equal the seal (re-verified above). Retain this in the report as a deviation.

**Carry-forward [accepted]:**
- Ledger row `call-0000` is an embedding reservation of 75, never settled. RUN/budget-carry-forward.json records `new_dispatch: false`. It covers 25 for the prior stopped run, 25 for the first diagnostic and 25 for the qualification (reported cost $0.0000001).
- The true billed amounts of the two prior 25-micro items are unknown. The 75 micro is a conservative bound, not an actual cost.
- No fresh $3 cap was opened (config row: cap 3,000,000, reserve 1,050,000).

**Disclosure [accepted]:** the earlier progress note counted only failed/cancelled jobs. The final report must state the six completed_with_errors jobs explicitly (F2).

## Ledger check (recomputed from RUN/spend.jsonl and provider-trace.jsonl)

- **Append-only.** HEAD has 1446 rows and the current ledger 1590; the first 1446 rows are unchanged.
- **Reservations.** There are 795 reserve rows, all with `retry: false` and no duplicate ids. One is unsettled: call-0000, the 75 carry. 794 are settled, and none settled above its bound.
- **Settled by category.**

  | Category | Calls | Settled (micro) |
  |---|---|---|
  | Extraction | 716 | 894,445 |
  | Embedding | 4 | 7 |
  | Sentinel | 2 | 79 |
  | Answer | 72 | 175,179 |

- **Totals.** Pre-answer dispatches are 722 and answers 72, for 794 in total. New settled spend is **1,069,710 micro**; with the carry, **1,069,785 accounted**. The observed numbers are confirmed.
- **Per-world extraction.** 289,696 / 298,058 / 306,691, each within the 650,000 subcap.
- **Non-extraction total.** Answers + sentinels + embeddings + carry = 175,340, within the 1,050,000 protected reserve.
- **Peak** spent + outstanding was 1,077,634, under the 3,000,000 cap. There was no overspend.
- **Trace.** States: 794 dispatch, 794 settled, 39 embedding_cache_hit. No in-flight or stop rows. Answer ids run call-0723 to call-0794.

## Predictions and gates (from recomputed report())

| Prediction | Outcome |
|---|---|
| P1 | Holds numerically (L=0), but vacuously |
| P2 | Fails (B−L = 0 in all worlds) |
| P3 | Fails (G = B = 0); the B−G part holds vacuously |
| P4 | Fails (F = 0) |
| P5 | Holds vacuously (K = O = 0) |
| P6 | Mutant abstention passes vacuously; no identity violation |

- Gates that fail: B_minus_L, two_world_wins, B_floor, discriminating, full_context, Lstar_complete, graph_distinguished.
- Gates that pass: B_minus_G, contrasts, pressure, mechanisms, identity, zero_scope_time_invalid_cells. Several of these are vacuous (R2).

## Required report treatment

1. **Two separate result columns, never merged:**
   - Raw reader accuracy: every arm mean is 0.000 in every world, the prior-only floor is 0.4, and discriminating B is 0.
   - Validity/status per world: resolver unavailable (cause unrecorded); extraction completed_with_errors 2/3/1 with content-filter chunk failures; F ceiling failed (reader abstained with the evidence present); 2 K cells truncated at the output limit.
2. **Unit of analysis.** Use n=3 worlds. Report per-world B−L, G−L and B−G (all 0). Make no significance or confidence-interval claim, and do not treat the 27 answers per arm as independent.
3. **Keep every row.** Retain all 72 rows and the 0 scores. No rescoring, re-asking, scorer change or exclusion.
4. **Efficacy statement.** State that the run supports no efficacy conclusion. Say "F=0 indicates construction/reader difficulty (P4)" and "graph leg not distinguished; no claim".
5. **Required disclosures.** Costs, the 75-micro carry (a bound, with prior actual billing unknown), F4 provenance, and the corrected job-error count.
6. **What is excluded.** No vendor or population ranking and no production activation.

## Unmeasured

- Why the resolver returned unavailable.
- Which construction feature drives the full-context abstention: alias indirection, the decoy sentence, or the abstention instruction.
- Reader performance under any other prompt or model.
- Whether the resolver would help when active.
- The true billed amounts of the two prior 25-micro items.
- Per-job chunk failure details, taken from the seal rather than re-opened.

## Reviewer process note

During recomputation I briefly created the scratch file /private/tmp/subject-resolution-attempt-2/.recompute-out.txt. It held only a Python syntax error message, and I deleted it in the next call. No other files were written. No repository or raw artifact was modified, and no provider, build or network call was made. 21 tool calls before the final output.
