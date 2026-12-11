#!/usr/bin/env bash
# G1 / FR-G-14 / FR-M-13: which model is live, and is it the approved one?
#
#   ops/verify-model.sh [model-version] [kibana-window]   (default model-p4c-r2, 1h)
#
# Read-only: GETs, `kubectl get/exec sha256sum/logs`, and one Elasticsearch
# count query if Elasticsearch answers. Changes nothing, so it needs no
# CONFIRM. Checks, each PASS/FAIL:
#
#   1. every Ready minotaur pod has that model_version baked in (the image
#      tag is only reported: an app build re-tags the same model);
#   2. every Ready minotaur pod serves a model.txt byte-identical to
#      model/approved/<version>/ (SHA256SUMS);
#   3. the minotaur Service answers /health with that version, seen from
#      inside a game pod (the path decisions take);
#   4. the game UI's /api/info (through the Ingress, localhost:8081) shows it;
#   5. no `config_mismatch` fallback in the game pods' last 5 minutes (the
#      game build and the model were made for the same config/game.yaml);
#   6. Kibana: events carrying model_version=<version> in minotaur-* over the
#      window (skipped, not failed, while ELK is stopped).
#
# Exit 0 only if every check that ran passed. The ELASTIC_PASSWORD reaches
# curl on stdin, never in argv, and is never printed.
set -euo pipefail
# shellcheck source=ops/lib.sh
. "$(dirname "$0")/lib.sh"

version=${1:-model-p4c-r2}
window=${2:-1h}
[[ "$window" =~ ^[0-9]+[smhd]$ ]] || { echo "window must look like 30m, 2h or 1d" >&2; exit 2; }
sums=$REPO_ROOT/model/approved/$version/SHA256SUMS
[ -r "$sums" ] || { echo "no $sums" >&2; exit 2; }
want=$(awk '$2 == "model.txt" { print $1 }' "$sums")
APP_URL=${APP_URL:-http://localhost:8081}
ES_URL=${ES_URL:-http://localhost:9200}

failed=0
check() { # check <what> <got> <want>
    if [ "$2" = "$3" ]; then
        echo "PASS  $1: $2"
    else
        echo "FAIL  $1: got '$2', want '$3'"
        failed=1
    fi
}

# The tag is the model version after a model pipeline deploy, or the app
# build number after an app pipeline deploy, which carries the production
# model forward. So the tag is reported; the model inside each pod is checked.
image=$(kubectl -n "$NAMESPACE" get deploy minotaur -o jsonpath='{.spec.template.spec.containers[0].image}')
echo "INFO  minotaur image: $image"

pods=$(kubectl -n "$NAMESPACE" get pods -l app.kubernetes.io/name=minotaur \
    -o jsonpath='{range .items[?(@.status.containerStatuses[0].ready==true)]}{.metadata.name}{" "}{end}')
[ -n "$pods" ] || { echo "FAIL  no Ready minotaur pod"; failed=1; }
meta='import json; print(json.load(open("/opt/minotaur/model/metadata.json"))["model_version"])'
for pod in $pods; do
    got=$(kubectl -n "$NAMESPACE" exec "$pod" -- python -c "$meta" 2>/dev/null || true)
    check "model_version baked into $pod" "${got:-missing}" "$version"
    got=$(kubectl -n "$NAMESPACE" exec "$pod" -- sha256sum /opt/minotaur/model/model.txt 2>/dev/null | cut -c1-64 || true)
    check "model.txt in $pod" "${got:-missing}" "$want"
done

probe='import json, sys, urllib.request; print(json.load(urllib.request.urlopen(sys.argv[1], timeout=3))["model_version"])'
seen=$(kubectl -n "$NAMESPACE" exec deploy/game -- python -c "$probe" http://minotaur/health 2>/dev/null || echo unreachable)
check "minotaur /health from a game pod" "$seen" "$version"

ui=$(curl -fsS --max-time 5 "$APP_URL/api/info" 2>/dev/null \
    | python3 -c 'import json, sys; print(json.load(sys.stdin).get("model_version"))' 2>/dev/null || echo unreachable)
check "game /api/info model_version" "$ui" "$version"

mismatches=0
for pod in $(kubectl -n "$NAMESPACE" get pods -l app.kubernetes.io/name=game -o jsonpath='{.items[*].metadata.name}'); do
    n=$(kubectl -n "$NAMESPACE" logs "$pod" --since=5m 2>/dev/null | grep -c '"reason":"config_mismatch"' || true)
    mismatches=$((mismatches + n))
done
check "config_mismatch fallbacks, last 5 min" "$mismatches" 0

if curl -s -o /dev/null --max-time 3 "$ES_URL"; then
    if [ -z "${ELASTIC_PASSWORD:-}" ] && [ -r "$REPO_ROOT/.env" ]; then
        ELASTIC_PASSWORD=$(sed -n 's/^ELASTIC_PASSWORD=//p' "$REPO_ROOT/.env" | tail -n 1)
    fi
    count=$(printf 'user = "elastic:%s"\n' "${ELASTIC_PASSWORD:-}" |
        curl -sS -K - -H 'Content-Type: application/json' "$ES_URL/minotaur-*/_count" \
            --data-binary "{\"query\":{\"bool\":{\"filter\":[{\"term\":{\"model_version.keyword\":\"$version\"}},{\"range\":{\"@timestamp\":{\"gte\":\"now-$window\"}}}]}}}" \
        | python3 -c 'import json, sys; print(json.load(sys.stdin).get("count", 0))' 2>/dev/null || echo 0)
    if [ "${count:-0}" -gt 0 ]; then
        echo "PASS  Kibana: $count events with model_version=$version in minotaur-* over $window"
    else
        echo "FAIL  Kibana: no event with model_version=$version in minotaur-* over $window"
        failed=1
    fi
else
    echo "SKIP  Kibana: Elasticsearch does not answer at $ES_URL (ELK stopped?)"
fi

exit "$failed"
