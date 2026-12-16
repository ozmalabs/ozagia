#!/usr/bin/env python3
"""Check shared edit-lossless fixtures against the Python implementation."""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[4]
sys.path.insert(0, str(ROOT / "src"))

from ozagia.edit.lossless import LosslessText  # noqa: E402

FIXTURES = Path(__file__).resolve().parents[1] / "fixtures"


def rows(name: str):
    for line in (FIXTURES / name).read_text(encoding="ascii").splitlines():
        if line and not line.startswith("#"):
            yield line.split("\t")


def decode(value: str) -> str:
    if value == "<empty>":
        return ""
    return bytes.fromhex(value).decode("utf-8")


for fields in rows("lines.tsv"):
    source, expected = fields
    leaves = [] if expected == "-" else [decode(part) for part in expected.split(",")]
    actual = LosslessText.from_lines(decode(source))
    assert [leaf.text for leaf in actual.leaves] == leaves

for source, start, end, replacement, expected in rows("replacements.tsv"):
    actual = LosslessText.from_lines(decode(source))
    actual.replace(int(start), int(end), decode(replacement))
    assert actual.render() == decode(expected)

print("edit-lossless shared fixtures: ok")
