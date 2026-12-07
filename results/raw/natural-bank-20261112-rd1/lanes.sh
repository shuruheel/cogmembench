#!/bin/sh
# The other eight worlds in three sequential lanes (at most three servers at once).
lane() { PORT=$1; shift; for spec in "$@"; do W=${spec%:*}; MAX=${spec#*:}; sh /data/bank5/bin/run-world.sh "$W" "$PORT" "$MAX"; done; }
lane 18802 bitemporal-20261112-00:3200000 decision-lineage-20261112-00:3000000 recursive-20261112-03:2300000 > /data/bank5/lane1.log 2>&1 &
lane 18803 bitemporal-20261112-03:3200000 decision-lineage-20261112-03:3000000 recursive-20261112-06:2300000 > /data/bank5/lane2.log 2>&1 &
lane 18804 bitemporal-20261112-06:3200000 decision-lineage-20261112-06:3000000 > /data/bank5/lane3.log 2>&1 &
wait
echo "ALL LANES DONE $(date -u +%FT%TZ)" >> /data/bank5/lanes.log
