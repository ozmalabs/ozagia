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


@pytest.mark.parametrize('fault', ['alias', 'timeout', 'subprocess', 'custom', 'nan', 'infinite'])
def test_blocked_diagnostic_restart(tmp_path, fault):
    import subprocess
    from hashlib import sha256
    from pathlib import Path
    from ozagia.core import openapi_repair

    secret = 'sensitive-input-never-persist'
    calls = []

    def fail():
        calls.append(1)
        if fault == 'alias':
            openapi_repair.dependencies(tmp_path, tmp_path / secret)
        if fault == 'timeout':
            raise subprocess.TimeoutExpired([secret], 1, output=secret)
        if fault == 'subprocess':
            raise subprocess.CalledProcessError(1, [secret], stderr=secret)
        if fault == 'custom':
            raise type(secret, (Exception,), {})(secret)
        return {secret: float('nan' if fault == 'nan' else 'inf')}

    actions = dict(alias='inspect_validation', timeout='inspect_execution_limit',
                   subprocess='inspect_offline_check', custom='inspect_callback',
                   nan='inspect_validation', infinite='inspect_validation')
    for first in (True, False):
        work = Worklist(tmp_path, 'e' * 64, allocate)
        key = work.add('p', 'check', {}, fail)
        other = work.add('q', 'independent', {}, lambda: {'ok': True})
        assert work.execute() is first
        assert calls == [1] and work.results == {other: {'ok': True}}
        row = json.loads((tmp_path / 'worklist.json').read_bytes())['jobs'][key]
        assert row['status'] == 'blocked' and row['diagnostic']['action'] == actions[fault]
        if fault == 'alias':
            site = row['diagnostic']['site']
            source = Path(openapi_repair.__file__)
            assert site['module'] == source.name and site['sha256'] == sha256(source.read_bytes()).hexdigest()
            assert 'PACKAGE_ROOT' in source.read_text().splitlines()[site['line'] - 1]
        assert not any(secret in p.read_text() for p in tmp_path.rglob('*') if p.is_file())
        with pytest.raises(ValueError, match='unobserved prerequisite'):
            work.add('p', 'dependent', {}, lambda: {}, parents=[key])


@pytest.mark.parametrize('fault', ['action', 'line', 'module', 'digest', 'grant'])
def test_reject_changed_diagnostic(tmp_path, fault):
    from ozagia.core.work_generation import digest

    work = Worklist(tmp_path, 'a' * 64, allocate)
    key = work.add('p', 'check', {}, lambda: {})
    assert work.execute()
    path = work.folder / (key + '.json')
    row = json.loads(path.read_bytes())
    info = row['diagnostic']
    if fault == 'action':
        info['action'] = 'retry'
    elif fault == 'line':
        info['site']['line'] = True
    elif fault == 'module':
        info['site']['module'] = '../outside.py'
    elif fault == 'digest':
        info['site']['sha256'] = 'unknown'
    else:
        info['approval'] = True
    path.write_text(json.dumps(row))
    marker = work.history.folder / key
    marker.write_text(json.dumps(dict(json.loads(marker.read_bytes()), record=digest(row))))
    with pytest.raises(ValueError, match='invalid blocked diagnostic'):
        work.history.audit(work.folder)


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


