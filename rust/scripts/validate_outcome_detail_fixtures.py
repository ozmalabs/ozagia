#!/usr/bin/env python3
"""Validate shared Rust outcome detail fixtures against Python's projector."""

import json
from pathlib import Path

from ozagia.core.outcomes.view import _build_view
from outcome_detail_inspect_fixtures import HISTORY_FIXTURE_PATH, materialized_cases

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
materialized = materialized_cases()
actual_inspections = {case["name"]: case["page"] for case in materialized}
if stored_inspections != actual_inspections:
    raise SystemExit("materialized detail fixtures differ from OutcomeStore.inspect")
history_fixture = json.loads(HISTORY_FIXTURE_PATH.read_text(encoding="utf-8"))
if history_fixture.get("schema") != "ozagia.outcomes.history-fixtures.v1":
    raise SystemExit("unsupported outcome history fixture schema")
stored_history = {
    case["name"]: {key: case[key] for key in ("intent_id", "journal_bytes", "expected")}
    for case in history_fixture["cases"]
}
actual_history = {
    case["name"]: {
        "intent_id": case["page"]["intent"]["intent_id"],
        "journal_bytes": case["journal_bytes"],
        "expected": case["history_expected"],
    }
    for case in materialized
}
if stored_history != actual_history:
    raise SystemExit("history fixtures differ from fresh OutcomeStore inspections")
print(f"validated {len(fixture['cases'])} shared outcome detail fixtures")
