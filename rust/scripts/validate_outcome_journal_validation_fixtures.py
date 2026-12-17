#!/usr/bin/env python3
"""Compare shared journal validation fixtures with the Python scanner."""

import json
import tempfile
from pathlib import Path

from ozagia.core.outcomes.errors import (
    OutcomeBoundsError,
    OutcomeIntegrityError,
    OutcomeUnsupportedError,
)
from ozagia.core.outcomes.store import _scan_journal

fixture_path = (
    Path(__file__).parents[1]
    / "noncore/outcome-journal/fixtures/validation.v1.json"
)
fixture = json.loads(fixture_path.read_text(encoding="utf-8"))
if fixture.get("schema") != "ozagia.outcomes.journal-validation-fixtures.v1":
    raise SystemExit("unsupported journal validation fixture schema")

with tempfile.TemporaryDirectory(prefix="ozagia-journal-validation-") as temp_dir:
    path = Path(temp_dir) / "outcomes.jsonl"
    for case in fixture["cases"]:
        path.write_bytes(case["journal"].encode("utf-8"))
        try:
            _scan_journal(path)
        except OutcomeUnsupportedError:
            actual = "unsupported"
        except OutcomeBoundsError:
            actual = "bounds"
        except OutcomeIntegrityError:
            actual = "integrity"
        else:
            actual = "accepted"
        if actual != case["expected"]:
            raise SystemExit(
                f"{case['name']}: expected {case['expected']}, got {actual}"
            )
print(f"validated {len(fixture['cases'])} shared journal validation fixtures")
