# Sealing review manifest — subject-resolution held-out attempt 2

Written by the controller on 2026-11-14, after the reviewer returned its verdict. The reviewer wrote only `sealing-review.md`; the controller wrote this file.

## Review provenance

- Review type: independent post-extraction, pre-answer sealing review
- Mechanism: the Claude Code Workflow tool, run ID `wf_e099a09f-da3`, task `w1vcwckpv`
- Reviewer: exactly one agent, `experiment-reviewer:sealing` (agent ID `a4a5c97165b196cd2`). It spawned no subagents: its transcript records only Bash tool uses and no Agent or Workflow calls.
- Model: explicit `opus` override, resolved to `claude-opus-5-5`. All 67 model-stamped turns in the agent transcript show `claude-opus-5-5`.
- Effort: explicit `high`
- Tool calls: 22 of the 28-call cap
- Tokens: 167,824
- Duration: 428.7 s
- Reviewer definition: `~/.codex/agents/experiment-reviewer.toml`
- Method: `~/.codex/skills/experiment-integrity/SKILL.md`
- Workflow script: `.../workflows/scripts/subject-resolution-sealing-review-wf_e099a09f-da3.js`, sha256 `cce49df127402bd74ddbaf482979485506fa28cfbfb34586c8a0cb31dd565e58`
- Workflow journal: `.../subagents/workflows/wf_e099a09f-da3/journal.jsonl`, sha256 `53a42d492ebd4ec4a1d7b8ecf1c42fb33fb598bd21c16043a34bf8a4ae865b7e`
- Review output: `/private/tmp/subject-resolution-attempt-2/sealing-review.md` (78 lines), sha256 `41d275a0072d9146cbb5fa8fb7dbd256fa9ffac1207d1ac770cbecd27a6e0f52`

## Subject under review

- Repository: `/Users/shuruheel/Code/mindgraph/.worktrees/cmb`
- Worktree HEAD: `e97f69c7bd031a2ccba9b8a6562ac0130840bc8c`, branch `experiment/subject-resolution-heldout-attempt-2`
- Candidate: `1dfc90d949a92982e63ac80a838e6feac53068d6`
- Engine: `99a87cd`
- Natural set: natural-v1
- Run directory: `cogmembench/results/raw/subject-resolution-heldout-20261114-attempt-2`
- Protocol: `docs/plans/subject-resolution-heldout-2026-11-13.md` and `attempt-addendum.md`

## Raw-artifact immutability

The controller hashed the run directory before launching the review and again after the verdict. The digest is a sha256 over a sorted `shasum -a 256` listing of every file.

| | before review | after review |
|---|---|---|
| file count | 1128 | 1128 |
| tree digest | `30cbc9b93a2fab5327b6fb244f549ae552f874b75874608f470f9d7aad4817f7` | `30cbc9b93a2fab5327b6fb244f549ae552f874b75874608f470f9d7aad4817f7` |
| manifest.json | `9394257afbd0740861f48f7e4212d0afe55578a2a456d92354be864bbcb9c00e` | same |
| spend.jsonl | `6cf229885e6a033bf112699c9e55e4776a72c11c661ec43c78970adbc0154d19` | same |
| provider-trace.jsonl | `1aa58fafdad8c9115669bb280ad1915da8dec7373f043088f2942c8503b00c8b` | same |

Nothing in the run directory changed during the review. The review made no provider call and dispatched nothing: the ledger and the provider trace are byte-identical before and after.

## Verdict, as returned by the reviewer

**READY.** Counts at the context level, before any answers exist:

- scope_violations = 0
- time_violations = 0
- invalid_cells = 0

Whether individual answer cells are valid can only be determined once answers exist.

The per-file sha256 values for all 27 contexts, plus public.json, mechanism.json and world.json for each world, are in `sealing-review.md`. The reviewer reports that they match `pre-seal-inventory.json` key by key.

The reviewer listed these findings. Disclosure is required; none of them is an integrity defect.

- **F1, HIGH: the resolver was unavailable in all 12 resolution-bearing primary reads.** As a result, the L, G, B and L* contexts are byte-identical within each world. The B−L, G−L and B−G contrasts can therefore reflect only reader sampling. The Lstar_complete and graph_distinguished report gates will fail, and the cause is not recorded. No mechanism or graph-leg claim is permitted.
- **F2, MEDIUM: extraction completed, but the provider content-filtered some chunks.** Six jobs finished with errors. Five of them lost a chunk to the filter, and three of those chunks come from target evidence sessions. Report this as a measured failure, not an exclusion.
- **F3, LOW: candidate-internal JSON re-asks.** They are accounted for and are not transport retries.
- **F4, LOW: no pre-registered hashes for held-out inputs or the oracle in the manifest.** Identity rests on the construction and overlap self-hashes.
- **F5, INFO:** the exact keys the sealing JSON must use.

`sealing-review.json` has not been written. The parent may assemble it only from this verdict and these hashes.
