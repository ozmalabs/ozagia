#!/usr/bin/env python3
"""Check the shared line/edit wire fixtures against LosslessText."""
import json
from pathlib import Path

from ozagia.edit.lossless import LosslessText


BASE = Path(__file__).resolve().parents[1] / "noncore/edit-wire/fixtures/cases.json"


def validate(case):
    req = case["request"]
    op = req["op"]
    if op in {"capabilities", "from_python"} or not case["response"]["ok"]:
        return
    doc = LosslessText.from_lines(req["source"])
    if op == "replace":
        doc.replace(req["start"], req["end"], req["text"])
    elif op == "insert":
        doc.insert(req["at"], req["text"])
    elif op == "delete":
        doc.delete(req["start"], req["end"])
    expected = case["response"]["result"]
    if "text" in expected:
        assert doc.render() == expected["text"], case["name"]
    records = doc.cst_records()
    assert records == expected.get("leaves", records), case["name"]
    assert doc.stats() == expected.get("stats", doc.stats()), case["name"]


if __name__ == "__main__":
    for fixture in json.loads(BASE.read_text(encoding="utf-8")):
        validate(fixture)
