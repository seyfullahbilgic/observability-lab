"""Exercise HTTP, Prometheus output, log correlation and OTLP parentage."""
import json
import os
from pathlib import Path
import socket
import subprocess
import sys
import tempfile
import threading
import time
from http.server import BaseHTTPRequestHandler, HTTPServer
from urllib.error import HTTPError, URLError
from urllib.request import urlopen

ROOT = Path(__file__).resolve().parents[1]
spans = []


class Collector(BaseHTTPRequestHandler):
    def do_POST(self):
        document = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        resource = document["resourceSpans"][0]
        service = resource["resource"]["attributes"][0]["value"]["stringValue"]
        spans.append((service, resource["scopeSpans"][0]["spans"][0]))
        self.send_response(200)
        self.end_headers()


def free_port():
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


def ready(url):
    for _ in range(60):
        try:
            with urlopen(url, timeout=0.5):
                return
        except HTTPError:
            return
        except URLError:
            time.sleep(0.05)
    raise AssertionError(f"Service did not start at {url}")


def main():
    with tempfile.TemporaryDirectory() as directory, HTTPServer(("127.0.0.1", 0), Collector) as collector:
        thread = threading.Thread(target=collector.serve_forever, daemon=True)
        thread.start()
        app_port, provider_port = free_port(), free_port()
        events = Path(directory) / "events.ndjson"
        provider_url = f"http://127.0.0.1:{provider_port}/"
        base_url = f"http://127.0.0.1:{app_port}"
        env = dict(os.environ, OTLP_URL=f"http://127.0.0.1:{collector.server_port}/v1/traces",
                   EVENTS_FILE=str(events), PROVIDER_URL=provider_url)
        processes = []
        try:
            for mode, port in (("provider", provider_port), ("app", app_port)):
                processes.append(subprocess.Popen(
                    [sys.executable, str(ROOT / "examples/app.py")],
                    env=dict(env, SERVICE_MODE=mode, SERVICE_PORT=str(port)),
                ))
            ready(provider_url)
            ready(base_url + "/metrics")
            with urlopen(base_url + "/llm", timeout=5) as response:
                event = json.load(response)
            with urlopen(base_url + "/metrics", timeout=5) as response:
                assert "demo_llm_tokens_total 42" in response.read().decode()
            try:
                urlopen(base_url + "/fail", timeout=5)
            except HTTPError as error:
                assert error.code == 500
                error.close()
            else:
                raise AssertionError("The /fail route should return HTTP 500")
            child, parent = spans[:2]
            assert child[0] == "synthetic-provider" and parent[0] == "demo"
            assert child[1]["parentSpanId"] == parent[1]["spanId"]
            assert child[1]["traceId"] == parent[1]["traceId"] == event["trace_id"]
            assert json.loads(events.read_text().splitlines()[0]) == event
            print("HTTP, metrics, log correlation and trace parentage passed")
        finally:
            for process in processes:
                process.terminate()
            for process in processes:
                process.wait(timeout=5)
            collector.shutdown()
            thread.join()


if __name__ == "__main__":
    main()
