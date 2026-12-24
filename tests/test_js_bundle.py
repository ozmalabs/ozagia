"""Discovering standalone function-expression IIFE statements in JS bundles."""
import pytest

from ozagia.index.js_bundle import MAX_BYTES, MAX_DEPTH, discover

pytest.importorskip("tree_sitter")
pytest.importorskip("tree_sitter_typescript")


def test_minified_siblings_and_exact_spans():
    first = b"(function(g){var x=String(Math.max(1,2));g(document);})(window);"
    second = b"(function(g){g(String(0));})(window)"
    source = first + second
    found = discover(source)
    assert len(found) == 2
    one, two = found
    assert (one["start"], one["end"]) == (0, len(first))
    assert one["source"] == first
    assert one["dependencies"] == ["Math", "String", "document", "window"]
    assert (two["start"], two["end"]) == (len(first), len(source))
    assert two["source"] == second + b";"
    assert two["dependencies"] == ["String", "window"]
    assert source[one["start"]:one["end"]] == first
    assert source[two["start"]:two["end"]] == second


def test_nested_wrappers_siblings_and_ordered_candidates():
    inner = b"(function(inner){inner(window);})(document);"
    outer = b"(function(){var a=helper();" + inner + b"})();"
    sibling = b"!function(){decode(String(payload));}();"
    source = (
        b'define("m",function(){' + outer + b"});\n"
        + sibling
    )
    found = discover(source)
    assert [item["start"] for item in found] == sorted(
        item["start"] for item in found)
    assert len(found) == 3
    outer_item, inner_item, sibling_item = found
    assert source[outer_item["start"]:outer_item["end"]] == outer
    assert source[inner_item["start"]:inner_item["end"]] == inner
    assert source[sibling_item["start"]:sibling_item["end"]] == sibling
    assert outer_item["dependencies"] == ["document", "helper", "window"]
    assert inner_item["dependencies"] == ["document", "window"]
    assert sibling_item["dependencies"] == ["String", "decode", "payload"]


def test_utf8_byte_offsets_and_unicode_content():
    prefix = "/* café 世界 */\n".encode("utf-8")
    statement = (
        '(function(g){const label="naïve 日本語";'
        "g.text=document.title+String(label.length);})(window);"
    ).encode("utf-8")
    source = prefix + statement
    found = discover(source)
    assert len(found) == 1
    item = found[0]
    assert item["start"] == len(prefix)
    assert item["end"] == len(source)
    assert item["source"] == statement
    assert source[item["start"]:item["end"]] == statement
    assert item["dependencies"] == ["String", "document", "window"]


def test_missing_final_semicolon_normalized_without_moving_span():
    source = b'  (function () { foo() })()  '
    found = discover(source)
    assert len(found) == 1
    item = found[0]
    assert item["start"] == 2
    assert item["end"] == len(source) - 2
    assert item["source"] == source[item["start"]:item["end"]] + b";"
    assert item["dependencies"] == ["foo"]


def test_scope_shadowing_destructuring_and_globals():
    source = (
        b"(function({a=window.x},[b,...rest]){"
        b"const {c:d=document,e}=a;"
        b"function inner(v=Math){return v+b+d+e+rest;}"
        b"return inner()+String(1);"
        b"})(obj);"
    )
    found = discover(source)
    assert len(found) == 1
    assert found[0]["dependencies"] == [
        "Math", "String", "document", "obj", "window"]
    assert found[0]["source"] == source
    assert found[0]["dependencies"] == sorted(found[0]["dependencies"])


def test_non_iife_and_non_standalone_forms_are_not_candidates():
    source = (
        b"const x=(function(){return 1;})();\n"
        b"(()=>{foo();})();\n"
        b"(function(){foo();})\n"
        b"window.answer=(function(){return 42;})();\n"
        b"function wrapper(){return function(){bar();}();}\n"
    )
    assert discover(source) == []


def test_throw_in_source_is_parsed_not_executed():
    source = b"(function(){throw new Error('must not run');})();"
    found = discover(source)
    assert len(found) == 1
    assert found[0]["dependencies"] == ["Error"]


@pytest.mark.parametrize("source", [
    b"",
    b"function (",
    b"(function(){})(); function (",
    b"(function(){})(); )",
    b"\xff\xfe(function(){})();",
    "not bytes",
    None,
    b"x" * (MAX_BYTES + 1),
    b"(" * (MAX_DEPTH + 2) + b"x" + b")" * (MAX_DEPTH + 2),
])
def test_malformed_oversize_and_overdeep_inputs_are_rejected(source):
    with pytest.raises(ValueError):
        discover(source)
