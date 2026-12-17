#!/usr/bin/env python3
"""Verify shared static HTML output against the Python source renderer."""

from __future__ import annotations

import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "src"))

from ozagia.view_html import render_html  # noqa: E402


FIXTURE = ROOT / "rust/crates/ozagia-report/fixtures/html/cases.json"
cases = json.loads(FIXTURE.read_text(encoding="utf-8"))
for case in cases:
    actual = render_html(case["view"], title=case["title"])
    if actual != case["expected_html"]:
        raise SystemExit(f"{case['name']}: stored HTML differs from Python oracle")
print(f"Python view_html oracle: {len(cases)} cases match exact HTML")
