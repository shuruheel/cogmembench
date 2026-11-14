# Sealing review (post-extraction, pre-answer) — subject-resolution attempt 2

Reviewer: experiment-reviewer (independent, no subagents). Date 2026-11-14.
Status: IN PROGRESS

## Scope and method
- Read: experiment-reviewer.toml, experiment-integrity SKILL.md, protocol (docs/plans/subject-resolution-heldout-2026-11-13.md), attempt-addendum.md, manifest.json, runner code (subject_runner.py checked_manifest L87-317, mechanism_audit L458, audit_mask L590, read_arm L799, context_file L869, answer_all L897, report L982, main L1085), subject_resolution.py (digest L73, strict_context L85, audit_world L396), telemetry/tokens.py (count_tokens = len(re.findall(r"\w+|[^\w\s]")) - pure offline regex).
- No runner/gateway entrypoint executed. All hashes below computed by this reviewer with hashlib.sha256 over file bytes (runner `digest(bytes)` is identical).
- Execution log (execution-prepare-contexts.log): 3 sentinels, generate x3, then per world extract -> read O,L,G,B,L*,missing_bridge,missing_decision,K,F -> mechanism; every exit_code 0.

## Hash table (sha256 of file bytes, computed by reviewer)

| world | file | bytes | sha256 | tokens (count_tokens recount) |
|---|---|---|---|---|
| 2026111301 | O/context.json | 479301 | 1637c13138eeb4543c8077b3e2c4355b48173404e5c2581cde835c1d4a4e8d19 | 1083 |
| 2026111301 | L/context.json | 485306 | ba2a10c6689d9e69ab2a3dabaf7adee381ec750bc8e6da1a5779ec2adb8d9289 | 1076 |
| 2026111301 | G/context.json | 485305 | f29b9017019b661d00ef07616e60306e054776c92d6b5efa18a9e9c4a983fdd9 | 1076 |
| 2026111301 | B/context.json | 485307 | 156abf7f4d75f2babe87c8e51bf7971dd5773fde069f7928cafbbac2cf17ab4c | 1076 |
| 2026111301 | K.json | 6759 | a95a6fefae21e5ac705d4d398e59b7835d1eba407035e6ba1823693508a2f213 | 1179 |
| 2026111301 | F.json | 23615 | c718adc6398d85253cf2ab5cc06fa411eab956ada7093846a8ed64f1e0267ed2 | 4013 |
| 2026111301 | L*/context.json | 485306 | 421fd0c7a83818f95deddb6959c44b5d9a5fbf6506d4890a5f9e70204a89378f | 1076 |
| 2026111301 | missing_bridge/context.json | 436811 | fd4a52d1f98377624a41a9d2c6845fd2e34e395021012a2f07128f0f5d766811 | 1051 |
| 2026111301 | missing_decision/context.json | 464762 | 1614dc515c3965e43a0333f4ff8268197a19147ce9a3d2ec1ccb145c507f338a | 1062 |
| 2026111301 | public.json | 30504 | 5bdc33982aef57430cc009b6eefb564dbf2e6d52095bfdb6124b1b4a1dbeab67 | - |
| 2026111301 | mechanism.json | 10168 | 9ce2f5f380e8a799d60a21d3ea274eacb39acbe9b38c4cb55638f7205948b162 | - |
| 2026111301 | world.json | 42891 | e8eb7bc929b5775df92c72e320796bfb93ed51091eb31a59cb5c40881b7563ae | - |
| 2026111302 | O/context.json | 524475 | e19575ffa2cda7a5fa2d851235184f1ecfb44feca7ee886350f28c5932e6052b | 1009 |
| 2026111302 | L/context.json | 530692 | 55a4646b329fc8b49564b7f54bd1eed764c7dc3327e009f00f01fccd3695ab0b | 1020 |
| 2026111302 | G/context.json | 530692 | c602d35296615a4db9a3ec170ffc121a0b9c83935e62c85bad428daeecc05aa5 | 1020 |
| 2026111302 | B/context.json | 530692 | 8b92a8ed17315ba4236abc14493c4c04bb87a7a071ed03923e990c057fa8558c | 1020 |
| 2026111302 | K.json | 6791 | 3d808c0fb8e556138ee283879c72342dcb9c256c472f19bf4c6f41a68e1805f8 | 1180 |
| 2026111302 | F.json | 23734 | ad37fbc52af83a9af634970446a1cad31291d5dfcaee5fabebe251177df8cf30 | 4020 |
| 2026111302 | L*/context.json | 530691 | 25cbaafa02c18a9c1eee4b7f4e0170e67449e8a1cb664028dc0ec9d5c09f2009 | 1020 |
| 2026111302 | missing_bridge/context.json | 463444 | 36bbf279963153cd0163b75189ea5d10caca14fd474ba1d762e13398247eeb94 | 1044 |
| 2026111302 | missing_decision/context.json | 521072 | 60827940a1a570684e473fcbe3455473e8354ca5262c834404d53ab3c6e0201d | 1010 |
| 2026111302 | public.json | 30623 | ea8032b2380f3d5e23b8d5097a08457723d8b58442792c4e36dec3e15332a1a7 | - |
| 2026111302 | mechanism.json | 9666 | 3066945fc68bd056c8a11facf3b84af0bda5d74f552b298898c1730f84252923 | - |
| 2026111302 | world.json | 43085 | 5b53ff4fd701853fa914a30302a3868b6385cbc9ccdd2965197a7ecac79c2195 | - |
| 2026111303 | O/context.json | 495077 | 3428819b2b9f9bfb3b8199e11f97ad85718ae909ebec06b8ede1e88ee12157a5 | 1064 |
| 2026111303 | L/context.json | 501317 | 943d5be84ce29230b4c4bb88914c68e48ed41e48ab4a5dcb5e36ff4973aef1fd | 1072 |
| 2026111303 | G/context.json | 501318 | 9c9cb5a64bf1ba798ceb3ea0e4bacf3f24da4b05bf6794ba8bae4b5b40969281 | 1072 |
| 2026111303 | B/context.json | 501317 | 3fb482858175e241bdae705b891b2650aee3f6e52c9503bed939ee2d19536e3a | 1072 |
| 2026111303 | K.json | 6837 | cc324817209b732b9a35b81e2d333b2257a59143c286f7e276cb55f29d7d2d62 | 1183 |
| 2026111303 | F.json | 23695 | d0e993bed6eafd7e8d92795fc88c17de16cf3912e23cde940e7c7bbe495040cc | 4018 |
| 2026111303 | L*/context.json | 501318 | e86dbb0ee82f338fe7ebab76ba1f1e21264601bf26458600163786ac8921fb70 | 1072 |
| 2026111303 | missing_bridge/context.json | 452868 | c84bbe9326aaa4594897cda5b7affb5db300a870722c1d9a9052056c69ac360f | 1077 |
| 2026111303 | missing_decision/context.json | 478934 | 5c502c5636462e72a49549d2543b131837c2a84b12369033f35c5f658ffaa807 | 1075 |
| 2026111303 | public.json | 30584 | 2db3366bc9be5b83cce50b18359069414edf491c7e2c149f8522f27c71f4ee0c | - |
| 2026111303 | mechanism.json | 10309 | 1e6b76752d09d6a4835e72de95486100e2a5d1946e5c1ad91044fc2bb5f6cad3 | - |
| 2026111303 | world.json | 42895 | 4087060dc4b8d23b39e4253762df5cf47c727af7c0d09c22cf4a36ed6d3693c5 | - |
| run | manifest.json | 16171 | 9394257afbd0740861f48f7e4212d0afe55578a2a456d92354be864bbcb9c00e | - |
| run | spend.jsonl | 122404 | 6cf229885e6a033bf112699c9e55e4776a72c11c661ec43c78970adbc0154d19 | - |
| run | provider-trace.jsonl | 534431 | 1aa58fafdad8c9115669bb280ad1915da8dec7373f043088f2942c8503b00c8b | - |

