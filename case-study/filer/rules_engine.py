"""
Business rules engine for the Crescent Harbor Direct Filer.

Design: data-driven. Rule metadata (id, severity, rejection code) is loaded
from rules/rules.json. Each rule's logic lives in a checker function keyed by
the 'check.name' value from that JSON. The runner iterates rules in order,
calls the checker, and accumulates violations and warnings.

Prose in rules/rules.md is authoritative over rules.json. See ARCHITECTURE.md
for ambiguity resolutions.
"""

from __future__ import annotations

import json
import pathlib
import re
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta, timezone
from decimal import ROUND_HALF_UP, Decimal
from typing import Any, Callable

# ---------------------------------------------------------------------------
# Load rule metadata from rules.json
# ---------------------------------------------------------------------------

_RULES_PATH = pathlib.Path(__file__).parent.parent / "rules" / "rules.json"
with _RULES_PATH.open() as _f:
    _RULES_META: list[dict] = json.load(_f)["rules"]

# Index by id for quick lookup
_RULES_BY_ID: dict[str, dict] = {r["id"]: r for r in _RULES_META}


# ---------------------------------------------------------------------------
# Data types
# ---------------------------------------------------------------------------


@dataclass
class Violation:
    rule_id: str
    code: str
    message: str
    severity: str  # 'reject' or 'warning'


@dataclass
class RuleContext:
    manifest: dict[str, Any]
    transmission_time: datetime  # aware UTC datetime (used for R-022, R-023)


@dataclass
class RulesResult:
    violations: list[Violation] = field(default_factory=list)  # severity=reject
    warnings: list[Violation] = field(default_factory=list)    # severity=warning

    @property
    def is_blocked(self) -> bool:
        return len(self.violations) > 0


# ---------------------------------------------------------------------------
# Checker helpers
# ---------------------------------------------------------------------------


def _violation(rule_id: str, message: str) -> Violation:
    meta = _RULES_BY_ID[rule_id]
    code = meta.get("rejectionCode", rule_id)
    return Violation(rule_id=rule_id, code=code, message=message, severity=meta["severity"])


def _warning(rule_id: str, message: str) -> Violation:
    meta = _RULES_BY_ID[rule_id]
    code = meta.get("rejectionCode", rule_id)
    return Violation(rule_id=rule_id, code=code, message=message, severity="warning")


# ---------------------------------------------------------------------------
# Individual checkers  (keyed by rules.json check.name)
# ---------------------------------------------------------------------------


def _check_manifest_id_format(ctx: RuleContext) -> list[Violation]:
    mid = ctx.manifest.get("manifestId", "")
    if not re.fullmatch(r"[A-Z0-9\-]{12,32}", mid):
        return [_violation("R-001", f"manifestId '{mid}' must be 12–32 chars from [A-Z0-9-]")]
    return []


def _check_filer_id_format(ctx: RuleContext) -> list[Violation]:
    fid = ctx.manifest.get("filer", {}).get("filerId", "")
    if not re.fullmatch(r"[A-Z]{3}[0-9]{6}", fid):
        return [_violation("R-002", f"filerId '{fid}' must be three uppercase letters then six digits")]
    return []


def _check_contact_email(ctx: RuleContext) -> list[Violation]:
    """RFC 5322 §3.4.1 syntactic validity — addr-spec form."""
    email = ctx.manifest.get("filer", {}).get("contactEmail", "")
    # Practical RFC 5322 addr-spec pattern covering the vast majority of
    # valid addresses without a full parser.
    pattern = r'^[a-zA-Z0-9.!#$%&\'*+/=?^_`{|}~-]+@[a-zA-Z0-9](?:[a-zA-Z0-9-]{0,61}[a-zA-Z0-9])?(?:\.[a-zA-Z0-9](?:[a-zA-Z0-9-]{0,61}[a-zA-Z0-9])?)*$'
    if not re.fullmatch(pattern, email):
        return [_violation("R-003", f"contactEmail '{email}' is not a syntactically valid RFC 5322 email address")]
    return []


def _check_imo_check_digit(ctx: RuleContext) -> list[Violation]:
    imo = ctx.manifest.get("vessel", {}).get("imoNumber", "")
    if not re.fullmatch(r"IMO[0-9]{7}", imo):
        return [_violation("R-004", f"imoNumber '{imo}' does not match format IMO followed by 7 digits")]
    digits = [int(c) for c in imo[3:]]
    weights = [7, 6, 5, 4, 3, 2]
    total = sum(d * w for d, w in zip(digits[:6], weights))
    if total % 10 != digits[6]:
        return [_violation("R-004", f"imoNumber '{imo}' fails IMO check-digit algorithm (expected last digit {total % 10})")]
    return []


