#!/bin/sh
# Replay the nine saved worlds one at a time (one server at a time on port 18811).
sh /data/bank5/bin/balance.sh
for W in recursive-20261112-00 recursive-20261112-03 recursive-20261112-06 \
         bitemporal-20261112-00 bitemporal-20261112-03 bitemporal-20261112-06 \
         decision-lineage-20261112-00 decision-lineage-20261112-03 decision-lineage-20261112-06; do
  echo "[$(date -u +%FT%TZ)] load before $W: $(cut -d' ' -f1-3 /proc/loadavg); tmux: $(tmux ls 2>/dev/null | cut -d: -f1 | tr '\n' ' ')"
  TAG= sh /data/bank5/bin/replay-world.sh "$W" 18811 3 5 0.15
done
sh /data/bank5/bin/balance.sh
echo "REPLAY ALL DONE $(date -u +%FT%TZ)"
