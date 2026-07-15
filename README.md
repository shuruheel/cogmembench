# CogMemBench

CogMemBench is a treatment-controlled benchmark for persistent cognitive memory in agents.
It compares stateless, transcript replay, flat BM25, MindGraph passive, and MindGraph active
conditions on multi-session preference, belief-revision, project-continuation and
failure-learning tasks.

The benchmark distinguishes `reference` smoke runs from actual `mindgraph-local` and
`mindgraph-cloud` evidence. Reference results validate the harness only.

## Install and reproduce

```bash
cd cogmembench
python -m venv .venv
. .venv/bin/activate
pip install -e ".[dev]"

cogmembench inspect
cogmembench generate --scale smoke --seed 42
cogmembench run --scale smoke --model deterministic-v1 \
  --conditions stateless,transcript,flat,mindgraph-passive,mindgraph-active
cogmembench evaluate --run-id latest
cogmembench report --run-id latest
cogmembench export-trajectories --run-id latest
```

Development harness run:

```bash
cogmembench generate --scale development --seed 42
cogmembench run --scale development --model deterministic-v1 --resume
cogmembench report --run-id latest
```

Real-model runs use OpenRouter's OpenAI-compatible API. The inexpensive pinned configuration
is `qwen/qwen3-32b` on DeepInfra with provider fallbacks disabled:

```bash
export OPENROUTER_API_KEY=sk-or-v1-...
cogmembench run --scale smoke --model qwen/qwen3-32b --backend reference
```

Actual local MindGraph additionally requires a running server. The command below reproduces
the FTS-only server used for the first real smoke run. `OpenAIChatProvider` appends
`/v1/chat/completions`, so its OpenRouter base is `/api` (the Python benchmark provider uses
`/api/v1`). Automatic wiki compilation is disabled because it is outside the memory treatment,
adds unmetered LLM calls, and can outlive graph reset.

```bash
# Terminal 1, from the workspace root
cd mindgraph-rs
CARGO_TARGET_DIR=../mnestic/target cargo build -p mindgraph-server
set -a
source ../cogmembench/.env
set +a
MINDGRAPH_DB_PATH=:memory: \
MINDGRAPH_LLM_API_KEY="$OPENROUTER_API_KEY" \
MINDGRAPH_LLM_BASE_URL=https://openrouter.ai/api \
MINDGRAPH_LLM_MODEL=qwen/qwen3-32b \
MINDGRAPH_LLM_PROVIDER_ONLY=deepinfra \
MINDGRAPH_LLM_REASONING=off \
MINDGRAPH_LLM_MAX_OUTPUT_TOKENS=8192 \
MINDGRAPH_WIKI_MAX_TOKENS=8192 \
MINDGRAPH_WIKI_AUTOCOMPILE=off \
MINDGRAPH_MAX_INGESTION_CHUNKS=1 \
../mnestic/target/debug/mindgraph-server

# Terminal 2
cd cogmembench
MINDGRAPH_BASE_URL=http://127.0.0.1:18790 \
cogmembench run --scale smoke --seed 42 --model qwen/qwen3-32b \
  --backend mindgraph-local \
  --conditions stateless,transcript,flat,mindgraph-passive,mindgraph-active \
  --run-id smoke-openrouter-local-$(date +%Y%m%d)
```

The runner defaults to a 180-second provider read timeout and a 300-second MindGraph job
timeout. Override them with `COGMEMBENCH_PROVIDER_TIMEOUT_SECONDS` and
`COGMEMBENCH_MINDGRAPH_TIMEOUT_SECONDS`. No OpenAI embedding key was supplied for the recorded
run, so results are explicitly FTS-only rather than vector/hybrid evidence.

Never compare or pool reference and actual-MindGraph runs. See `docs/METHODOLOGY.md` and the
cross-repository audit at `../docs/cogmembench/REPOSITORY_AUDIT.md`.

## Artifacts

Runs write checkpointed JSONL to `results/raw`, traces to `results/traces`, aggregate JSON to
`results/aggregated`, trajectories to `results/trajectories`, and the current report to
`../docs/cogmembench/RESULTS.md`. Each run includes prompt/config hashes and repository SHAs.
