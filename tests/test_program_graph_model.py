import base64
import copy
import json

import pytest

from ozagia.program_graph import model, syntax


@pytest.mark.parametrize(
    "path,source",
    [
        ("a.rs", b"fn name() -> u32 { 42 }\r\n"),
        ("a.py", b"def name():\n    return 42  # test\n"),
    ],
)
def test_content_revision_and_identity(path, source):
    doc = model.ingest(path, source)
    assert doc == json.loads(json.dumps(model.ingest(path, source)))
    tree = model.current(doc)
    key = next(k for k, n in tree["nodes"].items() if n["kind"] == "identifier")
    op = {"op": "rename", "id": key, "before": "name", "after": "longer_name"}
    changed = model.edit(doc, doc["head"], [op])
    assert base64.b64decode(model.current(changed)["nodes"][key]["data"]) == b"longer_name"
    assert syntax.project(model.current(changed)) == source.replace(b"name", b"longer_name")
    restored = model.restore(changed, changed["head"], doc["head"])
    assert model.current(restored) == tree
    assert len(restored["history"]) == 3
    assert restored["head"] != doc["head"]
    with pytest.raises(ValueError):
        model.edit(changed, doc["head"], [op])
    with pytest.raises(ValueError):
        model.edit(doc, doc["head"], [op, op])
    with pytest.raises(ValueError):
        model.edit(doc, doc["head"], [{**op, "after": "bad name"}])
    broken = copy.deepcopy(restored)
    broken["history"][doc["head"]]["action"] = "forged"
    with pytest.raises(ValueError):
        model.current(broken)
    assert syntax.project(model.current(doc)) == source
