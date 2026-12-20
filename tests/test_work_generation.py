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
    with pytest.raises(ValueError, match="changed start history"):
        q.add("a", "task", {}, lambda: pytest.fail("replayed"))
    q = Worklist(tmp_path, "c" * 64, allocate)

    def interrupt():
        raise SystemExit(2)

    key = q.add("a", "task", {}, interrupt)
    with pytest.raises(SystemExit):
        q.execute()
    q = Worklist(tmp_path, "c" * 64, allocate)
    q.add("a", "task", {}, lambda: pytest.fail("replayed"))
    assert q.records[key]["status"] == "interrupted" and not q.execute()


def test_legacy_records_enrolled_without_rewrite_or_replay(tmp_path):
    from ozagia.core.work_generation import digest

    snap = "d" * 64
    folder = tmp_path / ("generated-" + snap)
    folder.mkdir()
    scope = dict(snapshot=snap, project="a", kind="test", parents={}, inputs=digest({}))
    key = digest(scope)
    path = folder / (key + ".json")
    original = json.dumps(
        dict(
            scope=scope,
            status="blocked",
            error="ValueError",
            approval=None,
            dispatch_authorized=False,
        )
    )
    path.write_text(original)
    work = Worklist(tmp_path, snap, allocate)
    assert path.read_text() == original
    assert json.loads((work.history.folder / key).read_bytes())["status"] == "blocked"
    path.unlink()
    with pytest.raises(ValueError, match="previously started"):
        Worklist(tmp_path, snap, allocate).add("a", "test", {}, lambda: pytest.fail("replayed"))
    work.history.folder.rename(tmp_path / "removed")
    with pytest.raises(ValueError, match="missing start inventory"):
        Worklist(tmp_path, snap, allocate)


def test_prior_selection_refuses_replay_when_both_files_are_missing(tmp_path):
    snap = "d" * 64
    q = Worklist(tmp_path, snap, allocate)
    key = q.add("p", "inspect", {}, lambda: dict(ok=True))
    event = dict(snapshot=snap, selected=[key], dispatch_authorized=False)
    log = tmp_path / "stream-events.jsonl"
    log.write_text(json.dumps(event) + "\n")
    assert q.execute()

    def restart():
        restored = Worklist(tmp_path, snap, allocate)
        restored.add("p", "inspect", {}, lambda: pytest.fail("replayed"))
        return restored

    assert restart().results[key] == {"ok": True}
    log.write_text((json.dumps(event) + "\n") * 2)
    with pytest.raises(ValueError, match="duplicate generated"):
        restart()
    log.write_text(json.dumps(event) + "\n")
    (q.folder / (key + ".json")).unlink()
    (q.history.folder / key).unlink()
    with pytest.raises(ValueError, match="unreconciled scheduler"):
        restart()
    log.write_text(json.dumps(dict(event, snapshot="other")) + "\n")
    assert key in restart().pending


def test_partial_event_and_authorized_journal_fail_closed(tmp_path):
    log = tmp_path / "stream-events.jsonl"
    for raw in (
        "{",
        json.dumps(dict(snapshot="a" * 64, selected=[], dispatch_authorized=True)) + "\n",
    ):
        log.write_text(raw)
        with pytest.raises(ValueError):
            Worklist(tmp_path, "a" * 64, allocate)


def test_journal_required_before_callback(tmp_path):
    snap = "f" * 64
    with pytest.raises(ValueError, match="missing scheduler journal"):
        Worklist(tmp_path, snap, allocate, require_journal=True)
    log = tmp_path / "stream-events.jsonl"
    log.touch()
    q = Worklist(tmp_path, snap, allocate, require_journal=True)
    key = q.add("p", "inspect", {}, lambda: dict(ok=True))
    with pytest.raises(ValueError, match="not durably journaled"):
        q.execute()
    assert not (q.folder / (key + ".json")).exists()

    def journal(items, done):
        result = allocate(items, done)
        log.write_text(json.dumps(dict(result, snapshot=snap)) + "\n")
        return result

    q.allocate = journal
    assert q.execute() and q.results[key]["ok"]
    log.write_text("")
    with pytest.raises(ValueError, match="inconsistent scheduler history"):
        Worklist(tmp_path, snap, allocate, require_journal=True)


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
