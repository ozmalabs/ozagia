import json
from threading import Barrier

import pytest

from ozagia.core.work_generation import Worklist, trace


def test_exception_in_subtest_is_not_a_survivor(tmp_path):
    from ozagia.core.diagnostic_suite import run_suite

    directory = tmp_path / "suites/core"
    directory.mkdir(parents=True)
    (directory / "test_cases.py").write_text("""import unittest
class Example(unittest.TestCase):
    def test_case(self):
        with self.subTest(i=1): raise ValueError()
        with self.subTest(i=2): self.fail()
""")
    result = run_suite({"conformance": tmp_path}, ["test_cases"], [], tmp_path)
    assert result["failures"] == 1 and len(result["errors"]) == 1
    assert [item["exception"] for item in result["details"]] == ["ValueError"]


def allocate(items, done):
    return dict(
        selected=[item["id"] for item in items if set(item["needs"]) <= done][:4],
        deferred={},
        dispatch_authorized=False,
        next_ms=None,
    )


def test_children_require_observation_and_do_not_replay(tmp_path):
    def load():
        return Worklist(tmp_path, "a" * 64, allocate)

    q = load()
    barrier = Barrier(4, timeout=5)
    keys = [q.add(name, "trace", {}, lambda: dict(worker=barrier.wait())) for name in "abcd"]
    with pytest.raises(ValueError):
        q.add("a", "join", {}, lambda: {}, parents=keys)
    assert q.execute()
    q = load()
    for name in "abcd":
        q.add(name, "trace", {}, lambda: pytest.fail("replayed"))
    assert len(q.results) == 4
    key = q.add("a", "join", {}, lambda: dict(count=len(q.results)), parents=keys)
    assert q.execute()
    assert json.loads((q.folder / (key + ".json")).read_bytes())["result"] == {"count": 4}


def test_interrupt_and_no_allocation_are_visible(tmp_path):
    q = Worklist(tmp_path, "b" * 64, lambda items, done: dict(allocate(items, done), selected=[]))
    key = q.add("a", "task", {}, lambda: {})
    assert not q.execute()
    assert "attention" in json.loads((tmp_path / "worklist.json").read_bytes())
    q.allocate = allocate
    assert q.execute() and q.records[key]["status"] == "blocked"
    f = q.folder / (key + ".json")
    f.write_text(json.dumps(dict(json.loads(f.read_bytes()), status="running")))
    q = Worklist(tmp_path, "b" * 64, allocate)
    q.add("a", "task", {}, lambda: pytest.fail("replayed"))
    assert q.records[key]["status"] == "interrupted" and not q.execute()


def test_roots_cross_projects_without_promoting_impact():
    graph = dict(
        snapshot_digest="a",
        tasks=[dict(project="p", id="a"), dict(project="q", id="b")],
        edges=[
            {"from": "a", "to": "b", "kind": "depends_on"},
            {"from": "b", "to": "c", "kind": "impacts"},
        ],
    )
    queue = dict(snapshot_digest="a", verified_done=[])
    assert trace(graph, queue, "p")["roots"] == {"a": ["b"]}
    graph["edges"].append({"from": "b", "to": "a", "kind": "depends_on"})
    assert trace(graph, queue, "p")["roots"] == {"a": ["a", "b"]}
