#!/bin/sh
# Replay one saved world: replay-world.sh <world id> <port> <trials> <repeats> <max agent usd> [model]
set -u
W=$1; PORT=$2; TRIALS=$3; REPEATS=$4; MAXUSD=$5; MODEL=${6:-strong-model}
D=/data/bank5/$W
OUT=/data/bank5/replay/$W${TAG:-}.json
mkdir -p /data/bank5/replay
. /data/bank5/bin/server-env.sh
echo "[$(date -u +%FT%TZ)] replay $W port $PORT model $MODEL"
start_server "$D" "$PORT" "$D/replay-llm-usage.jsonl" || exit 1
export OPENROUTER_API_KEY="$MINDGRAPH_LLM_API_KEY"
/cogmembench/.venv/bin/python /cogmembench/scripts/rd1-replay.py --scenario \
  "/cogmembench/scenarios/diagnostic/natural-bank-20261112/$W.jsonl" \
  --base-url "http://127.0.0.1:$PORT" --output "$OUT" --trials "$TRIALS" --repeats "$REPEATS" \
  --max-agent-usd "$MAXUSD" --model "$MODEL"
echo "[$(date -u +%FT%TZ)] replay exit $? for $W"
stop_server
