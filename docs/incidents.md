# Incident Scenarios

- **Error spike.** Generate requests to `/fail`. Check the error rate, then correlate the response trace ID against a Jaeger span and an Elasticsearch log record.
- **Latency regression.** Mix `/slow` and `/` requests. Compare P95 and P99 against average latency. The buckets approximate quantiles.
- **Availability failure.** Stop the lab app with `docker compose stop app`, wait for the 30-second alert to fire, and inspect Alertmanager at localhost:9093. Restore it with `docker compose start app`.
- **Missing traces.** Check `docker compose logs collector jaeger app`. Verify the service appears in Jaeger and generate a fresh request after the collector starts.
- **Missing logs.** Check Logstash and Elasticsearch logs, verify the index exists, and wait for the index refresh before searching.
