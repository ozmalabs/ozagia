#!/usr/bin/env python3
"""Check shared edit-wire operation fixtures against LosslessText."""
import json
from pathlib import Path

from ozagia.edit.lossless import Leaf, LosslessError, LosslessText


BASE = Path(__file__).resolve().parents[1] / "noncore/edit-wire/fixtures/cases.json"


def check_error(case):
    req = case["request"]
    expected = case["response"]["error"]["message"]
    op = req["op"]
    try:
        if op == "from_leaves":
            LosslessText([Leaf(**leaf) for leaf in req["leaves"]], req["source"])
        elif op == "delete":
            LosslessText.from_lines(req["source"]).delete(req["start"], req["end"])
        else:
            return
    except LosslessError as exc:
        assert str(exc) == expected, case["name"]
    else:
        raise AssertionError(f"{case['name']}: expected LosslessError")


def check_success(case):
    req = case["request"]
    op = req["op"]
    if op == "capabilities":
        return
    if op == "from_python":
        doc = LosslessText.from_python(req["source"])
    elif op == "from_leaves":
        doc = LosslessText([Leaf(**leaf) for leaf in req["leaves"]], req["source"])
    else:
        doc = LosslessText.from_lines(req["source"])

    if op == "replace":
        doc.replace(req["start"], req["end"], req["text"])
    elif op == "insert":
        doc.insert(req["at"], req["text"])
    elif op == "delete":
        doc.delete(req["start"], req["end"])

    expected = case.get("python_response", case["response"])["result"]
    if "text" in expected:
        assert doc.render() == expected["text"], case["name"]
    if "leaves" in expected:
        assert [leaf.__dict__ for leaf in doc.leaves] == expected["leaves"], case["name"]
    if "cst_records" in expected:
        assert doc.cst_records() == expected["cst_records"], case["name"]
    if "stats" in expected:
        assert doc.stats() == expected["stats"], case["name"]


def validate(case):
    response = case["response"]
    if case["request"]["op"] == "from_python":
        check_success(case)
        return
    if not response["ok"]:
        check_error(case)
        return
    check_success(case)


if __name__ == "__main__":
    for fixture in json.loads(BASE.read_text(encoding="utf-8")):
        validate(fixture)
