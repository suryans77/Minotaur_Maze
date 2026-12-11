#!/usr/bin/env bash
# Watch the HPA, replica counts and pod usage (read only).
#
#   ops/watch-scaling.sh [interval-s] [out-file]
#
# One CSV line per interval: time, HPA current/desired replicas, CPU
# utilisation the HPA sees, Ready minotaur pods, and per-deployment ready
# counts. Ctrl-C (or the calling script) stops it. Read only: it never
# changes the cluster.
set -uo pipefail
# shellcheck source=ops/lib.sh
. "$(dirname "$0")/lib.sh"

interval=${1:-5}
out=${2:-/dev/stdout}

echo "time,hpa_current,hpa_desired,hpa_cpu_pct,minotaur_ready,game_ready,frontend_ready" > "$out"
while true; do
    hpa=$(kubectl -n "$NAMESPACE" get hpa minotaur -o jsonpath='{.status.currentReplicas},{.status.desiredReplicas},{.status.currentMetrics[0].resource.current.averageUtilization}' 2>/dev/null || echo ",,")
    ready() { kubectl -n "$NAMESPACE" get deploy "$1" -o jsonpath='{.status.readyReplicas}' 2>/dev/null; }
    printf '%s,%s,%s,%s,%s\n' "$(date -u +%Y-%m-%dT%H:%M:%S)" "$hpa" "$(ready minotaur)" "$(ready game)" "$(ready frontend)" >> "$out"
    sleep "$interval"
done