The controller pre-seal-inventory context_hashes / auxiliary_hashes / private_world_hashes were compared key-by-key against the values above (result recorded in findings).

## Verified checks (all by reviewer computation)
1. Worlds/construction: run dir holds exactly 3 world dirs (2026111301/02/03) plus credential-qualification/ and embedding-cache/. Every world has construction.json, overlap.json, renderer-capacity.json and renderer-capacity-input.json. public.json == world.json["public"]. construction.public_sha256 == digest(public) and construction.oracle_sha256 == digest(hidden_world) in all 3 worlds. overlap world_hashes accumulate 1->2->3 distinct public hashes. Renderer capacity is 5/5 complete sources at 1186/1188/1181 tokens. Pressure counts total 3713/3720/3718. index-audit/audit.json passed with no errors in all worlds. The pre-seal inventory context, auxiliary and private hashes equal the reviewer's values key by key.
2. Oracle isolation: 50 hidden-only strings per world (hidden_world + evaluator leaves of 6+ characters that are absent from public.json): 0 hits in all 27 contexts. Cross-world scan: 106 other-world-unique strings per world (session IDs, world_ids, nicknames, handles): 0 hits. Time: no context date after as_of 2030-01-27. time_filter.as_of = 2030-01-27 and nodes_excluded = 0 on every server read. All observed report_time values are <=25, and the question is at 26.
3. Snapshot identity: recomputed tree_hash(checkpoint) equals checkpoint.json sha256 in every world (83cf43b7..., e06051e2..., a0a386a4...). Every server-read context records the same checkpoint_sha256, and each clone marker file matches it. L* is diagnostic only: it is absent from execution_order, which covers 72 cells.
4. Mutants: in every world and mutation, mask-documents equals the registered hidden mask_sessions (one Document each). The declared removed_nodes equal the actually missing nodes exactly. The declared removed_edges equal the actually missing edges exactly. Added or changed nodes, edges, aliases, names, node_sources and edge_sources: 0. Removed nodes lacking mask-document provenance: 0. leak-audit passed in all 6 mutants.
5. Contexts: for all 27 files, artifact sha256 == sha256(context_text) and the tokens field == an independent regex recount. Non-full arms run 1009-1183 tokens (<=1200). Every server read used exactly two attempts (2000 -> scaled), with the second <=1200 and no truncation fallback. F equals an independent reconstruction from public.json (4013/4020/4018 tokens) and contains every required target source in full. K is made only of whole wrapped passages (9 per world). The answer_all request-byte bound fits: filtered max 8633/10000 bytes, F max 25530/30000.
6. mechanism.json: in all worlds both contrasts passed, identity_violations == [], duplicate_subject_nodes == 1, and Lstar_complete == false.
7. Ledger/trace: spend.jsonl has 1 config row, 723 reserve rows and 722 settle rows. The only unsettled ID is call-0000, the 75-microdollar carry-forward, as designed. No settle exceeds its bound, retry flags are 0, and no body hash is dispatched twice. The trace has 722 dispatch and 722 settled rows with identical ID sets, and no usage cost exceeds the settled actual. There are 39 embedding_cache_hit rows (13 per world). Models are haiku 321, embeddings 302, qwen 98 and reader 1 (the sentinel). Cumulative charged including call-0000 = 894,606 microdollars. The cap is 3,000,000 with a 1,050,000 protected reserve. Per-world extraction is 289,696 / 298,058 / 306,691 against a 650,000 subcap each. Sentinel-2 (call-0003): openai/gpt-5.4-mini, provider OpenAI, service_tier default, 15 in / 9 out tokens, cost 51.75 micro (= 15x0.75 + 9x4.5 frozen rates), settled 52. There is no terminal-status file, no stop row, no answers/ directory, and no answer-started.json.
8. Frozen inputs: all 39 manifest artifact sha256 values match the on-disk files. The recomputed runtime_tree_sha256 (110a8014...) matches the manifest. Execution log: every stage exit_code is 0, and extraction finished for all 3 worlds (25/25 jobs terminal per world).
9. Gate code reading: answer_all (subject_runner.py:897) would accept 27 context hashes (keys `<seed>/<arm>/context.json`, `<seed>/K.json`, `<seed>/F.json`), 6 auxiliary hashes (public.json, mechanism.json), passed contrasts and empty identity_violations. Two conditions are left for runtime: gateway phase=="answer", and checked_manifest's binary capabilities probe. report (L982) needs private_world_hashes equal to the world.json file digests (verified) and integer zeros for scope/time/invalid.

