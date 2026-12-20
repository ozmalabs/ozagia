import base64

import pytest

from ozagia.program_graph import syntax


@pytest.mark.parametrize(
    ("path", "data"),
    [
        ("a.py", b"# comment\r\ndef f():\r\n    return 'caf\xc3\xa9'\r\n"),
        ("a.rs", b'#[cfg(feature = "x")]\nmacro_rules! m { () => {} }\nfn main() {}\n'),
        ("a.py", b"def broken(\xff\n"),
        ("a.bin", b"\x00\xffarbitrary"),
        ("a.py", b"   \n  # outside root\n\t"),
        ("a.rs", b"\xef\xbb\xbf  pub fn f() {}\r\n  "),
        ("a.py", b"(" * 1200 + b"a" + b")" * 1200),
        ("a.rs", b""),
    ],
)
def test_exact_round_trip(path, data):
    tree = syntax.parse(path, data)
    assert syntax.project(tree) == data
    assert tree["parser_status"] in {"available", "unavailable", "unsupported"}


def test_unavailable_parser_keeps_bytes(monkeypatch):
    monkeypatch.setattr(syntax, "_parser", lambda language: (None, "unavailable"))
    tree = syntax.parse("sample.rs", b"fn x() {}\xff")
    assert tree["parser_status"] == "unavailable"
    assert syntax.project(tree) == b"fn x() {}\xff"


def test_tampered_forest_is_rejected():
    tree = syntax.parse("a.py", b"x = 1\n")
    leaf = next(node for node in tree["nodes"].values() if "data" in node)
    leaf["data"] = "!"
    with pytest.raises(ValueError):
        syntax.validate(tree)


def test_ordered_gaps_and_leaf_data_mutation():
    pytest.importorskip("tree_sitter_python")
    raw = b"# before\nx = 1\n"
    tree = syntax.parse("a.py", raw)
    assert syntax.project(tree) == raw
    leaf = next(node for node in tree["nodes"].values() if node["kind"] == "gap")
    leaf["data"] = base64.b64encode(b"# changed").decode("ascii")
    assert b"# changed" in syntax.project(tree)


def test_reject_duplicate_ownership_and_detached_cycles():
    tree = syntax.parse("test.txt", b"z")
    tree["nodes"]["loop"] = {"kind": "test", "children": ["loop"]}
    with pytest.raises(ValueError):
        syntax.project(tree)
    tree["nodes"]["loop"]["children"] = [tree["root"], tree["root"]]
    with pytest.raises(ValueError):
        syntax.project(tree)
