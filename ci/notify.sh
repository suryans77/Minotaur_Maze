#!/usr/bin/env bash
# Build notification (SRS 6.2 step 13, Build Plan Phase 6).
#
#   ci/notify.sh <result> <summary-file>
#
# Reads the build's identity from Jenkins's environment (JOB_NAME,
# BUILD_NUMBER, BUILD_URL, GIT_COMMIT) and a short plain-text summary file
# written by the pipeline (what was deployed, or which gate refused a model
# and its measured value). It always:
#
#   * prints the notification to the build log, and
#   * writes notification.json next to the summary (archived by Jenkins),
#
# and, only if TELEGRAM_TOKEN and TELEGRAM_CHAT are set (Jenkins secret-text
# credentials notify-telegram-token / notify-telegram-chat), sends it to that
# Telegram chat. The token never appears on a command line or in the log:
# curl reads the URL from stdin. Never fails the build: exit status is 0.
set -u
set +x

result="${1:-UNKNOWN}"
summary_file="${2:-}"
job="${JOB_NAME:-local}"
build="${BUILD_NUMBER:-0}"
url="${BUILD_URL:-}"
commit="${GIT_COMMIT:-unknown}"

case "$result" in
    SUCCESS) icon="OK" ;;
    UNSTABLE) icon="UNSTABLE" ;;
    ABORTED) icon="ABORTED" ;;
    *) icon="FAILED" ;;
esac

summary=""
if [ -n "$summary_file" ] && [ -f "$summary_file" ]; then
    summary=$(head -c 3000 "$summary_file")
fi

text=$(printf '%s %s #%s\ncommit %s\n%s%s' \
    "$icon" "$job" "$build" "${commit:0:12}" \
    "${summary:+$summary
}" "${url:+$url}")

echo "---- notification ----"
printf '%s\n' "$text"
echo "----------------------"

dir=$(dirname "${summary_file:-./x}")
RESULT="$result" JOB="$job" BUILD="$build" URL="$url" COMMIT="$commit" SUMMARY="$summary" \
python3 - "$dir/notification.json" <<'EOF' || true
import json, os, sys
from datetime import datetime, timezone
keys = ("RESULT", "JOB", "BUILD", "URL", "COMMIT", "SUMMARY")
body = {k.lower(): os.environ.get(k, "") for k in keys}
body["ts"] = datetime.now(timezone.utc).isoformat(timespec="seconds")
with open(sys.argv[1], "w") as f:
    json.dump(body, f, indent=1)
EOF

if [ -n "${TELEGRAM_TOKEN:-}" ] && [ -n "${TELEGRAM_CHAT:-}" ]; then
    if printf 'url = "https://api.telegram.org/bot%s/sendMessage"\n' "$TELEGRAM_TOKEN" \
        | curl -fsS --max-time 10 -o /dev/null --config - \
            --data-urlencode "chat_id=${TELEGRAM_CHAT}" \
            --data-urlencode "text=${text}" \
            --data-urlencode "disable_web_page_preview=true"; then
        echo "notification sent to Telegram"
    else
        echo "Telegram notification failed (the build result is unchanged)"
    fi
else
    echo "Telegram not configured (credentials notify-telegram-token / notify-telegram-chat): log only"
fi
exit 0
