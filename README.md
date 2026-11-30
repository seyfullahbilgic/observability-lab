# Observability Lab

[![Main CI](https://github.com/seyfullahbilgic/observability-lab/actions/workflows/ci.yml/badge.svg?branch=main)](https://github.com/seyfullahbilgic/observability-lab/actions/workflows/ci.yml?query=branch%3Amain)

Run a local synthetic service and follow its metrics, structured logs and traces through Grafana, Prometheus, OpenTelemetry, Jaeger and Elastic Stack.

## Run the lab

Use Docker with Compose v2, at least 4 GB of available RAM and an Elasticsearch-compatible virtual memory limit. Defaults bind the published ports to loopback. Copy `.env.example` to `.env` only when changing ports. This Compose stack is designed for local development.

```sh
docker compose up -d
for i in $(seq 1 30); do
  curl -fsS http://localhost:8080/llm
  curl -fsS http://localhost:8080/slow
  curl -sS http://localhost:8080/fail
  sleep 1
done
```

Open Grafana at [localhost:3000](http://localhost:3000/d/lab) and find the Synthetic application dashboard. Metrics include request rate, error rate, latency, process CPU, resident RAM, scrape availability and simulated LLM usage. Open Jaeger at [localhost:16686](http://localhost:16686) and search for service `demo`. The dashboard lists recent demo traces. Open a `/llm` trace in Grafana Explore or Jaeger to inspect its two service spans. Use the trace ID from an app response to correlate the span with logs.

```sh
curl -fsS 'http://localhost:9200/lab-events/_search?size=2'
bash tests/smoke.sh
docker compose down
```

The log volume persists between runs. See the [incident scenarios](docs/incidents.md), [trace notes](jaeger/README.md) and [log storage notes](elasticsearch/README.md).

[Maintainer website](https://seyfullahbilgic.com)

## Validation

GitHub Actions runs the Compose stack and checks the app response, the Prometheus scrape, the Jaeger span chain, the indexed Elasticsearch log, Grafana dashboard provisioning and Alertmanager readiness. To repeat the check locally after starting the lab, run `bash tests/stack.sh`. Export any custom port variables before running the test.

## License

[MIT](LICENSE)
