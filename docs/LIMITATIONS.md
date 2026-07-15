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