## Findings
F1 [HIGH; disclosure, not an integrity defect]: the resolver returned unavailable in all 12 resolution-bearing primary reads. Evidence: mechanism.json resolution L/G/B/L* = unresolved/unavailable/route none in every world. L, G, B and L* context_text are byte-identical within each world (text sha 642bd532..., f3164781..., 719cdc2a...). In 1dfc90d:mindgraph-server/src/subject_resolution.rs:335 and :345, "unavailable" is the fallback for a full 2-slot semaphore, a 25 ms timeout, or an engine error, so the cause is not recorded. Mutant B-mode reads sometimes return multi_subject, so the resolver does run in this environment. Consequence: the B-L, G-L and B-G contrasts can only show reader sampling variation. The missing_bridge "resolver did not resolve" pass is vacuous. Lstar_complete is false everywhere, so the report gates will fail. Required action: under the protocol this is a measured system failure, not grounds for exclusion, rerun or tuning. Answer unchanged. The report must carry a per-world status "resolver unavailable (cause unrecorded)" and must make no mechanism or graph-leg claim.
F2 [MEDIUM; disclosure]: extraction completed with provider content_filter failures. jobs/*.json shows 6 completed_with_errors jobs: 2, 3 and 1 per world. Five have chunks_failed=1, with "Reality pass failed ... finish_reason: content_filter, 0 chars". Three of these are target (subject 0) evidence sources: session-9778f8c0c00a, session-1178e70f9b77 and session-51c6605ca945. Read servers log "Interrupted ingestion requires review" (sampled_documents 1/3/1). All jobs are terminal, the checkpoint hash is stable, and costs are settled, so the checkpoint is not partial. Required action: report this as a measured extraction failure per world, not an exclusion.
F3 [LOW]: candidate-internal JSON re-asks ("after 2 attempts") are separate, accounted dispatches. Retry flags are 0 and no identical body is dispatched twice. These are not transport retries. Action: none beyond disclosure.
F4 [LOW; missing evidence / deviation]: the manifest (unchanged since 14:55) has no pre-registered held-out public or oracle hashes. Checkpoint hashes and write cost were recorded in per-world checkpoint.json and write-cost.json instead of being appended to the manifest. Generated-input identity therefore rests on construction/overlap self-hashes, which match. Deterministic regeneration was not performed (prohibited). Action: state this in the report.
F5 [INFO]: the sealing JSON must use the exact runner keys: verdict, candidate_sha 1dfc90d949a92982e63ac80a838e6feac53068d6, context_hashes (27), auxiliary_hashes (6), private_world_hashes (3), and scope_violations/time_violations/invalid_cells as the integer 0.

## Verdict: READY
scope_violations = 0, time_violations = 0, invalid_cells = 0 (context level, pre-answer; answer-cell validity is determined at answer time).
No demonstrated integrity defect. F1 and F2 are measured system outcomes that must be disclosed, not grounds to edit or regenerate. n=3 and the thresholds are preserved, and no comparative claim is made.
Tool calls used: 22 of 28.
