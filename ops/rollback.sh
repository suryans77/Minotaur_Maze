#!/usr/bin/env bash
# FR-M-15 / FR-D-17: roll a deployment back to its previous revision.
#
#   ops/rollback.sh [deployment]                       show history only (read only)
#   CONFIRM=yes ops/rollback.sh [deployment] [revision] roll back and verify
#
# deployment: minotaur (default), game or frontend. Without a revision,
# `kubectl rollout undo` returns to the previous one. Verifies the rollout,
# then prints the image now running and, for minotaur, the model version the
# Service answers with (through the game pod, as the game calls it).
#
# Rolling forward again: run it once more (undo of an undo), or re-run the
# pipeline for the wanted build.
set -euo pipefail
# shellcheck source=ops/lib.sh
. "$(dirname "$0")/lib.sh"

target=${1:-minotaur}
revision=${2:-}
image() { kubectl -n "$NAMESPACE" get "deployment/$target" -o jsonpath='{.spec.template.spec.containers[0].image}'; }

kubectl -n "$NAMESPACE" rollout history "deployment/$target"
echo "running now: $(image)"
[ "${CONFIRM:-}" = yes ] || { echo "(history only; CONFIRM=yes to roll back)"; exit 0; }
require_confirm "rollout undo of deployment/$target"

before=$(image)
if [ -n "$revision" ]; then
    kubectl -n "$NAMESPACE" rollout undo "deployment/$target" --to-revision="$revision"
else
    kubectl -n "$NAMESPACE" rollout undo "deployment/$target"
fi
kubectl -n "$NAMESPACE" rollout status "deployment/$target" --timeout=300s
after=$(image)
log "deployment/$target: $before -> $after"
if [ "$target" = minotaur ]; then
    # What the Service answers, as the game calls it: 5 answers in a row. For
    # a few seconds after the rollout, kube-proxy may still route to a removed
    # pod (a pod template without the preStop sleep), so a probe that gets no
    # answer is reported and retried, not fatal.
    answers=0
    for attempt in $(seq 1 20); do
        if line=$(kubectl -n "$NAMESPACE" exec deploy/game -- python -c \
            "import json, urllib.request; h = json.load(urllib.request.urlopen('http://minotaur/health', timeout=3)); print(h['model_version'], h['config_hash'])" 2>/dev/null); then
            echo "$line"
            answers=$((answers + 1))
            [ "$answers" -lt 5 ] || break
        else
            log "probe $attempt: no answer from http://minotaur/health yet"
            answers=0
            sleep 2
        fi
    done
    [ "$answers" -ge 5 ] || { log "the minotaur Service did not answer 5 times in a row"; exit 1; }
fi
