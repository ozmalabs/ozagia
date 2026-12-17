#!/usr/bin/env python3
"""Validate Rust outcomes list assembly against the Python list_view oracle."""

from __future__ import annotations

import importlib
import json
import sys
from pathlib import Path

view = importlib.import_module("ozagia.core.outcomes.view")
FIXTURE = (
    Path(__file__).parents[1]
    / "crates/ozagia-report/fixtures/outcome-list-view/cases.json"
)


def oracle(case: dict) -> dict:
    class FakeStore:
        def list_active(self, limit):
            assert limit == 500
            return case["active_page"]

        def follow(self, after_seq, *, limit):
            assert limit == 1000
            for page in case["follow_pages"]:
                if page["request_after"] == after_seq:
                    return page
            raise AssertionError(f"fixture has no follow page after {after_seq}")

    old_view = view.view
    try:
        view.view = lambda intent_id, _store, events_limit=1: case["details"][intent_id]
        return view.list_view(FakeStore(), limit=case["limit"])
    finally:
        view.view = old_view


fixture = json.loads(FIXTURE.read_text(encoding="utf-8"))
if "--write-expected" in sys.argv:
    for case in fixture["cases"]:
        case["expected"] = oracle(case)
    FIXTURE.write_text(json.dumps(fixture, indent=2) + "\n", encoding="utf-8")
else:
    for case in fixture["cases"]:
        if oracle(case) != case["expected"]:
            raise SystemExit(f"{case['name']}: Python list_view projection differs")
print(f"validated {len(fixture['cases'])} outcomes list-view fixtures")
