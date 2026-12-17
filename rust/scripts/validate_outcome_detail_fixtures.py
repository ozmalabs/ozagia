#!/usr/bin/env python3
"""Validate shared Rust outcome detail fixtures against Python's projector."""

import json
from pathlib import Path

from ozagia.core.outcomes.view import _build_view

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
print(f"validated {len(fixture['cases'])} shared outcome detail fixtures")
