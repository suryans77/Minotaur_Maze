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
#   6. runs ops/request_distribution.py on Elasticsearch over the whole run:
#      requests per pod (NFR-04, +-20 %, every pod judged), the same per 10 s
#      slice, and decide latency p50/p95/p99/max. ELK must be up. The pods'
#      own logs are saved and analysed too, for information.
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
# of about 7.4 GB. ELK must be up for the NFR-04 verdict. On 2026-12-14 the
# full run (1,800 games) ran with ELK up, with about 2.5 GB still available.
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
run_from=$(date -u -d "@$start" +%Y-%m-%dT%H:%M:%SZ)
run_to=$(date -u -d "$bots_done 15 seconds" +%Y-%m-%dT%H:%M:%SZ)

# NFR-04 verdict: the whole run, every pod that served it (--min-requests 0:
# a pod that got nothing is -100 %, not skipped), counted in Elasticsearch,
# the method the SRS names (the Kibana requests-per-pod panel). The pods'
# own logs cannot judge a long run: the kubelet rotates each container log
# at 10 MiB and kubectl logs returns only the latest file, which starts at a
# different moment for each pod. The 10 s slices show the balancer at each
# moment, start-up and the end included. The scale-down watch above also
# gives Filebeat time to ship the last events.
set +e
echo "== whole run $run_from .. $run_to (NFR-04 verdict, Elasticsearch) ==" | tee "$out/distribution.txt"
(
    set -a
    # shellcheck source=/dev/null
    . "$(dirname "$0")/../.env"
    set +a
    python3 "$(dirname "$0")/request_distribution.py" --from-es "${ES_URL:-http://localhost:9200}" \
        --after "$run_from" --before "$run_to" --min-requests 0 --intervals 10 \
        --json-out "$out/distribution.json"
) 2>&1 | tee -a "$out/distribution.txt"
balance_status=${PIPESTATUS[0]}
echo "== the same from the pods' logs (for information; rotation cuts long runs) ==" | tee -a "$out/distribution.txt"
python3 "$(dirname "$0")/request_distribution.py" --from-dir "$out/logs" --min-requests 0 --intervals 10 \
    --json-out "$out/distribution-podlogs.json" | tee -a "$out/distribution.txt"
for f in "$out"/logs/*.log; do
    printf '%s: first logged request %s\n' "$(basename "$f" .log)" \
        "$(grep -m1 -o '"ts":"[^"]*","event":"http_request"' "$f" | cut -d'"' -f4)"
done | tee -a "$out/distribution.txt"
set -e

log "games: exit $bots_status (0 = all complete); load window ${peak_window}s"
log "NFR-04 over the whole run (Elasticsearch): $(case $balance_status in 0) echo PASS ;; 1) echo FAIL ;; *) echo 'not judged (is ELK up?)' ;; esac)"
log "peak Ready minotaur pods: $peak (the Phase 5 gate needs >= 6)"
log "evidence in $out"
