#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."
app="http://127.0.0.1:${APP_PORT:-8080}"
alertmanager="http://127.0.0.1:${ALERTMANAGER_PORT:-9093}"
retry() {
  for ((attempt=0; attempt<60; attempt++)); do
    if "$@"; then return; fi
    sleep 2
  done
  echo "Timed out waiting for $1" >&2
  return 1
}
query() {
  docker compose exec -T provider python - "$1" "$2" <<'PY'
import json
import sys
from urllib.parse import urlencode
from urllib.request import urlopen
params = urlencode({"query": sys.argv[1]})
with urlopen(f"http://prometheus:9090/api/v1/query?{params}", timeout=5) as response:
    rows = json.load(response)["data"]["result"]
sys.exit(not any(float(row["value"][1]) >= float(sys.argv[2]) for row in rows))
PY
}
retry query 'up{job="demo"}' 1
for _ in {1..12}; do
  curl -fsS --max-time 5 "$app/llm" >/dev/null
  curl -fsS --max-time 5 "$app/slow" >/dev/null
done
verify_latency() {
  query 'demo_llm_tokens_total' 504 &&
  query 'rate(demo_provider_seconds_sum[1m])/rate(demo_provider_seconds_count[1m])' 0.05 &&
  query 'histogram_quantile(0.95,sum by(le)(rate(demo_request_duration_seconds_bucket[1m])))' 0.25 &&
  query 'histogram_quantile(0.99,sum by(le)(rate(demo_request_duration_seconds_bucket[1m])))' 0.25
}
retry verify_latency
echo 'Synthetic LLM tokens, provider latency and P95/P99 thresholds passed'
alert_state() {
  curl -fsS --max-time 5 "$alertmanager/api/v2/alerts" |
    python3 -c '
import json, sys
active = any(
    row["labels"].get("alertname") == "DemoUnavailable"
    and row["status"]["state"] == "active"
    for row in json.load(sys.stdin)
)
sys.exit(active != (sys.argv[1] == "active"))
' "$1"
}
trap 'docker compose start app >/dev/null' EXIT
docker compose stop app
retry alert_state active
echo 'Prometheus delivered DemoUnavailable to Alertmanager'
docker compose start app
retry query 'up{job="demo"}' 1
retry alert_state resolved
echo 'Scrapes recovered and the alert resolved'
