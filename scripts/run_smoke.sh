#!/usr/bin/env bash
# Deployment smoke test: selftest + one real multimodal HTTP request + protocol requests.
set -euo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"; cd "$ROOT"
IMG="${1:-data/screenshots/game/uno_duo_g01.png}"
./scripts/start_server.sh start
venv/bin/python -m phase1 selftest
venv/bin/python -m phase1 smoke --image "$IMG" --out logs/smoke_result.json
