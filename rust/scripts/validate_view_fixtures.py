#!/usr/bin/env python3
"""Validate graph view fixtures against the Python runtime oracle."""
import json
from pathlib import Path

from ozagia.core.view import ViewError, build_view

fixture_path = Path(__file__).parents[1] / "crates/ozagia-report/fixtures/view/cases.json"
fixture = json.loads(fixture_path.read_text(encoding="utf-8"))
for case in fixture["cases"]:
    graph = case["graph"]
    before = json.dumps(graph, sort_keys=True)
    try:
        actual = build_view(graph, case["aperture"], **case["options"])
    except ViewError as error:
        if str(error) != case.get("error"):
            raise SystemExit(f"{case['name']}: error mismatch: {error}")
    else:
        if "error" in case or actual != case["expected"]:
            raise SystemExit(f"{case['name']}: expected projection differs from Python oracle")
    if json.dumps(graph, sort_keys=True) != before:
        raise SystemExit(f"{case['name']}: graph input was mutated")
print(f"validated {len(fixture['cases'])} graph view fixtures")
