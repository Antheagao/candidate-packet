# RUNNING.md — Crescent Harbor Direct Filer

## Prerequisites

- **Docker Desktop** running (needed for the mock Customs Authority)
- **Python 3.12+** on your PATH
- Internet access for the initial Docker image pull (python:3.12-slim)

---

## 1. Start the mock Authority endpoint

```bash
cd case-study
docker compose -f mock-customs/docker-compose.yml up -d
```

The server starts on **http://localhost:8080**. Verify with:

```bash
curl http://localhost:8080/v3/manifests
# Expected: {"error": "not found"}  (405 would also be fine — the server is up)
```

To view server logs:

```bash
docker compose -f mock-customs/docker-compose.yml logs -f
```

To stop the server when done:

```bash
docker compose -f mock-customs/docker-compose.yml down
```

---

## 2. Install Python dependencies

```bash
cd case-study
pip install -r requirements.txt
```

---

## 3. Run a single scenario (for debugging)

```bash
cd case-study
./run.sh --scenario 01-aurora-borealis
```

Or directly with Python:

```bash
cd case-study
python - <<'EOF'
import json
from filer import pipeline

with open("scenarios/01-aurora-borealis.json") as f:
    scenario = json.load(f)

result = pipeline.run(scenario)
print(json.dumps(result, indent=2))
EOF
```

The output is a JSON object with fields:
- `scenarioId` — the scenario identifier
- `outcome` — one of `accepted`, `rejected_by_schema`, `rejected_by_rules`, `rejected_by_authority`, `error`
- `manifestId`, `receiptId` — set when a manifest was built / transmitted
- `errors` — list of `{code, message}` dicts (empty on success)
- `warnings` — list of `{rule_id, code, message}` dicts (non-blocking)

---

## 4. Run all 8 scenarios and produce the report

```bash
cd case-study
./run.sh
```

Or equivalently:

```bash
cd case-study
python -m filer.main
```

This prints a live progress summary and writes **`results.json`** in the
`case-study/` directory. The file uses Format B from the spec:

```json
{
  "results": [
    { "scenario": "01-aurora-borealis", "outcome": "accepted", ... },
    ...
    { "scenario": "07-tempest",         "outcome": "rejected_by_rules", ... },
    { "scenario": "08-polaris",         "outcome": "rejected_by_schema", ... }
  ]
}
```

Expected output:

```
Loaded 8 scenario(s) from .../scenarios
  Processing 01-aurora-borealis ... accepted
  Processing 02-pacific-crest ... accepted
    WARN [R-015] Manifest contains HAZ container(s) ...
  Processing 03-star-of-helios ... accepted
  Processing 04-iron-brigade ... accepted
  Processing 05-silver-mariner ... accepted
  Processing 06-northern-lights ... accepted
    WARN [R-015] Manifest contains HAZ container(s) ...
  Processing 07-tempest ... rejected_by_rules
    ERR  [V-301] declaredValueTotal 7913.89 does not match ...
  Processing 08-polaris ... rejected_by_schema
    ERR  [M-102] /vessel/vesselType: 'PASSENGER' is not one of ...

Results written to .../results.json

--- Summary ---
  01-aurora-borealis             accepted
  02-pacific-crest               accepted
  03-star-of-helios              accepted
  04-iron-brigade                accepted
  05-silver-mariner              accepted
  06-northern-lights             accepted
  07-tempest                     rejected_by_rules
  08-polaris                     rejected_by_schema
```

---

## Environment variables (optional overrides)

| Variable | Default | Purpose |
|---|---|---|
| `CUSTOMS_BASE_URL` | `http://localhost:8080` | Mock Authority base URL |
| `FILER_ID` | `CHC100001` | Direct Filer identifier |
| `HMAC_SECRET` | *(case-study secret)* | HMAC-SHA256 signing key |
| `SIGNER_NAME` | `Automated Filing System` | filerSignature.signerName |
| `SIGNER_TITLE` | `Direct Filer Agent` | filerSignature.signerTitle |
