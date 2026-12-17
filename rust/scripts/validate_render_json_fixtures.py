#!/usr/bin/env python3
"""Validate deterministic report JSON fixtures against the Python oracle."""
import json
from pathlib import Path

from ozagia.core.view import render_json

fixture_path = Path(__file__).parents[1] / "crates/ozagia-report/fixtures/render-json/cases.json"
fixture = json.loads(fixture_path.read_text(encoding="utf-8"))
for case in fixture["cases"]:
    if "view_json" in case:
        try:
            render_json(json.loads(case["view_json"]))
        except ValueError as error:
            if str(error) != case["error"]:
                raise SystemExit(f"{case['name']}: error differs from Python oracle")
        else:
            raise SystemExit(f"{case['name']}: expected refusal for non-finite float")
        continue
    before = json.dumps(case["view"], sort_keys=True)
    if render_json(case["view"]) != case["expected"]:
        raise SystemExit(f"{case['name']}: rendering differs from Python oracle")
    if json.dumps(case["view"], sort_keys=True) != before:
        raise SystemExit(f"{case['name']}: view input was mutated")
print(f"validated {len(fixture['cases'])} deterministic JSON fixtures")
