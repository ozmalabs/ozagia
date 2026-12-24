"""Tests for enclosing-scope shadowing of a standalone JavaScript IIFE."""
from __future__ import annotations

import importlib
import pytest

from ozagia.index import tag_languages
from ozagia.index.js_context import (
    MAX_BYTES,
    MAX_DEPENDENCIES,
    MAX_DEPTH,
    shadowed,
)

pytest.importorskip("tree_sitter")
pytest.importorskip("tree_sitter_typescript")


def expression_statements(source: bytes):
    from tree_sitter import Language, Parser

    entry = tag_languages.language_for("component.tsx")
    grammar = importlib.import_module(entry["module"])
    parser = Parser(Language(getattr(grammar, entry["factory"])()))
    root = parser.parse(source).root_node
    found = []
    stack = [root]
    while stack:
        node = stack.pop()
        if node.type == "expression_statement":
            found.append(node)
        stack.extend(node.children)
    return root, sorted(found, key=lambda node: node.start_byte)


def span_of(source: bytes, needle: bytes, occurrence: int = 0):
    starts = []
    cursor = -1
    while True:
        cursor = source.find(needle, cursor + 1)
        if cursor < 0:
            break
        starts.append(cursor)
    start = starts[occurrence]
    root, statements = expression_statements(source)
    assert not root.has_error
    matches = [node for node in statements if int(node.start_byte) == start]
    assert len(matches) == 1
    return start, int(matches[0].end_byte)


def check(source: bytes, needle: bytes, dependencies: list[str],
          expected: list[str], occurrence: int = 0):
    start, end = span_of(source, needle, occurrence)
    assert shadowed(source, start, end, dependencies) == expected


def test_program_lexical_and_hoisted_bindings_shadow_dependencies():
    source = (
        b"const document = fake;\n"
        b"var Math;\n"
        b"function String() {}\n"
        b"let window;\n"
        b"(function (global) {\n"
        b"  return document + Math + String + window + fetch;\n"
        b"})(globalThis);\n"
    )
    check(
        source,
        b"(function (global)",
        ["window", "document", "Math", "String", "fetch"],
        ["window", "document", "Math", "String"],
    )


def test_declarations_after_target_still_shadow_their_scope():
    check(
        b"(function () {})();\nconst document = 1;\n",
        b"(function () {})",
        ["document"],
        ["document"],
    )
    check(
        b"(function () {})();\nvar Math;\nfunction String() {}\n",
        b"(function () {})",
        ["Math", "String"],
        ["Math", "String"],
    )


def test_enclosing_parameters_and_ignored_sibling_or_target_locals():
    source = (
        b"function boot(seed, {document: doc, ...rest}, Math) {\n"
        b"  var String;\n"
        b"  (function (window) {\n"
        b"    return document + doc + rest + Math + String + window;\n"
        b"  })(globalThis);\n"
        b"  function sibling() { const window = 1; return window; }\n"
        b"}\n"
    )
    check(
        source,
        b"(function (window)",
        ["document", "doc", "rest", "Math", "String", "window", "seed", "globalThis"],
        ["doc", "rest", "Math", "String", "seed"],
    )
    check(
        b"const build = document => { (function () {})(); };\n",
        b"(function () {})",
        ["document"],
        ["document"],
    )
    check(
        b"function outer({a: [window]}) { (function () {})(); }\n",
        b"(function () {})",
        ["window", "a"],
        ["window"],
    )


def test_imports_shadow_but_type_only_and_aliases_follow_local_names():
    source = (
        b"import defaultGlobal, { Math as M, document } from 'pkg';\n"
        b"import * as window from 'env';\n"
        b"import type { String } from 'types';\n"
        b"import 'side-effect';\n"
        b"(function () {\n"
        b"  return defaultGlobal + M + document + window + String + Math;\n"
        b"})();\n"
    )
    check(
        source,
        b"(function ()",
        ["document", "String", "window", "M", "defaultGlobal", "Math"],
        ["document", "window", "M", "defaultGlobal"],
    )
    check(
        b"import document = require('pkg');\n(function () {})();\n",
        b"(function () {})",
        ["document"],
        ["document"],
    )


def test_hoisting_nested_blocks_and_sibling_functions():
    source = (
        b"function run() {\n"
        b"  (function () {})();\n"
        b"  var document;\n"
        b"  let Math;\n"
        b"  { const window = 1; }\n"
        b"  function helper() { var String = 1; return String; }\n"
        b"}\n"
    )
    check(
        source,
        b"(function () {})",
        ["document", "Math", "window", "String", "helper"],
        ["document", "Math", "helper"],
    )
    check(
        b"function run() {\n"
        b"  if (true) { var document; }\n"
        b"  (function () {})();\n"
        b"}\n",
        b"(function () {})",
        ["document"],
        ["document"],
    )
    check(
        b"function sibling() { const document = 1; }\n(function () {})();\n",
        b"(function () {})",
        ["document"],
        [],
    )


def test_target_function_parameters_and_locals_are_not_enclosing():
    source = (
        b"const document = outerDocument;\n"
        b"(function (window) {\n"
        b"  const Math = 1;\n"
        b"  { let String = 2; }\n"
        b"  return document + window + Math + String;\n"
        b"})(globalThis);\n"
    )
    check(
        source,
        b"(function (window)",
        ["document", "window", "Math", "String"],
        ["document"],
    )


