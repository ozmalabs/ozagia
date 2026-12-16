#!/usr/bin/env python3
"""Check the built PyO3 module against the pure Python source and shared TSVs."""
from __future__ import annotations

import argparse
import importlib.util
import importlib
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[4]
FIXTURES = ROOT / "rust/noncore/edit-lossless/fixtures"
sys.path.insert(0, str(ROOT / "src"))

from ozagia.edit.lossless import Leaf, LosslessError, LosslessText  # noqa: E402


def rows(name: str):
    for line in (FIXTURES / name).read_text(encoding="ascii").splitlines():
        if line and not line.startswith("#"):
            yield line.split("\t")


def decode(value: str) -> str:
    if value == "<empty>":
        return ""
    return bytes.fromhex(value).decode("utf-8")


def leaves(value: str) -> list[tuple[str, str]]:
    if value == "-":
        return []
    return [
        (decode(kind), decode(text))
        for kind, text in (item.split("=", 1) for item in value.split(";"))
    ]


def load_module(path: Path):
    if path.is_dir():
        sys.path.insert(0, str(path))
        return importlib.import_module("ozagia_edit_v1")
    spec = importlib.util.spec_from_file_location("ozagia_edit_v1", path)
    if spec is None or spec.loader is None:
        raise RuntimeError(f"cannot load extension: {path}")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("extension", type=Path)
    module = load_module(parser.parse_args().extension)
    assert module.api_version() == 1

    for source_hex, expected in rows("lines.tsv"):
        source = decode(source_hex)
        python = LosslessText.from_lines(source)
        actual = module.from_lines(source)
        assert actual == [(leaf.kind, leaf.text) for leaf in python.leaves]
        assert [text for _, text in actual] == (
            [] if expected == "-" else [decode(part) for part in expected.split(",")]
        )

    for source, start, end, replacement, rendered, expected_leaves in rows("replacements.tsv"):
        document = LosslessText.from_lines(decode(source))
        document.replace(int(start), int(end), decode(replacement))
        actual = module.replace(
            module.from_lines(decode(source)), int(start), int(end), decode(replacement)
        )
        assert actual == [(leaf.kind, leaf.text) for leaf in document.leaves]
        assert actual == leaves(expected_leaves)
        assert module.render(actual) == document.render() == decode(rendered)

    for leaf_spec, records_spec, stats_spec in rows("snapshots.tsv"):
        current = leaves(leaf_spec)
        python = LosslessText([Leaf(kind, text) for kind, text in current])
        actual_records = module.cst_records(current)
        assert actual_records == [
            (item["kind"], item["text"], item["start"], item["end"], item["child_index"])
            for item in python.cst_records()
        ]
        assert module.stats(current) == list(python.stats().items())
        assert actual_records == [
            (decode(kind), decode(text), int(start), int(end), int(index))
            for kind, text, start, end, index in (
                row.split(",") for row in records_spec.split(";")
            )
        ]
        assert module.stats(current) == [
            (decode(key), int(value))
            for key, value in (row.split("=") for row in stats_spec.split(";"))
        ]

    for operation, source, leaf_spec, start, end, replacement, expected in rows("errors.tsv"):
        try:
            if operation == "construct":
                module.from_leaves(leaves(leaf_spec), decode(source))
            else:
                module.replace(
                    module.from_lines(decode(source)),
                    int(start),
                    int(end),
                    decode(replacement),
                )
        except ValueError as error:
            assert str(error) == expected
        else:
            raise AssertionError("invalid shared error fixture was accepted")
        try:
            if operation == "construct":
                LosslessText([Leaf(kind, text) for kind, text in leaves(leaf_spec)], decode(source))
            else:
                LosslessText.from_lines(decode(source)).replace(
                    int(start), int(end), decode(replacement)
                )
        except LosslessError as error:
            assert str(error) == expected
        else:
            raise AssertionError("Python accepted invalid shared error fixture")

    # These are known representation limits that a Python selector must handle
    # before calling the extension.
    try:
        module.from_lines("\ud800")
    except UnicodeError:
        pass
    else:
        raise AssertionError("unpaired surrogate unexpectedly crossed the Rust str boundary")
    try:
        module.replace(module.from_lines("x"), 10**100, 10**100, "")
    except OverflowError:
        pass
    else:
        raise AssertionError("arbitrary-size index unexpectedly crossed the i64 boundary")

    print("PyO3 v1 API parity and boundary probes: ok")


if __name__ == "__main__":
    main()
