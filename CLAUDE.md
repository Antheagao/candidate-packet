# Project: GreenGrowth Crescent Harbor Direct Filer

Tech stack: Python 3.12, JSON Schema, HMAC-SHA256, Docker for mock endpoint

Goal: Build production-shaped end-to-end manifest filer that passes all 8 scenarios.

Key files:
- spec/manifest-filing-specification-v3.md (read first — authoritative)
- schema/manifest.schema.json
- rules/rules.md (prose is authoritative) + rules/rules.json
- scenarios/*.json (compute eta from _etaOffsetHours)
- mock-customs/ (run with docker compose up)

Filer ID: CHC100001
HMAC secret: case-study-shared-secret-do-not-use-in-production-zX4qP9rL

Workflow rules:
- Always read the full spec before implementing
- Resolve ambiguities in ARCHITECTURE.md with clear justification
- Rules engine must be data-driven where possible
- Produce results.json in the exact allowed formats
- Never hardcode scenario outcomes

Always plan first, then implement. Run tests and the full pipeline after changes.