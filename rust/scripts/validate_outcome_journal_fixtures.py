#!/usr/bin/env python3
"""Validate shared outcome journal follow fixtures against Python OutcomeStore."""

from __future__ import annotations

import json
import tempfile
from pathlib import Path

from ozagia.core.outcomes.store import OutcomeStore
from ozagia.core.outcomes.records import PAYLOAD_SCHEMAS

ROOT = Path(__file__).resolve().parents[1]
FIXTURE = ROOT / "noncore/outcome-journal/fixtures/follow.v1.json"
fixture = json.loads(FIXTURE.read_text(encoding="utf-8"))
if fixture.get("schema") != "ozagia.outcomes.follow-fixtures.v1":
    raise SystemExit("unsupported outcome journal fixture schema")
if fixture.get("event_schemas") != dict(sorted(PAYLOAD_SCHEMAS.items())):
    raise SystemExit("Python event-to-payload schema table differs from fixture")

with tempfile.TemporaryDirectory(prefix="ozagia-outcome-journal-fixtures-") as temporary:
    base = Path(temporary)
    for case in fixture["cases"]:
        state = base / case["name"]
        state.mkdir()
        (state / "journal.jsonl").write_bytes(case["journal"].encode("utf-8"))
        actual = OutcomeStore(base, state_dir=state, actor="fixture").follow(
            **case["query"])
        if actual != case["expected"]:
            raise SystemExit(f"{case['name']}: Python follow projection differs")

print(f"validated {len(fixture['cases'])} shared outcome journal fixtures")
