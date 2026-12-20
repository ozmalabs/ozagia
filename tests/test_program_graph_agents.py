import base64

import pytest

from ozagia.program_graph import agents, model, syntax


def _doc():
    return model.ingest("sample.py", b"left = 1\nright = 2\n")


def _identifier(tree, name):
    return next(
        key
        for key, node in tree["nodes"].items()
        if node["kind"] == "identifier" and base64.b64decode(node["data"]) == name.encode()
    )


def _integer(tree, value):
    return next(
        key
        for key, node in tree["nodes"].items()
        if node["kind"] in ("integer", "integer_literal")
        and base64.b64decode(node["data"]) == str(value).encode()
    )


def _plan(revision, node, before, after):
    return {
        "expected_revision": revision,
        "reads": [],
        "writes": [node],
        "scope": [node],
        "operations": [{"op": "integer", "id": node, "before": str(before), "after": str(after)}],
    }


def test_merges_independent_same_revision_operations_once():
    doc = _doc()
    tree = model.current(doc)
    left, right = _integer(tree, 1), _integer(tree, 2)
    result = agents.apply_plan(
        doc, doc["head"], [_plan(doc["head"], left, 1, 3), _plan(doc["head"], right, 2, 4)]
    )
    assert len(result["history"]) == len(doc["history"]) + 1
    output = syntax.project(model.current(result))
    assert output == b"left = 3\nright = 4\n"
    assert model.current(doc) == tree


def test_rejects_overlap_stale_revision_and_out_of_scope_write():
    doc = _doc()
    tree = model.current(doc)
    node = _integer(tree, 1)
    first = _plan(doc["head"], node, 1, 3)
    overlap = _plan(doc["head"], node, 1, 4)
    with pytest.raises(ValueError, match="conflicting"):
        agents.apply_plan(doc, doc["head"], [first, overlap])
    stale = dict(first, expected_revision="wrong")
    with pytest.raises(ValueError, match="stale"):
        agents.apply_plan(doc, doc["head"], [stale])
    invalid = dict(first, scope=[])
    with pytest.raises(ValueError, match="scope"):
        agents.apply_plan(doc, doc["head"], [invalid])


def test_rejects_stale_token_precondition():
    doc = _doc()
    node = _integer(model.current(doc), 1)
    with pytest.raises(ValueError, match="stale or unchanged"):
        agents.apply_plan(doc, doc["head"], [_plan(doc["head"], node, 9, 3)])
