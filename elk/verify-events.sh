#!/usr/bin/env bash
# Phase 2 exit gate check: "every event type in SRS Appendix B arrives in
# Elasticsearch" (Build Plan, Phase 2), for the event types produced in
# Phase 2 (SRS Appendix B, "When each event type first appears").
#
#   elk/verify-events.sh            # last 24 hours
#   elk/verify-events.sh 2h         # any Elasticsearch date-math window
#
# Counts each event type in minotaur-* over the window, plus the services and
# bot styles behind them, and exits 1 if any Phase 2 type is missing.
# `pipeline_run` (added in Phase 3, one per run of the app pipeline) is
# listed but not required: it exists only once Jenkins has run the Phase 3
# Jenkinsfile. `model_trained` and `model_deployed` are listed but never
# required here: they come from the model pipeline and are verified at the
# Phase 4 gate, never simulated before it exists.
#
# Logs in as `elastic` with ELASTIC_PASSWORD from the environment, or from
# .env. The password reaches curl on stdin, never in argv. Read-only.
set -euo pipefail

cd "$(dirname "$0")/.."
ES_URL=${ES_URL:-http://localhost:9200}
WINDOW=${1:-24h}
[[ "$WINDOW" =~ ^[0-9]+[smhdw]$ ]] || { echo "window must look like 30m, 2h or 7d" >&2; exit 2; }

if [ -z "${ELASTIC_PASSWORD:-}" ]; then
  [ -r .env ] || { echo "ELASTIC_PASSWORD is not set and .env is missing" >&2; exit 1; }
  ELASTIC_PASSWORD=$(sed -n 's/^ELASTIC_PASSWORD=//p' .env | tail -n 1)
fi
[ -n "$ELASTIC_PASSWORD" ] || { echo "ELASTIC_PASSWORD is empty" >&2; exit 1; }

PHASE2=(game_start step minotaur_decision prediction_outcome fallback game_end error http_request app_deployed)
PHASE3=(pipeline_run)
PHASE4=(model_trained model_deployed)

# One aggregation query over the window (validated above). curl reads the
# credentials config on stdin (-K -); the fixed query body is an argument.
response=$(printf 'user = "elastic:%s"\n' "$ELASTIC_PASSWORD" |
  curl -sS --fail-with-body -K - -H 'Content-Type: application/json' \
    "${ES_URL}/minotaur-*/_search?size=0" \
    --data-binary "{\"query\":{\"range\":{\"@timestamp\":{\"gte\":\"now-${WINDOW}\"}}},\"aggs\":{\"events\":{\"terms\":{\"field\":\"event.keyword\",\"size\":50},\"aggs\":{\"services\":{\"terms\":{\"field\":\"service.keyword\",\"size\":10}},\"styles\":{\"terms\":{\"field\":\"bot_style.keyword\",\"size\":10,\"missing\":\"-\"}}}}}}")

python3 - "$WINDOW" "${PHASE2[*]}" "${PHASE3[*]}" "${PHASE4[*]}" "$response" <<'PY'
import json
import sys

window, phase2, phase3, phase4 = sys.argv[1], sys.argv[2].split(), sys.argv[3].split(), sys.argv[4].split()
raw = sys.argv[5]
buckets = {b["key"]: b for b in json.loads(raw)["aggregations"]["events"]["buckets"]}

def describe(name):
    b = buckets.get(name)
    if not b:
        return 0, ""
    services = ",".join(s["key"] for s in b["services"]["buckets"])
    styles = ",".join(s["key"] for s in b["styles"]["buckets"] if s["key"] != "-")
    return b["doc_count"], f"service={services}" + (f" bot_style={styles}" if styles else "")

print(f"Appendix B event types in minotaur-* over the last {window}:")
missing = []
for name in phase2:
    count, detail = describe(name)
    mark = "ok  " if count else "MISSING"
    print(f"  {mark:<7} {name:<20} {count:>8}  {detail}")
    if not count:
        missing.append(name)
for name in phase3:
    count, detail = describe(name)
    print(f"  {'ok' if count else 'not yet':<7} {name:<20} {count:>8}  {detail or '(after the next Jenkins run)'}")
for name in phase4:
    count, _ = describe(name)
    print(f"  {'phase 4':<7} {name:<20} {count:>8}  (verified at the Phase 4 gate)")
unknown = sorted(set(buckets) - set(phase2) - set(phase3) - set(phase4))
if unknown:
    print(f"  unexpected event types: {', '.join(unknown)}")
if missing:
    print(f"FAILED: {len(missing)} Phase 2 event type(s) missing: {', '.join(missing)}")
    sys.exit(1)
print("OK: every Phase 2 event type arrived.")
PY
