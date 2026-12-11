#!/usr/bin/env bash
# Trivy scans, REPORT ONLY (SRS 6.2 step 9, NFR-08): findings are recorded
# and archived, never turned into a failed build. Base images gain new CVEs
# through no fault of ours; gitleaks is the blocking security gate.
#
#   ci/trivy-scan.sh <report-dir> image <image>...   vulnerabilities in built images
#   ci/trivy-scan.sh <report-dir> fs                 dependencies (uv.lock, package.json)
#                                                    and misconfigurations (Dockerfiles,
#                                                    k8s/, compose) in the checkout
#
# For each target it writes <name>.json (every severity, nothing filtered or
# ignored) and <name>.txt (a HIGH/CRITICAL table for people), then prints one
# summary line per target. It always exits 0, even if Trivy itself cannot
# run (for example no network for the first vulnerability database
# download): a missing report is printed as such.
#
# The database is cached in the Docker volume `trivy-cache`, so after the
# first run of the day a scan needs no download.
set -u

TRIVY_IMAGE="${TRIVY_IMAGE:-aquasec/trivy:0.68.2}"
out="${1:?report directory}"
kind="${2:?image or fs}"
shift 2
mkdir -p "$out"

run_trivy() {  # trivy args...; the Docker socket only for image scans
    docker run --rm \
        -v trivy-cache:/root/.cache/ \
        ${SOCKET:+-v /var/run/docker.sock:/var/run/docker.sock:ro} \
        ${SRC:+-v "$SRC:/src:ro"} \
        "$TRIVY_IMAGE" "$@"
}

summarise() {  # json label
    python3 - "$1" "$2" <<'EOF'
import json, sys
from collections import Counter
path, label = sys.argv[1], sys.argv[2]
try:
    report = json.load(open(path))
except Exception as exc:  # noqa: BLE001
    print(f"trivy {label}: NO REPORT ({exc.__class__.__name__})")
    sys.exit(0)
vulns, misconf = Counter(), Counter()
for result in report.get("Results") or []:
    for v in result.get("Vulnerabilities") or []:
        vulns[v.get("Severity", "UNKNOWN")] += 1
    for m in result.get("Misconfigurations") or []:
        if m.get("Status") == "FAIL":
            misconf[m.get("Severity", "UNKNOWN")] += 1
order = ["CRITICAL", "HIGH", "MEDIUM", "LOW", "UNKNOWN"]
v = " ".join(f"{s}={vulns.get(s, 0)}" for s in order)
line = f"trivy {label}: vulnerabilities {v}"
if misconf:
    line += " | misconfigurations " + " ".join(f"{s}={misconf.get(s, 0)}" for s in order)
print(line + " (report only)")
EOF
}

case "$kind" in
    image)
        for image in "$@"; do
            name=$(printf '%s' "$image" | tr '/:@' '___')
            SOCKET=1 run_trivy image --quiet --scanners vuln --format json "$image" \
                > "$out/$name.json" 2> "$out/$name.err" || true
            SOCKET=1 run_trivy image --quiet --scanners vuln --severity HIGH,CRITICAL --format table "$image" \
                > "$out/$name.txt" 2>> "$out/$name.err" || true
            summarise "$out/$name.json" "$image"
        done
        ;;
    fs)
        SRC="$(pwd)" run_trivy fs --quiet --scanners vuln,misconfig --format json /src \
            > "$out/repository.json" 2> "$out/repository.err" || true
        SRC="$(pwd)" run_trivy fs --quiet --scanners vuln,misconfig --severity HIGH,CRITICAL --format table /src \
            > "$out/repository.txt" 2>> "$out/repository.err" || true
        summarise "$out/repository.json" "repository (dependencies, Dockerfiles, k8s)"
        ;;
    *)
        echo "unknown scan kind: $kind (image or fs)" >&2
        ;;
esac
exit 0
