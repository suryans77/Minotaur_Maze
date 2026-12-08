#!/usr/bin/env bash
# The second-pass layout search in 8 processes: seeds 816-2815.
#   docs/phase4c/exploration/search_all.sh OUT_DIR
HERE=$(cd "$(dirname "$0")" && pwd)
OUT=$(realpath "$1")
for i in 0 1 2 3 4 5 6 7; do
  lo=$((816 + i * 250)); hi=$((lo + 250))
  "$HERE/run.sh" mazecore layout_search2.py "$OUT/l2_$i.jsonl" $lo $hi > "$OUT/l2_$i.log" 2>&1 &
done
wait
