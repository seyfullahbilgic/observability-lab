#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."
app="http://127.0.0.1:${APP_PORT:-8080}"
grafana="http://127.0.0.1:${GRAFANA_PORT:-3000}"
jaeger="http://127.0.0.1:${JAEGER_PORT:-16686}"
elastic="http://127.0.0.1:${ELASTIC_PORT:-9200}"
alertmanager="http://127.0.0.1:${ALERTMANAGER_PORT:-9093}"
retry() {
  for ((attempt = 0; attempt < 45; attempt++)); do
    if "$@"; then return; fi
    sleep 2
  done
  printf 'Timed out waiting for %s\n' "$1" >&2
  return 1
}
ready() { curl -fsS --max-time 5 "$1" >/dev/null 2>&1; }
retry ready "$app/metrics"
retry ready "$grafana/api/health"
retry ready "$alertmanager/-/ready"
retry ready "$elastic/_cluster/health"
test "$(curl -sS -o /dev/null -w '%{http_code}' "$app/fail")" = 500
trace_id=$(curl -fsS "$app/llm" | python3 -c 'import json,sys; print(json.load(sys.stdin)["trace_id"])')
verify_trace() {
  curl -fsS --max-time 5 "$jaeger/api/traces/$trace_id" 2>/dev/null | python3 -c '
import json, sys
try:
    trace = json.load(sys.stdin)["data"][0]
    names = {p["serviceName"] for p in trace["processes"].values()}
    assert {"demo", "synthetic-provider"} <= names
    assert len(trace["spans"]) >= 2
except (ValueError, KeyError, IndexError, AssertionError):
    raise SystemExit(1)
'
}
verify_log() {
  curl -fsS --max-time 5 "$elastic/lab-events/_search?q=trace_id:$trace_id" 2>/dev/null |
    python3 -c '
import json, sys
try:
    hits = json.load(sys.stdin)["hits"]["hits"]
except (ValueError, KeyError, TypeError):
    raise SystemExit(1)
if not isinstance(hits, list):
    raise SystemExit(1)
for hit in hits:
    source = hit.get("_source") if isinstance(hit, dict) else None
    if (isinstance(source, dict)
            and source.get("trace_id") == sys.argv[1]
            and source.get("path") == "/llm"
            and source.get("status") == 200):
        raise SystemExit(0)
raise SystemExit(1)
' "$trace_id"
}
verify_metrics() {
  docker compose exec -T app python -c '
import json
from urllib.request import urlopen
with urlopen("http://prometheus:9090/api/v1/query?query=demo_llm_tokens_total", timeout=5) as res:
    data = json.load(res)
assert any(float(row["value"][1]) >= 42 for row in data["data"]["result"])
' >/dev/null 2>&1
}
retry verify_trace
retry verify_log
retry verify_metrics
verify_dashboard() {
  curl -fsS "$grafana/api/dashboards/uid/lab" 2>/dev/null | python3 -c '
import json,sys
d=json.load(sys.stdin)["dashboard"]
assert d["title"] == "Synthetic application"
assert len(d["panels"]) == 12
'
}
retry verify_dashboard
verify_grafana_traces() {
  curl -fsS --max-time 8 -H 'Content-Type: application/json' \
    -d '{"from":"now-5m","to":"now","queries":[{"refId":"A","datasource":{"type":"jaeger","uid":"jaeger"},"queryType":"search","service":"demo","limit":20}]}' \
    "$grafana/api/ds/query" 2>/dev/null | python3 -c '
import json,sys
try:
    result = json.load(sys.stdin)["results"]["A"]
    assert any(frame.get("data", {}).get("values") for frame in result["frames"])
except (ValueError, KeyError, AssertionError):
    raise SystemExit(1)
'
}
retry verify_grafana_traces
echo 'Live metrics, cross-service trace, indexed log, dashboard and alertmanager passed'
