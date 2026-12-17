#!/usr/bin/env python3
"""Check repository aperture cases against the Python source implementation."""

from __future__ import annotations

import json
from pathlib import Path
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "src"))

from ozagia.core.apertures import repo_apertures  # noqa: E402


FIXTURE = ROOT / "rust/crates/ozagia-report/fixtures/repo-apertures/cases.json"
cases = json.loads(FIXTURE.read_text(encoding="utf-8"))
for case in cases:
    with tempfile.TemporaryDirectory(prefix="ozagia-aperture-oracle-") as temp:
        root = Path(temp)
        directory = root / "ozagia" / "apertures"
        directory.mkdir(parents=True)
        for source in case["sources"]:
            (directory / source["path"]).write_text(
                source["content"], encoding="utf-8"
            )
        actual = repo_apertures(root)
    if actual != case["expected"]:
        raise SystemExit(f"{case['name']}: fixture differs from Python oracle")
print(f"Python repo_apertures oracle: {len(cases)} cases match")
