#!/bin/sh
# Live run of one world on its own server and database: run-world.sh <world id> <port> <max extraction tokens>
set -u
W=$1; PORT=$2; MAXTOK=$3
D=/data/bank5/$W
mkdir -p "$D" /data/bank5/results
. /data/bank5/bin/server-env.sh
echo "[$(date -u +%FT%TZ)] start $W port $PORT max_extraction_tokens $MAXTOK"
start_server "$D" "$PORT" "$D/llm-usage.jsonl" || exit 1
export OPENROUTER_API_KEY="$MINDGRAPH_LLM_API_KEY"
MINDGRAPH_BASE_URL="http://127.0.0.1:$PORT" COGMEMBENCH_MINDGRAPH_DEDICATED=1 \
COGMEMBENCH_MINDGRAPH_NATURAL="{\"chunk_limit\": null, \"max_extraction_tokens\": $MAXTOK}" \
  /cogmembench/.venv/bin/cogmembench run-cognitive-v2 \
    --scenarios "/cogmembench/scenarios/diagnostic/natural-bank-20261112/$W.jsonl" \
    --model strong-model --adapter mindgraph-natural --operating-mode natural \
    --conditions automatic-passive --max-inference-cost-usd 0.10 \
    --run-id "bank5-20261115-$W" --results-root /data/bank5/results >"$D/run.json" 2>"$D/run.err"
STATUS=$?
echo "[$(date -u +%FT%TZ)] cogmembench exit $STATUS for $W"
stop_server
echo "[$(date -u +%FT%TZ)] done $W"
