#!/usr/bin/env python3
"""Check graph-kind cases against the Python implementation."""

import json
from pathlib import Path

from ozagia.core.view import ViewError, graph_kind


path = Path(__file__).parents[1] / "crates/ozagia-report/fixtures/graph-kind/cases.json"
fixture = json.loads(path.read_text(encoding="utf-8"))
for case in fixture["cases"]:
    try:
        actual = graph_kind(case["graph"])
    except ViewError as error:
        assert case.get("error") == str(error), case["name"]
    else:
        assert case.get("expected") == actual, case["name"]