def test_loop_catch_switch_class_and_method_scopes():
    cases = [
        (
            b"for (let document of items) { (function () {})(); }\n",
            ["document"],
            ["document"],
        ),
        (
            b"for (var window in obj) { (function () {})(); }\n",
            ["window"],
            ["window"],
        ),
        (
            b"for (const [Math] of pairs) { (function () {})(); }\n",
            ["Math"],
            ["Math"],
        ),
        (
            b"for (document of items) { (function () {})(); }\n",
            ["document"],
            [],
        ),
        (
            b"try {} catch ({document: doc}) { (function () {})(); }\n",
            ["doc", "document"],
            ["doc"],
        ),
        (
            b"switch (x) { case 1: let String = 1; "
            b"case 2: (function () {})(); }\n",
            ["String"],
            ["String"],
        ),
        (
            b"class C { method(document) { (function () {})(); } }\n",
            ["document"],
            ["document"],
        ),
        (
            b"class C { static { const window = 1; (function () {})(); } }\n",
            ["window"],
            ["window"],
        ),
        (
            b"class Math {}\n(function () {})();\n",
            ["Math"],
            ["Math"],
        ),
    ]
    for source, dependencies, expected in cases:
        check(source, b"(function () {})", dependencies, expected)


def test_supported_iife_forms_accept_exact_statement_spans():
    forms = [
        b"(function () {})();\n",
        b"(function () {})()\n",
        b"(function () {}());\n",
        b"!function () {}();\n",
        b"void function () {}();\n",
        b"(() => {})();\n",
        b"((function () {}))();\n",
    ]
    for target in forms:
        source = b"const document = 1;\n" + target
        start, end = span_of(source, target.splitlines()[0])
        assert shadowed(source, start, end, ["document"]) == ["document"]


@pytest.mark.parametrize(
    "source,start,end",
    [
        (b"(function () {})();", -1, 18),
        (b"(function () {})();", 0, 99),
        (b"(function () {})();", 4, 4),
        (b"(function () {})();", True, 18),
        (b"(function () {})();", 0, 16.0),
        (b"(function () {})();", 0, 16),
        (b"(function () {})();\n", 0, 18),
        (b"const x = (function () {})();", 0, 28),
        (b"function () {}", 0, 15),
        (b"(function () {})();\n(function () {})();", 0, 37),
    ],
)
def test_ambiguous_or_non_iife_spans_are_rejected(source, start, end):
    with pytest.raises(ValueError):
        shadowed(source, start, end, ["document"])


def test_syntax_errors_and_dynamic_scope_constructs_are_rejected():
    with pytest.raises(ValueError):
        shadowed(b"(function () {});\nfunction broken(", 0, 17, ["document"])
    cases = [
        b"with (x) { (function () {})(); }\n",
        b"(function () { eval('x'); })();\n",
        b"function sibling() { eval('x'); }\n(function () {})();\n",
    ]
    for source in cases:
        start = source.find(b"(function ()")
        end = source.find(b";\n", start) + 1
        with pytest.raises(ValueError):
            shadowed(source, start, end, ["document"])


def test_input_validation_and_budgets(monkeypatch):
    source = b"(function () {});"
    start, end = 0, 17
    with pytest.raises(ValueError):
        shadowed("not bytes", start, end, [])
    with pytest.raises(ValueError):
        shadowed(b"", 0, 1, [])
    with pytest.raises(ValueError):
        shadowed(b"\xff(function () {});", 1, 18, [])
    with pytest.raises(ValueError):
        shadowed(b" " * (MAX_BYTES + 1), 0, 1, [])
    for dependencies in [
        "document",
        [1],
        [""],
        ["not a name"],
        ["a.b"],
        ["x" * 1 for _ in range(MAX_DEPENDENCIES + 1)],
    ]:
        with pytest.raises(ValueError):
            shadowed(source, start, end, dependencies)
    deep = b"const x = " + b"(" * (MAX_DEPTH + 2) + b"1" + b")" * (MAX_DEPTH + 2) + b";"
    with pytest.raises(ValueError, match="budget|nesting"):
        shadowed(deep, 0, len(deep), ["document"])
    monkeypatch.setattr(tag_languages, "language_for", lambda path: None)
    with pytest.raises(ValueError):
        shadowed(source, start, end, ["document"])


def test_dependency_order_and_duplicates_are_preserved_after_dedup():
    source = b"const document = 1; const Math = 2;\n(function () {})();\n"
    start, end = span_of(source, b"(function () {})")
    assert shadowed(
        source, start, end, ["window", "document", "document", "Math"]
    ) == ["document", "Math"]


def test_sibling_function_scope_budget_is_independent():
    sibling = b"(function(){ function f(){ let document = {}; } })();"
    target = b"(function(){ document.title; })();"
    prefix = sibling * 150
    assert shadowed(prefix + target, len(prefix), len(prefix + target), ["document"]) == []
    unsafe = b"(function(){ eval('x'); })();"
    with pytest.raises(ValueError):
        shadowed(unsafe + target, len(unsafe), len(unsafe + target), ["document"])
