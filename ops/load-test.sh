#!/usr/bin/env bash
# NFR-03 / NFR-04 / FR-D-14: 40 concurrent bot games against the live cluster.
#
#   CONFIRM=yes ops/load-test.sh [games-per-style] [concurrency]   (default 10 x 4 styles, 40)
#
# What it does, in order:
#   1. builds the bot runner image locally (simbots/Dockerfile; never pushed);
#   2. records the starting state (deployments, HPA, pods, top);
#   3. starts ops/watch-scaling.sh (HPA replicas and CPU every 5 s);
#   4. plays the games from a container on the Minikube Docker network through
#      the Ingress, as players reach the game (no port-forward bottleneck);
#   5. keeps watching for 4 more minutes so the scale-down shows too;
#   6. saves every minotaur pod's log and runs ops/request_distribution.py:
#      requests per pod (NFR-04, +-20 %) and decide latency p50/p95/p99/max.
#
# Outputs in ops/out/load-<time>/: before.txt, scaling.csv, bots.txt,
# after.txt, logs/<pod>.log, distribution.txt, distribution.json.
#
# The pass/fail criteria are the SRS's, unchanged: >= 6 minotaur replicas at
# peak (FR-D-14), every game complete, each pod's share within +-20 % (NFR-04),
# decide p95 < 20 ms (NFR-02, measured in the minotaur pods). The script
# reports measurements; it does not relax or tune any of them.
#
# Resource note (docs/PHASE5_GATE.md): Minikube is capped at 6 GB in a WSL VM
# of about 7.4 GB. Stop ELK first unless the VM has been given more memory.
set -euo pipefail
# shellcheck source=ops/lib.sh
. "$(dirname "$0")/lib.sh"

games=${1:-10}
concurrency=${2:-40}
require_confirm "plays $((games * 4)) concurrent bot games against the live game (the HPA will scale minotaur)"

out=$(out_dir load)
log "output: $out"
build_bots
snapshot > "$out/before.txt"
start=$(date -u +%s)

bash "$(dirname "$0")/watch-scaling.sh" 5 "$out/scaling.csv" &
watcher=$!
trap 'kill $watcher 2>/dev/null || true' EXIT

log "playing $((games * 4)) games, $concurrency at a time"
set +e
run_bots "$games" "$concurrency" 7 --require-complete 2>&1 | tee "$out/bots.txt"
bots_status=${PIPESTATUS[0]}
set -e
bots_done=$(date -u +%Y-%m-%dT%H:%M:%S)
peak_window=$(( $(date -u +%s) - start ))

# The pods' logs first, while every pod that served the load still exists: the
# HPA may remove pods during the scale-down watch, and their logs with them.
mkdir -p "$out/logs"
since=$(( $(date -u +%s) - start + 30 ))s
for pod in $(kubectl -n "$NAMESPACE" get pods -l app.kubernetes.io/name=minotaur -o jsonpath='{.items[*].metadata.name}'); do
    kubectl -n "$NAMESPACE" logs "$pod" --since="$since" > "$out/logs/$pod.log" || true
done

log "games done (exit $bots_status); watching scale-down for 240 s"
sleep 240
kill "$watcher" 2>/dev/null || true
snapshot > "$out/after.txt"

peak=$(awk -F, 'NR > 1 && $5 != "" && $5 > max { max = $5 } END { print max + 0 }' "$out/scaling.csv")
# Steady window: from the first sample at the peak replica count to the end of
# the games. Pods the HPA added mid-run serve less by construction, so NFR-04
# is judged on this window, over every Ready pod (an idle one fails it). If
# the peak came only after the games ended, NFR-04 is reported as not judged.
# The whole run is reported too, for information.
steady_from=$(awk -F, -v peak="$peak" 'NR > 1 && $5 == peak { print $1; exit }' "$out/scaling.csv")

set +e
echo "== whole run ==" | tee "$out/distribution.txt"
python3 "$(dirname "$0")/request_distribution.py" --from-dir "$out/logs" --min-requests 50 \
    --json-out "$out/distribution.json" | tee -a "$out/distribution.txt"
echo "== steady window $steady_from .. $bots_done (UTC, at $peak Ready pods) ==" | tee -a "$out/distribution.txt"
if [ -n "$steady_from" ] && [[ "$steady_from" < "$bots_done" ]]; then
    # Every pod is judged here (--min-requests 0): all of them were Ready for
    # the whole window, so a pod that received nothing is -100 %, not skipped.
    python3 "$(dirname "$0")/request_distribution.py" --from-dir "$out/logs" --min-requests 0 \
        --after "$steady_from" --before "$bots_done" \
        --json-out "$out/distribution-steady.json" | tee -a "$out/distribution.txt"
else
    echo "NFR-04 not judged by this run: the HPA reached its peak ($peak pods) at ${steady_from:-never}," \
        "after the games ended at $bots_done. Play longer (more games per style) to hold the load." \
        | tee -a "$out/distribution.txt"
fi
set -e

log "games: exit $bots_status (0 = all complete); load window ${peak_window}s"
log "peak Ready minotaur pods: $peak (FR-D-14 needs >= 6)"
log "evidence in $out"
