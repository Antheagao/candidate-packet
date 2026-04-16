# Architecture — GreenGrowth Crescent Harbor Direct Filer

## Overview

The filer is a Python 3.12 CLI that reads scenario fixtures, builds conformant
manifest documents, validates them locally, and transmits them to the Crescent
Harbor Customs Authority's HTTP endpoint.

```
scenarios/*.json
      │
      ▼
  ManifestBuilder        (filer/builder.py)
      │  strips metadata, computes ETA, injects filer block
      ▼
  SchemaValidator        (filer/schema_validator.py)
      │  Draft 2020-12 JSON Schema; short-circuits on failure
      ▼
  RulesEngine            (filer/rules_engine.py)
      │  25 business rules; data-driven dispatch via rules/rules.json
      ▼
  TransmissionClient     (filer/client.py)
      │  HMAC-SHA256 headers; POST then poll GET
      ▼
  results.json
```

---

## Ambiguity Resolutions

### R-005 — Vessel name normalisation

**Decision:** Silently uppercase lowercase vessel names before validation.

**Justification:** §4.1 states "vessel names containing lowercase letters in
the input *shall be uppercased by the filer* prior to submission." This is a
normative obligation on the filer, not a data-quality error in the source data.
Treating it as a rejection would contradict the spec's intent.

---

### R-014 — Hazmat gross weight proportion

**Decision:** Rule is not enforced (unenforced, not skipped by accident).

**Justification:** The spec says "the combined gross weight of HAZ containers …
may not exceed 25 percent of the vessel's `grossRegisterTons`." However,
`grossRegisterTons` (GRT) is a *volumetric* measure — 1 GRT = 100 cubic feet ≈
2.83 m³ — not a mass measure. Comparing `grossWeightKg` (kg) against a GRT
number without a substance-specific density or an explicit unit-conversion
factor produces a dimensionally undefined result.

