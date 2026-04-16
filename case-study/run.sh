#!/usr/bin/env bash
# Run all 8 scenarios end-to-end and produce results.json.
# Usage: ./run.sh [--scenario <scenarioId>]
#
# Prerequisites:
#   - Docker is running
#   - Python 3.12+ is on PATH
#   - pip install -r requirements.txt has been run (or will be done below)
#
# The mock Authority is started automatically if not already up.

set -euo pipefail
cd "$(dirname "$0")"

# ── 1. Install dependencies (idempotent) ────────────────────────────────────
pip install -q -r requirements.txt

# ── 2. Ensure mock Authority is running ─────────────────────────────────────
if ! curl -sf http://localhost:8080/v3/manifests > /dev/null 2>&1; then
  echo "[run.sh] Starting mock Customs Authority..."
  docker compose -f mock-customs/docker-compose.yml up -d
  # Wait up to 10 s for the server to accept connections
  for i in $(seq 1 10); do
    if curl -sf http://localhost:8080/v3/manifests > /dev/null 2>&1; then
      break
    fi
    sleep 1
  done
fi

# ── 3. Run the filer ─────────────────────────────────────────────────────────
if [[ "${1:-}" == "--scenario" && -n "${2:-}" ]]; then
  # Single-scenario debug mode
  python - <<PYEOF
import json, sys
from pathlib import Path
from filer import pipeline

sid = "$2"
candidates = list(Path("scenarios").glob(f"*{sid}*.json"))
candidates = [f for f in candidates if not f.name.startswith("._")]
if not candidates:
    print(f"ERROR: no scenario file matching '{sid}'", file=sys.stderr)
    sys.exit(1)
with candidates[0].open() as fh:
    scenario = json.load(fh)
result = pipeline.run(scenario)
print(json.dumps(result, indent=2))
PYEOF
else
  # Full run
  python -m filer.main
fi