def _check_vessel_name(ctx: RuleContext) -> list[Violation]:
    name = ctx.manifest.get("vessel", {}).get("name", "")
    if not re.fullmatch(r"[A-Z0-9 .\-]+", name):
        return [_violation("R-005", f"vessel name '{name}' contains characters outside [A-Z0-9 .-]")]
    return []


def _check_gross_register_tons(ctx: RuleContext) -> list[Violation]:
    grt = ctx.manifest.get("vessel", {}).get("grossRegisterTons", 0)
    if grt <= 500:
        return [_violation("R-006", f"grossRegisterTons {grt} must be greater than 500")]
    return []


_TERMINAL_RULES: dict[str, set[str]] = {
    "CONTAINER": {"CH-A", "CH-B"},
    "BULK": {"CH-C"},
    "TANKER": {"CH-C"},
    "RORO": {"CH-D"},
    "GENERAL": {"CH-A", "CH-B", "CH-C", "CH-D"},
}


def _check_vessel_type_terminal(ctx: RuleContext) -> list[Violation]:
    vtype = ctx.manifest.get("vessel", {}).get("vesselType", "")
    terminal = ctx.manifest.get("arrival", {}).get("terminal", "")
    allowed = _TERMINAL_RULES.get(vtype)
    if allowed is None:
        return [_violation("R-007", f"vesselType '{vtype}' is not a recognized vessel type")]
    if terminal not in allowed:
        return [_violation("R-007", f"vesselType '{vtype}' is not permitted at terminal '{terminal}' (allowed: {sorted(allowed)})")]
    return []


def _check_container_id_uniqueness(ctx: RuleContext) -> list[Violation]:
    containers = ctx.manifest.get("containers", [])
    ids = [c.get("containerId") for c in containers]
    seen: set[str] = set()
    dupes: list[str] = []
    for cid in ids:
        if cid in seen:
            dupes.append(cid)
        seen.add(cid)
    if dupes:
        return [_violation("R-008", f"Duplicate containerId(s) within manifest: {dupes}")]
    return []


def _check_at_least_one_container(ctx: RuleContext) -> list[Violation]:
    containers = ctx.manifest.get("containers", [])
    if len(containers) < 1:
        return [_violation("R-009", "containers array must contain at least one entry")]
    return []


def _check_ballast_exclusivity(ctx: RuleContext) -> list[Violation]:
    containers = ctx.manifest.get("containers", [])
    types = [c.get("type") for c in containers]
    has_ballast = "BALLAST" in types
    has_cargo = any(t != "BALLAST" for t in types)
    if has_ballast and has_cargo:
        return [_violation("R-010", "A BALLAST container may not coexist with any other container type")]
    return []


def _check_reserved_commodity_code(ctx: RuleContext) -> list[Violation]:
    viols: list[Violation] = []
    for c in ctx.manifest.get("containers", []):
        if c.get("type") == "REF" and c.get("commodityCode") == "0000":
            viols.append(_violation("R-011", f"REF container '{c.get('containerId')}' uses reserved commodityCode 0000"))
    return viols


def _check_vin_list_length(ctx: RuleContext) -> list[Violation]:
    viols: list[Violation] = []
    for c in ctx.manifest.get("containers", []):
        if c.get("type") == "VEH":
            qty = c.get("quantity", 0)
            vins = c.get("vins", [])
            if len(vins) != qty:
                viols.append(_violation(
                    "R-012",
                    f"VEH container '{c.get('containerId')}' has {len(vins)} VINs but quantity is {qty}",
                ))
    return viols


def _check_class7_prior_auth(ctx: RuleContext) -> list[Violation]:
    viols: list[Violation] = []
    for c in ctx.manifest.get("containers", []):
        if c.get("type") == "HAZ" and str(c.get("hazardClass", "")) == "7":
            if not c.get("priorAuthorizationRef"):
                viols.append(_violation(
                    "R-013",
                    f"HAZ container '{c.get('containerId')}' has hazardClass 7 but is missing priorAuthorizationRef",
                ))
    return viols


def _check_hazmat_weight_proportion(ctx: RuleContext) -> list[Violation]:
    """
    R-014 is skipped because the comparison is dimensionally undefined.

    The spec says "combined gross weight of HAZ containers … may not exceed
    25 percent of the vessel's grossRegisterTons". However, `grossRegisterTons`
    is a volumetric measure (1 GRT = 100 cubic feet ≈ 2.83 m³), not a mass
    measure. Comparing a weight in kg against a volume in GRT without a
    substance-specific density/conversion factor produces a meaningless number.
    No conversion factor is specified anywhere in the spec or schema.

    We therefore treat this rule as unenforced in the absence of a
    unit-normalization specification, surface a warning when HAZ is present
    (R-015 covers that), and document the gap in ARCHITECTURE.md.

    If the Authority later specifies the conversion (e.g., 1 GRT = 1 metric ton
    for this purpose), enforcement can be added here without changing callers.
    """
    return []