No conversion factor appears anywhere in the spec or schema. Without one, any
threshold comparison would be arbitrary and could produce false rejections on
valid manifests. We therefore do not enforce this rule, surface R-015 warnings
for hazmat presence (§6.1), and document the gap here for Authority review. If
the Authority specifies a normalisation factor (e.g., "treat 1 GRT as 1 metric
ton for this check"), enforcement can be added to `_check_hazmat_weight_proportion`
without changing any caller.

---

### R-023 — Filing clock definition

**Decision:** The filing clock is the UTC instant at which the client *begins*
the HTTPS POST (`time.time()` captured immediately before the POST call in
`client.py`).

**Justification:** This is the only clock fully within the filer's control and
auditable without server cooperation. Server receive time introduces unknowable
network latency. Receipt time is too late in the handshake to be useful. Using
client-send time also matches how the 90-day duplicate window would be
reasoned about in practice (the spec says "submitted").

---

### R-024 / R-025 — Amendment invariants against a database

**Decision:** Amendment sequence validation is structural only: R-025 checks
that `amendmentSequence >= 1`; R-024 does no cross-manifest comparison.

**Justification:** The rules.md note explicitly says "your filer is not
expected to enforce uniqueness of manifestId against a database for the case
study." Without a persistent store of prior accepted manifests, any attempt
to verify that `vessel.imoNumber` and `arrival.eta` are unchanged from the
original would require a database query against the Authority's records, which
is not part of the Direct Filer protocol (§12.2 says retrieval requires the
support desk, not an automated API). In production, the filer's own database of
transmitted manifests would back this check.

---

## Checker dispatch

The rules engine loads `rules/rules.json` at startup and derives a registry key
from each rule's `check` block:

| check.type | key form          |
|------------|-------------------|
| `custom`   | `{check.name}`    |
| `regex`    | `regex:{pattern}` |
| `minValue` | `minValue:{value}`|
| `maxValue` | `maxValue:{value}`|
| `minItems` | `minItems:{value}`|
| `notEquals`| `notEquals:{value}`|

Each key maps to a Python callable. The runner iterates all 25 rules in the
order they appear in `rules.json`, dispatches to the checker, and accumulates
`Violation` objects. `severity=reject` → blocks transmission;
`severity=warning` → surfaced in results but does not block.

---

## Decimal arithmetic for R-016

R-016 requires "standard half-away-from-zero rounding" (§7.1). Python's
built-in `round()` uses banker's rounding (half-to-even), which would give
incorrect results for values like 0.005. We use `decimal.Decimal` with
`ROUND_HALF_UP` throughout the value-sum check to match the spec exactly.

---

## HMAC signature (§10.3)

Canonical string:

```
CHCAv3\n
{HTTP_METHOD}\n
{path}\n
{unix_timestamp_as_integer_string}\n
{lowercase_hex_sha256_of_request_body}
```

For GET polling requests the body is empty (`b""`), so the SHA-256 digest is
the well-known empty-string hash. A fresh timestamp is captured for each
request (POST and each GET poll) to stay within the Authority's ±300-second
tolerance window.

---

## Known limitations (case-study scope)

- No retry logic on transient network errors (out of scope for case study).
- Amendment database not implemented (documented above).
- `contactEmail` validation uses a practical regex approximation of RFC 5322
  addr-spec rather than a full parser; covers all well-formed addresses that
  would appear in real carrier data.
- Scenarios are processed sequentially (not concurrently) for simplicity.

---

## What I would do differently with more time

**Tests.** The pipeline has no automated tests. I'd write pytest fixtures that
cover each rule in isolation (happy path + at least one violating case), plus
an integration test that spins the mock server and asserts outcomes for all 8
scenarios. Right now correctness is verified by running the full pipeline and
reading the output — fine for a case study, not for production.

**Secret management.** `HMAC_SECRET` defaults to a hardcoded string in
`config.py`. In production this would be injected exclusively via a secrets
manager (AWS Secrets Manager, HashiCorp Vault, etc.) and never present in
source control, environment files, or logs. The current design makes it easy
to swap in; it's the wiring that's missing.

**Retry and idempotency.** `client.py` has no exponential back-off on network
errors, no deduplication guard for double-submits (beyond what the Authority
enforces), and no circuit breaker. For a production filer that runs unattended
overnight, losing a submission silently is a compliance risk.

**Structured logging.** `print()` calls would be replaced with a structured
logger (JSON lines to stdout) so that a log aggregator can query by scenarioId,
manifestId, or rejection code without regex.

---

## Scaling to five document types, three regulators

The current design couples the pipeline stages loosely enough that this is an
extension, not a rewrite. The key moves:

**1. Schema and rules are already data, not code.**
`schema_validator.py` loads a schema from a file path. `rules_engine.py` loads
rule metadata from JSON. Adding a second document type means pointing each
stage at a different schema file and rules file — the runner is unchanged.
I would introduce a `DocumentType` registry that maps a type identifier to its
`(schema_path, rules_path, builder_class)` triple and inject that at pipeline
construction time.

**2. The transmission client is authority-agnostic except for config.**
The HMAC construction and polling loop are parameterized entirely by constants
in `config.py`. A second regulator with a different signing scheme or endpoint
pattern becomes a second config class implementing the same interface. The
pipeline doesn't care.

**3. The builder is the variance point.**
Different document types have different field mappings, normalization rules
(e.g., R-005's uppercasing), and injected metadata (filer block shape varies
by authority). I'd make `builder.py` a base class with a `build()` template
method, with subclasses overriding only the type-specific parts.

**4. Observability comes before scale.**
Before adding a second document type I'd instrument every pipeline stage with
OpenTelemetry spans so I can see where time is spent and where rejections
cluster. Regulatory systems fail in surprising ways; you want traces, not
guesswork.

**5. Amendment state needs a database.**
At scale, R-024/R-025 amendment validation requires a durable store (Postgres
is the obvious choice) of every accepted manifest keyed by `(filerId,
manifestId)`. The pipeline would look up the original before validating an
amendment. This is the only structurally new component a scaled system would
need beyond what's here.
