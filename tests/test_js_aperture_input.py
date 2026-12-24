"""Mechanical JavaScript aperture input contract tests."""
import copy

import pytest

from ozagia.index.js_graph import MAX_BYTES, aperture_input, project

pytest.importorskip("tree_sitter")
pytest.importorskip("tree_sitter_typescript")

APERTURE_ATTRS = {"field", "ordered", "named", "start", "end", "symbol"}


def strip_aperture(graph):
    result = copy.deepcopy(graph)
    for node in result["nodes"]:
        for name in APERTURE_ATTRS:
            node["attrs"].pop(name, None)
    return result


def assert_aperture_contract(graph, expanded):
    nodes = graph["nodes"]
    edges = graph["edges"]
    assert nodes and nodes[0]["type"] == "program"
    assert nodes[0]["attrs"]["field"] == ""
    assert nodes[0]["attrs"]["ordered"] == 0

    children = [[] for _ in nodes]
    bindings = {}
    for edge in edges:
        src, tgt = edge["src"], edge["tgt"]
        assert 0 <= src < len(nodes) and 0 <= tgt < len(nodes)
        if edge["type"] == "binds_to":
            assert src not in bindings
            bindings[src] = tgt
        else:
            assert src < tgt
            children[src].append(tgt)

    parents = [child for group in children for child in group]
    assert len(parents) == len(set(parents))
    assert set(parents) == set(range(1, len(nodes)))
    private = {i for i, node in enumerate(nodes)
               if node["attrs"].get("private") is True}
    for i, node in enumerate(nodes):
        attrs = node["attrs"]
        assert node["id"] == i
        assert isinstance(node["type"], str)
        assert isinstance(attrs["field"], str)
        assert type(attrs["ordered"]) is int
        assert type(attrs["named"]) is bool
        assert type(attrs["start"]) is int and type(attrs["end"]) is int
        assert 0 <= attrs["start"] <= attrs["end"] <= len(expanded)
        assert "symbol" in attrs
        ordered = sorted(children[i])
        assert [nodes[c]["attrs"]["ordered"] for c in ordered] == list(
            range(len(ordered)))
        if i in private:
            assert node["type"] == "identifier"
            assert attrs["symbol"] == i
        else:
            target = bindings.get(i)
            if target is not None:
                assert node["type"] == "identifier"
                assert target in private and attrs["symbol"] == target
            else:
                assert attrs["symbol"] is None
        if not children[i] and attrs["symbol"] is None:
            assert isinstance(attrs["token"], str)
            assert expanded[attrs["start"]:attrs["end"]].decode() == attrs["token"]


def test_project_output_is_preserved_and_enriched():
    source = b"function view(root) { const a = root; return () => a.textContent; }"
    base = project(source)
    rich = aperture_input(source)

    assert strip_aperture(rich) == base
    assert rich["edges"] == base["edges"]
    assert sum(edge["type"] == "binds_to" for edge in rich["edges"]) >= 2
    assert_aperture_contract(rich, source)


def test_field_ordered_named_and_offsets():
    source = b"function f(a) { return a + a; }"
    graph = aperture_input(source)
    assert_aperture_contract(graph, source)

    nodes = graph["nodes"]
    f_decl = next(n for n in nodes
                  if n["type"] == "identifier" and n["attrs"].get("token") == "f")
    assert f_decl["attrs"]["field"] == "name"
    assert f_decl["attrs"]["named"] is True
    assert f_decl["attrs"]["symbol"] is None
    f_start = source.index(b"f(")
    assert (f_decl["attrs"]["start"], f_decl["attrs"]["end"]) == (
        f_start, f_start + 1)

    params = next(n for n in nodes if n["type"] == "formal_parameters")
    assert params["attrs"]["field"] == "parameters"
    assert params["attrs"]["named"] is True

    a_nodes = [n for n in nodes
               if n["type"] == "identifier"
               and source[n["attrs"]["start"]:n["attrs"]["end"]] == b"a"]
    assert len(a_nodes) == 3
    declaration = a_nodes[0]
    assert declaration["attrs"].get("private") is True
    assert declaration["attrs"]["symbol"] == declaration["id"]
    assert declaration["attrs"]["field"] == "pattern"
    assert all(n["attrs"]["symbol"] == declaration["id"] for n in a_nodes[1:])
    assert all("token" not in n["attrs"] for n in a_nodes)

    plus = next(n for n in nodes if n["type"] == "+")
    assert plus["attrs"]["named"] is False
    assert plus["attrs"]["field"] == "operator"
    assert plus["attrs"]["symbol"] is None


def test_shorthand_expanded_offsets_and_binding():
    source = b"function f(a) {return {a};}"
    expanded = b"function f(a) {return {a:a};}"
    graph = aperture_input(source)
    assert_aperture_contract(graph, expanded)

    nodes = graph["nodes"]
    declaration = next(
        n for n in nodes
        if n["type"] == "identifier"
        and n["attrs"].get("private") is True
        and expanded[n["attrs"]["start"]:n["attrs"]["end"]] == b"a")
    assert declaration["attrs"]["start"] == source.index(b"a)")
    assert declaration["attrs"]["end"] == declaration["attrs"]["start"] + 1
    key_pos = expanded.index(b"{a:a}") + 1
    refs = [
        n for n in nodes
        if n["type"] == "identifier" and n["attrs"]["symbol"] == declaration["id"]
        and n["id"] != declaration["id"]
    ]
    assert len(refs) == 1
    assert refs[0]["attrs"]["start"] == key_pos + 2
    assert refs[0]["attrs"]["end"] == key_pos + 3
    assert refs[0]["attrs"]["field"] == "value"
    assert strip_aperture(graph) == project(source)


@pytest.mark.parametrize("source", [
    b"",
    b"// comment",
    b"function (",
    b"x" * (MAX_BYTES + 1),
    b"(" * 110 + b"x" + b")" * 110,
    b"function f(a) { eval(a); }",
    b"function f(a) { eval((a)); }",
    b"function f(a) { with (a) { return a; } }",
    b"\xff\xfe",
])
def test_script_guards(source):
    with pytest.raises(ValueError):
        aperture_input(source)