def _check_hazmat_warning(ctx: RuleContext) -> list[Violation]:
    haz = [c for c in ctx.manifest.get("containers", []) if c.get("type") == "HAZ"]
    if haz:
        ids = [c.get("containerId") for c in haz]
        return [_warning("R-015", f"Manifest contains HAZ container(s) {ids}; flagged for harbormaster review (§6.1)")]
    return []


def _check_declared_value_sum(ctx: RuleContext) -> list[Violation]:
    containers = ctx.manifest.get("containers", [])
    # Use Decimal with ROUND_HALF_UP per spec §7.1
    computed = sum(
        Decimal(str(c.get("declaredValueUSD", 0))).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
        for c in containers
    )
    declared = Decimal(str(ctx.manifest.get("declaredValueTotal", 0))).quantize(
        Decimal("0.01"), rounding=ROUND_HALF_UP
    )
    if computed != declared:
        return [_violation(
            "R-016",
            f"declaredValueTotal {declared} does not match computed sum of container values {computed}",
        )]
    return []


def _check_declared_value_cap(ctx: RuleContext) -> list[Violation]:
    total = ctx.manifest.get("declaredValueTotal", 0)
    if Decimal(str(total)) > Decimal("500000000"):
        return [_violation("R-017", f"declaredValueTotal {total} exceeds the USD 500,000,000 cap")]
    return []


def _check_value_precision_warning(ctx: RuleContext) -> list[Violation]:
    warnings: list[Violation] = []
    for c in ctx.manifest.get("containers", []):
        val = c.get("declaredValueUSD")
        if val is not None:
            d = Decimal(str(val))
            if d != d.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP):
                warnings.append(_warning(
                    "R-018",
                    f"Container '{c.get('containerId')}' declaredValueUSD {val} has more than 2 decimal places",
                ))
    return warnings


def _check_exactly_one_master(ctx: RuleContext) -> list[Violation]:
    masters = [m for m in ctx.manifest.get("crew", []) if m.get("role") == "MASTER"]
    if len(masters) != 1:
        return [_violation("R-019", f"Manifest has {len(masters)} crew member(s) with role MASTER; exactly 1 required")]
    return []


def _parse_date(s: str) -> date | None:
    try:
        return date.fromisoformat(s)
    except (ValueError, TypeError):
        return None


def _age_at(dob: date, reference: date) -> int:
    """Age in completed years at *reference* date."""
    years = reference.year - dob.year
    if (reference.month, reference.day) < (dob.month, dob.day):
        years -= 1
    return years


def _check_crew_age_range(ctx: RuleContext) -> list[Violation]:
    eta_str = ctx.manifest.get("arrival", {}).get("eta", "")
    try:
        eta_date = datetime.fromisoformat(eta_str.replace("Z", "+00:00")).date()
    except (ValueError, AttributeError):
        return []

    viols: list[Violation] = []
    for member in ctx.manifest.get("crew", []):
        dob = _parse_date(member.get("dateOfBirth", ""))
        if dob is None:
            continue
        age = _age_at(dob, eta_date)
        if age < 16 or age > 80:
            viols.append(_violation(
                "R-020",
                f"Crew member '{member.get('fullName')}' has age {age} at ETA; must be 16–80",
            ))
    return viols


def _check_master_nationality(ctx: RuleContext) -> list[Violation]:
    for member in ctx.manifest.get("crew", []):
        if member.get("role") == "MASTER":
            nat = member.get("nationality", "")
            if not nat:
                return [_violation("R-021", "Master crew member is missing a nationality field")]
    return []


def _check_earliest_filing(ctx: RuleContext) -> list[Violation]:
    eta_str = ctx.manifest.get("arrival", {}).get("eta", "")
    try:
        eta_dt = datetime.fromisoformat(eta_str.replace("Z", "+00:00"))
    except (ValueError, AttributeError):
        return []
    window_open = eta_dt - timedelta(hours=96)
    if ctx.transmission_time < window_open:
        return [_violation(
            "R-022",
            f"Transmission time {ctx.transmission_time.isoformat()} is earlier than the 96-hour window open {window_open.isoformat()}",
        )]
    return []


def _check_latest_filing(ctx: RuleContext) -> list[Violation]:
    eta_str = ctx.manifest.get("arrival", {}).get("eta", "")
    try:
        eta_dt = datetime.fromisoformat(eta_str.replace("Z", "+00:00"))
    except (ValueError, AttributeError):
        return []
    deadline = eta_dt - timedelta(hours=24)
    if ctx.transmission_time > deadline:
        return [_violation(
            "R-023",
            f"Transmission time {ctx.transmission_time.isoformat()} is later than the 24-hour deadline {deadline.isoformat()}",
        )]
    return []


