#!/usr/bin/env python3
"""Validate compact Rust outcome list rows against the Python view oracle."""

from __future__ import annotations

import json
import sys
from pathlib import Path

from ozagia.core.outcomes.view import _list_row

FIXTURE = (
    Path(__file__).parents[1]
    / "crates/ozagia-report/fixtures/outcome-list/cases.json"
)
fixture = json.loads(FIXTURE.read_text(encoding="utf-8"))
if "--write-expected" in sys.argv:
    for case in fixture["cases"]:
        case["expected"] = _list_row(case["detail"], case.get("fallback_event"))
    FIXTURE.write_text(json.dumps(fixture, indent=2) + "\n", encoding="utf-8")
else:
    for case in fixture["cases"]:
        actual = _list_row(case["detail"], case.get("fallback_event"))
        if actual != case["expected"]:
            raise SystemExit(f"{case['name']}: Python list-row projection differs")
print(f"validated {len(fixture['cases'])} outcome list fixtures")
