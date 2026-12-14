#!/usr/bin/env bash
# Phase 6: rebuild and test the whole project from a clean copy, isolated from
# the running system.
#
#   ops/clean-rebuild.sh [--head]
#
# Source: every tracked and untracked-but-not-ignored file of the working tree
# (what a commit of the current work would contain), or with --head exactly
# the last commit (git archive HEAD). Either way: no .env, no ignored model
# files, no caches, no virtualenvs. The copy lives in a fresh temporary
# directory, deleted at the end.
#
# Then, all local:
#   1. the test stage of every image (each suite and its lint, as CI runs them);
#   2. the runtime images, tagged mm-clean/<service>:clean (never pushed);
#   3. `kubectl kustomize k8s` renders the manifests (client side, no cluster);
#   4. ansible-playbook --syntax-check of every playbook;
#   5. the compose stack as project mm-clean on 127.0.0.1:18090 (the running
#      app, Minikube and ELK are untouched), health checks, then four bots
#      play complete games against it (--require-complete);
#   6. the stack, its network and its images are removed again.
#
# Without the ignored model files the minotaur image is the rule-based
# Minotaur, as on a fresh clone; the model is supplied by the pipelines.
# Output: ops/out/clean-rebuild-<time>/.
set -euo pipefail
# shellcheck source=ops/lib.sh
. "$(dirname "$0")/lib.sh"

out=$(out_dir clean-rebuild)
src=$(mktemp -d)
project=mm-clean
export IMAGE_PREFIX=mm-clean TAG=clean FRONTEND_PUBLISH=127.0.0.1:18090
compose() { docker compose -p "$project" -f "$src/docker-compose.yml" --project-directory "$src" "$@"; }
cleanup() {
    compose --profile bots down --volumes --remove-orphans >/dev/null 2>&1 || true
    docker image rm "mm-clean/game:clean" "mm-clean/minotaur:clean" "mm-clean/frontend:clean" \
        "mm-clean/simbots:clean" "mm-clean/trainer:clean" >/dev/null 2>&1 || true
    rm -rf "$src"
}
trap cleanup EXIT

cd "$REPO_ROOT"
if [ "${1:-}" = --head ]; then
    git archive HEAD | tar -x -C "$src"
    echo "source: git archive HEAD ($(git rev-parse --short HEAD))" | tee "$out/source.txt"
else
    git ls-files -z --cached --others --exclude-standard \
        | while IFS= read -r -d '' f; do [ -e "$f" ] && printf '%s\0' "$f"; done \
        | tar --null -T - -cf - | tar -x -C "$src"
    echo "source: working tree of $(git rev-parse --short HEAD) with uncommitted changes" | tee "$out/source.txt"
fi
[ ! -e "$src/.env" ] && [ ! -e "$src/minotaur/model/model.txt" ] || { echo "secrets or ignored model files in the copy" >&2; exit 1; }
find "$src" -type f | wc -l | xargs echo "files:" | tee -a "$out/source.txt"

step() { log "== $*"; }
status=0

step "1. test stages"
# The frontend's base image, as in the Jenkinsfile (NGINX_IMAGE).
export NGINX_IMAGE="${NGINX_IMAGE:-nginx:1.30-alpine}"
for image in mazecore game minotaur frontend simbots model; do
    args=()
    [ "$image" = frontend ] && args=(--build-arg "NGINX_IMAGE=$NGINX_IMAGE")
    if docker build --output type=cacheonly "${args[@]}" -f "$src/$image/Dockerfile" --target test "$src" \
        > "$out/test-$image.log" 2>&1; then
        echo "test $image: PASS"
    else
        echo "test $image: FAIL (see $out/test-$image.log)"; status=1
    fi
done | tee "$out/tests.txt"
grep -q FAIL "$out/tests.txt" && status=1

step "2. runtime images"
if compose --profile bots build > "$out/build.log" 2>&1; then echo "compose build: PASS"; else echo "compose build: FAIL"; status=1; fi
if docker build -f "$src/model/Dockerfile" -t mm-clean/trainer:clean "$src" >> "$out/build.log" 2>&1; then
    echo "trainer build: PASS"
else
    echo "trainer build: FAIL"; status=1
fi

step "3. manifests"
if kubectl kustomize "$src/k8s" > "$out/manifests.yaml"; then
    echo "kustomize: PASS ($(grep -c '^kind:' "$out/manifests.yaml") objects)"
else
    echo "kustomize: FAIL"; status=1
fi

step "4. ansible syntax"
for playbook in "$src"/ansible/*.yml; do
    case "$playbook" in *vault*) continue ;; esac
    if ansible-playbook -i "$src/ansible/inventory/hosts.yml" --syntax-check \
        -e build_number=1 -e dockerhub_namespace=x "$playbook" > /dev/null 2>> "$out/ansible.log"; then
        echo "syntax $(basename "$playbook"): PASS"
    else
        echo "syntax $(basename "$playbook"): FAIL"; status=1
    fi
done

step "5. isolated stack + bots"
if compose up -d --wait > "$out/up.log" 2>&1; then
    compose ps | tee "$out/ps.txt"
    curl -fsS --max-time 5 http://127.0.0.1:18090/api/info | tee "$out/api-info.json"; echo
    if compose --profile bots run --rm simbots > "$out/bots.txt" 2>&1; then
        echo "bots (4 complete games): PASS"
    else
        echo "bots: FAIL"; status=1
    fi
    tail -n 8 "$out/bots.txt"
else
    echo "compose up: FAIL"; status=1; tail -n 30 "$out/up.log"
fi

step "6. cleanup"
cleanup
trap - EXIT
log "clean rebuild: $([ "$status" -eq 0 ] && echo PASS || echo FAIL); evidence in $out"
exit "$status"
