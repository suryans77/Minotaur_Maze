#!/usr/bin/env bash
# Import the Kibana saved objects in elk/kibana/*.ndjson into the running
# Kibana (SRS §8.1 step 5). Idempotent: objects keep fixed ids and are
# overwritten, so re-running after a change updates them in place and never
# creates a second copy of a dashboard.
#
#   elk/kibana/import.sh            # from anywhere in the checkout
#
# data-views.ndjson goes first and discover.ndjson second, because the
# dashboards refer to their data views and saved searches. The `elk` Ansible
# role does the same import in the same order (ansible/roles/elk).
#
# Logs in as `elastic` with ELASTIC_PASSWORD from the environment, or from
# .env if it is not set. The password reaches curl on stdin, never in argv.
set -euo pipefail

cd "$(dirname "$0")/../.."
KIBANA_URL=${KIBANA_URL:-http://localhost:5601}

if [ -z "${ELASTIC_PASSWORD:-}" ]; then
  [ -r .env ] || { echo "ELASTIC_PASSWORD is not set and .env is missing" >&2; exit 1; }
  ELASTIC_PASSWORD=$(sed -n 's/^ELASTIC_PASSWORD=//p' .env | tail -n 1)
fi
[ -n "$ELASTIC_PASSWORD" ] || { echo "ELASTIC_PASSWORD is empty" >&2; exit 1; }

files=(elk/kibana/data-views.ndjson elk/kibana/discover.ndjson)
for file in elk/kibana/*.ndjson; do
  case "$file" in
    elk/kibana/data-views.ndjson | elk/kibana/discover.ndjson) ;;
    *) files+=("$file") ;;
  esac
done

status=0
for file in "${files[@]}"; do
  response=$(printf 'user = "elastic:%s"\n' "$ELASTIC_PASSWORD" |
    curl -sS -K - -H 'kbn-xsrf: true' \
      -F "file=@${file}" \
      "${KIBANA_URL}/api/saved_objects/_import?overwrite=true")
  if printf '%s' "$response" | grep -q '"success":true'; then
    count=$(printf '%s' "$response" | grep -o '"successCount":[0-9]*' | cut -d: -f2)
    echo "imported ${file}: ${count} objects"
  else
    echo "FAILED ${file}: ${response}" >&2
    status=1
  fi
done
exit "$status"
