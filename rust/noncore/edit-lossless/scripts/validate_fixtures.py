#!/usr/bin/env python3
"""Check shared edit-lossless fixtures against the Python implementation."""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[4]
sys.path.insert(0, str(ROOT / "src"))

from ozagia.edit.lossless import Leaf, LosslessError, LosslessText  # noqa: E402

FIXTURES = Path(__file__).resolve().parents[1] / "fixtures"


def rows(name: str):
    for line in (FIXTURES / name).read_text(encoding="ascii").splitlines():
        if line and not line.startswith("#"):
            yield line.split("\t")


def decode(value: str) -> str:
    if value == "<empty>":
        return ""
    return bytes.fromhex(value).decode("utf-8")


def decode_leaves(value: str) -> list[Leaf]:
    if value == "-":
        return []
    return [
        Leaf(decode(kind), decode(text))
        for kind, text in (entry.split("=", 1) for entry in value.split(";"))
    ]


for fields in rows("lines.tsv"):
    source, expected = fields
    leaves = [] if expected == "-" else [decode(part) for part in expected.split(",")]
    actual = LosslessText.from_lines(decode(source))
    assert [leaf.text for leaf in actual.leaves] == leaves

for source, start, end, replacement, expected, expected_leaves in rows("replacements.tsv"):
    actual = LosslessText.from_lines(decode(source))
    actual.replace(int(start), int(end), decode(replacement))
    assert actual.render() == decode(expected)
    assert actual.leaves == decode_leaves(expected_leaves)

for leaf_spec, record_spec, stats_spec in rows("snapshots.tsv"):
    actual = LosslessText(decode_leaves(leaf_spec))
    expected_records = []
    for item in record_spec.split(";"):
        kind, text, start, end, child_index = item.split(",")
        expected_records.append(
            {
                "kind": decode(kind),
                "text": decode(text),
                "start": int(start),
                "end": int(end),
                "child_index": int(child_index),
            }
        )
    expected_stats = [
        (decode(key), int(value))
        for key, value in (entry.split("=") for entry in stats_spec.split(";"))
    ]
    assert actual.cst_records() == expected_records
    assert list(actual.stats().items()) == expected_stats

for operation, source, leaf_spec, start, end, replacement, expected in rows("errors.tsv"):
    if operation == "construct":
        try:
            LosslessText(decode_leaves(leaf_spec), decode(source))
        except LosslessError as exc:
            assert str(exc) == expected
        else:
            raise AssertionError("constructor fixture accepted malformed leaves")
        continue
    actual = LosslessText.from_lines(decode(source))
    original = list(actual.leaves)
    try:
        actual.replace(int(start), int(end), decode(replacement))
    except LosslessError as exc:
        assert str(exc) == expected
        assert actual.leaves == original
    else:
        raise AssertionError("range fixture accepted an invalid range")

print("edit-lossless shared fixtures: ok")
