#!/usr/bin/env python3
"""Validate timeline date fixtures against the Python runtime oracle."""
import json
from pathlib import Path

from ozagia.core.view import node_dates

fixture_path = Path(__file__).parents[1] / "crates/ozagia-report/fixtures/node-dates/cases.json"
fixture = json.loads(fixture_path.read_text(encoding="utf-8"))
for case in fixture["cases"]:
    before = json.dumps(case["nodes"], sort_keys=True)
    actual = node_dates(case["nodes"])
    if actual != case["expected"]:
        raise SystemExit(f"{case['name']}: timeline dates differ from Python oracle")
    if json.dumps(case["nodes"], sort_keys=True) != before:
        raise SystemExit(f"{case['name']}: nodes were mutated")
print(f"validated {len(fixture['cases'])} timeline date fixtures")
