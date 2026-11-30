"""Synthetic HTTP service exposing Prometheus metrics and emitting OTLP spans."""
import json
import os
import resource
import secrets
import time
from collections import Counter
from http.server import BaseHTTPRequestHandler, HTTPServer
from urllib.error import URLError
from urllib.request import Request, urlopen

OTLP_URL = os.environ.get("OTLP_URL", "http://collector:4318/v1/traces")
EVENTS_FILE = os.environ.get("EVENTS_FILE", "/telemetry/events.ndjson")
PROVIDER_URL = os.environ.get("PROVIDER_URL", "http://provider:8081/")
BUCKETS = (0.025, 0.05, 0.1, 0.25, 0.5, 1)
requests = Counter({"200": 0, "500": 0})
buckets = Counter()
latency_sum = 0
tokens = 0
provider_seconds = 0
provider_calls = 0


def metrics():
    count = sum(requests.values())
    usage = resource.getrusage(resource.RUSAGE_SELF)
    yield from (f'demo_requests_total{{code="{c}"}} {n}' for c, n in requests.items())
    yield "# TYPE demo_request_duration_seconds histogram"
    for boundary in BUCKETS:
        yield f'demo_request_duration_seconds_bucket{{le="{boundary}"}} {buckets[boundary]}'
    yield f'demo_request_duration_seconds_bucket{{le="+Inf"}} {count}'
    yield f"demo_request_duration_seconds_sum {latency_sum}"
    yield f"demo_request_duration_seconds_count {count}"
    yield f"demo_llm_tokens_total {tokens}"
    yield f"demo_provider_seconds_sum {provider_seconds}"
    yield f"demo_provider_seconds_count {provider_calls}"
    yield f"process_cpu_seconds_total {usage.ru_stime + usage.ru_utime}"
    with open("/proc/self/statm", encoding="ascii") as stream:
        resident_pages = int(stream.read().split()[1])
    yield f"process_resident_memory_bytes {resident_pages * os.sysconf('SC_PAGE_SIZE')}"


def export_span(service, path, code, started, trace, span_id, parent=None):
    span = {
        "traceId": trace,
        "spanId": span_id,
        "name": f"GET {path}",
        "kind": 2,
        "startTimeUnixNano": str(started),
        "endTimeUnixNano": str(time.time_ns()),
        "status": {"code": 2 if code == "500" else 1},
    }
    if parent:
        span["parentSpanId"] = parent
    body = {"resourceSpans": [{
        "resource": {"attributes": [
            {"key": "service.name", "value": {"stringValue": service}}
        ]},
        "scopeSpans": [{"spans": [span]}],
    }]}
    request = Request(OTLP_URL,
                      json.dumps(body).encode(),
                      {"Content-Type": "application/json"})
    try:
        with urlopen(request, timeout=1):
            pass
    except (URLError, TimeoutError):
        print("Trace export unavailable", flush=True)


class Provider(BaseHTTPRequestHandler):
    def do_GET(self):
        started = time.time_ns()
        traceparent = self.headers.get("traceparent", "")
        identifiers = traceparent.split("-")
        if len(identifiers) != 4:
            self.send_error(400, "Expected trace context")
            return
        _, trace, parent, _ = identifiers
        time.sleep(0.06)
        export_span("synthetic-provider", "/", "200", started, trace,
                    secrets.token_hex(8), parent)
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.end_headers()
        self.wfile.write(b'{"tokens":42}')


class Handler(BaseHTTPRequestHandler):
    def do_GET(self):
        global latency_sum, tokens, provider_seconds, provider_calls
        if self.path == "/metrics":
            return self.respond(200, "\n".join(metrics()) + "\n", "text/plain")
        if self.path not in {"/", "/slow", "/fail", "/llm"}:
            return self.respond(404, "Unknown route\n", "text/plain")
        started = time.time_ns()
        trace, span_id = secrets.token_hex(16), secrets.token_hex(8)
        code = "500" if self.path == "/fail" else "200"
        if self.path == "/slow":
            time.sleep(0.3)
        if self.path == "/llm":
            before = time.monotonic()
            request = Request(PROVIDER_URL, headers={"traceparent": f"00-{trace}-{span_id}-01"})
            try:
                with urlopen(request, timeout=3) as response:
                    tokens += json.load(response)["tokens"]
            except (URLError, TimeoutError):
                code = "500"
            finally:
                provider_seconds += time.monotonic() - before
                provider_calls += 1
        elapsed = (time.time_ns() - started) / 1e9
        requests[code] += 1
        latency_sum += elapsed
        for boundary in BUCKETS:
            if elapsed <= boundary:
                buckets[boundary] += 1
        event = {"trace_id": trace, "path": self.path, "status": int(code)}
        with open(EVENTS_FILE, "a", encoding="utf-8") as stream:
            stream.write(json.dumps(event) + "\n")
        export_span("demo", self.path, code, started, trace, span_id)
        self.respond(int(code), json.dumps(event), "application/json")

    def respond(self, code, body, content_type):
        self.send_response(code)
        self.send_header("Content-Type", content_type)
        self.end_headers()
        self.wfile.write(body.encode())


if __name__ == "__main__":
    if os.environ.get("SERVICE_MODE") == "provider":
        port, handler = 8081, Provider
    else:
        port, handler = 8080, Handler
    HTTPServer(("0.0.0.0", int(os.environ.get("SERVICE_PORT", port))), handler).serve_forever()