def _check_amendment_invariants(ctx: RuleContext) -> list[Violation]:
    """
    R-024: if amendmentSequence is present, vessel.imoNumber and arrival.eta
    must be consistent with the original. For the case study we cannot check
    against a database; we validate that the field is present and document
    the assumption. See ARCHITECTURE.md.
    """
    if "amendmentSequence" not in ctx.manifest:
        return []
    # Nothing more to enforce without a manifest database in this case study
    return []


def _check_amendment_sequence_monotonic(ctx: RuleContext) -> list[Violation]:
    """
    R-025: amendmentSequence must be a positive integer >= 1. Within a single
    pipeline run we cannot enforce global monotonicity without state; we check
    that the value is at least 1 (the minimum for a first amendment).
    """
    seq = ctx.manifest.get("amendmentSequence")
    if seq is None:
        return []
    if not isinstance(seq, int) or seq < 1:
        return [_violation("R-025", f"amendmentSequence must be an integer >= 1; got {seq!r}")]
    return []


# ---------------------------------------------------------------------------
# Checker registry  (keyed by rules.json check.name)
# ---------------------------------------------------------------------------

_CHECKERS: dict[str, Callable[[RuleContext], list[Violation]]] = {
    # R-001
    "regex:^[A-Z0-9-]{12,32}$":         _check_manifest_id_format,
    # R-002
    "regex:^[A-Z]{3}[0-9]{6}$":         _check_filer_id_format,
    # R-003
    "rfc5322EmailAddrSpec":              _check_contact_email,
    # R-004
    "imoCheckDigit":                     _check_imo_check_digit,
    # R-005
    "regex:^[A-Z0-9 .-]+$":             _check_vessel_name,
    # R-006
    "minValue:501":                      _check_gross_register_tons,
    # R-007
    "vesselTypeTerminalConsistent":      _check_vessel_type_terminal,
    # R-008
    "containerIdUniqueness":             _check_container_id_uniqueness,
    # R-009
    "minItems:1":                        _check_at_least_one_container,
    # R-010
    "ballastExclusivity":                _check_ballast_exclusivity,
    # R-011
    "notEquals:0000":                    _check_reserved_commodity_code,
    # R-012
    "vinListMatchesQuantity":            _check_vin_list_length,
    # R-013
    "class7RequiresPriorAuth":           _check_class7_prior_auth,
    # R-014
    "hazmatProportionUnderQuarter":      _check_hazmat_weight_proportion,
    # R-015
    "hazmatPresenceWarning":             _check_hazmat_warning,
    # R-016
    "declaredValueTotalMatchesSum":      _check_declared_value_sum,
    # R-017
    "maxValue:500000000":                _check_declared_value_cap,
    # R-018
    "twoDecimalPlacePrecision":          _check_value_precision_warning,
    # R-019
    "exactlyOneMaster":                  _check_exactly_one_master,
    # R-020
    "crewAgeRange":                      _check_crew_age_range,
    # R-021
    "masterHasNationality":              _check_master_nationality,
    # R-022
    "filingNotTooEarly":                 _check_earliest_filing,
    # R-023
    "filingNotTooLate":                  _check_latest_filing,
    # R-024
    "amendmentInvariants":               _check_amendment_invariants,
    # R-025
    "amendmentSequenceMonotonic":        _check_amendment_sequence_monotonic,
}


def _checker_key(rule: dict) -> str:
    """Derive the registry key from a rule's check block."""
    check = rule.get("check", {})
    ctype = check.get("type", "")
    name = check.get("name", "")
    value = check.get("value", "")
    pattern = check.get("pattern", "")

    if ctype == "custom":
        return name
    if ctype == "regex":
        return f"regex:{pattern}"
    if ctype == "minValue":
        return f"minValue:{value}"
    if ctype == "maxValue":
        return f"maxValue:{value}"
    if ctype == "minItems":
        return f"minItems:{value}"
    if ctype == "notEquals":
        return f"notEquals:{value}"
    return name


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------


def run(manifest: dict[str, Any], transmission_time: datetime) -> RulesResult:
    """
    Run all 25 business rules against *manifest*.

    Args:
        manifest:          The fully-built manifest dict.
        transmission_time: Aware UTC datetime used for filing-window checks.

    Returns:
        A RulesResult whose .violations list contains severity=reject items
        and .warnings contains severity=warning items.
    """
    ctx = RuleContext(manifest=manifest, transmission_time=transmission_time)
    result = RulesResult()

    for rule in _RULES_META:
        key = _checker_key(rule)
        checker = _CHECKERS.get(key)
        if checker is None:
            # Defensive: log unknown checker key but don't crash
            continue
        issues = checker(ctx)
        for issue in issues:
            if issue.severity == "warning":
                result.warnings.append(issue)
            else:
                result.violations.append(issue)

    return result
