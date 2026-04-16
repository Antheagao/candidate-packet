"""
End-to-end pipeline for a single scenario.

Stages:
  1. Build manifest from scenario dict
  2. Validate against JSON Schema  →  rejected_by_schema
  3. Run business rules engine     →  rejected_by_rules
  4. Transmit to authority         →  accepted | rejected_by_authority | error
"""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from filer import builder, client, rules_engine, schema_validator


def run(scenario: dict[str, Any]) -> dict[str, Any]:
    """
    Process one scenario through the full pipeline.

    Returns a result dict with keys:
        scenarioId   : str
        outcome      : 'accepted'|'rejected_by_schema'|'rejected_by_rules'|
                       'rejected_by_authority'|'error'
        manifestId   : str | None
        receiptId    : str | None
        errors       : list[{code, message}]
        warnings     : list[{rule_id, code, message}]
    """
    scenario_id = scenario.get("_scenarioId", "unknown")

    # --- Stage 1: Build ---
    now = datetime.now(tz=timezone.utc)
    try:
        manifest = builder.build(scenario, now)
    except Exception as exc:
        return _result(scenario_id, "error", errors=[{"code": "BUILD_ERROR", "message": str(exc)}])

    manifest_id = manifest.get("manifestId")

    # --- Stage 2: Schema validation ---
    schema_errors = schema_validator.validate(manifest)
    if schema_errors:
        return _result(
            scenario_id,
            "rejected_by_schema",
            manifest_id=manifest_id,
            errors=schema_errors,
        )

    # --- Stage 3: Business rules ---
    rules_result = rules_engine.run(manifest, transmission_time=now)
    warnings = [
        {"rule_id": w.rule_id, "code": w.code, "message": w.message}
        for w in rules_result.warnings
    ]

    if rules_result.is_blocked:
        violations = [
            {"code": v.code, "message": v.message}
            for v in rules_result.violations
        ]
        return _result(
            scenario_id,
            "rejected_by_rules",
            manifest_id=manifest_id,
            errors=violations,
            warnings=warnings,
        )

    # --- Stage 4: Transmit ---
    try:
        tx = client.submit(manifest)
    except Exception as exc:
        return _result(
            scenario_id,
            "error",
            manifest_id=manifest_id,
            warnings=warnings,
            errors=[{"code": "TRANSMIT_ERROR", "message": str(exc)}],
        )

    return _result(
        scenario_id,
        tx["outcome"],
        manifest_id=manifest_id,
        receipt_id=tx.get("receipt_id"),
        errors=tx.get("errors", []),
        warnings=warnings,
    )


def _result(
    scenario_id: str,
    outcome: str,
    manifest_id: str | None = None,
    receipt_id: str | None = None,
    errors: list | None = None,
    warnings: list | None = None,
) -> dict[str, Any]:
    return {
        "scenarioId": scenario_id,
        "outcome": outcome,
        "manifestId": manifest_id,
        "receiptId": receipt_id,
        "errors": errors or [],
        "warnings": warnings or [],
    }
