#!/usr/bin/env python3
"""Check shared raw config registry fixtures against Python's current oracle."""
from __future__ import annotations

import json
import sys
import tomllib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "src"))
from ozagia.core.settings import validate_file_value  # noqa: E402


def parse(fragment: str):
    return tomllib.loads("value = " + fragment)["value"]


def main() -> int:
    fixture = ROOT / "rust/fixtures/config-registry-validation/cases.tsv"
    count = 0
    for line_no, raw in enumerate(fixture.read_text().splitlines(), 1):
        if not raw or raw.startswith("#"):
            continue
        key, source, expected = raw.split("|", 2)
        value = parse(source)
        try:
            got = validate_file_value(key, value)
        except (TypeError, ValueError):
            if expected != "!":
                raise AssertionError(f"{fixture}:{line_no}: {key} rejected, expected {expected}")
        else:
            if expected == "!":
                raise AssertionError(f"{fixture}:{line_no}: {key} accepted unexpectedly: {got!r}")
            want = parse(expected)
            if got != want:
                raise AssertionError(f"{fixture}:{line_no}: got {got!r}, expected {want!r}")
        count += 1
    print(f"validated {count} shared registry fixtures against Python")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
