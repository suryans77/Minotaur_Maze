#!/usr/bin/env bash
# Look for the project's real secret values where they must never be, and
# report only key names and hit counts: no value is ever printed or placed on
# a command line (each one goes to grep through a private mode-600 file).
#
#   ops/leak-check.sh [--jenkins N]
#
# Searches, for every secret in the git-ignored .env:
#   - the working tree: tracked files and untracked, not-ignored files;
#   - the whole git history (git log -p --all);
#   - ops/out/ (test evidence, git-ignored but shared in reports);
#   - with --jenkins N, the console logs of the last N builds of each
#     minotaur-* job (read only; uses JENKINS_USER/JENKINS_API_TOKEN from
#     .env, passed to curl on stdin).
#
# Exit 0: no hit. Exit 1: at least one hit (the report names where). Values
# shorter than 8 characters are skipped (too short to search meaningfully).
# The encrypted ansible/group_vars/all/vault.yml is ciphertext and cannot hit.
set -euo pipefail

cd "$(dirname "$0")/.."
jenkins_builds=0
while [ $# -gt 0 ]; do
    case "$1" in
        --jenkins) jenkins_builds="${2:?}"; shift 2 ;;
        -h|--help) sed -n '2,20p' "$0" | sed 's/^# \{0,1\}//'; exit 0 ;;
        *) echo "unknown argument: $1" >&2; exit 2 ;;
    esac
done
[ -f .env ] || { echo "no .env: nothing to check against" >&2; exit 2; }

secrets=(ELASTIC_PASSWORD KIBANA_SYSTEM_PASSWORD LOGSTASH_INTERNAL_PASSWORD
         KIBANA_ENCRYPTION_KEY KIBANA_SECURITY_ENCRYPTION_KEY JENKINS_API_TOKEN)

tmp=$(mktemp -d)
chmod 700 "$tmp"
trap 'rm -rf "$tmp"' EXIT

value_of() {  # last assignment in .env, surrounding quotes removed
    sed -n "s/^$1=//p" .env | tail -n 1 | sed -e 's/^"\(.*\)"$/\1/' -e "s/^'\(.*\)'$/\1/"
}

# Corpora, each a file in $tmp (so values never meet a command line).
git ls-files -z --cached --others --exclude-standard \
    | while IFS= read -r -d '' f; do [ -f "$f" ] && printf '%s\0' "$f"; done > "$tmp/tree.list"
git log -p --all --format='commit %H' > "$tmp/history.txt"
if [ -d ops/out ]; then
    find ops/out -type f -print0 > "$tmp/out.list"
else
    : > "$tmp/out.list"
fi
: > "$tmp/jenkins.txt"
if [ "$jenkins_builds" -gt 0 ]; then
    jenkins_user=$(value_of JENKINS_USER)
    jenkins_token=$(value_of JENKINS_API_TOKEN)
    auth="$tmp/curl.cfg"
    ( umask 077; printf 'user = "%s:%s"\n' "$jenkins_user" "$jenkins_token" > "$auth" )
    for job in minotaur-maze minotaur-model minotaur-datagen; do
        numbers=$(curl -gsf -K "$auth" \
            "http://localhost:8080/job/$job/api/json?tree=builds[number]{0,$jenkins_builds}" \
            | python3 -c 'import json,sys; print(" ".join(str(b["number"]) for b in json.load(sys.stdin)["builds"]))' \
            2>/dev/null || true)
        for n in $numbers; do
            curl -gsf -K "$auth" "http://localhost:8080/job/$job/$n/consoleText" >> "$tmp/jenkins.txt" || true
            echo "jenkins: $job #$n" >&2
        done
    done
fi

hits=0
printf '%-32s %8s %8s %8s %8s\n' key tree history ops/out jenkins
for key in "${secrets[@]}"; do
    value=$(value_of "$key")
    if [ "${#value}" -lt 8 ]; then
        printf '%-32s %s\n' "$key" "skipped (absent or shorter than 8 characters)"
        continue
    fi
    pattern="$tmp/pattern"
    ( umask 077; printf '%s\n' "$value" > "$pattern" )
    unset value
    tree=$({ xargs -0 -r grep -lF -f "$pattern" -- < "$tmp/tree.list" || true; } | tee "$tmp/tree.hits" | wc -l)
    history=$(grep -cF -f "$pattern" "$tmp/history.txt" || true)
    out=$({ xargs -0 -r grep -lF -f "$pattern" -- < "$tmp/out.list" || true; } | wc -l)
    jenkins=$(grep -cF -f "$pattern" "$tmp/jenkins.txt" || true)
    rm -f "$pattern"
    printf '%-32s %8s %8s %8s %8s\n' "$key" "$tree" "$history" "$out" "$jenkins"
    if [ "$tree" -gt 0 ]; then sed 's/^/    found in: /' "$tmp/tree.hits"; fi
    hits=$((hits + tree + history + out + jenkins))
done

if [ "$hits" -gt 0 ]; then
    echo "LEAK: $hits hit(s). Rotate the affected credential; do not just delete the file." >&2
    exit 1
fi
echo "no secret value found"
