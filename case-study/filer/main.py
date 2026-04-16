"""
Entry point for the Crescent Harbor Direct Filer.

Loads all scenario files from scenarios/, runs each through the pipeline,
and writes results.json in the case-study root directory.

Usage:
    cd case-study
    python -m filer.main

The mock Authority must be running before transmission scenarios are processed:
    docker compose -f mock-customs/docker-compose.yml up -d
"""

from __future__ import annotations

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


def main() -> None:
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
