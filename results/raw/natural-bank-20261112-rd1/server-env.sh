# Sourced: server settings shared by the live run and the replay (extraction models as in the
# published BEAM-100K R5 block, /bench/configs/beam-100k-r5.provider.json).
export MINDGRAPH_LLM_MODEL=qwen/qwen3.6-plus
export MINDGRAPH_LLM_MODEL_REALITY=anthropic/claude-haiku-5.5
export MINDGRAPH_LLM_MODEL_EPISTEMIC=qwen/qwen3.6-plus
export MINDGRAPH_LLM_MODEL_INTENT=anthropic/claude-haiku-5.5
export MINDGRAPH_LLM_MODEL_ACTION=anthropic/claude-haiku-5.5
export MINDGRAPH_LLM_MODEL_MEMORY=anthropic/claude-haiku-5.5
export MINDGRAPH_LLM_MODEL_ONTOLOGY=anthropic/claude-haiku-5.5
export MINDGRAPH_LLM_MODEL_FALLBACK=openai/gpt-5.5
export MINDGRAPH_EMBEDDING_MODEL=text-embedding-3-small
export MINDGRAPH_LLM_REASONING=off
export MINDGRAPH_LLM_PROVIDER_SORT=throughput
export MINDGRAPH_CONTEXT_SOURCE_DEFAULT=on
export MINDGRAPH_WIKI_AUTOCOMPILE=off
export MINDGRAPH_BIBLIO_ENRICHMENT=off
export MINDGRAPH_SERVER_SOURCE_SHA=ecd5cc0
export MINDGRAPH_SERVER_BINARY_SHA256=407b9a18cec37192c18f228a9fff0645734dd600da5179967e0f74869c5e1ef2

# start_server <dir> <port> <usage log>: starts the server on <dir>/db, waits for /health.
start_server() {
  MINDGRAPH_DB_PATH="$1/db" MINDGRAPH_PORT="$2" MINDGRAPH_LLM_USAGE_LOG="$3" \
    /usr/local/bin/mindgraph-server >>"$1/server.log" 2>&1 &
  SERVER_PID=$!
  for _ in $(seq 1 120); do
    if python3 -c "import urllib.request,sys;urllib.request.urlopen('http://127.0.0.1:$2/health',timeout=2)" 2>/dev/null; then
      return 0
    fi
    kill -0 "$SERVER_PID" 2>/dev/null || { echo "server exited"; return 1; }
    sleep 1
  done
  echo "server did not become healthy"; return 1
}

stop_server() {
  kill -TERM "$SERVER_PID" 2>/dev/null
  for _ in $(seq 1 60); do kill -0 "$SERVER_PID" 2>/dev/null || return 0; sleep 1; done
  kill -KILL "$SERVER_PID" 2>/dev/null
}
