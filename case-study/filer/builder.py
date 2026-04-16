"""
ManifestBuilder — converts a raw scenario dict into a fully-formed manifest
dict ready for schema validation and rules checking.

Responsibilities:
  - Strip input-metadata fields (_scenarioId, _etaOffsetHours)
  - Compute arrival.eta from _etaOffsetHours and the given submission time
  - Uppercase vessel.name (R-005: spec §4.1 charges the filer with this)
  - Inject the filer block, manifestId, and filerSignature
  - Pass declaredValueTotal through unchanged (R-016 in the rules engine
    validates it — we must not silently correct it)
"""

from __future__ import annotations

import copy
import re
import uuid
from datetime import datetime, timezone
from typing import Any

from filer import config


def _generate_manifest_id() -> str:
    """UUIDv4 hyphens-removed uppercased; always 32 chars, satisfies §3.4."""
    return uuid.uuid4().hex.upper()


def _format_eta(dt: datetime) -> str:
    """Format a datetime as ISO 8601 UTC with second precision, ending in Z."""
    utc = dt.astimezone(timezone.utc)
    return utc.strftime("%Y-%m-%dT%H:%M:%SZ")


def build(scenario: dict[str, Any], now: datetime) -> dict[str, Any]:
    """
    Build a manifest dict from *scenario* using *now* as the submission clock.

    Args:
        scenario: Raw JSON loaded from a scenarios/*.json file.
        now:      The UTC moment at which transmission is being attempted.
                  Callers must pass an aware datetime.

    Returns:
        A dict structured per §3.2, ready for schema + rules validation.
    """
    scenario = copy.deepcopy(scenario)

    eta_offset_hours: float = scenario.pop("_etaOffsetHours")
    scenario.pop("_scenarioId", None)

    # Compute ETA: now + offset
    from datetime import timedelta
    eta_dt = now + timedelta(hours=eta_offset_hours)
    eta_str = _format_eta(eta_dt)

    # Uppercase vessel name per spec §4.1 (see ARCHITECTURE.md R-005 decision)
    vessel = scenario["vessel"]
    vessel["name"] = vessel["name"].upper()

    # Inject arrival.eta (not present in scenario files — only offset is)
    scenario["arrival"]["eta"] = eta_str

    # Build the manifest
    manifest: dict[str, Any] = {
        "manifestId": _generate_manifest_id(),
        "filer": {
            "filerId": config.FILER_ID,
            "legalName": config.LEGAL_NAME,
            "contactEmail": config.CONTACT_EMAIL,
        },
        "vessel": scenario["vessel"],
        "arrival": scenario["arrival"],
        "containers": scenario["containers"],
        "crew": scenario["crew"],
        "declaredValueTotal": scenario["declaredValueTotal"],
        "filerSignature": {
            "signerName": config.SIGNER_NAME,
            "signerTitle": config.SIGNER_TITLE,
            "signedAtUtc": _format_eta(now),
        },
    }

    # Carry through amendmentSequence if present in the scenario
    if "amendmentSequence" in scenario:
        manifest["amendmentSequence"] = scenario["amendmentSequence"]

    return manifest
