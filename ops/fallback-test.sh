#!/usr/bin/env bash
# G6 / FR-M-16 / NFR-06 on Minikube: games go on when the Minotaur service is gone.
#
#   CONFIRM=yes ops/fallback-test.sh
#
#   1. records the minotaur replica count and starts 12 bot games;
#   2. 8 s in, scales deployment/minotaur to 0 (the HPA stops acting on a
#      Deployment at 0 replicas, so it does not fight the test);
#   3. waits for the games: every one must complete;
#   4. counts the `fallback` events the game pods logged, by reason;
#   5. ALWAYS restores the recorded replica count (also on error or Ctrl-C)
#      and waits for the minotaur pods to be Ready again.
#
# Outputs in ops/out/fallback-<time>/. The game's fallback rule (game/app,
# mazecore) is the shipped one; this script only takes the service away.
set -euo pipefail
# shellcheck source=ops/lib.sh
. "$(dirname "$0")/lib.sh"

require_confirm "scales deployment/minotaur to 0 for about a minute while 12 bot games play"
out=$(out_dir fallback)
log "output: $out"
build_bots
replicas=$(kubectl -n "$NAMESPACE" get deployment/minotaur -o jsonpath='{.spec.replicas}')
[ "${replicas:-0}" -ge 1 ] || replicas=2
echo "$replicas" > "$out/replicas-before.txt"
snapshot > "$out/before.txt"
start=$(date -u +%s)

restore() {
    log "restoring deployment/minotaur to $replicas replicas"
    kubectl -n "$NAMESPACE" scale deployment/minotaur --replicas="$replicas"
    kubectl -n "$NAMESPACE" rollout status deployment/minotaur --timeout=180s
}
trap restore EXIT

set +e
run_bots 3 12 13 --require-complete > "$out/bots.txt" 2>&1 &
bots=$!
sleep 8
log "scaling deployment/minotaur to 0"
kubectl -n "$NAMESPACE" scale deployment/minotaur --replicas=0
wait "$bots"
bots_status=$?
set -e
snapshot > "$out/during.txt"

trap - EXIT
restore
snapshot > "$out/after.txt"

since=$(( $(date -u +%s) - start + 30 ))s
for pod in $(kubectl -n "$NAMESPACE" get pods -l app.kubernetes.io/name=game -o jsonpath='{.items[*].metadata.name}'); do
    kubectl -n "$NAMESPACE" logs "$pod" --since="$since" >> "$out/game-logs.jsonl" || true
done
python3 - "$out/game-logs.jsonl" <<'EOF' | tee "$out/fallbacks.txt"
import collections, json, sys
reasons = collections.Counter()
for line in open(sys.argv[1], encoding="utf-8", errors="replace"):
    try:
        event = json.loads(line)
    except ValueError:
        continue
    if event.get("event") == "fallback":
        reasons[event.get("reason")] += 1
print("fallback events by reason:", dict(reasons) or "none")
EOF
tail -n 12 "$out/bots.txt"
log "games: exit $bots_status (0 = every game complete)"
log "evidence in $out"
