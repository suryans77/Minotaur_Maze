#!/usr/bin/env bash
# NFR-05 / FR-D-16: a rolling update while players are playing.
#
#   CONFIRM=yes ops/zero-downtime-test.sh [deployment]     (game | minotaur | frontend; default game)
#
#   1. starts 12 bot games (3 per style) through the Ingress;
#   2. polls / and /api/info through the Ingress every 0.5 s, recording each
#      HTTP status;
#   3. 10 s in, `kubectl rollout restart deployment/<deployment>` (same image,
#      new pods: the rollout path every deploy takes) and waits for it;
#   4. classifies the outcome:
#        * games complete                      - the requirement
#        * games refused at start (close 1013) - a draining pod refusing a NEW
#          game; the client may retry. Reported separately, not hidden.
#        * games dropped mid-game (any other non-normal close) - a failure
#        * HTTP polls that were not 200        - a failure
#
# Outputs in ops/out/zdt-<deployment>-<time>/. Nothing is tuned to pass: the
# drain budget, probes and strategy are the ones in k8s/.
#
# Rollback: a restart keeps the image, so there is nothing to roll back; the
# previous ReplicaSet is still there for `kubectl rollout undo` if needed.
set -euo pipefail
# shellcheck source=ops/lib.sh
. "$(dirname "$0")/lib.sh"

target=${1:-game}
case "$target" in game | minotaur | frontend) ;; *) echo "deployment: game, minotaur or frontend" >&2; exit 2 ;; esac
require_confirm "rolling restart of deployment/$target while 12 bot games play"

out=$(out_dir "zdt-$target")
log "output: $out"
build_bots
snapshot > "$out/before.txt"
kubectl -n "$NAMESPACE" rollout history "deployment/$target" > "$out/history-before.txt"
ip=$(node_ip)

# The poller: one container on the Minikube network, one line per request.
docker run -d --rm --name "zdt-poller-$$" --network minikube --entrypoint sh curlimages/curl:8.11.1 -c "
    while true; do
        for path in / /api/info; do
            code=\$(curl -s -o /dev/null -w '%{http_code}' --max-time 3 http://$ip\$path || echo 000)
            echo \"\$(date -u +%H:%M:%S) \$path \$code\"
        done
        sleep 0.5
    done" > "$out/poller.id"
trap 'docker rm -f "zdt-poller-$$" >/dev/null 2>&1 || true' EXIT

run_bots 3 12 11 > "$out/bots.txt" 2>&1 &
bots=$!
sleep 10
log "kubectl rollout restart deployment/$target"
kubectl -n "$NAMESPACE" rollout restart "deployment/$target"
kubectl -n "$NAMESPACE" rollout status "deployment/$target" --timeout=300s | tee "$out/rollout.txt"
log "rollout complete; waiting for the games"
wait "$bots" || true
sleep 5
docker logs "zdt-poller-$$" > "$out/poller.txt" 2>&1
docker rm -f "zdt-poller-$$" >/dev/null 2>&1 || true
snapshot > "$out/after.txt"

# The runner's last line is its JSON summary; per-game lines read
# "<style> INCOMPLETE (<error or close code>) ..." for a game that did not end normally.
summary=$(grep '^{' "$out/bots.txt" | tail -n 1)
games=$(printf '%s' "$summary" | python3 -c 'import json, sys; print(json.load(sys.stdin)["games"])' 2>/dev/null || echo "?")
complete=$(printf '%s' "$summary" | python3 -c 'import json, sys; print(json.load(sys.stdin)["complete"])' 2>/dev/null || echo "?")
refused=$(grep 'INCOMPLETE' "$out/bots.txt" | grep -c '1013' || true)
dropped=$(grep 'INCOMPLETE' "$out/bots.txt" | grep -vc '1013' || true)
polls=$(grep -c '' "$out/poller.txt" || true)
bad=$(awk '$3 != 200' "$out/poller.txt" | grep -c '' || true)
{
    echo "deployment restarted: $target"
    echo "games played: $games"
    echo "games complete: $complete"
    echo "games refused at start (1013, retryable): $refused"
    echo "games dropped mid-game: $dropped"
    echo "HTTP polls: $polls, not 200: $bad"
    [ "$bad" -eq 0 ] || awk '$3 != 200' "$out/poller.txt" | head -20
} | tee "$out/result.txt"
if [ "$games" != "?" ] && [ "$games" -gt 0 ] && [ "$dropped" -eq 0 ] && [ "$bad" -eq 0 ] && [ "$polls" -gt 0 ]; then log "ZERO DOWNTIME: PASS"; else log "ZERO DOWNTIME: FAIL"; fi
log "evidence in $out"
