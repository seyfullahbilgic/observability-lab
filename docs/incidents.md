# Incident Scenarios

- **Error spike.** Generate requests to `/fail`. Check the error rate, then correlate the response trace ID against a Jaeger span and an Elasticsearch log record.
- **Latency regression.** Mix `/slow` and `/` requests. Compare P95 and P99 against average latency. The buckets approximate quantiles.
- **Availability failure.** Stop the lab app with `docker compose stop app`, wait for the 30-second alert to fire, and inspect Alertmanager at localhost:9093. Restore it with `docker compose start app`.
- **Missing traces.** Check `docker compose logs collector jaeger app`. Verify the service appears in Jaeger and generate a fresh request after the collector starts.
- **Missing logs.** Check Logstash and Elasticsearch logs, verify the index exists, and wait for the index refresh before searching.

## Reproduce a scrape outage

With the local stack running, execute `bash tests/stack.sh` and then `bash tests/incident.sh`. The incident test generates twelve synthetic provider requests and twelve slow requests, then exercises two independent outages: the lab app first, followed by its synthetic provider. It checks:

- At least 504 synthetic LLM tokens and provider mean latency of at least 50 ms.
- P95 and P99 of at least 250 ms during the mixed load. Histogram buckets approximate quantiles.
- An active `DemoUnavailable` alarm received through Alertmanager's API after the scrape outage.
- Recovery to `up{job="demo"} == 1` and removal of the active alarm after the app restarts.
- A direct HTTP `200` from `/llm`, JSON `status: 200`, and a valid trace ID after app recovery.
- With only the provider stopped, HTTP `200` from `/` but HTTP `500` from `/llm`.
- After restarting the provider, `/llm` returns direct HTTP `200` and JSON `status: 200` with a valid, non-zero, 32-character lowercase hexadecimal trace ID; `/` still returns `200`.

The test retries recovery checks and restores both lab services on exit. These are synthetic lab incidents; no external provider is stopped.

In Grafana, correlate Service availability with the alarm timestamps. Compare provider mean latency with P95 and P99 of the service histogram. The provider and end-to-end latency panels measure different parts of a request. If a lab request is still failing after recovery, inspect its Jaeger trace and search Elasticsearch for the same trace ID.

## Verify recovery manually

After running `docker compose start app` in the local lab, confirm all three signals:

1. **HTTP:** Run `curl -sS --max-time 5 -o /dev/null -w '%{http_code}\n' http://127.0.0.1:8080/` and expect `200`. Use your configured app port if it differs from the default.
2. **Prometheus:** In Grafana Explore, select the Prometheus data source and run `up{job="demo"}` as an instant query. Expect the value `1`.
3. **Alertmanager:** Open [Alertmanager](http://localhost:9093) and confirm `DemoUnavailable` is no longer active. If it still appears immediately after restarting the app, allow time for the next scrape and rule evaluation, then check again.

### Optional: verify the downstream request

After the app restarts, run `curl -fsS --max-time 10 http://127.0.0.1:8080/llm` (use your configured app port if different). Expect HTTP `200` and a JSON response with `status: 200` and a non-empty `trace_id`. Unlike `/`, `/llm` calls the synthetic provider, so this checks that the app can complete a downstream request, not just respond to a basic health check.

## Reproduce a downstream provider outage

In the local lab, start with both `app` and `provider` running. Use the configured app port if it differs from the default:

```sh
app="http://127.0.0.1:${APP_PORT:-8080}"
curl -sS --max-time 5 -o /dev/null -w '%{http_code}\n' "$app/llm"  # 200 before the outage
docker compose stop provider
curl -sS --max-time 5 -o /dev/null -w '%{http_code}\n' "$app/"     # 200: app is still reachable
curl -sS --max-time 5 -o /dev/null -w '%{http_code}\n' "$app/llm"  # 500: provider call failed
docker compose start provider
curl -fsS --max-time 5 --retry 5 --retry-delay 1 "$app/llm"          # 200 with a trace_id
```

A successful response from `/` does not prove that `/llm` works. Check the endpoint that actually calls the dependency, and confirm that it recovers after restarting the provider. This exercise stops only the lab's synthetic provider, not the app or any external service.
