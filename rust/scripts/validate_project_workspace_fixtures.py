#!/usr/bin/env python3
"""Compare Rust project snapshot fixtures with the Python workspace oracle."""

from __future__ import annotations

import json
import sys
from datetime import datetime as RealDateTime, timezone
from pathlib import Path
from types import SimpleNamespace

from ozagia.core.outcomes import project_workspace as workspace


FIXTURE = (
    Path(__file__).parents[1]
    / "crates/ozagia-report/fixtures/project-workspace/cases.json"
)


def namespace(row: dict) -> SimpleNamespace:
    return SimpleNamespace(**row)


def oracle(case: dict) -> dict:
    data = case["input"]
    state_data = data["materialized"]

    class FakeStore:
        def __init__(self, root, *, state_dir=None):
            self.journal = Path(root) / ".ozagia/outcomes/journal.jsonl"
            self.cursor_calls = 0
            self.state = SimpleNamespace(
                cursor=state_data["cursor"],
                intents={row["intent_id"]: namespace(row)
                         for row in state_data["intents"]},
                work={row["work_id"]: namespace(row)
                      for row in state_data["work"]},
                attempts={row["attempt_id"]: namespace(row)
                          for row in state_data["attempts"]},
            )

        def list_active(self, limit=1):
            cursor = data["before_cursor"] if self.cursor_calls == 0 else data["after_cursor"]
            self.cursor_calls += 1
            return {"cursor": cursor}

        def materialize(self):
            return self.state

        def follow(self, after_seq=0, *, limit=1):
            source = data["source"]
            return {
                "journal_state": source["journal_state"],
                "torn_bytes": source["torn_bytes"],
                "tail_truncated": source["tail_truncated"],
            }

    def fixed_list_view(_store, *, limit):
        return data["listing"]

    class FixedDateTime:
        @staticmethod
        def now(tz=None):
            value = RealDateTime(2025, 1, 1, tzinfo=timezone.utc)
            return value if tz is None else value.astimezone(tz)

    original_store = workspace.OutcomeStore
    original_list_view = workspace.list_view
    original_datetime = workspace.datetime
    try:
        workspace.OutcomeStore = FakeStore
        workspace.list_view = fixed_list_view
        workspace.datetime = FixedDateTime
        registration = workspace.ProjectRegistration(
            data["project"]["project_id"],
            data["project"]["name"],
            Path(data["project"]["repository"]),
        )
        return workspace.project_workspace((registration,))["projects"][0]
    finally:
        workspace.OutcomeStore = original_store
        workspace.list_view = original_list_view
        workspace.datetime = original_datetime


fixture = json.loads(FIXTURE.read_text(encoding="utf-8"))
if "--write-expected" in sys.argv:
    for case in fixture["cases"]:
        case["expected"] = oracle(case)
    FIXTURE.write_text(json.dumps(fixture, indent=2) + "\n", encoding="utf-8")
else:
    for case in fixture["cases"]:
        actual = oracle(case)
        if actual != case["expected"]:
            raise SystemExit(f"{case['name']}: Python workspace projection differs")
print(f"validated {len(fixture['cases'])} project workspace fixtures")
