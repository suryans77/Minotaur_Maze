# shellcheck shell=bash
# Shared helpers for the ops/ scripts. Source it; do not run it.
#
# Every script that changes or loads the live cluster calls `require_confirm`
# and refuses to run unless CONFIRM=yes is set in its environment: each such
# run is a deliberate, approved operation (docs/APPROVALS.md).

NAMESPACE=${NAMESPACE:-minotaur}
REPO_ROOT=$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)
BOTS_IMAGE=${BOTS_IMAGE:-minotaur-ops-simbots:local}

log() { printf '%s %s\n' "$(date -u +%H:%M:%S)" "$*"; }

require_confirm() {
    if [ "${CONFIRM:-}" != yes ]; then
        echo "$(basename "$0") changes or loads the live cluster: $1" >&2
        echo "Re-run with CONFIRM=yes once this operation is approved (docs/APPROVALS.md)." >&2
        exit 3
    fi
}

# A per-run output directory under ops/out/ (git-ignored).
out_dir() {
    local dir
    dir="$REPO_ROOT/ops/out/$1-$(date -u +%Y%m%dT%H%M%SZ)"
    mkdir -p "$dir"
    printf '%s' "$dir"
}

node_ip() { minikube ip; }

# The bot runner, built locally from simbots/Dockerfile; never pushed.
build_bots() {
    docker build -q -f "$REPO_ROOT/simbots/Dockerfile" -t "$BOTS_IMAGE" "$REPO_ROOT" >/dev/null
}

# Bots on the Minikube Docker network, through the Ingress (hostPort 80 on the
# node), like a player: no kubectl port-forward in the path.
#   run_bots <games-per-style> <concurrency> <seed> [extra simbots.run args...]
run_bots() {
    local games=$1 concurrency=$2 seed=$3
    shift 3
    docker run --rm --network minikube "$BOTS_IMAGE" \
        --url "ws://$(node_ip)/ws" --games-per-style "$games" --concurrency "$concurrency" \
        --seed "$seed" "$@"
}

# One snapshot of deployments, HPA, pods and (if metrics-server answers) usage.
snapshot() {
    kubectl -n "$NAMESPACE" get deploy,hpa -o wide 2>&1
    kubectl -n "$NAMESPACE" get pods -o wide 2>&1
    kubectl -n "$NAMESPACE" top pods 2>&1 || true
}
