#!/usr/bin/env python3
"""Compare daemon deadline contract fixtures with the Python server predicate."""
from __future__ import annotations

import json
from pathlib import Path
from unittest.mock import patch

from ozagia.daemon.server import _expired


FIXTURES = Path(__file__).resolve().parents[1] / "noncore/daemon-wire/fixtures/deadlines.json"


def main() -> None:
    data = json.loads(FIXTURES.read_text(encoding="utf-8"))
    for case in data["cases"]:
        request = case["request"]
        op = request.get("op") if isinstance(request, dict) else None
        # The dispatcher invokes _expired only for these two operations.
        with patch("ozagia.daemon.server.time.time", return_value=case["now_ms"] / 1000):
            actual = op in {"tool", "after"} and _expired(request)
        assert actual is case["expired"], (case["name"], actual, case["expired"])


if __name__ == "__main__":
    main()
