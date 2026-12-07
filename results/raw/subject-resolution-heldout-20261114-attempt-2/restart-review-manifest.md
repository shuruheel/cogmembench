# Review manifest — subject-resolution held-out, attempt 2

- Scope: attempt-2 addendum and driver/accounting delta only (the earlier execution-protocol review is not repeated for unchanged inputs)
- Repo: /Users/shuruheel/Code/mindgraph/.worktrees/cmb @ 8d088b7595a36c3bb0db7909cd9f3b8d9efc106d (branch experiment/subject-resolution-heldout-attempt-2)
- Original run: cogmembench/results/raw/subject-resolution-heldout-20261113
- New run: cogmembench/results/raw/subject-resolution-heldout-20261114-attempt-2
- Orchestration: Claude Code Workflow tool, 1 agent (experiment-reviewer), no subagents
  - Workflow run ID: wf_d4783eb3-c19 (background task wz3htn4rz)
  - Model: opus (session model claude-opus-5-5), effort: high
  - Reviewer tool calls: 11 of a 12-call cap; subagent tokens 104,498; duration 229,062 ms; 0 errors
  - Role/skill inputs: ~/.codex/agents/experiment-reviewer.toml, ~/.codex/skills/experiment-integrity/SKILL.md
  - Workflow script: ~/.claude/projects/-Users-shuruheel-Code-mindgraph--worktrees-cmb/98769ea6-d54b-4a9e-a2bf-411447ba0475/workflows/scripts/subject-resolution-attempt-2-review-wf_d4783eb3-c19.js
  - Journal: ~/.claude/projects/-Users-shuruheel-Code-mindgraph--worktrees-cmb/98769ea6-d54b-4a9e-a2bf-411447ba0475/subagents/workflows/wf_d4783eb3-c19/journal.jsonl
- Constraints: read-only repos; no cargo, tests, builds, network, paid calls or generation. The reviewer wrote only review.md; the controller wrote only this file.
- Report: /private/tmp/subject-resolution-attempt-2/review.md
  - sha256: 9d1456f456353197381f9fe4c9ce254620fcbef190a4534e2cb1a6704244116a
  - bytes: 15928
- Verdict: READY (execution readiness and budget accounting only; no claim about efficacy or model comparison)
- Findings: 0 blocker, 0 major, 4 minor (M1–M4, provenance), 5 info (I1–I5)
- Not in scope: other files in this directory (review-events.jsonl, review-prompt.txt, review-stderr.log) were already here before this run; they are not part of this review.
