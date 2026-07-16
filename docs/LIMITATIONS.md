# Limitations

- Deterministic smoke/development runs validate harness behavior, not language-model ability.
- The reference structured backend is not MindGraph and cannot support product claims.
- Actual session extraction and vector retrieval require configured providers.
- HTTP instrumentation observes request timing and snapshots, not internal database timing.
- BM25 is intentionally simple and auditable; it is not a tuned production vector store.
- Four families are deep enough for an MVP but do not cover all ten proposed publication
  families.
- Exact deterministic checks can miss stylistic or nuanced reasoning quality; optional LLM
  judging is not enabled in CI.
- Development-scale confidence intervals are diagnostic. Publication claims require held-out
  scenarios, real models, repeated sampling and human audit.

## Hybrid and strong-model smoke runs

- `smoke-hybrid-qwen-20260716` and `smoke-hybrid-gpt54mini-20260716` are diagnostic smoke
  runs with four scenarios each. They verify true FTS/vector retrieval but are too small for
  roadmap or publication claims.
- The strong model used memory tools and explicitly retrieved in every active trial. Its
  active-condition failures therefore cannot be attributed solely to an inability to emit
  tool calls; retrieval quality, tool-result interpretation, graph pollution and integration
  policy remain live explanations.
- Trace audit found brittle wording in the initial failure-learning evaluator and a generator
  that advertised a parser inconsistent with its delimiter. Those artifacts are retained as
  debug evidence, but a corrected clean rerun is required before treating their task scores
  as benchmark results.
- The clean smoke trace audit added deterministic equivalences for an explicit superseding
  preference update, CSV/quoted-delimited parser terminology, and explicit exclusion of
  fixed-width binary data. The raw rows preserve their run-time pre-audit evaluations; the
  generated report is a deterministic post-audit rescore of the unchanged model outputs.
  These rules are locked by tests before any development run, but the adjustment was informed
  by smoke outputs and must be disclosed as benchmark-development iteration.
- Tested-agent and flat-hybrid embedding costs are measured. MindGraph extraction-model and
  server-side embedding token usage/cost remain unavailable, so total treatment cost is a
  lower bound even though wall time includes those operations.
- OpenRouter's `openai/gpt-5.4-mini` alias was provider-pinned but not snapshot-pinned. Model
  and provider identifiers are recorded; exact publication reproducibility requires a stable
  snapshot identifier if OpenRouter exposes one.
- The first Qwen active-pull artifact predates explicit tool-result context-token accounting;
  its total provider input is valid, but its retrieved-context subtotal is understated. The
  strong-model run and subsequent runs use the corrected accounting.

## First OpenRouter/local run

- `smoke-openrouter-local-debug2-20260715` contains four scenarios and 20 matched valid
  trials. Its confidence intervals are descriptive; it is not publication evidence and no
  real-model development run has been completed.
- The local server had no OpenAI embedding key. MindGraph context retrieval therefore used
  its documented FTS fallback. This run does not measure vector/hybrid MindGraph retrieval.
- The reported cost covers tested-agent OpenRouter calls only. Server-side extraction made
  additional OpenRouter calls whose token usage and cost are not exposed by the HTTP API.
- Five initial attempts timed out or had transient connection resets. Raw JSONL preserves all
  25 attempts; resume produced one latest valid attempt for each of the 20 stable trial IDs.
- `temperature=0` does not eliminate provider/model variance. Publication runs need repeated
  matched executions and should separate scenario variance from provider variance.
- Active memory made useful writes but never invoked explicit retrieval: appropriate retrieval
  was 0 and missed retrieval was 1.0. This is evidence about the tested Qwen tool policy, not a
  general upper bound on active cognitive memory.
- Session extraction created roughly 145--153 nodes plus edges per scenario on average. The
  resulting memory recall was high but precision was below 0.10, so graph growth and memory
  pollution remain major failure modes.
- The server's automatic wiki task is registered as a job but can finish a graph write after
  `/clear` has cancelled jobs and returned. A live probe reproduced a post-reset Article write.
  The benchmark run therefore set `MINDGRAPH_WIKI_AUTOCOMPILE=off`; wiki synthesis is not part
  of Conditions D/E. The server lifecycle bug remains a documented core limitation.
- A separate reset race was found in detached automatic embedding writes: an embedding request
  started before `/clear` could finish afterward and recreate an orphan embedding row. The
  local core now invalidates in-flight auto-embedding generations on clear and has a blocked-
  provider regression test. Repeated delayed contamination probes passed after the fix.
