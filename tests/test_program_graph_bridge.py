import json

from ozagia.program_graph.bridge import bridge, rust_definitions
from ozagia.program_graph.syntax import parse


def test_bridge_exact_byte_and_line_spans():
    source = b"def alpha():\n    return 1\n"
    tree = parse("a.py", source)
    facts = [
        {
            "id": "sym:alpha",
            "name": "alpha",
            "kind": "function",
            "path": "a.py",
            "start_byte": 0,
            "end_byte": 25,
        },
        {"path": "a.py", "start_line": 2, "end_line": 2},
    ]
    rows = bridge(tree, source, facts)
    assert rows[0]["status"] == "matched"
    # A line-only span is deliberately not treated as the enclosing function.
    assert rows[1]["status"] == "unmatched"


def test_bridge_preserves_stale_and_path_ambiguity_explicitly():
    source = b"x = 1\n"
    tree = parse("a.py", source)
    facts = [
        {"path": "b.py", "start_byte": 0, "end_byte": 1},
        {"path": "a.py", "start_byte": 0, "end_byte": 1},
    ]
    assert bridge(tree, source, facts)[0]["reason"] == "path_mismatch"
    stale = bridge(tree, b"x = 2\n", facts)[1]
    assert stale["status"] == "stale"
    assert stale["reason"] == "source_differs_from_syntax_tree"


def test_existing_rust_index_on_canonical_json():
    raw = b"pub fn admitted(count: u32) -> bool { count <= 8 }\n"
    tree = json.loads(json.dumps(parse("src/lib.rs", raw), sort_keys=True))
    (definition,) = rust_definitions(tree)
    assert definition["symbol"] == "admitted" and definition["status"] == "matched"
    fact = {"path": "src/lib.rs", "start_byte": 7, "end_byte": 15}
    assert bridge(tree, raw, [fact])[0]["syntax_node"] == definition["candidates"][0]
    assert bridge(tree, raw, [{**fact, "source_sha256": "old"}])[0]["status"] == "stale"
