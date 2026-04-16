# Threat Model — GreenGrowth Crescent Harbor Direct Filer

## Sensitive data inventory

| Asset | Where it lives | Classification |
|---|---|---|
| HMAC shared secret | `config.py` default (case-study only); production: env var / secrets manager | Secret — must never appear in logs, source control, or error messages |
| Manifest contents | In memory during pipeline run; written to `results.json` | Confidential — contains carrier cargo, crew PII (names, passport numbers, DOBs, nationalities) |
| Crew PII | Manifest `crew` array | Sensitive — names, passport numbers, dates of birth, nationalities |
| `results.json` | Written to disk in the case-study directory | Confidential — contains manifest IDs and receipt IDs that could be used to correlate filings |
| HMAC request headers | In-flight over HTTPS | Secret in transit |

---

## HMAC secret handling

**Current (case-study):** The secret is a hardcoded default in `filer/config.py`
and overridable via `HMAC_SECRET` environment variable. This is acceptable for
a controlled case-study environment with no real regulatory data.

**What a security reviewer would flag:**
1. The string `case-study-shared-secret-do-not-use-in-production-zX4qP9rL`
   is in source control — intentional for the case study, a critical finding
   in a production review.
2. There is no rotation mechanism; if the secret is compromised, there is no
   way to revoke it without re-enrolling with the Authority.

**Production posture:**
- Secret injected exclusively from a secrets manager (AWS Secrets Manager,
  HashiCorp Vault) at runtime; never stored in source, config files, or
  environment files committed to version control.
- Secret never logged. `client.py` logs request metadata but never the raw
  secret or signature input string.
- Secret rotation policy aligned with Direct Filer enrollment agreement (the
  Authority issues a new secret; the filer swaps via the secrets manager with
  no code change).

---

## Audit trail

The current implementation produces:
- **Console output** — scenario ID, outcome, rejection codes, warnings; suitable
  for piping to a log aggregator.
- **`results.json`** — manifest IDs, receipt IDs, and full error payloads; a
  point-in-time record of every filing attempt in the run.

What is missing for production compliance (§12.1 requires 7-year retention):
- A **durable store** (database or append-only log) of every transmitted
  manifest, its HMAC-signed request bytes, and the Authority's receipt and
  final acknowledgment. The current design writes only the outcome summary to
  `results.json`; the full manifest body is not persisted.
- **Request-level logging** that captures the `X-Crescent-Timestamp` and
  `receiptId` for every HTTP exchange, so the audit log can prove the filing
  window was honoured.
- **Log integrity** — append-only, write-once storage (e.g., S3 with object
  lock) so that post-hoc tampering of the audit record is detectable.

---

## What a security reviewer sees in the code

| Finding | File | Severity (production) | Notes |
|---|---|---|---|
| Secret in source | `config.py:9` | Critical | Intentional for case study; flagged here so reviewers see it |
| No TLS verification override | `client.py` | None | `requests` verifies TLS by default; no `verify=False` |
| No secret in logs | `client.py` | Pass | HMAC headers are sent but never printed |
| No command injection | `main.py`, `pipeline.py` | Pass | No subprocess calls; no shell interpolation |
| PII in `results.json` | `main.py` | Medium | Warnings may echo container IDs and names; crew PII is not echoed to `results.json` (only to console warnings in the current design) |
| Timing attack on HMAC | `client.py` | Low (mock only) | Mock server uses `hmac.compare_digest` (constant-time); our client does not need to, as we only compute, not verify |
| No rate limiting on polls | `client.py` | Low | Poll loop sleeps 2s between requests; no token bucket, but the authority guarantees terminal state within 30s |

---

## Trust boundary summary

```
[Carrier source data]
       │  (untrusted input — validated by schema + rules engine)
       ▼
[Filer process]  ── HMAC-signed HTTPS ──► [Mock Authority]
       │
       ▼
[results.json]  (written to local disk — treat as confidential)
```

Everything inside the filer process is trusted. The only external trust
boundary is the HTTPS connection to the Authority, which is authenticated in
both directions: our HMAC proves our identity to the Authority; TLS certificate
validation (via `requests` defaults) proves the Authority's identity to us.
