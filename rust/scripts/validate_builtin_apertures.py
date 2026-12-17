#!/usr/bin/env python3
"""Compare embedded Rust aperture data with the Python source oracle."""

from __future__ import annotations

import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "src"))

from ozagia.core.apertures import builtin_apertures  # noqa: E402


FIXTURE = ROOT / "rust/crates/ozagia-report/fixtures/builtin-apertures.json"
expected = builtin_apertures()
recorded = json.loads(FIXTURE.read_text(encoding="utf-8"))
if recorded != expected:
    raise SystemExit("embedded built-in apertures differ from Python oracle")
print(f"Python builtin_apertures oracle: {len(recorded)} definitions match")
