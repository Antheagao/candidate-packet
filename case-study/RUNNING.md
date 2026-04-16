# RUNNING.md — Crescent Harbor Direct Filer

## Get the code

```
git clone https://github.com/Antheagao/candidate-packet.git
cd candidate-packet/case-study
```

> **All commands in this document must be run from inside `case-study/`.** The `cd` above gets you there — do not skip it.

---

## Prerequisites

| Tool | Version | Download |
|---|---|---|
| Docker Desktop | any recent | https://www.docker.com/products/docker-desktop |
| Python | 3.12 or newer | https://www.python.org/downloads/ |

---

## Quick start

Run these three commands:

```
docker compose -f mock-customs/docker-compose.yml up -d
pip install -r requirements.txt
python -m filer.main
```

Results are written to `results.json`. That's it.

---

## Step by step

### 1. Start the mock Customs Authority

```
docker compose -f mock-customs/docker-compose.yml up -d
```

**Verify it's up** — pick any option below. You should see `{"error": "not found"}`, which means the server is running.

| Platform | Command |
|---|---|
| Mac / Linux | `curl http://localhost:8080/v3/manifests` |
| Windows (PowerShell) | `Invoke-WebRequest http://localhost:8080/v3/manifests` |
| Windows (Command Prompt) | `curl http://localhost:8080/v3/manifests` |
| Any (browser) | Open http://localhost:8080/v3/manifests |

---

### 2. Install Python dependencies

```
pip install -r requirements.txt
```

---

### 3. Run all 8 scenarios

```
python -m filer.main
```

Processes every scenario, prints a live summary, and writes `results.json` to `case-study/`.

Expected summary at the end:

```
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

### 4. Debug a single scenario

```
python -m filer.main --scenario 01-aurora-borealis
```

Replace `01-aurora-borealis` with any scenario name from `scenarios/`.  
Output is printed to the terminal as JSON; `results.json` is not overwritten.

---

### Stop the mock server

```
docker compose -f mock-customs/docker-compose.yml down
```
