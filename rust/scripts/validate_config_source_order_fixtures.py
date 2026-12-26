#!/usr/bin/env python3
"""Check synthetic Rust source-order cases against Python TOML and project parsing."""

from __future__ import annotations

import json
import sys
import tempfile
import tomllib
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "src"))
from ozagia.config import _parse  # noqa: E402

FIXTURES = (
    Path(__file__).resolve().parents[1]
    / "fixtures"
    / "config-source-order"
    / "cases.json"
)


def main() -> int:
    cases = json.loads(FIXTURES.read_text(encoding="utf-8"))
    if not cases or len({case["id"] for case in cases}) != len(cases):
        raise SystemExit("expected nonempty fixtures with unique IDs")
    for case in cases:
        data = tomllib.loads(case["toml"])
        runtime = data.get("runtime", {})
        actual = {
            "environments": list(data.get("environments", {})),
            "services": list(data.get("services", {})),
            "relays": list(data.get("relays", {})),
            "runtime_services": list(runtime.get("services", {})),
            "runtime_tunnels": list(runtime.get("tunnels", {})),
        }
        if actual != case["expected"]:
            raise SystemExit(f"{case['id']}: {actual!r} != {case['expected']!r}")
        with tempfile.TemporaryDirectory() as temp:
            config = _parse(Path(temp), None, data)
        projected = {
            key: [entry.name for entry in getattr(config, key)] for key in actual
        }
        if projected != actual:
            raise SystemExit(f"{case['id']}: project order {projected!r} != {actual!r}")
    print(f"{len(cases)} source-order fixtures match tomllib and project parsing")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
