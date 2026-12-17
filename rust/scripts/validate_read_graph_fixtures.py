#!/usr/bin/env python3
"""Compare the read-graph fixture categories to the Python oracle."""

import json
import tempfile
from pathlib import Path

from ozagia.core.view import ViewError, read_graph


fixture_path = (
    Path(__file__).parents[1]
    / "crates/ozagia-report/fixtures/read-graph/cases.json"
)
fixture = json.loads(fixture_path.read_text(encoding="utf-8"))
with tempfile.TemporaryDirectory(prefix="ozagia-read-graph-") as temporary:
    root = Path(temporary)
    for index, case in enumerate(fixture["cases"]):
        path = root / f"case-{index}.json"
        if case.get("directory"):
            path.mkdir()
        elif not case.get("missing"):
            content = (
                bytes(case["bytes"])
                if "bytes" in case
                else case["content"].encode("utf-8")
            )
            path.write_bytes(content)
        try:
            actual = read_graph(path)
        except ViewError as error:
            message = str(error)
            if "decode_error" in case:
                assert message.endswith(case["decode_error"]), case["name"]
            if case.get("error_detail") == "is_directory":
                assert message == (
                    f"cannot read graph at {path}: "
                    f"[Errno 21] Is a directory: '{path}'"
                ), case["name"]
            if message.startswith("no graph at "):
                kind = "not_found"
            elif " is not valid JSON:" in message:
                kind = "invalid_json"
            elif message.endswith(" must be a JSON object"):
                kind = "not_object"
            else:
                kind = "read"
            assert case.get("error_kind") == kind, case["name"]
        else:
            assert actual == case["expected"], case["name"]
