#!/usr/bin/env python3
"""Verify the explicit Rust facade and pre-dispatch Python compatibility path."""
from __future__ import annotations

from ozagia.edit.lossless import Leaf, LosslessError, LosslessText
from ozagia.edit.rust_backend import RustLosslessText


def assert_same(python: LosslessText, rust: RustLosslessText) -> None:
    assert rust.render() == python.render()
    assert len(rust) == len(python)
    assert [(leaf.kind, leaf.text) for leaf in rust.leaves] == [
        (leaf.kind, leaf.text) for leaf in python.leaves
    ]
    assert rust.cst_records() == python.cst_records()
    assert rust.stats() == python.stats()


def error_text(call) -> str:
    try:
        call()
    except LosslessError as error:
        return str(error)
    raise AssertionError("expected LosslessError")


python = LosslessText.from_lines("a\r\n😀")
rust = RustLosslessText.from_lines("a\r\n😀")
assert rust._python is None, "representable input must use the Rust extension"
assert_same(python, rust)
python.replace(1, 2, "ø")
rust.replace(1, 2, "ø")
assert rust._python is None
assert_same(python, rust)

python = LosslessText.from_python("x = '😀'  # keep\n")
rust = RustLosslessText.from_python("x = '😀'  # keep\n")
assert_same(python, rust)

source = "left\ud800right"
python = LosslessText.from_lines(source)
rust = RustLosslessText.from_lines(source)
assert rust._python is not None, "surrogate input must select Python before conversion"
assert_same(python, rust)
python.insert(4, "\udfff")
rust.insert(4, "\udfff")
assert_same(python, rust)
python.leaves.append(Leaf("manual", "!"))
rust.leaves.append(Leaf("manual", "!"))
assert_same(python, rust)

python = LosslessText.from_lines("x")
rust = RustLosslessText.from_lines("x")
huge = 10**100
expected = error_text(lambda: python.replace(huge, huge, ""))
assert error_text(lambda: rust.replace(huge, huge, "")) == expected
assert rust._python is not None, "wide integer must select Python before narrowing"
assert_same(python, rust)

python = LosslessText.from_lines("abc")
rust = RustLosslessText.from_lines("abc")
expected = error_text(lambda: python.replace(2, 1, "x"))
assert error_text(lambda: rust.replace(2, 1, "x")) == expected
assert rust._python is None, "ordinary invalid range retains the Rust path"
assert_same(python, rust)

print("opt-in Rust facade parity and fallback checks: ok")
