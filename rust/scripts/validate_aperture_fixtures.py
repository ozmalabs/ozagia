#!/usr/bin/env python3
"""Check the shared aperture validator corpus against Python authority."""

from __future__ import annotations

import copy
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "src"))

from ozagia.core.apertures import (  # noqa: E402
    ApertureError,
    builtin_apertures,
    validate_aperture,
)


def main() -> int:
    fixture = ROOT / "rust/crates/ozagia-report/fixtures/aperture-validation/cases.json"
    cases = json.loads(fixture.read_text(encoding="utf-8"))["cases"]
    for case in cases:
        original = copy.deepcopy(case["input"])
        try:
            actual = validate_aperture(case["input"])
        except ApertureError as exc:
            if case.get("error") != str(exc):
                raise AssertionError(
                    f"{case['name']}: expected {case.get('error')!r}, got {str(exc)!r}"
                ) from None
        else:
            if case.get("expected") != actual:
                raise AssertionError(f"{case['name']}: normalized output differs")
        if case["input"] != original:
            raise AssertionError(f"{case['name']}: input was mutated")
    print(f"validated {len(cases)} aperture cases against Python")

    builtin_fixture = (
        ROOT / "rust/crates/ozagia-report/fixtures/builtin-apertures.v1.json"
    )
    expected_builtins = json.loads(builtin_fixture.read_text(encoding="utf-8"))
    if builtin_apertures() != expected_builtins:
        raise SystemExit("built-in aperture catalog differs from Python authority")
    print(f"validated {len(expected_builtins)} built-in apertures against Python")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