@pytest.mark.parametrize("after", [2, 3])
@pytest.mark.parametrize("blocked", [True, False])
def test_restart_finishes_prepared_result_once(tmp_path, monkeypatch, after, blocked):
    from ozagia.core import work_generation as module

    snap = "a" * 64
    q = Worklist(tmp_path, snap, allocate)
    calls = []

    def callback():
        calls.append(1)
        if blocked:
            raise ValueError("fixture")
        return {"verified": True}

    key = q.add("p", "inspect", {}, callback)
    writes = []
    publish = module._publish

    def stop(path, row):
        publish(path, row)
        writes.append(path)
        if len(writes) == after:
            raise SystemExit(2)

    with monkeypatch.context() as patch:
        patch.setattr(module, "_publish", stop)
        with pytest.raises(SystemExit):
            q.execute()
    marker = q.history.folder / key
    original = marker.read_bytes()
    q.history.audit(q.folder)
    assert original == marker.read_bytes()
    def lost():
        raise RuntimeError("lost watcher")

    with pytest.raises(RuntimeError, match="lost watcher"):
        Worklist(tmp_path, snap, allocate, check_owner=lost).add("p", "inspect", {}, callback)
    assert marker.read_bytes() == original
    changed = json.loads(original)
    changed["prepared"]["dispatch_authorized"] = 0
    changed["record"] = module.digest(changed["prepared"])
    marker.write_text(json.dumps(changed))
    with pytest.raises(ValueError, match="changed prepared completion"):
        q.history.audit(q.folder)
    marker.write_bytes(original)
    for _ in range(2):
        fresh = Worklist(tmp_path, snap, allocate)
        fresh.add("p", "inspect", {}, callback)
        assert not fresh.execute() and calls == [1]
        assert fresh.records[key]["status"] == ("blocked" if blocked else "observed")
        assert fresh.results == ({} if blocked else {key: {"verified": True}})
        assert "prepared" not in json.loads(marker.read_bytes())


def test_unconfirmed_terminal_row_cannot_upgrade_a_start(tmp_path):
    from ozagia.core.work_generation import digest

    snap = "a" * 64
    q = Worklist(tmp_path, snap, allocate)
    key = q.add("p", "inspect", {}, lambda: {"ok": True})
    q.history.reserve(key)
    row = q.history.running(q.pending[key][1])
    row.update(status="observed", result={"ok": True}, digest=digest({"ok": True}))
    (q.folder / (key + ".json")).write_text(json.dumps(row))
    with pytest.raises(ValueError, match="changed terminal"):
        q.history.audit(q.folder)
    with pytest.raises(ValueError, match="changed terminal"):
        Worklist(tmp_path, snap, allocate).add("p", "inspect", {}, lambda: pytest.fail("replayed"))


def test_durable_preparation_survives_process_exit(tmp_path):
    import os
    import subprocess
    import sys

    from ozagia.core import work_generation as module

    snap = "b" * 64
    (tmp_path / "stream-events.jsonl").touch()
    script = '''
import json, os, sys
from pathlib import Path
from ozagia.core import work_generation as module
root = Path(sys.argv[1])
def allocate(items, done):
    event = dict(snapshot="b"*64, selected=[items[0]["id"]], dispatch_authorized=False)
    with (root / "stream-events.jsonl").open("a") as log:
        log.write(json.dumps(event)+"\\n")
        log.flush()
        os.fsync(log.fileno())
    return dict(event, deferred={}, next_ms=None)
def callback():
    (root / "called").touch(exist_ok=False)
    return {"count": 1}
publish = module._publish
def interrupt(path, row):
    publish(path, row)
    if "prepared" in row:
        os._exit(73)
module._publish = interrupt
work = module.Worklist(root, "b"*64, allocate, require_journal=True)
work.add("p", "review", {}, callback)
work.execute()
'''
    child = subprocess.run([sys.executable, "-IB", "-c", script, str(tmp_path)],
                           timeout=15, env=dict(os.environ, TMPDIR=str(tmp_path)))
    assert child.returncode == 73 and (tmp_path / "called").exists()
    work = Worklist(tmp_path, snap, allocate, require_journal=True)
    key = work.add("p", "review", {}, lambda: pytest.fail("replayed"))
    assert work.results[key] == {"count": 1} and not work.execute()
    assert module.prior_selections(tmp_path, snap) == {key: 1}
    work.history.folder.with_suffix(".initialized").unlink()
    with pytest.raises(ValueError, match="missing start inventory initialization"):
        Worklist(tmp_path, snap, allocate, require_journal=True)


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
