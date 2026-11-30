"""Synthetic HTTP service exposing Prometheus metrics and emitting OTLP spans."""
import json
import resource
import secrets
import time
from collections import Counter
from http.server import BaseHTTPRequestHandler, HTTPServer
from urllib.error import URLError
from urllib.request import Request, urlopen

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
    for boundary in BUCKETS:
        yield f'demo_request_duration_seconds_bucket{{le="{boundary}"}} {buckets[boundary]}'
    yield f'demo_request_duration_seconds_bucket{{le="+Inf"}} {count}'
    yield f"demo_request_duration_seconds_sum {latency_sum}"
    yield f"demo_request_duration_seconds_count {count}"
    yield f"demo_llm_tokens_total {tokens}"
    yield f"demo_provider_seconds_sum {provider_seconds}"
    yield f"demo_provider_seconds_count {provider_calls}"
    yield f"process_cpu_seconds_total {usage.ru_stime + usage.ru_utime}"
    yield f"process_resident_memory_bytes {usage.ru_maxrss * 1024}"


def emit(path, code, started):
    trace = secrets.token_hex(16)
    event = {"trace_id": trace, "path": path, "status": int(code)}
    with open("/telemetry/events.ndjson", "a", encoding="utf-8") as stream:
        stream.write(json.dumps(event) + "\n")
    span = {
        "traceId": trace,
        "spanId": secrets.token_hex(8),
        "name": f"GET {path}",
        "kind": 2,
        "startTimeUnixNano": str(started),
        "endTimeUnixNano": str(time.time_ns()),
        "status": {"code": 2 if code == "500" else 1},
    }
    body = {"resourceSpans": [{
        "resource": {"attributes": [
            {"key": "service.name", "value": {"stringValue": "demo"}}
        ]},
        "scopeSpans": [{"spans": [span]}],
    }]}
    request = Request("http://collector:4318/v1/traces",
                      json.dumps(body).encode(),
                      {"Content-Type": "application/json"})
    try:
        with urlopen(request, timeout=1):
            pass
    except (URLError, TimeoutError):
        print("Trace export unavailable", flush=True)
    return event


class Handler(BaseHTTPRequestHandler):
    def do_GET(self):
        global latency_sum, tokens, provider_seconds, provider_calls
        if self.path == "/metrics":
            return self.respond(200, "\n".join(metrics()) + "\n", "text/plain")
        if self.path not in {"/", "/slow", "/fail", "/llm"}:
            return self.respond(404, "Unknown route\n", "text/plain")
        started = time.time_ns()
        if self.path == "/slow":
            time.sleep(0.3)
        if self.path == "/llm":
            before = time.monotonic()
            time.sleep(0.06)
            provider_seconds += time.monotonic() - before
            provider_calls += 1
            tokens += 42
        code = "500" if self.path == "/fail" else "200"
        elapsed = (time.time_ns() - started) / 1e9
        requests[code] += 1
        latency_sum += elapsed
        for boundary in BUCKETS:
            if elapsed <= boundary:
                buckets[boundary] += 1
        self.respond(int(code), json.dumps(emit(self.path, code, started)), "application/json")

    def respond(self, code, body, content_type):
        self.send_response(code)
        self.send_header("Content-Type", content_type)
        self.end_headers()
        self.wfile.write(body.encode())


if __name__ == "__main__":
    HTTPServer(("0.0.0.0", 8080), Handler).serve_forever()
