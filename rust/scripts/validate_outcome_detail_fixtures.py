#!/usr/bin/env python3
"""Validate shared Rust outcome detail fixtures against Python's projector."""

import json
from pathlib import Path

from ozagia.core.outcomes.view import _build_view
from outcome_detail_inspect_fixtures import materialized_cases

fixture_path = (
    Path(__file__).parents[1]
    / "crates/ozagia-report/fixtures/outcome-detail/cases.json"
)
fixture = json.loads(fixture_path.read_text(encoding="utf-8"))
if fixture.get("schema") != "ozagia.outcomes.detail-fixtures.v1":
    raise SystemExit("unsupported outcome detail fixture schema")
for case in fixture["cases"]:
    actual = _build_view(case["page"])
    if actual != case["expected"]:
        raise SystemExit(f"{case['name']}: Python outcome detail differs")
stored_inspections = {
    case["name"]: case["page"] for case in fixture["cases"]
    if case["name"].startswith("materialized_")
}
actual_inspections = {
    case["name"]: case["page"] for case in materialized_cases()
}
if stored_inspections != actual_inspections:
    raise SystemExit("materialized detail fixtures differ from OutcomeStore.inspect")
print(f"validated {len(fixture['cases'])} shared outcome detail fixtures")
