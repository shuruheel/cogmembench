# Result review manifest — subject-resolution held-out, attempt 2

- Controller: Claude Code (claude-opus-5-5), Workflow tool, session 2d450e02-d72b-4627-a1ec-79fdd0a100c5
- Workflow run: `wf_7cb49c28-e6a` (task `wjj15ay0p`), script `subject-resolution-attempt-2-result-review-wf_7cb49c28-e6a.js`
- Transcript dir: `~/.claude/projects/-Users-shuruheel-Code-mindgraph--worktrees-cmb/2d450e02-d72b-4627-a1ec-79fdd0a100c5/subagents/workflows/wf_7cb49c28-e6a/` (agent `ad98e02f91b1bd719`)
- Reviewers: exactly 1 (`experiment-reviewer`), explicit `model: 'opus'`, `effort: 'high'`; no subagents
- Reviewer tool calls: 22 self-reported, 23 measured by the harness (cap 24). Controller tool calls (excluding Workflow): 5 of 8.
- Agents: 1 done, 0 errors, 0 skipped; subagent tokens 111,291; duration 281.6 s
- Report: `/private/tmp/subject-resolution-attempt-2/result-review.md`, 16,325 bytes, mtime 2026-11-14 16:40:50
- Report SHA-256: `b55b74915b2d37008f99518a4bd4edd04bca7cae2c11b4a218a8e7dec3141950`
- Verdict: **READY_FOR_REPORT**. The raw result is reproduced and NOT_JUSTIFIED_BY_THIS_RUN is preserved. The efficacy measurement is uninformative: the resolver was unavailable and the F ceiling was 0 because the reader abstained.
- Findings: R0 HIGH, F1 HIGH, R1 MEDIUM (new: 2 K answers cut off at the output limit), R2 MEDIUM (vacuous gate passes), F2 MEDIUM, F3 LOW, F4 LOW, CF INFO, DISC INFO
- Repo state: the tracked modifications to `provider-trace.jsonl` and `spend.jsonl` were already present when the controller session started and come from the execution stages. The review wrote no repo files, receipts or raw rows.
- Constraints given to the reviewer: read-only repos; no builds, cargo, pytest, network, provider calls, or stage launches; offline recomputation only, with the worktree on sys.path and a natural-v1 assertion; the single writable file was result-review.md.
