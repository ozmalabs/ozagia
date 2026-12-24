"""Standalone JavaScript component graph contract tests."""
import pytest

from ozagia.index.js_graph import MAX_BYTES, project

pytest.importorskip("tree_sitter")
pytest.importorskip("tree_sitter_typescript")


def test_rename_preserves_ordered_closure_binding():
    source = b"function view(root) { const a = root; return () => a.textContent; }"
    graph = project(source)
    assert graph == project(source.replace(b"root", b"container"))
    assert graph != project(source.replace(b"a.text", b"root.text"))
    assert graph != project(source.replace(b"textContent", b"innerHTML"))
    assert sum(e["type"] == "binds_to" for e in graph["edges"]) >= 2


def test_callback_order_and_shadowing():
    before = b"function f(a,b) { a(); b(); }"
    assert project(before) != project(b"function f(a,b) { b(); a(); }")
    inner = b"function f(a) { return (b) => b.value; }"
    outer = b"function f(a) { return (b) => a.value; }"
    assert project(inner) != project(outer)
    assert project(inner) == project(b"function f(a) { return (a) => a.value; }")


@pytest.mark.parametrize("source", [b"", b"// comment", b"function (", b"x" * (MAX_BYTES + 1),
                                    b"(" * 110 + b"x" + b")" * 110, b"function f(a) { eval(a); }"])
def test_missing_or_unsupported_evidence(source):
    with pytest.raises(ValueError):
        project(source)


def test_property_and_shorthand_remain_observable():
    assert project(b"function f(a) { return {a}; }") != project(b"function f(b) { return {b}; }")
    assert project(b"function f(a) { return a.name; }") != project(b"function f(b) { return b.title; }")


def test_formatting_and_duplicate_use_sites():
    graph = project(b"function f(a){return a + a;}")
    assert graph == project(b"// build marker\nfunction f(b) { return b + b; }")
    uses = [e for e in graph["edges"] if e["type"] == "binds_to"]
    assert len(uses) == 2
    assert uses[0]["src"] != uses[1]["src"]
    assert uses[0]["tgt"] == uses[1]["tgt"]


def test_object_shorthand_and_final_terminator():
    original = project(b"function f(a) {return {a};}")
    assert original == project(b"function f(b){return {a:b}}")
    assert original != project(b"function f(b){return {b:b}}")
    with pytest.raises(ValueError):
        project(b"function f(__proto__){return {__proto__}}")


def test_empty_statement_preserved():
    assert project(b"function f(a){if(a); a();}") != project(b"function f(a){if(a) a();}")
