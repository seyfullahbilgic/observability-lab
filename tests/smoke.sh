#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."
docker compose config --quiet
python3 -m py_compile examples/app.py
python3 -m json.tool grafana/dashboards/demo.json >/dev/null
python3 tests/app_integration.py
