#!/usr/bin/env bash
# NFR-01 / NFR-03 / NFR-04: 40 concurrent bot games against the live cluster.
#
#   CONFIRM=yes ops/load-test.sh [games-per-style] [concurrency]   (default 450 x 4 styles, 40)
#
# The default keeps 40 games in play for about 12 minutes (1,800 games of
# 2-45 s each). NFR-04 is judged on every pod's total over the whole run, and
# the pods the HPA adds start late: over a short run the first pods' head
# start dominates the totals (docs/PHASE5_GATE.md, load balancing).
#
# What it does, in order:
#   1. builds the bot runner image locally (simbots/Dockerfile; never pushed);
#   2. waits (up to 10 minutes) for minotaur to be back at the HPA's minimum,
#      so every run starts from the same resting state; records the starting
#      state (deployments, HPA, pods, top) and the metrics-server resolution;
#   3. starts ops/watch-scaling.sh (HPA replicas and CPU every 5 s);
#   4. plays the games from a container on the Minikube Docker network through
#      the Ingress, as players reach the game (no port-forward bottleneck);
#   5. keeps watching for 4 more minutes so the scale-down shows too;
#   6. saves every minotaur pod's log and runs ops/request_distribution.py:
#      requests per pod over the whole run (NFR-04, +-20 %, every pod judged),
#      the same per 10 s slice, and decide latency p50/p95/p99/max.
#
# Outputs in ops/out/load-<time>/: before.txt, scaling.csv, bots.txt,
# after.txt, logs/<pod>.log, distribution.txt, distribution.json.
#
# The pass/fail criteria are the SRS's, unchanged: >= 6 minotaur replicas at
# peak (Build Plan Phase 5 gate), every game complete, each pod's share within +-20 % (NFR-04),
# decide p95 < 20 ms (NFR-01, measured in the minotaur pods). The script
# reports measurements; it does not relax or tune any of them.
#
# Resource note (docs/PHASE5_GATE.md): Minikube is capped at 6 GB in a WSL VM
# of about 7.4 GB. Stop ELK first unless the VM has been given more memory.
set -euo pipefail
# shellcheck source=ops/lib.sh
. "$(dirname "$0")/lib.sh"

games=${1:-450}
concurrency=${2:-40}
require_confirm "plays $((games * 4)) concurrent bot games against the live game (the HPA will scale minotaur)"

out=$(out_dir load)
log "output: $out"
build_bots

min=$(kubectl -n "$NAMESPACE" get hpa minotaur -o jsonpath='{.spec.minReplicas}')
for _ in $(seq 1 120); do
    ready=$(kubectl -n "$NAMESPACE" get deploy minotaur -o jsonpath='{.status.readyReplicas}')
    replicas=$(kubectl -n "$NAMESPACE" get deploy minotaur -o jsonpath='{.status.replicas}')
    [ "$ready" = "$min" ] && [ "$replicas" = "$min" ] && break
    sleep 5
done
log "starting with $replicas minotaur pods ($ready Ready; HPA minimum $min)"
resolution=$(kubectl -n kube-system get deploy metrics-server \
    -o jsonpath='{.spec.template.spec.containers[0].args}' | grep -o 'metric-resolution=[0-9a-z]*' || echo unknown)
log "metrics-server $resolution"
{ snapshot; echo "metrics-server $resolution"; } > "$out/before.txt"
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
# NFR-04 verdict: the whole run, every pod that served it (--min-requests 0:
# a pod that got nothing is -100 %, not skipped). The 10 s slices show the
# balancer at each moment, start-up and the end included. The steady window
# (first sample at the peak replica count to the end of the games) is
# reported for comparison with earlier runs.
steady_from=$(awk -F, -v peak="$peak" 'NR > 1 && $5 == peak { print $1; exit }' "$out/scaling.csv")

set +e
echo "== whole run (NFR-04 verdict) ==" | tee "$out/distribution.txt"
python3 "$(dirname "$0")/request_distribution.py" --from-dir "$out/logs" --min-requests 0 --intervals 10 \
    --json-out "$out/distribution.json" | tee -a "$out/distribution.txt"
balance_status=${PIPESTATUS[0]}
echo "== steady window $steady_from .. $bots_done (UTC, at $peak Ready pods; for comparison) ==" \
    | tee -a "$out/distribution.txt"
if [ -n "$steady_from" ] && [[ "$steady_from" < "$bots_done" ]]; then
    python3 "$(dirname "$0")/request_distribution.py" --from-dir "$out/logs" --min-requests 0 \
        --after "$steady_from" --before "$bots_done" \
        --json-out "$out/distribution-steady.json" | tee -a "$out/distribution.txt"
else
    echo "no steady window: the HPA reached its peak ($peak pods) at ${steady_from:-never}," \
        "after the games ended at $bots_done" | tee -a "$out/distribution.txt"
fi
set -e

log "games: exit $bots_status (0 = all complete); load window ${peak_window}s"
log "NFR-04 over the whole run: $(case $balance_status in 0) echo PASS ;; 1) echo FAIL ;; *) echo 'not judged' ;; esac)"
log "peak Ready minotaur pods: $peak (the Phase 5 gate needs >= 6)"
log "evidence in $out"
