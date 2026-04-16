"""
Entry point for the Crescent Harbor Direct Filer.

Usage:
    # Run all 8 scenarios and write results.json
    python -m filer.main

    # Debug a single scenario (prints JSON to stdout, no results.json written)
    python -m filer.main --scenario 01-aurora-borealis

The mock Authority must be running first:
    docker compose -f mock-customs/docker-compose.yml up -d
"""

from __future__ import annotations

import argparse
import json
import pathlib
import sys

from filer import pipeline

_SCENARIOS_DIR = pathlib.Path(__file__).parent.parent / "scenarios"
_OUTPUT_PATH = pathlib.Path(__file__).parent.parent / "results.json"

_VALID_OUTCOMES = {
    "accepted",
    "rejected_by_schema",
    "rejected_by_rules",
    "rejected_by_authority",
    "error",
}


def _load_scenarios() -> list[dict]:
    # Exclude macOS resource-fork sidecar files (._*.json)
    files = sorted(f for f in _SCENARIOS_DIR.glob("*.json") if not f.name.startswith("._"))
    if not files:
        print(f"ERROR: No scenario files found in {_SCENARIOS_DIR}", file=sys.stderr)
        sys.exit(1)
    scenarios = []
    for f in files:
        with f.open() as fh:
            scenarios.append(json.load(fh))
    return scenarios


def _parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        prog="python -m filer.main",
        description="Crescent Harbor Direct Filer",
    )
    parser.add_argument(
        "--scenario",
        metavar="SCENARIO_ID",
        help="Run a single scenario by ID (e.g. 01-aurora-borealis). "
             "Prints JSON to stdout; does not write results.json.",
    )
    return parser.parse_args()


def _run_single(scenario_id: str) -> None:
    files = sorted(f for f in _SCENARIOS_DIR.glob("*.json") if not f.name.startswith("._"))
    matches = [f for f in files if scenario_id in f.stem]
    if not matches:
        print(f"ERROR: No scenario matching '{scenario_id}' in {_SCENARIOS_DIR}", file=sys.stderr)
        print(f"Available: {[f.stem for f in files]}", file=sys.stderr)
        sys.exit(1)
    with matches[0].open() as fh:
        scenario = json.load(fh)
    result = pipeline.run(scenario)
    print(json.dumps(result, indent=2, ensure_ascii=False))


def main() -> None:
    args = _parse_args()

    if args.scenario:
        _run_single(args.scenario)
        return

    scenarios = _load_scenarios()
    print(f"Loaded {len(scenarios)} scenario(s) from {_SCENARIOS_DIR}")

    result_entries = []
    for scenario in scenarios:
        sid = scenario.get("_scenarioId", "?")
        print(f"  Processing {sid} ...", end=" ", flush=True)
        result = pipeline.run(scenario)
        outcome = result["outcome"]
        assert outcome in _VALID_OUTCOMES, f"Unknown outcome: {outcome}"
        print(outcome)
        if result["warnings"]:
            for w in result["warnings"]:
                print(f"    WARN [{w['code']}] {w['message']}")
        if result["errors"]:
            for e in result["errors"]:
                print(f"    ERR  [{e['code']}] {e['message']}")
        # Build a Format-B entry (README §Required deliverables #4).
        # "scenario" key matches the input filename (without .json suffix).
        # Extra fields are permitted and aid human review.
        entry: dict = {
            "scenario": result["scenarioId"],
            "outcome": outcome,
        }
        if result.get("manifestId"):
            entry["manifestId"] = result["manifestId"]
        if result.get("receiptId"):
            entry["receiptId"] = result["receiptId"]
        if result.get("errors"):
            entry["errors"] = result["errors"]
        if result.get("warnings"):
            entry["warnings"] = result["warnings"]
        result_entries.append(entry)

    # results.json — Format B as required by the grading script
    output = {"results": result_entries}
    with _OUTPUT_PATH.open("w", encoding="utf-8") as f:
        json.dump(output, f, indent=2, ensure_ascii=False)
    print(f"\nResults written to {_OUTPUT_PATH}")

    # Summary
    print("\n--- Summary ---")
    for e in result_entries:
        print(f"  {e['scenario']:<30} {e['outcome']}")


if __name__ == "__main__":
    main()
